"""In-process OpenVINO GenAI engine (the OVMS-free inference path).

One engine, one process: the model is compiled and run inside this app, so the
runtime download/install/process/port plumbing in :mod:`app.ovms` is not needed
here. The public surface mirrors the status keys the UI consumes
(one model loaded at a time, device list).

Load runs on a background thread (model compilation takes seconds), generation
runs in the caller's thread and streams tokens through a queue, so a
``StreamingResponse`` can drain it while another request sets ``stop()``.
"""
from __future__ import annotations

import base64
import io
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import openvino as ov
import openvino_genai
from PIL import Image

from .config import DATA_DIR, MODELS_DIR

OV_CACHE_DIR = DATA_DIR / "ov_cache"   # compiled-model cache (same layout as the OVMS path)

# NPU compiles a static graph: prompt/response lengths must be fixed up front
# (same reason OVMS grows a --max_prompt_len default of 1024).
NPU_DEFAULT_MAX_PROMPT_LEN = 1024
NPU_DEFAULT_MIN_RESPONSE_LEN = 128
# Child-process compile probe for NPU loads (see Engine._probe_device_load).
PROBE_TIMEOUT_SEC = 900

# Model-kind rules, evaluated top down: the first row whose marker file exists
# in the model directory wins. Adding a model family means adding a row here,
# not a code branch. "pipeline" is the openvino_genai class to instantiate.
KIND_RULES: tuple[dict, ...] = (
    # VLM/Omni exports keep the language model in openvino_language_model.xml
    # (plus *embeddings*/merger files); chat works text-only, media is a TODO.
    {"kind": "vlm", "file": "openvino_language_model.xml", "pipeline": "VLMPipeline"},
    # Diffusion exports (SDXL/Flux) keep components in subfolders
    # (text_encoder*/unet/vae); chat does not apply.
    {"kind": "diffusion", "file": "unet/openvino_model.xml", "pipeline": "Text2ImagePipeline"},
    {"kind": "llm", "file": "openvino_model.xml", "pipeline": "LLMPipeline"},
)


def detect_kind(model_dir: Path) -> dict:
    """Return the KIND_RULES row matching a model directory (data-driven)."""
    for rule in KIND_RULES:
        if (model_dir / rule["file"]).is_file():
            return rule
    raise FileNotFoundError(
        f"no OpenVINO model files found in {model_dir} "
        f"(looked for: {', '.join(r['file'] for r in KIND_RULES)})")


_THINK_OPEN, _THINK_CLOSE = "<" + "think" + ">", "<" + "/think" + ">"


def _unclosed_think(prompt: str) -> bool:
    """True when the rendered chat prompt leaves the <think  block open.

    Qwen-style thinking templates append the opener to the generation prompt,
    so the model continues inside reasoning until it emits the closer — the
    opener itself never shows up in the stream. Reading the state from the
    rendered prompt keeps this data-driven: no per-model name tables.
    """
    return prompt.count(_THINK_OPEN) > prompt.count(_THINK_CLOSE)


def _image_tensors(messages: list[dict]) -> tuple[list[dict], list]:
    """Split OpenAI-style ``image_url`` parts out of messages for VLMPipeline.

    Returns ``(clean_messages, tensors)``: image parts (data URLs from the UI)
    are decoded to ``ov.Tensor`` (HWC uint8 RGB) and replaced in the text by
    GenAI's ``<ov_genai_image_N>`` media tags; other content parts are flattened
    to plain text. Messages without list content pass through unchanged.
    """
    tensors = []
    clean: list[dict] = []
    for msg in messages:
        content = msg.get("content")
        if not isinstance(content, list):
            clean.append(msg)
            continue
        texts: list[str] = []
        tags: list[str] = []
        for part in content:
            if not isinstance(part, dict):
                texts.append(str(part))
                continue
            ptype = part.get("type")
            if ptype == "image_url":
                url = (part.get("image_url") or {}).get("url", "")
                if isinstance(url, str) and url.startswith("data:") and "," in url:
                    raw = base64.b64decode(url.split(",", 1)[1])
                    img = Image.open(io.BytesIO(raw)).convert("RGB")
                    tensors.append(ov.Tensor(np.ascontiguousarray(np.asarray(img))))
                    tags.append(f"<ov_genai_image_{len(tensors) - 1}>")
            elif ptype == "text":
                texts.append(str(part.get("text", "")))
        text = " ".join(tags + texts).strip()
        clean.append({**msg, "content": text})
    return clean, tensors


class ReasoningSplitter:
    """Incremental <think/Decomposition classifier for streamed text.

    ``feed`` consumes one streamed chunk and returns ``(reasoning, content)``
    deltas; text is routed by the current block state. Holds back a possible
    tag split across chunk boundaries; ``flush`` returns what remains when the
    stream ends. Pure functions only — unit-testable without a model.
    """

    def __init__(self, start_in_reasoning: bool = False):
        self.in_reasoning = bool(start_in_reasoning)
        self._seen_reasoning = False
        self._pending = ""

    def _rchunk(self, head: str) -> str:
        """Reasoning emit; trims leading whitespace before the first chunk."""
        if not self._seen_reasoning:
            head = head.lstrip()
            if head:
                self._seen_reasoning = True
        return head

    def feed(self, chunk: str) -> tuple[str, str]:
        self._pending += chunk
        out_r = out_c = ""
        while True:
            tag = _THINK_CLOSE if self.in_reasoning else _THINK_OPEN
            idx = self._pending.find(tag)
            if idx >= 0:
                head, self._pending = self._pending[:idx], self._pending[idx + len(tag):]
                if self.in_reasoning:
                    out_r += self._rchunk(head)
                else:
                    out_c += head
                self.in_reasoning = not self.in_reasoning
                continue
            n = self._held_back()
            if n < len(self._pending):
                head = self._pending[:len(self._pending) - n]
                self._pending = self._pending[len(self._pending) - n:]
                if self.in_reasoning:
                    out_r += self._rchunk(head)
                else:
                    out_c += head
            return out_r, out_c

    def _held_back(self) -> int:
        """Length of the pending tail that may be a split tag prefix."""
        tag = _THINK_CLOSE if self.in_reasoning else _THINK_OPEN
        for n in range(min(len(tag) - 1, len(self._pending)), 0, -1):
            if self._pending.endswith(tag[:n]):
                return n
        return 0

    def flush(self) -> tuple[str, str]:
        out, self._pending = self._pending, ""
        if self.in_reasoning:
            return self._rchunk(out), ""
        return "", out


def normalize_devices(devices: list[str]) -> list[str]:
    """Normalize OpenVINO device names for the device picker.

    ``GPU.0`` collapses to ``GPU`` (the first adapter); further adapters keep
    their index (``GPU.1``, ``GPU.2``, ...) so every card on a multi-GPU host
    stays targetable. Ordered CPU/GPU/NPU.
    """
    order = ("CPU", "GPU", "NPU")
    seen: list[str] = []
    for name in devices:
        raw = str(name).strip().upper()
        if not raw:
            continue
        base, _, index = raw.partition(".")
        if base == "GPU" and index.isdigit() and int(index) > 0:
            label = f"GPU.{int(index)}"
        else:
            label = base
        if label and label not in seen:
            seen.append(label)

    def rank(item: str) -> tuple[int, str]:
        head = item.split(".", 1)[0]
        return (order.index(head) if head in order else len(order), item)

    return sorted(seen, key=rank)


def list_devices() -> list[dict]:
    """CPU/GPU/NPU devices visible to the bundled OpenVINO runtime."""
    core = ov.Core()
    out = []
    for dev in core.available_devices:
        try:
            name = core.get_property(dev, "FULL_DEVICE_NAME")
        except Exception:
            name = dev
        out.append({"id": normalize_devices([dev])[0], "name": str(name)})
    # stable order: CPU, GPU.*, NPU — same convention as the OVMS device list
    order = {"CPU": 0, "GPU": 1, "NPU": 2}
    _seen: dict[str, dict] = {}
    for _d in out:
        _seen.setdefault(_d["id"], _d)
    out = list(_seen.values())
    out.sort(key=lambda d: (order.get(d["id"].split(".")[0], 9), d["id"]))
    return out


def _scheduler_from_options(llm_options: dict) -> openvino_genai.SchedulerConfig:
    """Continuous-batching scheduler knobs (names match the OVMS load options).

    Note: as of openvino-genai 2026.5.1 the CB path injects ``sampler_num_threads``
    into the compile properties and the CPU plugin rejects it, so CB is opt-in
    (``continuous_batching: true``) until a fixed release is confirmed. The app
    is single-stream anyway, so CB buys nothing by default.
    """
    sched = openvino_genai.SchedulerConfig()
    # the OVMS load path passes "true"/"false" strings; accept both
    pc = llm_options.get("enable_prefix_caching", True)
    if isinstance(pc, str):
        pc = pc.strip().lower() != "false"
    sched.enable_prefix_caching = bool(pc)
    if llm_options.get("cache_size") not in (None, ""):
        sched.cache_size = int(llm_options["cache_size"])  # GB
    if llm_options.get("max_num_batched_tokens") not in (None, ""):
        sched.max_num_batched_tokens = int(llm_options["max_num_batched_tokens"])
    if llm_options.get("max_num_seqs") not in (None, ""):
        sched.max_num_seqs = int(llm_options["max_num_seqs"])
    return sched


def _compile_properties(device: str, llm_options: dict, graph_cache: bool = True) -> dict:
    """Device/model compile properties passed alongside the pipeline."""
    props: dict = {}
    if graph_cache:
        props["CACHE_DIR"] = str(OV_CACHE_DIR)  # persists compiled blobs per device/model
    if device.startswith("NPU"):
        # static shapes: never leave these at OVMS's tiny defaults
        props["MAX_PROMPT_LEN"] = int(llm_options.get("max_prompt_len") or NPU_DEFAULT_MAX_PROMPT_LEN)
        props["MIN_RESPONSE_LEN"] = NPU_DEFAULT_MIN_RESPONSE_LEN
    if llm_options.get("kv_cache_precision") not in (None, ""):
        props["KV_CACHE_PRECISION"] = str(llm_options["kv_cache_precision"])
    return props


def _generation_config(params: dict) -> openvino_genai.GenerationConfig:
    """UI chat params -> GenerationConfig (the UI defaults live in app.js)."""
    cfg = openvino_genai.GenerationConfig()
    cfg.max_new_tokens = int(params.get("max_tokens") or 4096)
    cfg.temperature = float(params.get("temperature") or 0.7)
    cfg.top_p = float(params.get("top_p") or 0.95)
    cfg.top_k = int(params.get("top_k") or 40)
    cfg.repetition_penalty = float(params.get("repetition_penalty") or 1.0)
    cfg.do_sample = True  # the UI always ships sampling params
    return cfg


def _tensor_to_png_bytes(tensor) -> bytes:
    """ov.Tensor image result -> PNG bytes (NHWC/NCHW, u8/float16/float32)."""
    shape = tuple(tensor.get_shape())
    etype = str(tensor.get_element_type()).lower()
    if "uint8" in etype or "u8" in etype:
        dtype = np.uint8
    elif "float16" in etype or "f16" in etype:
        dtype = np.float16
    elif "int8" in etype or "i8" in etype:
        dtype = np.int8
    else:
        dtype = np.float32
    arr = np.frombuffer(bytes(tensor.data), dtype=dtype).reshape(shape)
    if arr.ndim == 4:
        arr = arr[0]
    if arr.ndim == 3 and arr.shape[0] == 3 and arr.shape[1] != 3:
        arr = np.transpose(arr, (1, 2, 0))
    if np.issubdtype(arr.dtype, np.floating):
        arr = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(arr)).save(buf, format="PNG")
    return buf.getvalue()


class Engine:
    """One compiled model at a time, mirroring ``ovms.server`` semantics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pipe: openvino_genai.LLMPipeline | None = None
        self._info: dict = {}
        self._load_error: str | None = None
        self._load_state = "idle"  # idle / loading / ready / failed
        self._cancel = threading.Event()
        self._busy = threading.Lock()  # one generation at a time (UI guards too)
        self.last_usage: dict = {}

    # ------------------------------------------------------------------ load

    def load(self, model: str, device: str, llm_options: dict | None = None,
             graph_cache: bool = True, _skip_probe: bool = False) -> None:
        """Compile a model in the background; poll :meth:`status` for readiness."""
        model_dir = MODELS_DIR / model
        if not model_dir.is_dir():
            raise FileNotFoundError(f"model not found: {model_dir}")
        rule = detect_kind(model_dir)
        if rule["kind"] == "diffusion" and device.upper().startswith("NPU"):
            raise RuntimeError("image generation is not supported on NPU; use GPU or CPU")
        if device.upper().startswith("NPU") and not _skip_probe:
            self._probe_device_load(model, device)
        opts = dict(llm_options or {})
        with self._lock:
            if self._load_state == "loading":
                raise RuntimeError("a model is already loading")
            self._unload_locked()
            self._load_state = "loading"
            self._load_error = None
            self._info = {"model": model, "device": device,
                          "mode": "image_generation" if rule["kind"] == "diffusion" else "text_generation",
                          "runtime_id": "genai", "llm_options": opts, "kind": rule["kind"]}
        threading.Thread(target=self._load_worker, args=(model_dir, device, opts, graph_cache),
                         daemon=True, name="genai-load").start()

    def _probe_device_load(self, model: str, device: str) -> None:
        """Compile-check an NPU load in a child process first.

        The NPU compiler can abort the native process on some model graphs
        (observed with LFM3: a vpux-compiler LLVM error kills the process),
        which in-process would take the whole app down silently. In the
        child it becomes an exit code + stderr instead. On success the
        child has warmed the on-disk compile cache (--cache_dir), so the
        real load right after this is a fast import.
        """
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--npu-probe", model, device]
        else:
            entry = Path(__file__).resolve().parent.parent / "locarc.py"
            cmd = [sys.executable, str(entry), "--npu-probe", model, device]
        try:
            done = subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=PROBE_TIMEOUT_SEC)
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(
                f"NPU load probe timed out after {PROBE_TIMEOUT_SEC}s for {model}") from e
        if done.returncode != 0:
            tail = ((done.stderr or "") + (done.stdout or "")).strip()[-500:]
            raise RuntimeError(
                f"NPU load crashed in the device probe (exit {done.returncode}) for {model}. "
                "The NPU compiler may not support this model yet."
                + (f"\n{tail}" if tail else ""))

    def _load_worker(self, model_dir: Path, device: str, opts: dict, graph_cache: bool) -> None:
        try:
            rule = detect_kind(model_dir)
            with self._lock:
                self._info["kind"] = rule["kind"]
            pipeline_cls = getattr(openvino_genai, rule["pipeline"])
            if rule["kind"] == "diffusion":
                # component pipelines load with the plain (path, device) form;
                # llm_options / continuous batching do not apply
                pipe = pipeline_cls(str(model_dir), device)
            else:
                props = _compile_properties(device, opts, graph_cache)
                if opts.get("continuous_batching"):
                    # opt-in only: broken on the CPU plugin in openvino-genai 2026.5.1
                    props["scheduler_config"] = _scheduler_from_options(opts)
                pipe = pipeline_cls(str(model_dir), device, **props)
            with self._lock:
                self._pipe = pipe
                self._load_state = "ready"
        except Exception as e:
            with self._lock:
                self._pipe = None
                self._load_state = "failed"
                self._load_error = str(e)

    def unload(self) -> None:
        with self._lock:
            self._unload_locked()

    def _unload_locked(self) -> None:
        self._pipe = None  # free the compiled model; GC releases device memory
        self._load_state = "idle"
        self._load_error = None

    # ---------------------------------------------------------------- status

    def status(self) -> dict:
        """Same keys the UI reads: ``running`` is True while loading or ready
        (the UI shows its spinner/off-state from this, like the old OVMS path)."""
        with self._lock:
            running = self._load_state in ("loading", "ready")
            return {
                "running": running,
                "ready": self._load_state == "ready",
                "pid": None,  # in-process: no child process
                "exit_code": None,
                "load_state": self._load_state,
                "load_error": self._load_error,
                **{k: v for k, v in self._info.items()},
            }

    # ------------------------------------------------------------- generate

    def stop(self) -> None:
        self._cancel.set()

    def stream_chat(self, messages: list[dict], params: dict | None = None):
        """Yield ``(channel, text)`` chunks — ``"r"`` reasoning, ``"c"`` content —
        and set ``self.last_usage`` when the stream ends.

        Reasoning models: the <think/Decomposition split reads its initial state from
        the rendered prompt (templates that auto-open the block), so no per-model
        table is needed. ``suppress_thinking`` drops reasoning instead of
        streaming it.

        Blocking generator: run it in a threadpool (a sync generator is fine for
        ``StreamingResponse``). Cancellation: another request calls ``stop()``.
        """
        params = params or {}
        with self._lock:
            pipe = self._pipe
            ready = self._load_state == "ready"
            kind = self._info.get("kind", "llm")
        if not ready or pipe is None:
            raise RuntimeError("no model loaded")
        if kind == "diffusion":
            raise RuntimeError("an image model is loaded; chat is unavailable")
        if not self._busy.acquire(blocking=False):
            raise RuntimeError("a generation is already running")

        self.last_usage = {}
        self._cancel.clear()
        chunks: queue.Queue = queue.Queue()
        t0 = time.perf_counter()
        state = {"first": 0.0, "count": 0}

        suppress = bool(params.get("suppress_thinking"))
        splitter: list = []  # created in the worker once the prompt is rendered

        def streamer(subword: str):
            if self._cancel.is_set():
                chunks.put(None)
                return openvino_genai.StreamingStatus.STOP
            if not state["first"]:
                state["first"] = time.perf_counter() - t0
            state["count"] += 1
            if splitter:
                r, c = splitter[0].feed(subword)
                if r and not suppress:
                    chunks.put(("r", r))  # reasoning delta (OVMS parity)
                if c:
                    chunks.put(("c", c))
            else:
                chunks.put(("c", subword))
            return openvino_genai.StreamingStatus.RUNNING

        def worker() -> None:
            try:
                gen_cfg = _generation_config(params)
                if kind == "vlm":
                    # VLMPipeline applies the chat template itself from the history.
                    # Image parts are decoded here and passed as tensors; render
                    # the cleaned history once to learn whether the template
                    # leaves the reasoning block open.
                    history_messages, image_tensors = _image_tensors(messages)
                    history = openvino_genai.ChatHistory(history_messages)
                    try:
                        probe = pipe.get_tokenizer().apply_chat_template(
                            history, add_generation_prompt=True)
                    except Exception:
                        probe = ""
                    splitter.append(ReasoningSplitter(_unclosed_think(probe)))
                    if image_tensors:
                        pipe.generate(history, image_tensors, gen_cfg, streamer)
                    else:
                        pipe.generate(history, generation_config=gen_cfg, streamer=streamer)
                else:
                    flat, _ = _image_tensors(messages)  # text-only: drop image parts
                    prompt = pipe.get_tokenizer().apply_chat_template(
                        openvino_genai.ChatHistory(flat), add_generation_prompt=True)
                    splitter.append(ReasoningSplitter(_unclosed_think(prompt)))
                    pipe.generate(prompt, gen_cfg, streamer=streamer)
                elapsed = time.perf_counter() - t0
                self.last_usage = {
                    "prompt_tokens": 0,  # exact counts land with the /proxy wiring
                    "completion_tokens": state["count"],
                    "ttft_ms": int(state["first"] * 1000),
                    "total_ms": int(elapsed * 1000),
                    "tok_s": round(state["count"] / max(elapsed - state["first"], 1e-6), 2),
                    "cancelled": self._cancel.is_set(),
                }
            except Exception as e:
                self.last_usage = {"error": str(e)}
            finally:
                chunks.put(None)
                self._busy.release()

        threading.Thread(target=worker, daemon=True, name="genai-generate").start()
        try:
            while True:
                chunk = chunks.get()
                if chunk is None:
                    break
                yield chunk
        finally:
            self._cancel.set()  # client aborts the stream -> stop generating

    # --------------------------------------------------------------- images

    def generate_image(self, prompt: str, negative_prompt: str = "",
                       width: int = 512, height: int = 512, steps: int = 20,
                       guidance: float = 7.0) -> bytes:
        """Generate one image with the loaded diffusion pipeline; PNG bytes."""
        with self._lock:
            pipe = self._pipe
            ready = self._load_state == "ready"
            kind = self._info.get("kind")
        if not ready or pipe is None:
            raise RuntimeError("no model loaded")
        if kind != "diffusion":
            raise RuntimeError("loaded model is not an image generation model")
        if not self._busy.acquire(blocking=False):
            raise RuntimeError("an operation is already running")
        try:
            result = pipe.generate(
                prompt, width=int(width), height=int(height),
                num_inference_steps=int(steps), guidance_scale=float(guidance),
                negative_prompt=negative_prompt or "blurry, deformed, low quality")
            return _tensor_to_png_bytes(result)
        finally:
            self._busy.release()


def run_probe(model: str, device: str, timeout: float = 840) -> int:
    """Child-process entry point (``--npu-probe``): load once, report by exit code."""
    eng = Engine()
    try:
        eng.load(model, device, _skip_probe=True)
    except Exception as e:
        print(f"probe load raised: {e}", flush=True)
        return 2
    t0 = time.time()
    while time.time() - t0 < timeout:
        state = eng.status()["load_state"]
        if state == "ready":
            return 0
        if state == "failed":
            print(f"probe load failed: {eng.status().get('load_error')}", flush=True)
            return 2
        time.sleep(2)
    print("probe timed out", flush=True)
    return 2


engine = Engine()
