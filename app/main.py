"""FastAPI backend for the LocArc UI."""
from __future__ import annotations

import base64
import json
import os
import platform
import queue
import re
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import chats as chatsvc
from . import genai_engine as genai_mod
from . import models as modelsvc
from . import stats as statsvc
from . import tasks as taskmod
from . import updater
from .config import (
    APP_NAME,
    APP_VERSION,
    DATA_DIR,
    MODELS_DIR,
    STATIC_DIR,
    get_preset,
    load_config,
    save_config,
    save_preset,
)
from .i18n import normalize, tr

app = FastAPI(title=APP_NAME, version=APP_VERSION)


def _lang(request: Request | None) -> str:
    if request is None:
        return "en"
    return normalize(request.headers.get("accept-language"))

# ------------------------------------------------------------------ config / tasks


SECRET_KEYS = ("hf_token",)


@app.get("/api/config")
def api_get_config():
    cfg = load_config()
    masked = {k: ("" if k in SECRET_KEYS else v) for k, v in cfg.items()}
    return {**masked,
            "app_version": APP_VERSION,
            "legacy_install": bool(updater.legacy_install_markers()),
            "data_dir": str(DATA_DIR), "models_dir": str(MODELS_DIR),
            "hf_token_set": bool(cfg.get("hf_token"))}


def _validated_port(value, key: str, lang: str) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError) as e:
        raise HTTPException(400, tr(lang, "err.bad_port", key=key)) from e
    if not 1 <= port <= 65535:
        raise HTTPException(400, tr(lang, "err.bad_port", key=key))
    return port


@app.post("/api/config")
def api_post_config(body: dict, request: Request):
    lang = _lang(request)
    body = dict(body or {})
    for key in ("ui_port", "rest_port", "grpc_port"):
        if key in body:
            body[key] = _validated_port(body[key], key, lang)
    if "keep_runtimes" in body:
        try:
            body["keep_runtimes"] = max(0, min(50, int(body["keep_runtimes"])))
        except (TypeError, ValueError):
            body["keep_runtimes"] = 3
    # secrets: keep existing value when the field is omitted entirely
    cfg = load_config()
    for k in SECRET_KEYS:
        if k not in body:
            body[k] = cfg.get(k, "")
    return save_config(body)


@app.get("/api/tasks")
def api_tasks():
    return taskmod.list_all()


@app.post("/api/tasks/{tid}/cancel")
def api_task_cancel(tid: str):
    return {"cancelled": taskmod.cancel(tid)}


# ------------------------------------------------------------------ self-update


@app.get("/api/update/check")
def api_update_check(request: Request, force: int = 0):
    lang = _lang(request)
    try:
        info = updater.check_for_update(force=bool(force), lang=lang)
    except Exception as e:
        raise HTTPException(502, tr(lang, "err.update_failed", error=e)) from e
    return {**info,
            "frozen": bool(getattr(sys, "frozen", False)),
            "self_update": updater.can_self_update()}


@app.post("/api/update/run")
def api_update_run(body: dict, request: Request):
    lang = _lang(request)
    if not getattr(sys, "frozen", False):
        raise HTTPException(400, tr(lang, "err.update_source_mode"))
    if not updater.can_self_update():
        raise HTTPException(400, tr(lang, "err.update_managed_mode"))
    try:
        info = updater.check_for_update(force=False, lang=lang)
    except Exception as e:
        raise HTTPException(502, tr(lang, "err.update_failed", error=e)) from e
    tag = str((body or {}).get("tag") or "")
    if not info.get("available") or (tag and tag != info.get("tag")):
        raise HTTPException(400, tr(lang, "err.update_not_available"))
    tid = taskmod.create("update", tr(lang, "task.update_title", version=info.get("latest", "")), lang)
    threading.Thread(target=updater.update_worker, args=(tid, info), daemon=True).start()
    return {"task_id": tid}


@app.get("/api/devices")
def api_devices():
    """Devices visible to the bundled OpenVINO runtime (CPU/GPU/NPU)."""
    try:
        return {"devices": [d["id"] for d in genai_mod.list_devices()]}
    except Exception:
        return {"devices": None}


# ------------------------------------------------------------------ models


@app.get("/api/models")
def api_models():
    return modelsvc.scan()


@app.get("/api/models/search")
def api_models_search(request: Request, q: str = "", limit: int = 20,
                      sort: str = "downloads", cursor: str = ""):
    """Search Hugging Face for OpenVINO IR models (requires the .xml + .bin pair)."""
    lang = _lang(request)
    query = (q or "").strip()
    if not query:
        raise HTTPException(400, tr(lang, "err.search_query_required"))
    if len(query) > 120:
        query = query[:120]
    token = load_config().get("hf_token") or None
    try:
        results, next_cursor = modelsvc.search_hf_ir(query, limit=limit, sort=sort,
                                                     token=token, cursor=cursor or None)
        # Typing/pasting a full repo id should always find the repo, even when the
        # text search would rank it poorly.
        if "/" in query and " " not in query and not cursor:
            exact = modelsvc.repo_ir_info(query, token)
            if exact and not any(item["repo_id"] == exact["repo_id"] for item in results):
                results.insert(0, exact)
    except httpx.TransportError as e:
        # network-level failure (timeout/reset/DNS): a distinct, actionable
        # message instead of a bare "search failed"
        raise HTTPException(502, tr(lang, "err.search_unreachable", error=e)) from e
    except Exception as e:
        raise HTTPException(502, tr(lang, "err.search_failed", error=e)) from e
    return {"query": query, "results": results, "next": next_cursor}


@app.delete("/api/models/{name}")
def api_model_delete(name: str, request: Request):
    lang = _lang(request)
    try:
        modelsvc.delete(name, lang=lang)
    except Exception as e:
        raise HTTPException(404, str(e)) from e
    cfg = load_config()
    if cfg.get("selected_model") == name:
        save_config({"selected_model": None})
    return {"ok": True}


@app.post("/api/models/download_hf")
def api_dl_hf(body: dict, request: Request):
    lang = _lang(request)
    repo = (body.get("repo_id") or "").strip().strip("/")
    if not repo or "/" not in repo or " " in repo:
        raise HTTPException(400, tr(lang, "err.bad_repo_id"))
    patterns = body.get("allow_patterns")
    if isinstance(patterns, str):
        patterns = [p.strip() for p in patterns.split(",") if p.strip()] or None
    ignore_patterns = list(modelsvc.IR_IGNORE_PATTERNS) if body.get("ir_only") else None
    token = load_config().get("hf_token") or None
    # Reject duplicates: the same repo must not be downloaded twice in parallel
    # (double-click) or again while it is already in the library.
    err_state = modelsvc.claim_hf_download(repo)
    if err_state:
        raise HTTPException(409, tr(lang, f"err.hf_download_{err_state}"))
    tid = taskmod.create("model", tr(lang, "task.hf_download", repo=repo), lang)
    taskmod.update(tid, repo=repo)
    modelsvc.set_hf_download_task(repo, tid)
    try:
        threading.Thread(target=modelsvc.download_hf_worker,
                         args=(tid, repo, body.get("revision") or None, patterns, token,
                               ignore_patterns),
                         daemon=True).start()
    except Exception:
        modelsvc.release_hf_download(repo)
        raise
    return {"task_id": tid}


@app.post("/api/models/download_url")
def api_dl_url(body: dict, request: Request):
    lang = _lang(request)
    url = (body.get("url") or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        raise HTTPException(400, tr(lang, "err.bad_url"))
    tid = taskmod.create("model", tr(lang, "task.url_download", url=url[:70]), lang)
    threading.Thread(target=modelsvc.download_url_worker,
                     args=(tid, url, (body.get("name") or "").strip() or None,
                           bool(body.get("extract", True))),
                     daemon=True).start()
    return {"task_id": tid}


# ------------------------------------------------------------------ model load (LM Studio style)
# Detailed OVMS settings live only in the Settings tab; the load dialog stays minimal.


@app.get("/api/server/status")
def api_status():
    return genai_mod.engine.status()


@app.get("/api/diagnostics")
def api_diagnostics():
    """One-shot support bundle: versions, devices and the last load error.

    Lets a user paste everything needed to triage a load failure (runtime
    version, detected devices, load state/error, config with secrets masked)
    into a bug report without collecting logs by hand.
    """
    return {
        "app": {"name": APP_NAME, "version": APP_VERSION,
                "os": f"{platform.system()} {platform.release()}",
                "python": sys.version.split()[0]},
        "runtimes": [],
        "server": genai_mod.engine.status(),
        "config": {k: ("" if k in SECRET_KEYS else v) for k, v in load_config().items()},
    }


@app.get("/api/model/load_options")
def api_load_options(model: str):
    """Defaults for the load dialog: saved per-model preset over global config."""
    cfg = load_config()
    p = get_preset(model)
    try:
        devices = [d["id"] for d in genai_mod.list_devices()]
    except Exception:
        devices = None
    warnings: list[str] = []
    model_dir = MODELS_DIR / model
    meta = modelsvc.read_meta(model_dir)
    quant = modelsvc.quant_info(f"{model} {meta.get('origin', '')}")
    kind = modelsvc.detect_kind(model_dir) if model else "unknown"
    if kind in ('text_generation', 'embeddings', 'rerank', 'image_generation', 'text2speech', 'speech2text'):
        # OpenVINO GenAI loads the pipeline but then fails at generation time
        # without the tokenizer IR, which many community repos do not ship.
        candidates = [model_dir / "openvino_tokenizer.xml"]
        try:
            candidates += [sub / "openvino_tokenizer.xml" for sub in model_dir.iterdir() if sub.is_dir()]
        except OSError:
            pass
        if not any(path.is_file() for path in candidates):
            warnings.append("tokenizer_missing")
    return {
        "devices": devices,
        "kind": kind,
        "multimodal": modelsvc.is_multimodal(model_dir) if kind == "text_generation" else False,
        "template_vars": modelsvc.chat_template_vars(model_dir) if kind == "text_generation" else [],
        "warnings": warnings,
        "quant": quant["precision"],
        "cw": quant["cw"],
        "device": p.get("device") or cfg.get("target_device") or "AUTO",
        "mode": p.get("mode") or cfg.get("serve_mode") or "auto",
        "max_prompt_len": p.get("max_prompt_len"),
        "cache_size": p.get("cache_size"),
        "max_num_seqs": p.get("max_num_seqs"),
        "max_num_batched_tokens": p.get("max_num_batched_tokens"),
        "kv_cache_precision": p.get("kv_cache_precision"),
        "enable_prefix_caching": p.get("enable_prefix_caching"),
        "pipeline_type": p.get("pipeline_type"),
    }


def _free_ram_gb() -> float:
    """Available physical RAM in GiB (best effort; 8.0 when it cannot be read)."""
    if os.name == "nt":
        try:
            import ctypes

            class _MEM(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            st = _MEM()
            st.dwLength = ctypes.sizeof(_MEM)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return st.ullAvailPhys / (1024 ** 3)
        except Exception:
            return 8.0
    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return (pages * page_size) / (1024 ** 3)
    except (ValueError, OSError, AttributeError):
        return 8.0


@app.get("/api/model/recommend")
def api_recommend(model: str, request: Request):
    """Heuristic LLM load options from model size and free RAM.
    OVMS has no CPU-memory-offload flag; u8 KV precision + bounded cache is the lever."""
    lang = _lang(request)
    size_bytes = modelsvc.model_size_bytes(model)
    if size_bytes <= 0:
        raise HTTPException(404, tr(lang, "err.model_not_found"))
    size_gb = max(0.5, size_bytes / (1024 ** 3))
    free_gb = _free_ram_gb()
    cache = min(16, max(2, round(size_gb / 2)))
    # keep total (weights + kv) under ~80% of free RAM
    budget = max(1, int(free_gb * 0.8 - size_gb * 1.2))
    cache = int(max(1, min(cache, budget)))
    return {
        "cache_size": cache,
        "kv_cache_precision": "u8" if size_gb >= 4 else "",
        "max_num_seqs": 1,
        "model_size_gb": round(size_gb, 1),
        "free_ram_gb": round(free_gb, 1),
    }


@app.post("/api/model/load")
def api_load(body: dict, request: Request):
    lang = _lang(request)
    cfg = load_config()
    model = (body.get("model") or cfg.get("selected_model") or "").strip()
    if not model:
        raise HTTPException(400, tr(lang, "err.no_model_selected"))

    preset = get_preset(model)
    device = (body.get("device") or preset.get("device") or cfg.get("target_device") or "AUTO").strip()
    mode = (body.get("mode") or preset.get("mode") or cfg.get("serve_mode") or "auto").strip()
    if mode not in ("auto", "classic", "text_generation", "image_generation"):
        raise HTTPException(400, tr(lang, "err.bad_mode", allowed="auto / classic / text_generation / image_generation"))
    INT_KEYS = ("max_prompt_len", "cache_size", "max_num_seqs", "max_num_batched_tokens")
    STR_KEYS = ("kv_cache_precision", "pipeline_type")
    llm_options = {}
    for k in INT_KEYS + STR_KEYS + ("enable_prefix_caching",):
        v = body.get(k, preset.get(k))
        if v in (None, ""):
            continue
        if k == "enable_prefix_caching":  # pass only explicit choice (true/false)
            llm_options[k] = "true" if v in (True, "true", "1", 1) else "false"
            continue
        # max_prompt_len is only accepted by the NPU plugin (CPU/GPU reject it at init)
        if k == "max_prompt_len" and "NPU" not in device.upper():
            continue
        if k in STR_KEYS:
            vv = str(v).strip()
            allowed = {"kv_cache_precision": ("u8",), "pipeline_type": ("LM", "LM_CB", "VLM", "VLM_CB", "AUTO")}[k]
            if vv and vv not in allowed:
                raise HTTPException(400, tr(lang, "err.bad_option_value",
                                            key=k, allowed=" / ".join(allowed)))
            if vv:
                llm_options[k] = vv
            continue
        try:
            llm_options[k] = int(float(v))  # OVMS parses these as integers
        except (TypeError, ValueError) as e:
            raise HTTPException(400, tr(lang, "err.bad_option_number", key=k)) from e

    if mode not in ("auto", "text_generation", "image_generation"):
        raise HTTPException(400, tr(lang, "err.genai_mode_unsupported", mode=mode))
    genai_opts = dict(llm_options)
    # the engine wants a real bool ("true"/"false" strings come from the preset)
    genai_opts["enable_prefix_caching"] = llm_options.get("enable_prefix_caching", "true") != "false"
    try:
        genai_mod.engine.load(model, device, genai_opts,
                              graph_cache=bool(cfg.get("graph_cache", True)))
    except Exception as e:
        raise HTTPException(400, str(e)) from e
    save_preset(model, {"device": device, "mode": mode, **llm_options})
    save_config({"selected_model": model})
    return {"ok": True, **genai_mod.engine.status()}


@app.post("/api/model/unload")
def api_unload():
    genai_mod.engine.unload()
    return {"ok": True}


@app.get("/api/server/logs")
def api_logs(tail: int = 200):
    st = genai_mod.engine.status()
    lines = [f"[genai] load_state={st['load_state']} model={st.get('model') or '-'} device={st.get('device') or '-'}"]
    if st.get("load_error"):
        lines.append(f"[genai] {str(st['load_error'])[:400]}")
    return {"lines": lines}


# ------------------------------------------------------------------ chat sessions


@app.get("/api/chats")
def api_chats(request: Request):
    return chatsvc.list_chats(lang=_lang(request))


@app.post("/api/chats")
def api_chat_create(request: Request):
    return chatsvc.create(lang=_lang(request))


# Registered before /api/chats/{cid} so "export" is not read as a chat id.
@app.get("/api/chats/export")
def api_chats_export():
    chats = chatsvc.export_all()
    return {"app": "locarc", "type": "chats", "version": 1,
            "exported_at": time.time(), "count": len(chats), "chats": chats}


@app.post("/api/chats/import")
def api_chats_import(body: dict, request: Request):
    lang = _lang(request)
    items = body.get("chats") if isinstance(body, dict) else None
    if not isinstance(items, list) or len(items) > 20000:
        raise HTTPException(400, tr(lang, "err.bad_chat_import"))
    return chatsvc.import_many(items, lang=lang)


@app.delete("/api/chats")
def api_chats_reset():
    return {"deleted": chatsvc.delete_all()}


@app.get("/api/chats/{cid}")
def api_chat_get(cid: str, request: Request):
    lang = _lang(request)
    try:
        return chatsvc.get(cid, lang=lang)
    except Exception as e:
        raise HTTPException(404, str(e)) from e


@app.put("/api/chats/{cid}")
def api_chat_save(cid: str, body: dict, request: Request):
    lang = _lang(request)
    try:
        return chatsvc.save(cid, body or {}, lang=lang)
    except Exception as e:
        raise HTTPException(400, str(e)) from e


@app.delete("/api/chats/{cid}")
def api_chat_delete(cid: str, request: Request):
    lang = _lang(request)
    try:
        chatsvc.delete(cid, lang=lang)
    except Exception as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True}


# ------------------------------------------------------------------ usage statistics


@app.get("/api/stats/summary")
def api_stats_summary(days: int = 30, recent: int = 25):
    return statsvc.summary(days=days, recent=recent)


@app.delete("/api/stats")
def api_stats_clear():
    statsvc.clear()
    return {"ok": True}


# ------------------------------------------------------------------ proxy (GenAI engine)


def _genai_stats_ctx(cfg: dict, model: str, device: str) -> dict | None:
    """Record one chat run against the in-process engine (streamed only)."""
    if cfg.get("stats_enabled", True) is False:
        return None
    return {"kind": "chat", "model": model, "mode": "text_generation",
            "device": device, "runtime": "genai", "stream": True}


def _genai_sse(messages: list, params: dict, ctx: dict | None):
    """OpenAI-compatible SSE chunks straight from the GenAI engine."""
    def gen():
        try:
            model = genai_mod.engine.status().get("model") or "genai"
            for channel, text in genai_mod.engine.stream_chat(messages, params):
                delta = {"reasoning_content": text} if channel == "r" else {"content": text}
                payload = {"id": "chatcmpl-genai", "object": "chat.completion.chunk",
                           "model": model,
                           "choices": [{"index": 0, "delta": delta}]}
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            yield "data: " + json.dumps({"id": "chatcmpl-genai", "object": "chat.completion.chunk",
                                         "choices": [{"index": 0, "delta": {},
                                                      "finish_reason": "stop"}]}) + "\n\n"
            yield "data: [DONE]\n\n"
        finally:
            usage = genai_mod.engine.last_usage or {}
            if ctx is not None:
                run = dict(ctx)
                run.update(ok=not usage.get("error"), cancelled=bool(usage.get("cancelled")),
                           completion_tokens=usage.get("completion_tokens"),
                           ttft_ms=usage.get("ttft_ms"), total_ms=usage.get("total_ms"),
                           tps=usage.get("tok_s"))
                err = usage.get("error")
                if err:
                    run["error"] = str(err)[:200]
                statsvc.record(run)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


async def _genai_image(request: Request, lang: str, eng, st: dict, cfg: dict):
    """Serve /proxy/v3/images/generations from the loaded diffusion pipeline."""
    def _err(msg: str, code: int):
        return JSONResponse({"error": msg}, status_code=code)

    if st.get("kind") != "diffusion":
        return _err(tr(lang, "err.genai_diffusion_not_loaded"), 503)
    raw = await request.body()
    try:
        data = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeDecodeError):
        return _err("invalid JSON body", 400)
    if not isinstance(data, dict):
        return _err("invalid JSON body", 400)
    prompt = data.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return _err(tr(lang, "err.prompt_required"), 400)
    m = re.match(r"^(\d+)x(\d+)$", str(data.get("size") or "512x512"))
    width, height = (int(m.group(1)), int(m.group(2))) if m else (512, 512)
    width = max(256, min(2048, width // 8 * 8))
    height = max(256, min(2048, height // 8 * 8))
    try:
        steps = max(1, min(50, int(data.get("num_inference_steps") or 20)))
    except (TypeError, ValueError):
        steps = 20
    try:
        guidance = max(0.0, min(30.0, float(data.get("guidance_scale") or 7.0)))
    except (TypeError, ValueError):
        guidance = 7.0
    try:
        count = max(1, min(4, int(data.get("n") or 1)))
    except (TypeError, ValueError):
        count = 1
    negative = data.get("negative_prompt") or ""

    def job():
        t0 = time.perf_counter()
        items = []
        for _ in range(count):
            png = eng.generate_image(prompt, negative_prompt=str(negative),
                                     width=width, height=height,
                                     steps=steps, guidance=guidance)
            items.append({"b64_json": base64.b64encode(png).decode(),
                          "revised_prompt": prompt})
        return items, int((time.perf_counter() - t0) * 1000)

    try:
        items, total_ms = await run_in_threadpool(job)
    except Exception as e:
        return _err(str(e)[:500], 400)
    if cfg.get("stats_enabled", True) is not False:
        statsvc.record({"kind": "image",
                        "model": str(data.get("model") or st.get("model") or ""),
                        "mode": "image_generation",
                        "device": str(st.get("device") or ""), "runtime": "genai",
                        "ok": True, "total_ms": total_ms})
    return JSONResponse({"created": int(time.time()), "data": items})


async def _genai_proxy(path: str, request: Request, cfg: dict):
    """Serve /proxy chat completions and image generations in-process."""
    lang = _lang(request)
    eng = genai_mod.engine
    st = eng.status()
    if not st.get("ready"):
        raise HTTPException(503, tr(lang, "err.genai_not_loaded"))
    if path == "v3/images/generations":
        return await _genai_image(request, lang, eng, st, cfg)
    if path not in ("v3/chat/completions", "v3/completions"):
        raise HTTPException(503, tr(lang, "err.genai_path_unsupported"))
    if st.get("kind") == "diffusion":
        raise HTTPException(503, tr(lang, "err.genai_chat_on_image_model"))
    raw = await request.body()
    try:
        data = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "invalid JSON body") from None
    if not isinstance(data, dict):
        raise HTTPException(400, "invalid JSON body")
    if path == "v3/completions":
        prompt = data.get("prompt")
        messages = [{"role": "user", "content": prompt}] if isinstance(prompt, str) else []
    else:
        messages = data.get("messages") or []
    if not isinstance(messages, list) or not messages:
        raise HTTPException(400, tr(lang, "err.no_model_selected"))
    params = {k: data[k] for k in ("max_tokens", "max_completion_tokens", "temperature",
                                   "top_p", "top_k", "repetition_penalty",
                                   "suppress_thinking") if k in data}
    if "max_tokens" not in params and "max_completion_tokens" in params:
        params["max_tokens"] = params["max_completion_tokens"]
    st = eng.status()
    ctx = _genai_stats_ctx(cfg, str(data.get("model") or st.get("model") or ""),
                           str(st.get("device") or ""))
    if data.get("stream") is True:
        return _genai_sse(messages, params, ctx)
    # one-shot helpers (auto-title etc.): blocking, run off the event loop
    def complete():
        parts = list(eng.stream_chat(messages, params))
        usage = eng.last_usage or {}
        reasoning = "".join(t for ch, t in parts if ch == "r")
        content = "".join(t for ch, t in parts if ch == "c")
        message = {"role": "assistant", "content": content}
        if reasoning:
            message["reasoning_content"] = reasoning
        return JSONResponse({"id": "chatcmpl-genai", "object": "chat.completion",
                             "model": st.get("model") or "genai",
                             "choices": [{"index": 0,
                                          "message": message,
                                          "finish_reason": "stop"}],
                             "usage": {"prompt_tokens": usage.get("prompt_tokens", 0),
                                       "completion_tokens": usage.get("completion_tokens", 0)}})
    return await run_in_threadpool(complete)


@app.api_route("/proxy/{path:path}", methods=["GET", "POST"])
async def api_proxy(path: str, request: Request):
    return await _genai_proxy(path, request, load_config())


# ------------------------------------------------------------------ static UI

app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


def _linux_window_helper_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "app" / "linux_window.py"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent / "linux_window.py"


_WEBKIT_ABI = ("4.1", "4.0")


def _system_python_with_webkit() -> tuple[str, str] | None:
    """Return (system Python, WebKit2 ABI) that GTK3 + WebKit2 support.

    Prefers WebKit2 4.1 (Ubuntu 22.04+) and falls back to the older 4.0 ABI.
    """
    import shutil

    candidates = ["/usr/bin/python3", shutil.which("python3")]
    seen: set[str] = set()
    for python in candidates:
        if not python or python in seen:
            continue
        seen.add(python)
        for abi in _WEBKIT_ABI:
            probe = ("import gi; gi.require_version('Gtk', '3.0'); "
                     f"gi.require_version('WebKit2', '{abi}'); from gi.repository import Gtk, WebKit2")
            try:
                result = subprocess.run([python, "-c", probe], capture_output=True, timeout=20)
            except Exception:
                continue
            if result.returncode == 0:
                return python, abi
    return None


def _run_linux_webkit_window(url: str) -> bool:
    """Show the UI in a native window via the system Python + WebKitGTK.

    The packaged app bundles its own Python, which has no PyGObject/WebKit2, so
    on Linux the helper script runs under the distribution's Python. Returns
    False (so the caller falls back) when the helper is unavailable or the
    session is headless.
    """
    if os.environ.get("DISPLAY") is None and os.environ.get("WAYLAND_DISPLAY") is None:
        print("[desktop] no display server (headless); using the browser")
        return False
    found = _system_python_with_webkit()
    helper = _linux_window_helper_path()
    if found is None or not helper.is_file():
        print("[desktop] WebKitGTK backend is unavailable")
        return False
    python, abi = found
    try:
        proc = subprocess.Popen(
            [python, str(helper), url, abi],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0,
        )
    except Exception as e:
        print(f"[desktop] the WebKitGTK helper did not start ({e})")
        return False
    lines: queue.Queue[bytes | None] = queue.Queue()

    def _pump() -> None:
        if proc.stdout is not None:
            for line in iter(proc.stdout.readline, b""):
                lines.put(line)
        lines.put(None)

    threading.Thread(target=_pump, daemon=True).start()
    ready = False
    output = b""
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            line = lines.get(timeout=0.2)
        except queue.Empty:
            if proc.poll() is not None:
                break
            continue
        if line is None:
            break
        output += line
        if line.strip() == b"READY":
            ready = True
            break
    if not ready:
        try:
            if proc.poll() is None:
                proc.terminate()
        except Exception:
            pass
        detail = output.decode("utf-8", "replace").strip()
        print(f"[desktop] the WebKitGTK window could not start ({detail[:400]})")
        return False
    print("[desktop] window shown via system WebKitGTK")
    proc.wait()  # returns when the user closes the window
    return True


def _wait_for_server(url: str, timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with httpx.Client(timeout=1.0) as client:
                if client.get(f"{url}/api/config").status_code == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


def _run_desktop(url: str, port: int, log_config) -> None:
    """Show the UI in a native window (WebView2 on Windows, WebKitGTK on Linux)."""
    print("[desktop] starting the local server")
    uvi_config = uvicorn.Config(app, host="127.0.0.1", port=port,
                                log_level="warning", log_config=log_config)
    server = uvicorn.Server(uvi_config)
    threading.Thread(target=server.run, daemon=True).start()
    if not _wait_for_server(url):
        print("[desktop] the local server did not start")
    else:
        print("[desktop] server ready")

    window_shown = False
    if sys.platform.startswith("linux"):
        # Prefer the system Python + WebKitGTK: the bundled Python has no GUI stack.
        window_shown = _run_linux_webkit_window(url)
    if not window_shown:
        print("[desktop] importing pywebview")
        try:
            import webview  # bundled fallback backend (WebView2 on Windows)
        except Exception as e:
            print(f"[desktop] pywebview is unavailable ({e})")
        else:
            print("[desktop] creating the window")
            try:
                # pywebview cancels downloads by default, which would silently
                # break the chat-history export; with this on it shows a Save-as
                # dialog instead.
                try:
                    webview.settings["ALLOW_DOWNLOADS"] = True
                except Exception:
                    pass
                webview.create_window(APP_NAME, url, width=1280, height=860, min_size=(960, 640))
                webview.start()
                window_shown = True
            except Exception as e:
                print(f"[desktop] the window could not be created ({e})")
    if not window_shown:
        print("[desktop] opening the UI in the browser instead")
        webbrowser.open(url)
        while True:
            time.sleep(3600)  # keep the server alive; quit from the app UI
    try:
        genai_mod.engine.unload()  # free the compiled model (RAM/VRAM) on exit
    except Exception:
        pass
    server.should_exit = True
    time.sleep(0.5)
    os._exit(0)


def main():
    cfg = load_config()  # also ensures data dirs exist
    if getattr(sys, "frozen", False) and sys.stdout is None:
        # windowed PyInstaller exe has no console; uvicorn's logging setup probes
        # sys.stdout.isatty() and crashes. Log to a file instead.
        log_file = open(DATA_DIR / "app.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log_file
        log_config = None  # no tty formatters
    else:
        from uvicorn.config import LOGGING_CONFIG
        log_config = LOGGING_CONFIG

    port = int(cfg.get("ui_port") or 8810)
    url = f"http://127.0.0.1:{port}"
    print(f"{APP_NAME}: {url}")
    _run_desktop(url, port, log_config)


if __name__ == "__main__":
    main()
