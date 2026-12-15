"""API smoke tests. They run against a temporary data directory (see conftest)."""
import os
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import i18n
from app.config import CONFIG_PATH, load_config, save_config
from app.main import app

ROOT = Path(__file__).resolve().parents[1]
client = TestClient(app)


def reset_config() -> None:
    CONFIG_PATH.unlink(missing_ok=True)


def test_static_ui_is_served():
    assert client.get("/").status_code == 200
    assert "LocArc" in client.get("/").text
    # the key must be defined (not just referenced by isDefaultTitle), or the
    # frontend never recognizes the default chat title
    assert '"chat.new_title":' in client.get("/i18n.js").text
    assert "applyI18n" in client.get("/app.js").text
    assert "renderMarkdown" in client.get("/markdown.js").text


def test_diagnostics_masks_secrets():
    save_config({"hf_token": "tok", "ovms_api_key": "key"})
    r = client.get("/api/diagnostics")
    assert r.status_code == 200
    d = r.json()
    assert d["app"]["version"]
    assert isinstance(d["runtimes"], list)
    assert d["server"]["running"] is False
    assert d["config"]["hf_token"] == ""
    reset_config()


def test_genai_kind_detection(tmp_path):
    """Model kind comes from directory contents (data), not hardcoded names."""
    from app.genai_engine import detect_kind

    # VLM marker wins over llm (VLM exports may also carry other files)
    vlm = tmp_path / "vlm"
    vlm.mkdir()
    (vlm / "openvino_language_model.xml").write_text("", encoding="utf-8")
    (vlm / "openvino_text_embeddings_model.xml").write_text("", encoding="utf-8")
    assert detect_kind(vlm)["kind"] == "vlm"
    assert detect_kind(vlm)["pipeline"] == "VLMPipeline"

    llm = tmp_path / "llm"
    llm.mkdir()
    (llm / "openvino_model.xml").write_text("", encoding="utf-8")
    (llm / "openvino_tokenizer.xml").write_text("", encoding="utf-8")
    assert detect_kind(llm)["kind"] == "llm"

    diff = tmp_path / "diff"
    diff.mkdir()
    (diff / "unet").mkdir()
    (diff / "unet" / "openvino_model.xml").write_text("", encoding="utf-8")
    assert detect_kind(diff)["kind"] == "diffusion"
    assert detect_kind(diff)["pipeline"] == "Text2ImagePipeline"

    # nothing recognizable -> clear error naming the markers we looked for
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(FileNotFoundError):
        detect_kind(empty)


def test_genai_status_running_while_loading():
    """During compilation (no pipeline yet) the UI must still see 'running':
    its spinner and Load/Unload button visibility keys off that flag."""
    from app.genai_engine import Engine

    eng = Engine()
    assert eng.status()["running"] is False  # idle
    eng._load_state = "loading"  # pipe is still None here, like real compile
    st = eng.status()
    assert st["running"] is True and st["ready"] is False
    eng._load_state = "ready"
    assert eng.status()["ready"] is True
    eng._load_state = "failed"
    assert eng.status()["running"] is False


def test_genai_engine_wiring(monkeypatch):
    """The genai flag routes load/status/unload/proxy to the in-process engine."""
    from app import genai_engine as gemod

    loaded = {}
    monkeypatch.setattr(gemod.engine, "load",
                        lambda model, device, llm_options=None, graph_cache=True:
                        loaded.update(model=model, device=device))
    monkeypatch.setattr(gemod.engine, "status", lambda: {
        "running": True, "ready": False, "pid": None, "exit_code": None,
        "load_state": "loading", "load_error": None,
        "model": "m", "device": "CPU", "mode": "text_generation", "runtime_id": "genai"})
    unload_calls = []
    monkeypatch.setattr(gemod.engine, "unload", lambda: unload_calls.append(1))
    save_config({"inference_engine": "genai"})
    try:
        # load: no runtime required, engine.load called, preset/config saved
        r = client.post("/api/model/load", json={"model": "m", "device": "CPU"})
        assert r.status_code == 200 and r.json()["ok"] is True
        assert loaded == {"model": "m", "device": "CPU"}
        assert load_config()["selected_model"] == "m"
        # status comes from the engine
        assert client.get("/api/server/status").json()["load_state"] == "loading"
        # devices are listed without a runtime
        r = client.get("/api/devices")
        assert r.status_code == 200 and r.json()["devices"] is not None
        # unsupported proxied paths are rejected; chat needs a loaded model first
        assert client.get("/proxy/v3/models").status_code == 503
        r = client.post("/proxy/v3/chat/completions", json={"messages": []})
        assert r.status_code == 503  # engine not ready (monkeypatched status)
        # unload goes to the engine
        assert client.post("/api/model/unload").json()["ok"] is True
        assert unload_calls == [1]
    finally:
        reset_config()
    # back on the ovms engine, status is the OVMS server again
    assert "running" in client.get("/api/server/status").json()


def test_config_defaults_and_port_validation():
    reset_config()
    cfg = client.get("/api/config").json()
    assert cfg["ui_port"] == 8810
    r = client.post("/api/config", json={"rest_port": 99999})
    assert r.status_code == 400
    assert "65535" in r.json()["detail"]


def test_graph_cache_default_toggle_and_migration():
    reset_config()
    # default on: the UI checkbox uses "!== false" semantics
    assert client.get("/api/config").json()["graph_cache"] is True
    r = client.post("/api/config", json={"graph_cache": False})
    assert r.json()["graph_cache"] is False
    assert load_config()["graph_cache"] is False
    # v2.6 wrote the NPU-only key; it migrates on read
    CONFIG_PATH.write_text('{"npu_graph_cache": false}', encoding="utf-8")
    assert load_config()["graph_cache"] is False


def test_unknown_config_keys_are_dropped():
    # pre-GenAI installs wrote OVMS-era keys; they must not leak into the
    # live config (ovms_api_key would otherwise surface unmasked)
    CONFIG_PATH.write_text(
        '{"ovms_api_key": "secret", "selected_runtime": "r1", "ui_port": 9999}',
        encoding="utf-8")
    cfg = load_config()
    assert "ovms_api_key" not in cfg and "selected_runtime" not in cfg
    assert cfg["ui_port"] == 9999  # known keys still apply
    reset_config()


def test_errors_are_localized():
    body = {"model": "m", "mode": "bogus"}
    r = client.post("/api/model/load", json=body, headers={"Accept-Language": "en"})
    assert r.status_code == 400 and "auto" in r.json()["detail"]
    r = client.post("/api/model/load", json=body, headers={"Accept-Language": "ja"})
    assert r.status_code == 400 and "いずれか" in r.json()["detail"]


def test_chats_use_request_language():
    reset_config()
    r = client.post("/api/chats", headers={"Accept-Language": "ja"})
    assert r.status_code == 200 and r.json()["title"] == "新しいチャット"
    cid = r.json()["id"]
    assert client.get(f"/api/chats/{cid}").json()["params"]["max_tokens"] == 4096
    assert client.post("/api/chats", headers={"Accept-Language": "en"}).json()["title"] == "New chat"


def test_chat_template_kwargs_roundtrip():
    reset_config()
    cid = client.post("/api/chats").json()["id"]
    assert client.get(f"/api/chats/{cid}").json()["params"]["template_kwargs"] == ""
    chat = client.put(f"/api/chats/{cid}", json={"params": {
        "template_kwargs": '{"target_lang": "ja", "form": "polite"}',
    }}).json()
    assert chat["params"]["template_kwargs"] == '{"target_lang": "ja", "form": "polite"}'


def test_chats_keep_think_and_stats():
    reset_config()
    cid = client.post("/api/chats").json()["id"]
    body = {"messages": [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "yo", "think": "chain of thought",
         "stats": {"sec": 1.5, "tokens": 10, "tps": 6.7}, "junk": 1},
    ]}
    saved = client.put(f"/api/chats/{cid}", json=body).json()
    message = saved["messages"][1]
    assert message["think"] == "chain of thought"
    assert message["stats"] == {"sec": 1.5, "tokens": 10, "tps": 6.7}
    assert "junk" not in message
    reloaded = client.get(f"/api/chats/{cid}").json()
    assert reloaded["messages"][1]["think"] == "chain of thought"
    reset_config()


def test_chats_keep_attachments():
    reset_config()
    cid = client.post("/api/chats").json()["id"]
    body = {"messages": [
        {"role": "user", "content": "what is this?", "attachments": [
            {"kind": "image", "name": "pic.png", "mime": "image/png",
             "data": "data:image/png;base64,AAAA"},
            {"kind": "text", "name": "notes.txt", "mime": "text/plain", "data": "hello"},
            {"kind": "audio", "name": "x.wav", "data": "data:audio/wav;base64,AAAA"},  # unsupported
            {"kind": "text", "name": "big.txt", "data": "x" * (9 * 1024 * 1024)},      # too large
            {"kind": "text", "name": "empty.txt", "data": ""},                          # empty
        ]},
    ]}
    saved = client.put(f"/api/chats/{cid}", json=body).json()
    att = saved["messages"][0]["attachments"]
    assert [a["name"] for a in att] == ["pic.png", "notes.txt"]
    assert att[0]["kind"] == "image"
    reloaded = client.get(f"/api/chats/{cid}").json()
    assert reloaded["messages"][0]["attachments"][1]["data"] == "hello"
    # messages without attachments stay clean
    client.put(f"/api/chats/{cid}", json={"messages": [{"role": "user", "content": "hi"}]})
    assert "attachments" not in client.get(f"/api/chats/{cid}").json()["messages"][0]
    reset_config()


def test_chat_history_export_import_reset():
    reset_config()
    cid = client.post("/api/chats").json()["id"]
    client.put(f"/api/chats/{cid}", json={"title": "keep",
                                          "messages": [{"role": "user", "content": "hi"}]})

    bundle = client.get("/api/chats/export").json()
    assert bundle["type"] == "chats" and bundle["version"] == 1
    assert any(c["id"] == cid for c in bundle["chats"])

    # merge: same id overwrites, new id is added, invalid entries are skipped
    r = client.post("/api/chats/import", json={"chats": [
        {"id": cid, "title": "restored",
         "messages": [{"role": "user", "content": "new"},
                      {"role": "assistant", "content": "yo", "think": "t",
                       "stats": {"sec": 1, "tokens": 2, "tps": 3}}]},
        {"id": "0123456789ab", "title": "extra", "messages": []},
        {"id": "../evil", "title": "nope"},
        {"title": "no id"},
    ]}).json()
    assert r == {"imported": 1, "replaced": 1, "skipped": 2}
    got = client.get(f"/api/chats/{cid}").json()
    assert got["title"] == "restored"
    assert [m["content"] for m in got["messages"]] == ["new", "yo"]
    assert got["messages"][1]["think"] == "t"
    assert client.get("/api/chats/0123456789ab").json()["title"] == "extra"

    assert client.post("/api/chats/import", json={"chats": "nope"}).status_code == 400

    deleted = client.delete("/api/chats").json()["deleted"]
    assert deleted >= 2
    assert client.get("/api/chats").json() == []
    reset_config()


def test_path_traversal_is_rejected():
    reset_config()
    assert client.delete("/api/models/..%5Cconfig.json").status_code == 404


def test_load_options_warns_missing_tokenizer():
    reset_config()
    import shutil

    from app.config import MODELS_DIR
    model = MODELS_DIR / "imgmodel"
    model.mkdir(parents=True, exist_ok=True)
    (model / "model_index.json").write_text("{}", encoding="utf-8")
    r = client.get("/api/model/load_options?model=imgmodel")
    assert r.json()["kind"] == "image_generation"
    assert "tokenizer_missing" in r.json()["warnings"]
    (model / "openvino_tokenizer.xml").write_text("<net/>", encoding="utf-8")
    r = client.get("/api/model/load_options?model=imgmodel")
    assert r.json()["warnings"] == []

    # every GenAI kind needs the tokenizer IR, not only image generation
    llm = MODELS_DIR / "llm-no-tokenizer-ov"
    llm.mkdir(parents=True, exist_ok=True)
    (llm / "generation_config.json").write_text("{}", encoding="utf-8")
    r = client.get("/api/model/load_options?model=llm-no-tokenizer-ov")
    assert r.json()["kind"] == "text_generation"
    assert "tokenizer_missing" in r.json()["warnings"]

    # classic models run without a tokenizer
    cl = MODELS_DIR / "classic-ov"
    cl.mkdir(parents=True, exist_ok=True)
    (cl / "model.xml").write_text("<net/>", encoding="utf-8")
    r = client.get("/api/model/load_options?model=classic-ov")
    assert r.json()["kind"] == "classic"
    assert r.json()["warnings"] == []

    shutil.rmtree(model, ignore_errors=True)
    shutil.rmtree(llm, ignore_errors=True)
    shutil.rmtree(cl, ignore_errors=True)
    reset_config()


def test_load_options_detects_template_vars():
    reset_config()
    import json
    import shutil

    from app.config import MODELS_DIR
    model = MODELS_DIR / "template-vars-test-ov"
    model.mkdir(parents=True, exist_ok=True)
    (model / "openvino_tokenizer.xml").write_text("<net/>", encoding="utf-8")
    (model / "generation_config.json").write_text("{}", encoding="utf-8")
    # translation-style template: extra kwargs are introspected from the Jinja
    # source; Jinja/Transformers builtins and enable_thinking are filtered out
    (model / "chat_template.jinja").write_text(
        "{%- set pairs = [] -%}"
        "{%- if not messages or tools or documents %}{{ raise_exception('bad') }}{% endif -%}"
        "{%- if enable_thinking is defined %}{% endif -%}"
        "{{ bos_token }}{{ eos_token }}{{ add_generation_prompt }}{{ strftime_now('x') }}"
        "{%- if target_lang is not defined %}{{ raise_exception('target_lang is required') }}{% endif -%}"
        "{{ target_lang }}{{ source_lang }}{{ context }}{{ form }}{{ glossary }}"
        "{{ pairs }}{{ loop.index if false else '' }}",
        encoding="utf-8")
    r = client.get("/api/model/load_options?model=template-vars-test-ov").json()
    assert r["kind"] == "text_generation"
    assert r["template_vars"] == ["context", "form", "glossary", "source_lang", "target_lang"]

    # tokenizer_config.json's chat_template is the fallback when no .jinja exists
    (model / "chat_template.jinja").unlink()
    (model / "tokenizer_config.json").write_text(
        json.dumps({"chat_template": "{{ messages }} {{ target_lang_code }}"}),
        encoding="utf-8")
    assert client.get("/api/model/load_options?model=template-vars-test-ov").json()["template_vars"] \
        == ["target_lang_code"]

    # plain chat templates have no extra parameters
    (model / "tokenizer_config.json").write_text(
        json.dumps({"chat_template": "{{ messages }} {{ bos_token }}"}), encoding="utf-8")
    assert client.get("/api/model/load_options?model=template-vars-test-ov").json()["template_vars"] == []

    shutil.rmtree(model, ignore_errors=True)
    reset_config()


def test_load_options_detects_multimodal():
    reset_config()
    import shutil

    from app.config import MODELS_DIR
    vlm = MODELS_DIR / "vlm-test-ov"
    vlm.mkdir(parents=True, exist_ok=True)
    (vlm / "openvino_tokenizer.xml").write_text("<net/>", encoding="utf-8")
    # primary signal: image processor config (all HF VLM repos ship one)
    (vlm / "preprocessor_config.json").write_text("{}", encoding="utf-8")
    r = client.get("/api/model/load_options?model=vlm-test-ov")
    assert r.json()["kind"] == "text_generation"
    assert r.json()["multimodal"] is True

    # fallback: VLM architecture in config.json, no preprocessor config
    (vlm / "preprocessor_config.json").unlink()
    (vlm / "config.json").write_text(
        '{"architectures": ["Qwen2VLForConditionalGeneration"]}', encoding="utf-8")
    assert client.get("/api/model/load_options?model=vlm-test-ov").json()["multimodal"] is True

    # plain text-only model
    txt = MODELS_DIR / "textonly-test-ov"
    txt.mkdir(parents=True, exist_ok=True)
    (txt / "openvino_tokenizer.xml").write_text("<net/>", encoding="utf-8")
    (txt / "config.json").write_text('{"architectures": ["Qwen3ForCausalLM"]}', encoding="utf-8")
    r = client.get("/api/model/load_options?model=textonly-test-ov")
    assert r.json()["multimodal"] is False
    shutil.rmtree(vlm, ignore_errors=True)
    shutil.rmtree(txt, ignore_errors=True)
    reset_config()


def test_hf_download_claim():
    reset_config()
    from app import models as modelsvc
    from app.config import MODELS_DIR
    repo = "OpenVINO/claim-test-ov"
    assert modelsvc.claim_hf_download(repo) == ""
    assert modelsvc.claim_hf_download(repo) == "active"  # slot is reserved
    modelsvc.release_hf_download(repo)
    assert modelsvc.claim_hf_download(repo) == ""
    modelsvc.release_hf_download(repo)
    d = MODELS_DIR / "claim-test-ov"
    d.mkdir(parents=True, exist_ok=True)
    (d / ".ovmsui.json").write_text(
        '{"source": "huggingface", "origin": "OpenVINO/claim-test-ov@main"}', encoding="utf-8")
    assert modelsvc.claim_hf_download(repo) == "done"
    reset_config()


def test_duplicate_download_is_rejected(monkeypatch):
    reset_config()
    import threading

    from app import models as modelsvc

    gate = threading.Event()

    def fake_worker(tid, repo, *_args, **_kwargs):
        try:
            gate.wait(5)
        finally:
            modelsvc.release_hf_download(repo)

    monkeypatch.setattr(modelsvc, "download_hf_worker", fake_worker)
    try:
        body = {"repo_id": "OpenVINO/dupe-test-ov"}
        assert client.post("/api/models/download_hf", json=body).status_code == 200
        r = client.post("/api/models/download_hf", json=body,
                        headers={"Accept-Language": "ja"})
        assert r.status_code == 409 and "ダウンロード中" in r.json()["detail"]
    finally:
        gate.set()
        reset_config()


def test_load_options_reports_quantization():
    reset_config()
    from app.config import MODELS_DIR
    model = MODELS_DIR / "Qwen3-8B-int4-ov"
    model.mkdir(parents=True, exist_ok=True)
    r = client.get("/api/model/load_options?model=Qwen3-8B-int4-ov")
    assert r.json()["quant"] == "int4" and r.json()["cw"] is False
    reset_config()


def test_bind_to_job_does_not_raise():
    from app import procutil
    if os.name == "nt":
        import subprocess as sp
        child = sp.Popen(["cmd", "/c", "exit", "0"], creationflags=sp.CREATE_NO_WINDOW)
        assert procutil.bind_to_job(child) in (True, False)
        child.wait()
    else:
        assert procutil.bind_to_job(None) is False


def test_ov_ir_detection():
    from app.models import is_ov_ir
    assert is_ov_ir(["openvino_model.xml", "openvino_model.bin", "config.json"])
    assert is_ov_ir(["sub/model.xml", "sub/model.bin"])
    assert not is_ov_ir(["model.onnx", "config.json"])
    assert not is_ov_ir(["openvino_model.xml", "config.json"])
    assert not is_ov_ir([])
    # stems must match, and tokenizer IR alone is not a model
    assert not is_ov_ir(["openvino_model.xml", "weights.bin"])
    assert not is_ov_ir(["sub/a.xml", "other/a.bin"])
    assert not is_ov_ir(["openvino_tokenizer.xml", "openvino_tokenizer.bin"])


def test_quant_info_detection():
    from app.models import quant_info
    assert quant_info("OpenVINO/Qwen3-8B-int4-cw-ov") == {"precision": "int4", "cw": True}
    assert quant_info("OpenVINO/Qwen3-8B-int4-ov") == {"precision": "int4", "cw": False}
    assert quant_info("OpenVINO/Llama-3.2-1B-int8-ov") == {"precision": "int8", "cw": False}
    assert quant_info("org/model", ["openvino", "4-bit", "channel-wise"]) == \
        {"precision": "int4", "cw": True}
    assert quant_info("org/model", ["nf4"]) == {"precision": "nf4", "cw": False}
    # word boundaries: "print8" / "kcw" must not match
    assert quant_info("org/model") == {"precision": "", "cw": False}
    assert quant_info("org/kcw-model")["cw"] is False


def test_search_endpoint(monkeypatch):
    reset_config()
    from app import models as modelsvc

    captured = {}

    def fake_search(query, limit=30, sort="downloads", token=None, cursor=None):
        captured.update(query=query, limit=limit, sort=sort, cursor=cursor)
        results = [{"repo_id": "OpenVINO/test-ov", "downloads": 1, "likes": 0,
                    "last_modified": "2026-01-01T00:00:00.000Z", "gated": False,
                    "pipeline_tag": "text-generation", "library_name": "openvino", "files": 3}]
        return results, "CURSOR2"

    monkeypatch.setattr(modelsvc, "search_hf_ir", fake_search)
    r = client.get("/api/models/search?q=qwen&sort=likes&limit=5")
    assert r.status_code == 200
    assert r.json()["results"][0]["repo_id"] == "OpenVINO/test-ov"
    assert r.json()["next"] == "CURSOR2"
    assert captured == {"query": "qwen", "limit": 5, "sort": "likes", "cursor": None}

    r = client.get("/api/models/search?q=qwen&cursor=CURSOR2")
    assert r.status_code == 200 and captured["cursor"] == "CURSOR2"

    r = client.get("/api/models/search")
    assert r.status_code == 400

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(modelsvc, "search_hf_ir", boom)
    r = client.get("/api/models/search?q=x", headers={"Accept-Language": "ja"})
    assert r.status_code == 502 and "モデル検索に失敗" in r.json()["detail"]


def test_search_exact_repo_lookup(monkeypatch):
    reset_config()
    from app import models as modelsvc
    monkeypatch.setattr(modelsvc, "search_hf_ir", lambda *a, **k: ([], None))
    monkeypatch.setattr(modelsvc, "repo_ir_info", lambda repo_id, token=None: {
        "repo_id": repo_id, "downloads": 0, "likes": 0, "last_modified": "",
        "gated": False, "pipeline_tag": "", "library_name": "", "files": 24})
    r = client.get("/api/models/search?q=OpenVINO/stable-diffusion-v1-5-int8-ov")
    assert r.status_code == 200
    assert r.json()["results"][0]["repo_id"] == "OpenVINO/stable-diffusion-v1-5-int8-ov"
    reset_config()


def test_search_cursor_parsing():
    from app.models import next_cursor_from_link
    header = ('<https://huggingface.co/api/models?search=q&limit=5&cursor=abc123>; rel="next"')
    assert next_cursor_from_link(header) == "abc123"
    assert next_cursor_from_link(None) is None
    assert next_cursor_from_link('<https://example.com/x>; rel="prev"') is None


def test_token_score_word_matching():
    from app.models import _token_score
    assert _token_score("qwen3", {"qwen3", "8b"}, "qwen38b") == 2
    assert _token_score("qwen", {"qwen3", "8b"}, "qwen38b") == 1   # prefix
    assert _token_score("3", {"llama", "3layers"}, "llama3layers") == 0  # not inside a word
    assert _token_score("llama3", {"llama", "3"}, "llama3") == 1   # compact form


def test_rank_prefers_relevant_official_repos():
    from app.models import _rank_ir_entries

    def entry(repo, downloads):
        return {"repo_id": repo, "downloads": downloads, "likes": 0, "last_modified": ""}

    entries = [
        entry("yujiepan/llama-2-tiny-3layers-random", 1717),
        entry("blaj/Llama-3.1-8B-Lexi-Uncensored-V2-fp16-ov", 475),
        entry("OpenVINO/Llama-3.1-8B-Instruct-FastDraft-150M-int8-ov", 162),
    ]
    ranked = [e["repo_id"] for e in _rank_ir_entries(entries, "llama 3", "downloads")]
    assert ranked[0] == "OpenVINO/Llama-3.1-8B-Instruct-FastDraft-150M-int8-ov"
    assert ranked[-1] == "yujiepan/llama-2-tiny-3layers-random"


def test_search_hf_ir_uses_openvino_tag_and_ranks(monkeypatch):
    from app import models as modelsvc

    calls = []

    def fake_page(params, token):
        calls.append(dict(params))
        if params.get("filter") == "openvino":
            return ([{"id": "someone/my-qwen3-8b-int4-ov", "downloads": 10, "likes": 1,
                      "lastModified": "2026-01-01T00:00:00.000Z", "tags": ["openvino"],
                      "siblings": [{"rfilename": "openvino_model.xml"},
                                   {"rfilename": "openvino_model.bin"}]}], "CUR2")
        if params.get("author") == "OpenVINO":
            return ([{"id": "OpenVINO/Qwen3-8B-int4-ov", "downloads": 5, "likes": 2,
                      "lastModified": "2026-01-02T00:00:00.000Z", "tags": ["openvino"],
                      "siblings": [{"rfilename": "openvino_model.xml"},
                                   {"rfilename": "openvino_model.bin"}]}], None)
        return ([], None)  # plain fallback

    monkeypatch.setattr(modelsvc, "_hf_page", fake_page)
    results, nxt = modelsvc.search_hf_ir("qwen3 8b int4", limit=20)
    assert nxt == "CUR2"
    # official first (same query coverage), then the community repo
    assert [r["repo_id"] for r in results] == ["OpenVINO/Qwen3-8B-int4-ov",
                                               "someone/my-qwen3-8b-int4-ov"]
    assert any(p.get("filter") == "openvino" for p in calls)
    assert any(p.get("author") == "OpenVINO" for p in calls)


def test_search_hf_ir_cursor_skips_supplements(monkeypatch):
    from app import models as modelsvc

    calls = []

    def fake_page(params, token):
        calls.append(dict(params))
        return ([], "NEXT")

    monkeypatch.setattr(modelsvc, "_hf_page", fake_page)
    results, nxt = modelsvc.search_hf_ir("qwen3", limit=5, cursor="CUR1")
    assert results == [] and nxt == "NEXT"
    assert len(calls) == 1  # no official / plain supplement while paging
    assert calls[0].get("filter") == "openvino"
    assert calls[0].get("cursor") == "CUR1"


def test_task_cancel():
    from app import tasks
    tid = tasks.create("model", "test task", "en")
    assert tasks.is_running(tid)
    assert tasks.cancel(tid) is True
    assert not tasks.is_running(tid)
    assert tasks.cancel(tid) is False
    tasks.finish(tid)  # must not overwrite the cancelled state
    task = next(x for x in tasks.list_all() if x["id"] == tid)
    assert task["status"] == "cancelled"
    assert task["message"] == "Cancelled"


def test_task_cancel_endpoint():
    from app import tasks
    tid = tasks.create("ovms", "install task", "ja")
    r = client.post(f"/api/tasks/{tid}/cancel")
    assert r.status_code == 200 and r.json()["cancelled"] is True
    assert client.post("/api/tasks/does-not-exist/cancel").json()["cancelled"] is False


def test_safe_zip_extraction(tmp_path):
    from app.fsutil import extract_zip_safe
    archive_path = tmp_path / "a.zip"
    with zipfile.ZipFile(archive_path, "w") as z:
        z.writestr("ok.txt", "hi")
        z.writestr("../evil.txt", "no")
    with zipfile.ZipFile(archive_path) as z, pytest.raises(RuntimeError):
        extract_zip_safe(z, tmp_path / "out", lang="en")


def test_tar_filter_rewrites_absolute_symlink(tmp_path):
    import tarfile

    from app.fsutil import tar_safe_filter
    member = tarfile.TarInfo(
        "ovms/lib/python/openvino_tokenizers/lib/libopenvino_tokenizers.so")
    member.type = tarfile.SYMTYPE
    member.linkname = "/ovms/lib/libopenvino_tokenizers.so"
    tar_safe_filter(member, str(tmp_path))
    assert member.linkname == "../../../libopenvino_tokenizers.so"


def test_tar_filter_rejects_escaping_symlink(tmp_path):
    import tarfile

    from app.fsutil import tar_safe_filter
    member = tarfile.TarInfo("pkg/evil")
    member.type = tarfile.SYMTYPE
    member.linkname = "/../../etc/passwd"
    with pytest.raises(tarfile.LinkOutsideDestinationError):
        tar_safe_filter(member, str(tmp_path))


@pytest.mark.skipif(os.name == "nt", reason="symlink creation needs privileges on Windows")
def test_tar_absolute_symlink_extracts_relative(tmp_path):
    import io
    import tarfile

    from app.fsutil import tar_safe_filter
    archive_path = tmp_path / "ovms.tar.gz"
    with tarfile.open(archive_path, "w:gz") as t:
        data = b"tokenizers"
        info = tarfile.TarInfo("ovms/lib/libopenvino_tokenizers.so")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo(
            "ovms/lib/python/openvino_tokenizers/lib/libopenvino_tokenizers.so")
        link.type = tarfile.SYMTYPE
        link.linkname = "/ovms/lib/libopenvino_tokenizers.so"
        t.addfile(link)

    dest = tmp_path / "out"
    dest.mkdir()
    with tarfile.open(archive_path) as t:
        t.extractall(dest, filter=tar_safe_filter)

    extracted = dest / "ovms/lib/python/openvino_tokenizers/lib/libopenvino_tokenizers.so"
    assert extracted.is_symlink()
    assert os.readlink(extracted) == "../../../libopenvino_tokenizers.so"
    assert extracted.resolve() == (dest / "ovms/lib/libopenvino_tokenizers.so").resolve()


def test_version_comparison():
    from app.updater import is_newer, parse_version
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("1.0") == (1, 0)
    assert parse_version("nonsense") == ()
    assert is_newer("1.0.4", "1.0.3")
    assert is_newer("1.1", "1.0.9")
    assert is_newer("2.0.0", "1.9.9")
    assert not is_newer("1.0.3", "1.0.3")
    assert not is_newer("0.9", "1.0")


def test_update_checksum_parsing():
    from app.updater import checksum_for
    digest = "a" * 64
    text = f"{digest}  LocArc-windows-x64.zip\n{'b' * 64}  other.zip\n"
    assert checksum_for(text, "LocArc-windows-x64.zip") == digest
    assert checksum_for(text, "missing.zip") is None
    assert checksum_for("garbage", "x") is None


def test_update_url_allowlist(monkeypatch):
    from app import updater
    monkeypatch.setattr(updater, "repo", lambda: "someone/fork")
    assert updater.is_allowed_url(
        "https://github.com/Asahi-Prv/locarc/releases/download/v2.0.0/LocArc-windows-x64.zip")
    assert updater.is_allowed_url(
        "https://github.com/someone/fork/releases/download/v1.0/LocArc-windows-x64.zip")
    assert not updater.is_allowed_url(
        "https://github.com/Asahi-Prv/i-AI-Studio/releases/download/v1.14.2/Intel-AI-Studio-windows-x64.zip")
    assert not updater.is_allowed_url("https://evil.example.com/x.zip")
    assert not updater.is_allowed_url("")


def test_update_repo_migrates_legacy_config():
    import json as _json
    # config.json written before the rename contains the old repository name.
    reset_config()
    CONFIG_PATH.write_text(_json.dumps({"update_repo": "Asahi-Prv/i-AI-Studio"}), encoding="utf-8")
    assert load_config()["update_repo"] == "Asahi-Prv/locarc"
    # Other custom repositories are left alone.
    CONFIG_PATH.write_text(_json.dumps({"update_repo": "someone/fork"}), encoding="utf-8")
    assert load_config()["update_repo"] == "someone/fork"


def test_update_check_endpoint(monkeypatch):
    from app import updater
    payload = {"current": "1.0.3", "latest": "1.1.0", "tag": "v1.1.0", "available": True,
               "html_url": "https://github.com/Asahi-Prv/locarc/releases/tag/v1.1.0",
               "asset_url": "", "checksums_url": ""}
    monkeypatch.setattr(updater, "check_for_update", lambda force=False, lang=None: dict(payload))
    r = client.get("/api/update/check")
    assert r.status_code == 200
    assert r.json()["latest"] == "1.1.0" and r.json()["available"] is True
    assert r.json()["frozen"] is False  # tests run unfrozen

    def boom(*_a, **_k):
        raise RuntimeError("offline")

    monkeypatch.setattr(updater, "check_for_update", boom)
    r = client.get("/api/update/check", headers={"Accept-Language": "ja"})
    assert r.status_code == 502 and "更新の確認に失敗" in r.json()["detail"]


def test_update_run_requires_frozen():
    r = client.post("/api/update/run", json={"tag": "v1.1.0"})
    assert r.status_code == 400


def test_apply_update_requires_frozen(tmp_path):
    from app import updater
    with pytest.raises(RuntimeError):
        updater.apply_update(tmp_path)


def test_can_self_update_requires_writable_frozen_app(monkeypatch, tmp_path):
    import sys as _sys

    from app import updater
    assert updater.can_self_update() is False  # source run is never self-updating
    monkeypatch.setattr(_sys, "frozen", True, raising=False)
    monkeypatch.setattr(_sys, "executable", str(tmp_path / "LocArc"))
    assert updater.can_self_update() is True   # writable app folder (portable installs)
    monkeypatch.setattr(updater.os, "access", lambda *a, **k: False)
    assert updater.can_self_update() is False  # root-owned /opt (the .deb) -> update via apt


def test_config_cache_invalidates_on_change():
    reset_config()
    assert load_config() == load_config()          # cached
    save_config({"ui_port": 8999})
    assert load_config()["ui_port"] == 8999
    reset_config()                                  # deletion must be noticed
    assert load_config()["ui_port"] == 8810


def test_normalize_devices():
    from app.genai_engine import normalize_devices
    assert normalize_devices(["GPU.0", "GPU.1", "GPU.02", "CPU", "NPU", "cpu", "gpu.1"]) == \
        ["CPU", "GPU", "GPU.1", "GPU.2", "NPU"]
    assert normalize_devices([]) == []


def test_load_options_uses_cached_devices(monkeypatch):
    reset_config()
    from app import genai_engine as gemod
    monkeypatch.setattr(gemod, "list_devices",
                        lambda: [{"id": "CPU", "name": "x"}, {"id": "NPU", "name": "y"}])
    r = client.get("/api/model/load_options?model=anything")
    assert r.status_code == 200 and r.json()["devices"] == [
        {"id": "CPU", "name": "x"}, {"id": "NPU", "name": "y"}]
    reset_config()


def test_devices_endpoint(monkeypatch):
    reset_config()
    from app import genai_engine as gemod
    monkeypatch.setattr(gemod, "list_devices",
                        lambda: [{"id": "CPU", "name": "x"}, {"id": "NPU", "name": "y"}])
    r = client.get("/api/devices")
    assert r.status_code == 200 and r.json()["devices"] == [
        {"id": "CPU", "name": "x"}, {"id": "NPU", "name": "y"}]

    def boom():
        raise RuntimeError("probe failed")

    monkeypatch.setattr(gemod, "list_devices", boom)
    assert client.get("/api/devices").json()["devices"] is None
    reset_config()


def test_update_script_is_pid_reuse_safe(tmp_path):
    from app.updater import write_update_script
    script = tmp_path / "apply.ps1"
    write_update_script(tmp_path / "staged", tmp_path / "app", "LocArc.exe",
                        tmp_path / "updates" / "v1", script)
    text = script.read_text(encoding="utf-8")
    assert "[System.IO.File]::Open" in text  # waits for the exe lock, not a PID
    assert "Get-Process -Id" not in text
    assert "robocopy" in text and "Start-Process" in text


def test_update_asset_names_by_platform():
    from app import updater
    if os.name == "nt":
        assert updater.asset_name() == "LocArc-windows-x64.zip"
        assert updater.exe_name() == "LocArc.exe"
    else:
        assert updater.asset_name() == "LocArc-linux-x64.tar.gz"
        assert updater.exe_name() == "LocArc"


def test_update_staging_finds_app_folder(tmp_path):
    from app import updater
    current = tmp_path / "LocArc"
    current.mkdir()
    (current / updater.exe_name()).write_bytes(b"")
    assert updater.find_staged_app(tmp_path) == current
    assert updater.find_staged_exe(current).name == updater.exe_name()
    # unknown layouts are rejected
    (tmp_path / "Other").mkdir()
    assert updater.find_staged_app(tmp_path) == current


def test_update_script_posix(tmp_path):
    import stat

    from app.updater import write_update_script_posix
    script = tmp_path / "apply.sh"
    write_update_script_posix(tmp_path / "staged", tmp_path / "app", "LocArc",
                              tmp_path / "updates" / "v1", script, 4321)
    text = script.read_text(encoding="utf-8")
    assert text.startswith("#!/bin/sh")
    assert "kill -0" in text          # waits for the running app to exit
    assert "cp -a" in text and "setsid" in text
    if os.name != "nt":
        assert script.stat().st_mode & stat.S_IXUSR  # executable


def test_update_script_mirrors_internal(tmp_path):
    from app import updater
    from app.updater import write_update_script
    staged = tmp_path / "staged"
    (staged / "_internal").mkdir(parents=True)
    (staged / updater.exe_name()).write_bytes(b"new")
    app = tmp_path / "app"
    app.mkdir()
    script = tmp_path / "apply.ps1"
    write_update_script(staged, app, updater.exe_name(), tmp_path / "updates" / "v1", script)
    text = script.read_text(encoding="utf-8")
    assert "/MIR" in text                        # stale runtime files are removed
    assert "Intel-AI-Studio" not in text         # no legacy exe handling anymore


def test_legacy_install_markers(tmp_path):
    from app import updater
    # dev (non-frozen) runs never match, whatever the paths look like
    assert updater.legacy_install_markers(frozen=False,
                                          app_dir=tmp_path / "Intel AI Studio") == []
    # frozen + clean folder: no markers
    clean = tmp_path / "LocArc"
    clean.mkdir()
    assert updater.legacy_install_markers(frozen=True, app_dir=clean) == []
    # pre-rename executable left by an in-place update
    (clean / updater.LEGACY_EXE).write_bytes(b"")
    assert updater.legacy_install_markers(frozen=True, app_dir=clean) == ["exe"]
    # the old folder name (any pre-rename spelling) also marks the install
    assert updater.legacy_install_markers(frozen=True,
                                          app_dir=tmp_path / "Intel AI Studio") == ["dir"]
    assert updater.legacy_install_markers(frozen=True,
                                          app_dir=tmp_path / "Intel-AI-Studio") == ["dir"]


def test_free_ram_detection_is_positive():
    from app.main import _free_ram_gb
    assert _free_ram_gb() > 0



def test_subprocess_flags_hide_console():
    from app import procutil
    if os.name == "nt":
        import subprocess as sp
        flags = procutil.subprocess_flags()
        assert flags & sp.CREATE_NO_WINDOW
        assert flags & sp.CREATE_NEW_PROCESS_GROUP
    else:
        assert procutil.subprocess_flags() == 0


def test_static_js_syntax():
    quickjs = pytest.importorskip("quickjs")
    ctx = quickjs.Context()
    for name in ("app.js", "i18n.js", "markdown.js"):
        source = (ROOT / "app" / "static" / name).read_text(encoding="utf-8")
        ctx.eval("(function(){\n" + source + "\n})")  # compiles only; never executes


def test_markdown_renderer():
    quickjs = pytest.importorskip("quickjs")
    ctx = quickjs.Context()
    ctx.eval((ROOT / "app" / "static" / "markdown.js").read_text(encoding="utf-8"))
    assert "<strong>bold</strong>" in ctx.eval("renderMarkdown('**bold** and `code`')")
    assert "<code>code</code>" in ctx.eval("renderMarkdown('**bold** and `code`')")
    escaped = ctx.eval("renderMarkdown('<img src=x onerror=alert(1)>')")
    assert "&lt;img" in escaped and "<img" not in escaped
    table = ctx.eval("renderMarkdown('| a | b |\\n|---|---|\\n| 1 | 2 |')")
    assert "<table>" in table and "<td>1</td>" in table
    assert "<pre><code" in ctx.eval("renderMarkdown('```python\\nprint(1)\\n```')")


def test_release_notes_parsing():
    from scripts.release_notes import parse_subject
    assert parse_subject("feat: add model search") == ("feat", "add model search")
    assert parse_subject("fix(ui): align button") == ("fix", "**ui**: align button")
    assert parse_subject("chore!: drop old layout") == ("chore", "drop old layout")
    assert parse_subject("plain commit message") is None


def test_i18n_fallback():
    assert i18n.tr("xx", "err.not_found") == "Not found"
    assert i18n.tr("ja", "err.not_found") == "見つかりません"
    assert i18n.tr("ja", "err.bad_port", key="ui_port") == "ui_port は 1〜65535 の整数で指定してください"


def test_removed_webui_endpoints_are_gone():
    reset_config()
    for path in ("/api/login", "/api/logout", "/api/auth/state", "/api/shutdown"):
        assert client.get(path).status_code == 404, path


def test_genai_image_endpoint(monkeypatch):
    """Diffusion models serve images; chat on them is rejected."""
    import base64 as _b64

    from app import genai_engine as gemod

    monkeypatch.setattr(gemod.engine, "status", lambda: {
        "running": True, "ready": True, "pid": None, "exit_code": None,
        "load_state": "ready", "load_error": None, "model": "sd",
        "device": "GPU", "mode": "image_generation", "runtime_id": "genai",
        "kind": "diffusion"})
    monkeypatch.setattr(gemod.engine, "generate_image",
                        lambda prompt, **kw: b"\x89PNG-fake")
    try:
        r = client.post("/proxy/v3/images/generations",
                        json={"prompt": "a cat", "size": "512x512", "n": 1})
        assert r.status_code == 200
        item = r.json()["data"][0]
        assert _b64.b64decode(item["b64_json"]) == b"\x89PNG-fake"
        r = client.post("/proxy/v3/chat/completions",
                        json={"messages": [{"role": "user", "content": "hi"}], "stream": True})
        assert r.status_code == 503  # chat on an image model
    finally:
        reset_config()
