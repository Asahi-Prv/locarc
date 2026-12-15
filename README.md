# LocArc

[![CI](https://github.com/Asahi-Prv/locarc/actions/workflows/ci.yml/badge.svg)](https://github.com/Asahi-Prv/locarc/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![Platform: Windows | Linux](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey.svg)](#requirements)

> [!IMPORTANT]
> This is an independent, community-built project. It is **not affiliated with, endorsed by, or
> sponsored by Intel Corporation**. "Intel" and "OpenVINO" are trademarks of Intel Corporation,
> used here only to describe compatibility. This is not an official Intel product.

**LocArc** is a local-first desktop studio for running OpenVINO IR models in-process through
[OpenVINO GenAI](https://github.com/openvinotoolkit/openvino.genai) — no separate server process
and no runtime installation; downloading, loading, chatting and image generation all happen
inside the app's native WebView2 window:

> [!NOTE]
> **LocArc** was previously called **Intel AI Studio**. Compatibility with pre-rename installs
> has ended; see [Upgrading from Intel AI Studio](#upgrading-from-intel-ai-studio).

- **In-process inference** – models run inside the app through OpenVINO GenAI (bundled
  OpenVINO runtime); there is no OVMS-style runtime to install or update separately.
- **Download models** – from Hugging Face (public or gated with a token) or any direct URL
  (zip/tar auto-extract); downloads can be cancelled from the task panel.
- **Search models** – search Hugging Face for **OpenVINO IR** models only. The `openvino` tag and
  the official `OpenVINO` org are searched first (a plain text search is dominated by the much
  more popular PyTorch repos), hits are verified by a matching `.xml` + `.bin` pair, and results
  are ranked by query relevance, official origin, then popularity. Paging uses infinite scrolling,
  and downloads can skip non-IR weights (PyTorch/ONNX/...) to save disk space. Quantization is
  detected from the repo name/tags: CW (channel-wise) builds are badged, and the load dialog shows
  an NPU tip (or a warning for non-CW models) when NPU is selected.
- **Load / unload models** – device selection (CPU/GPU/NPU/AUTO), serve-mode auto-detection,
  and LLM load options such as KV-cache size, KV precision (u8), context length, and prefix caching.
  Compiled models are cached by default so reloads are faster (can be turned off in Settings).
  The dialog shows the detected model kind and, for a first load, starts from this PC's
  recommended values.
- **Chat** – streaming chat with Markdown rendering, thinking-content support, auto-generated
  titles, per-chat generation parameters, and persisted chat history that can be exported to
  JSON, imported (merged) and reset from the sidebar. Chat templates that take extra parameters
  (translation models are the common case) get an automatic parameter section — the names come
  from the model's own template, nothing model-specific is hardcoded (see
  [Chat template parameters](#chat-template-parameters)).
- **Generate images** – diffusion models (SDXL-class IR exports) generate 512×512 images
  in-process; see [Image generation](#image-generation).
- **Usage statistics** – a Statistics tab records every run locally (model, device, completion
  tokens, TTFT, tok/s, success rate; image runs record total time) with per-model breakdowns
  and a daily chart. Stored under `data/stats/`; nothing is ever sent over the network, and
  recording can be switched off in the tab.
- **Local API endpoints** – the UI port also serves OpenAI-shaped `/proxy/v3/chat/completions`
  and `/proxy/v3/images/generations` in-process; there is no separate model server anymore
  (see [Using the model API from other apps](#using-the-model-api-from-other-apps)).
- **Self-update** – packaged builds check GitHub Releases at startup (at most once a day) and can
  update themselves in one click: download, SHA-256 verification, automatic replacement and
  restart, keeping your models and chats.
- **Bilingual UI** – English / Japanese, switchable at runtime.

## Install

Every [release](https://github.com/Asahi-Prv/locarc/releases) publishes Windows and Linux
builds. Each bundles Python with the OpenVINO GenAI runtime and stores data (models, chats, settings) in a
`data` folder next to the executable (the Linux `.deb` keeps it in `~/.local/share/locarc/data`).

### Windows

| Build | Download | How it runs |
| --- | --- | --- |
| **Installer** (recommended) | `LocArc-Setup-x64.exe` | Installs per-user (no admin rights), adds Start Menu and optional desktop shortcuts, and opens the UI in a native desktop window (WebView2). |
| **Portable** | `LocArc-windows-x64.zip` | Extract it anywhere and run `LocArc.exe`; the app opens in a native desktop window (no installation required). |

Both builds use the same executable; the installer just adds shortcuts and an uninstaller. Windows
may show a SmartScreen warning because the binaries are unsigned (*More info → Run anyway*).

### Linux (Ubuntu 22.04 / 24.04 / 26.04, RHEL 9+)

| Build | Download | How it runs |
| --- | --- | --- |
| **Installer** (recommended, Ubuntu/Debian) | `LocArc-linux-x64.deb` | `sudo apt install ./LocArc-linux-x64.deb` — installs the app to `/opt/locarc` with a `locarc` launcher and an application-menu entry. Your data stays in `~/.local/share/locarc/data`; update by installing the newer `.deb` (the in-app updater is disabled for package installs). |
| **Portable** | `LocArc-linux-x64.tar.gz` | Extract it anywhere and run `./LocArc`, or run `./install.sh` for a per-user install (launcher + application-menu entry, no root required). |

The portable `install.sh` copies the app into `~/.local/share/locarc`, adds a `locarc`
command in `~/.local/bin`, and registers a `.desktop` entry. `./uninstall.sh` removes the app but
keeps your `data`; add `--purge` to delete the data too. The `.deb` and the portable install share
the same data folder, so switching between them keeps your models and chats.

The Linux build is compiled against Ubuntu 22.04 (glibc 2.35), so the same `.deb`/tarball runs
on 22.04, 24.04 and 26.04. For a native window install WebKitGTK with:

```bash
sudo apt install python3-gi gir1.2-webkit2-4.1
```

`install.sh` checks for it and prints this command when it is missing. Without WebKitGTK the app
opens in your default browser instead, and everything keeps working.

## Requirements

- Windows 10/11 (x64) or Ubuntu 22.04+ / RHEL 9+ (x64).
- Microsoft Edge WebView2 Runtime (bundled with Windows 11 and most Windows 10 systems).
- On Linux, WebKitGTK (`python3-gi`, `gir1.2-webkit2-4.1`) for the native window (optional; falls back to the browser).
- Python 3.12+ when running from source. The packaged executable bundles Python.
- Disk space: room for your models (packaged builds bundle the OpenVINO runtime — nothing else to install).

## Quick start (source)

Windows:

```bat
git clone https://github.com/Asahi-Prv/locarc.git
cd locarc
run.bat
```

Linux:

```bash
git clone https://github.com/Asahi-Prv/locarc.git
cd locarc
./run.sh
```

Or manually:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m app.main
```

A desktop window opens automatically (the local server listens on `http://127.0.0.1:8810`).

## First steps

1. **Download a model** — open the **Models** tab and enter a Hugging Face repo id, for example
   `OpenVINO/Qwen3-8B-int4-ov`, or use a direct URL. There is no runtime to install first:
   inference runs in-process through the bundled OpenVINO GenAI runtime.
2. **Load it** — choose a device and (if needed) load options in the load dialog (recommended
   values are pre-filled for a first load), then press *Load*. The UI waits until the engine
   reports the model ready.
3. **Chat** — once loaded, type a message. The right sidebar holds per-chat generation parameters
   (temperature, top-p/k, max tokens, system prompt, thinking control).
4. **Images (optional)** — load a diffusion model (for example
   `OpenVINO/stable-diffusion-xl-base-1.0-int8-ov`) on GPU and use the image panel; see
   [Image generation](#image-generation). Chat and image models cannot be loaded at the same time.

## Build a standalone executable

Windows:

```bat
build.bat
```

The result is `dist\LocArc\LocArc.exe`, a portable folder with the bundled
Python and OpenVINO GenAI runtime. Verify it before shipping:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\smoke-test.ps1
```

Linux:

```bash
./build.sh
```

The result is `dist/LocArc/LocArc` (plus `install.sh`/`uninstall.sh`), a portable
folder with the bundled Python and OpenVINO GenAI runtime. Verify it with:

```bash
scripts/smoke-test.sh dist/LocArc/LocArc
```

The app keeps its data in a `data` folder next to the executable. To distribute, package the whole
`dist/LocArc` folder — on Windows as a zip (users extract it and run the exe; SmartScreen
may warn because it is unsigned), on Linux as a `tar.gz` (users extract it and run `./install.sh`
or the executable directly). On Debian/Ubuntu you can also build the `.deb` package:

```bash
packaging/linux/build-deb.sh dist/LocArc 1.2.3 LocArc-linux-x64.deb
```

Build configuration lives in `locarc.spec` (datas, windowed mode, no UPX). CI builds the
same spec for Windows and Linux on tags matching `v*`, smoke-tests each executable, and attaches
all artifacts to the GitHub release (see `.github/workflows/build.yml`).

## Image generation

Diffusion models exported to OpenVINO IR — for example
[`OpenVINO/stable-diffusion-xl-base-1.0-int8-ov`](https://huggingface.co/OpenVINO/stable-diffusion-xl-base-1.0-int8-ov)
(SDXL components in `text_encoder*/`, `unet/`, `vae/` subfolders) — can be searched, downloaded,
loaded and used from the image panel through OpenVINO GenAI's `Text2ImagePipeline`.

Verified on an Arc B570 (10 GB): the SDXL int8 model loads in ~20 s and generates 512×512
images in ~6 s. At 1024×1024 the same model does not finish within VRAM limits on 10 GB-class
GPUs, so **512×512 is the practical size**; diffusion loads on NPU are rejected. Only one model
can be loaded at a time — unload the chat model before loading a diffusion model (and vice versa).

There is no tokenizer conversion step anymore: the engine reads the tokenizer from the model
folder (converted IR files or the original Hugging Face tokenizer files) directly.

## Chat template parameters

Some chat templates take extra parameters — translation models are the common case. The app
introspects the model's template (`chat_template.jinja`, falling back to `tokenizer_config.json`)
and adds an input for every parameter it references; built-ins provided by Transformers and the
sidebar's own "suppress thinking" control are excluded. The values are sent with each request
as template parameters; text that parses as JSON (`true`/`false`, numbers, `[...]`, `{...}`) is
sent as that JSON value. LocArc holds no per-model knowledge — the parameter names, values and
formats come from the model itself.

For example, for
[`pfnet/plamo-3-translate-0.8b`](https://huggingface.co/pfnet/plamo-3-translate-0.8b) the sidebar
shows `target_lang` (required, e.g. `ja`), `source_lang`, `form` (`plain` / `polite`), `context`
and `glossary` (JSON list, e.g. `[{"source": "owner", "target": "オーナー"}]`). See the model
card for what each parameter does. Templates that reject system messages (also common for
translation models) work as long as the system prompt is left empty.

## Using the model API from other apps

Inference runs inside the app, so there is no separate model server. For local integrations,
the UI server itself exposes OpenAI-shaped endpoints on its own port (default 8810):

| Interface | Endpoint |
| --- | --- |
| Chat completions (streaming SSE) | `POST http://127.0.0.1:8810/proxy/v3/chat/completions` |
| Image generation | `POST http://127.0.0.1:8810/proxy/v3/images/generations` |

Load a model in the UI first (one model at a time; chat and image models are mutually
exclusive). Request and response shapes are the OpenAI shapes the UI itself uses. There is no
API key — being able to reach the port is the trust boundary.

## Remote API access

The UI server (including the `/proxy/*` endpoints above) binds to `127.0.0.1` only and is not
exposed to the network. There is no separate model API server or port to publish anymore.
If you deliberately put the UI port behind a reverse proxy, treat it as trusted access:
anyone who can reach it can use the loaded model and change settings. Terminate TLS at the
proxy (Caddy, nginx, ...) when leaving localhost.

## Configuration and data

All state lives in one data directory:

- Source checkout: `<project>/data/`
- Packaged exe: `<folder of exe>/data/`
- Override with the `LOCARC_DATA` environment variable.

| Path | Contents |
| --- | --- |
| `config.json` | UI settings, selection, secrets (HF token) |
| `load_presets.json` | Per-model load options |
| `models/` | Downloaded models, one folder per model |
| `ov_cache/` | Compiled model cache for NPU/GPU etc. (can be turned off in Settings) |
| `chats/` | Chat histories (JSON) |
| `app.log` | Log file for windowed builds |

> The Hugging Face token is stored **in plain text** in
> `config.json`. Protect the data directory accordingly.

## Security notes

- The UI server (including the in-process `/proxy/*` endpoints) is bound to `127.0.0.1`; there is no separate model API port to expose.
- Self-updates are verified against the release's SHA-256 checksums before being applied. Archive extraction (model downloads, updates) rejects path-traversal entries.
- The Hugging Face token is stored in `config.json` and is only ever sent to Hugging Face by the backend; the config and diagnostics APIs return it masked, and browsers never see it.
- File operations (model deletion) are confined to the data directory.

## Troubleshooting

- **Model load fails** — open **Settings → Logs** (or copy **Diagnostics** for a report-ready
  bundle). LLM memory problems are usually fixed by a smaller KV cache, enabling `u8` KV
  precision, or a smaller context length (the *recommended values* button in the load dialog
  fills in heuristics based on free RAM). Some models also cannot compile on NPU (for example
  hybrid-attention VLMs whose linear-attention layers exceed NPU on-chip memory) — load those
  on GPU instead.
- **`max_prompt_len` is ignored** — that option only applies to NPU; CPU/GPU reject it, so the UI
  omits it automatically.
- **Image generation stalls at 1024×1024** — on 10 GB-class GPUs SDXL activations spill and the
  job may never finish. Use 512×512 (verified ~6 s). Diffusion models cannot load on NPU.
- **Build fails on OneDrive folders** — `build.bat` builds under `%TEMP%` and copies the result to
  `dist\` to avoid OneDrive sync file locks.
- **Filing a bug report** — paste the JSON from **Settings → Logs → Diagnostics** into the issue
  (app version, detected devices and the last load error, with secrets masked) to make
  triage much faster.

## Project structure

```
locarc.py              Entry point (also used by PyInstaller)
locarc.spec            PyInstaller build configuration (onedir, windowed)
build.bat / build.sh   Build scripts (Windows / Linux)
run.bat / run.sh      Development launchers (Windows / Linux)
app/
  main.py             FastAPI routes, in-process GenAI endpoints, static hosting
  genai_engine.py     In-process OpenVINO GenAI engine (load / stream / cancel)
  models.py           Hugging Face / URL downloads and search, model library
  chats.py            Chat history persistence
  config.py           Paths, configuration, password hashing
  i18n.py             Backend message catalog (en/ja)
  tasks.py            In-memory background task registry
  fsutil.py           Filesystem helpers (safe delete, path containment)
  updater.py          Self-update checks and apply logic (Windows/Linux)
  static/             SPA: index.html, app.js, i18n.js, style.css
scripts/              Helper scripts (smoke-test.ps1 / smoke-test.sh, release notes)
packaging/linux/      Linux install.sh, uninstall.sh, .desktop template and .deb build
tests/                Backend API tests (pytest)
.github/              Workflows and issue/PR templates
```

## Development

```bash
pip install -r requirements-dev.txt
ruff check .
python -m compileall -q app locarc.py
```

Pull requests run the same checks in CI on Windows and Linux. Windows and Linux executables are
built by the *Build apps* workflow on tags (`v*`) and via manual dispatch.

## Updates

Packaged builds check GitHub Releases on startup (at most once a day) and show an update badge on
the **Settings** tab when a newer version exists. **Settings → Updates** can check manually and
update in one click:

1. The new platform archive (`LocArc-windows-x64.zip` /
   `LocArc-linux-x64.tar.gz`) is downloaded and verified against the release's
   `SHA256SUMS.txt`.
2. The app stages the new build, exits, and a small detached helper replaces the app files
   (`LocArc.exe` / `LocArc` and `_internal`), then restarts the app. The helper
   is PowerShell + robocopy on Windows and a POSIX `sh` script on Linux.

Your `data` folder (models, chats, settings) is never touched. The startup check can be
disabled in the same card. When running from source, use `git pull`; when installed from the
Linux `.deb` (package-managed), Settings shows the download link instead of the update button —
install the newer package to upgrade.

> Builds up to **v1.4.0** could fail to apply an update automatically (the helper script was
> started in a way that stopped it from running after the app exited). If an update does not
> restart the app, download the latest release once manually — self-updates work from v1.4.1 on.

## Upgrading from Intel AI Studio

Compatibility for the old name (shipping legacy `Intel-AI-Studio-*` assets with releases,
accepting the old app layout, the `AI_STUDIO_DATA` environment-variable alias, and the automatic
Linux data carry-over) **ended in 26.11.1**. Builds from v1.14.x or older cannot update
themselves; install the latest release manually.

- The data layout has not changed: the app uses the `data` folder next to the executable.
- Windows: uninstall the old installation, then run the latest installer. The old folder's
  `data` survives the uninstall — copy it into the new install's `data` to carry models, chats
  and settings over.
- Linux: copy `~/.local/share/intel-ai-studio/data` to `~/.local/share/locarc/data` before
  running `install.sh` (the `.deb` behaves the same).
- A stored `update_repo` value naming the pre-rename repository is rewritten to
  `Asahi-Prv/locarc` at startup.
- Installs that were updated in place from Intel AI Studio (the pre-rename executable or folder
  name is still present) show a notice asking to reinstall cleanly.

## Contributing

Contributions are welcome! [CONTRIBUTING.md](CONTRIBUTING.md) covers the development setup,
coding and localization rules, and the pull request process
([Japanese version](CONTRIBUTING.ja.md)).

- Use the issue forms for bug reports and feature requests.
- Report security issues privately as described in [SECURITY.md](SECURITY.md).
- See [CHANGELOG.md](CHANGELOG.md) for the release history.

## License

[MIT](LICENSE) © 2026 Asahi

Intel and OpenVINO are trademarks of Intel Corporation. This project is not affiliated with,
endorsed by, or sponsored by Intel Corporation.
