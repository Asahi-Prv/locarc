# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Calendar Versioning](https://calver.org/) (`YY.MM.MICRO`).

## [Unreleased]

### Fixed

- NPU loads are now probe-compiled in a throwaway child process first: an
  NPU compiler abort (for example LFM3's vpux-compiler LLVM error, which
  previously killed the whole app silently) now surfaces as a clean load
  error with the compiler output attached.

## [26.12.1] - 2026-12-15

### Added

- Image generation through OpenVINO GenAI: diffusion models (SDXL/Flux
  exports) load via `Text2ImagePipeline` and serve the existing image panel
  and the OpenAI-shaped images endpoint, with local usage stats recorded.
  Kind detection stays data-driven (a new table row); the engine rejects
  diffusion loads on NPU and chat while an image model is loaded.
- Device picker now shows card names (e.g. `GPU — Intel(R) Arc(TM) B570`)
  from the engine's device list, so multiple same-model GPUs are
  distinguishable by index. True multi-GPU distributed loading remains
  future work and is not yet validated on multi-GPU hardware.

## [26.12.0] - 2026-12-14

### Added

- Experimental in-process **OpenVINO GenAI engine** (Settings → 推論エンジン →
  `inference_engine: "genai"`): loads OpenVINO IR models directly with
  `openvino-genai` — no runtime download/install, no tokenizer IR conversion,
  no child process or ports. Chat completions stream from the in-process
  pipeline using the same OpenAI-shaped SSE the UI already parses;
  `/api/server/status`, the device list, unload and logs all follow the engine
  flag, and usage stats are recorded locally as before. Text generation only
  for now (image generation and the OVMS REST/gRPC API stay on the classic
  engine), and continuous batching is opt-in until the openvino-genai 2026.5.1
  `sampler_num_threads` issue is fixed upstream. Model kind (LLM / VLM) is
  detected data-driven from the model directory contents, so VLM exports
  (Qwen3.5-style `openvino_language_model.xml` layouts) chat through
  `VLMPipeline`, including images attached in the UI (decoded via Pillow and
  passed as tensors); adding new model families is a table row, not a code
  branch.
  Reasoning models are handled too: an incremental splitter reads the thinking
  block state from the rendered prompt (templates that auto-open the block),
  streams reasoning as OpenAI `reasoning_content` deltas the UI already
  renders, and honors `suppress_thinking` by dropping it instead.
- Chat shell polish: navigation moved to the top of the sidebar with a
  separate history section (plain titles, no model subtitles), avatars
  replaced by right-aligned user bubbles, and the composer is now a
  single-row pill with attach, icon-only params, a Thinking toggle and
  a circular send button.

### Removed

- The OVMS engine path is gone. Deleted: the runtime manager (`ovms.py`,
  `ovms_assets.py`, `ovms_linux.py`, ~1400 lines) with its download/install
  flow and the `/api/ovms/*` endpoints, the Settings runtime panel, the OVMS
  REST/gRPC proxy passthrough, and tokenizer IR conversion (backend worker,
  endpoint, and load-dialog button). Inference now always runs in-process
  through OpenVINO GenAI, so no runtime install is needed before the first
  model load — which also removes child-process/port management entirely.
  Image generation and the external OVMS REST API are dropped for now
  (GenAI `Text2ImagePipeline` support may return later). The
  `inference_engine` setting and the `selected_runtime` / `keep_runtimes` /
  `ovms_api_key` config keys are removed; existing downloaded models in
  `data/models` are reused as-is. Upgrading from older installs: chats, models, stats
  and per-model presets carry over as-is; obsolete config keys
  (`selected_runtime`, `keep_runtimes`, `ovms_api_key`) are dropped on
  load; the old `data/runtimes` folder (several GB of OVMS builds) is
  unused and can be deleted, and `graph.pbtxt` files OVMS left in model
  folders are harmless.

### Fixed

- HF download tasks now switch to "almost done — writing files to disk" once all
  bytes are in, so the long hf-xet reconstruction tail no longer looks stuck.

## [26.11.4] - 2026-11-30

### Fixed

- Linux: the OVMS download list is now built from the host (`/etc/os-release` + glibc)
  instead of a fixed Ubuntu 24.04 filter. Ubuntu 22.04/24.04/26.04, RHEL 9+/Rocky/Alma,
  Fedora 39+ and newer Debian/glibc hosts get the best compatible published build
  (`ubuntu22`/`ubuntu24`/`ubuntu26`/`redhat`), and the list shows one legacy asset per
  release instead of every platform duplicate. Distros with no usable package report
  "Ubuntu 22.04 / glibc 2.35 is required" instead of an empty list.
- Linux: device detection probed `ovms/bin`, where the OpenVINO libraries are absent, so
  CPU/GPU/NPU were unknown. `libopenvino_c.so` is now loaded from the package's `ovms/lib`
  (Windows keeps probing next to `ovms.exe`).
- Linux: runtime health is checked with `ldd` (`=> not found`), so a runtime missing a
  shared library is reported with the exact names instead of looking healthy.
- Linux: leftover OVMS processes from a crashed manager are reaped by scanning `/proc`
  (SIGTERM, then SIGKILL) instead of a Windows-only job object; zombies and OVMS owned by a
  live manager are left alone.
- Linux: the native window is skipped in headless sessions (falls back to the browser
  immediately, no 20 s WebKit probe) and WebKitGTK 4.0 is accepted next to 4.1.

### Changed

- Linux builds are produced on Ubuntu 22.04 so one `.deb`/tarball runs on 22.04 through
  26.04; the package declares `libc6 (>= 2.35)` and CI covers both 22.04 and 24.04.

## [26.11.3] - 2026-11-29

### Fixed

- Hugging Face model search could appear to hang for minutes (or until the UI gave up) on
  networks with broken IPv6: huggingface.co resolves to several IPv6 and IPv4 addresses and
  each request walked every dead IPv6 address before reaching IPv4, and the search issued
  its requests back to back with a fresh client each time, multiplying the wait. The Hub API
  now uses one shared client with a keep-alive pool and an IPv4 transport (huggingface.co is
  dual-stack, so nothing is lost; a broken-IPv6 network gets a fast, clear error instead of
  a hang), and the tagged search and official-org sweep run in parallel. Measured on an
  affected network: 6 minutes → 0.4 s per search. A network-level failure now returns a
  distinct "could not reach Hugging Face" message instead of a bare "search failed".
- Settings: the OVMS version list is fetched automatically again when the tab is first
  opened (a regression from the previous release broke the trigger, leaving the empty
  "fetch the version list first" placeholder).

### Changed

- Settings: the OVMS runtime section is reorganized — recommended install first, the list of
  installed runtimes right below it, one quiet housekeeping line (total size, keep-count,
  refresh) and the manual version picker folded at the bottom as advanced settings.

### Added

- Recommended runtime path for beginners: a prominent "Install recommended runtime
  (latest stable)" button in Settings that installs the newest stable OVMS build without
  picking anything; the manual channel/version picker moved into an "Advanced" fold.
- Installed runtimes are listed with their disk size (plus a total), and a Refresh button
  picks up runtimes installed or replaced outside the app without a restart. The list also
  refreshes whenever the window regains focus.
- Runtimes to keep (`keep_runtimes`, default 3): after every install, runtimes beyond the
  newest N are deleted automatically (the selected and just-installed ones are never
  touched; in-use directories are skipped and pruned on the next install). Weekly builds
  used to pile up until the disk filled.

### Changed

- Installing an OVMS runtime that is already installed and healthy is now refused (409 from
  the API, disabled entries in the version dropdown, and a task-level guard): re-downloading
  the same build over an existing runtime is how installs could end up half-deleted, with
  ovms.exe present but git2.dll / libcurl-x64.dll / opencv_world4140.dll missing and OVMS
  dying with STATUS_DLL_NOT_FOUND (0xC0000135). Broken runtimes — detected by parsing the
  PE import tables of ovms.exe and checking every static/delay-loaded DLL next to it
  (plus the bundled python dir, system dirs and PATH; `api-ms-*` API sets are exempt) — are
  shown with a "broken" tag naming the missing files, cannot be selected, and remain
  reinstallable. Starting a model on a broken runtime now fails with a clear message
  instead of spawning an ovms.exe that immediately dies.
- A failed `ovms --help` flag probe (e.g. the crash above) is no longer cached as an empty
  flag list, which used to make every load drop all flags ("this build does not support
  --rest_port..." for all of them).

## [26.11.2] - 2026-11-20

### Added

- Dark mode: the UI now has a light (paper) and a dark (charcoal) variant. A new sidebar button next
  to the language switch cycles System → Light → Dark, where System follows the OS theme live. The
  choice is remembered per browser and applied before first paint (no white flash on startup in dark
  mode).

## [26.11.1] - 2026-11-20

### Removed

- Intel AI Studio compatibility, three weeks after the LocArc rename: releases no longer ship the
  legacy `Intel-AI-Studio-*` assets (this is what let pre-rename v1.14.x builds self-update), the
  updater no longer accepts the legacy repository/asset/folder/executable names, the
  `AI_STUDIO_DATA` environment variable alias is gone, and the Linux installer no longer carries
  data over from `~/.local/share/intel-ai-studio`. Installs on v1.14.x or older must install the
  latest release manually; a stored `update_repo` naming the pre-rename repository is rewritten to
  `Asahi-Prv/locarc` at startup.

### Added

- A reinstall notice shown only to installs carried over from Intel AI Studio — detected via the
  pre-rename executable or folder name left by in-place updates — asking to uninstall and install
  the latest LocArc (models, chats and settings can be carried over via the `data` folder).

### Changed

- The Windows installer deletes the pre-rename `Intel-AI-Studio.exe` from the installation folder
  on upgrade.

## [26.11.0] - 2026-11-19

### Changed

- Switched to [calendar versioning](https://calver.org/) (`YY.MM.MICRO`): this release is
  `26.11.0` (November 2026). The updater compares versions numerically, so installations on the
  old `2.x` scheme see the update as usual. No functional changes in this release.

## [2.7.0] - 2026-11-19

### Changed

- The compiled-model cache now applies to every device instead of NPU only: every load passes
  `--cache_dir` to OVMS, so GPU and CPU models are cached in `data/ov_cache` too and reloads import
  the cached blob instead of recompiling (the win is biggest on NPU, still noticeable on GPU). The
  Settings checkbox was renamed to "Cache compiled models" and the v2.6 NPU-only setting migrates
  automatically.

## [2.6.0] - 2026-11-19

### Added

- NPU graph cache: a new Settings checkbox (on by default) passes `--cache_dir` to OVMS whenever a
  model is loaded on NPU, so compiled NPU graphs persist in `data/ov_cache`. Reloads import the
  cached blob instead of recompiling, which dominates NPU load time (a recompile happens once after
  an NPU driver update or a load-option change). Loads on other devices are unaffected, and the
  flag is skipped automatically for OVMS builds without `--cache_dir`.

### Changed

- The load dialog is a two-step wizard now: step 1 holds the basics (device, serve mode, hints and
  warnings), step 2 holds the LLM tuning options (KV cache size, sequences, batched tokens, KV
  precision, context length, prefix caching and the recommendation button) in a compact grid. The
  tuning step only appears for LLM/auto modes, and the NPU-only context length field only for NPU.

## [2.5.1] - 2026-11-15

### Changed

- Chat template parameters are fully generic now: instead of the built-in translation preset
  (fixed language list, style values, stop tokens, system-prompt handling), the app introspects
  the model's own chat template (Jinja) and shows an input for every extra parameter it
  references — e.g. `target_lang`, `source_lang`, `context`, `form`, `glossary` for PFML3
  translation templates, or any other name a template may use. Values are sent as
  `chat_template_kwargs`; text that parses as JSON (`true`/`false`, numbers, `[...]`, `{...}`) is
  sent as that JSON value. No model-specific names, lists or values remain in the app, so every
  template with extra parameters works the same way (see *Chat template parameters* in the
  README).

## [2.5.0] - 2026-11-14

### Added

- Translation models: chat templates that require `target_lang` (e.g. the PFML3 format of
  `pfnet/plamo-3-translate-*`) are detected from the model folder and the chat sidebar exposes
  the translation options — target language (required), source language (auto-detect), the
  Japanese style (`polite`/`plain`), an optional reference context and a glossary
  (`source=translation`, one term per line). They are forwarded as `chat_template_kwargs`, the
  model's recommended stop tokens are appended, the system prompt is dropped (those templates
  reject system messages), sending without a target language is blocked with a hint, and
  auto-titling is skipped for these models.
- Tokenizer-IR warning for every GenAI task: the load dialog now warns about a missing
  `openvino_tokenizer.xml` for text generation, embeddings, rerank and speech models too
  (previously image generation only), and the detected-kind line marks translation-specialized
  templates.

## [2.4.0] - 2026-11-14

### Added

- Linux installer: releases now ship a Debian package (`LocArc-linux-x64.deb`). Install it with
  `sudo apt install ./LocArc-linux-x64.deb`; it adds a `locarc` launcher and an application-menu
  entry, and keeps user data in `~/.local/share/locarc/data` (the same folder as the portable
  install, so existing installations keep their data). Updates arrive as new `.deb` packages;
  the in-app updater now detects package-managed installs and points to the download instead of
  offering a button that cannot work.

## [2.3.0] - 2026-11-13

### Added

- Chat attachments: the composer has an attach button (also paste and drag & drop)
  for text files and images. Text files (.txt, .md, .csv, source code, ...) are inlined
  into the prompt as fenced blocks; images are sent as OpenAI-style `image_url` parts,
  so vision-capable models (e.g. Qwen2.5-VL, LLaVA) can see them. Attachments render as
  thumbnails/chips in the chat, survive reloads and re-sends, and big images are
  downscaled client-side to keep prompt payloads small.
- Multimodal gating: the app detects whether the loaded model accepts image input
  (image-processor config or VLM architecture in the model folder) and exposes it via
  the status and load-options APIs. On text-only models image attachments are rejected
  with a clear message, the attach button explains the limitation in its tooltip, and
  the load dialog notes when a model supports image input.
- Composer gating: without a ready model the Send and attach buttons are disabled
  (the textarea stays editable for drafting while a model loads); pasting or dropping
  files with nothing loaded shows the "no model" hint instead of attaching.

## [2.2.1] - 2026-11-13

### Changed

- Interface polish: paddings across the cards, chat header, message list, image panel and
  toast now sit on a consistent 4px scale (18px values became 16px), the buttons inside the
  composer use the nested corner radius (6px inside the 14px composer), the sidebar brand
  and message avatars are semibold instead of bold, and the title-generation button shows a
  pencil icon instead of the generic AI sparkle. No functional changes.

## [2.2.0] - 2026-11-06

### Added

- Chat history backup: the sidebar can export every chat to one JSON file, import a
  previously exported file (same chat IDs are overwritten, everything else is kept)
  and reset the whole history. Handy for backups and moving to another PC. Export asks
  for the destination: Chromium-based browsers and WebView2 use a save-file picker, and
  the packaged windows fall back to a native Save-as dialog (download handling is
  enabled for both WebView2 and the Linux WebKitGTK window).

### Changed

- The model load dialog explains itself better: when no preset is saved the fields
  start with this PC's recommended values (KV cache size, concurrent sequences), the
  detected model kind is shown under Serve mode (LLM / image generation / classic),
  and the KV cache, KV precision and NPU labels and hints are clearer.

### Fixed

- Chat replies no longer break when the user navigates away mid-generation. Moving
  to another chat (or pressing New chat) while a reply was streaming used to discard
  the exchange: the finished reply was written to whichever chat was on screen, and
  the prompt could vanish from disk entirely. The in-flight reply now belongs to the
  chat that started it — it keeps streaming in the background, the session list marks
  it as generating, reopening that chat restores the live output, prompt and reply are
  saved to that chat, and the composer (Send/Stop) reflects the chat that is actually
  generating. Deleting a chat that is streaming stops the reply cleanly.

## [2.1.0] - 2026-11-05

### Added

- Statistics tab: every chat and image-generation run served through the UI proxy is
  recorded locally (`data/stats/runs.jsonl`) — model, device, OVMS runtime, prompt and
  completion tokens, TTFT, generation time, tok/s and failures, with per-model breakdowns
  and a daily chart. Exact token counts come from OVMS usage reporting
  (`stream_options.include_usage`, injected by the proxy); when a server does not report
  usage the record is marked approximate. Nothing is ever sent over the network, and
  recording can be switched off in the tab (`stats_enabled` in `config.json`).
- Multi-GPU: the device picker keeps per-adapter entries (`GPU.1`, `GPU.2`, …) instead of
  collapsing every adapter into a single `GPU`, so each card can be targeted explicitly.

## [2.0.3] - 2026-11-03

### Fixed

- Self-updates no longer leave a mixed old/new installation behind. The update copied the
  new files over the old build but kept a pre-rename executable (`Intel-AI-Studio.exe`) and
  restarted it, so the stale executable loaded the updated `pydantic-core` and refused to
  start (`SystemError: The installed pydantic-core version (...) is incompatible ...`).
  Updates now mirror the bundled `_internal` folder (removing files that older versions left
  behind) and refresh both executable names from the new build before restarting, so a
  shortcut to either name always starts the updated app.

## [2.0.2] - 2026-11-03

### Fixed

- Weekly OVMS builds newer than 2026-09-14 are listed again: upstream switched weekly packages
  to a unified build (Python is now an optional dependency detected at runtime), so the files
  dropped the version and the `_python_on` suffix (`ovms_windows.zip`, `ovms_ubuntu24.tar.gz`).
  The old filename pattern matched nothing and every newer weekly build silently disappeared
  from the version list. Both naming schemes are parsed now, the `latest` entry takes its
  version from `version.txt`, and sha256 sidecars are resolved in both layouts
  (`<file>.sha256` and `ovms_windows.sha256`). Unified asset names are also accepted on the
  stable channel, where the version comes from the release tag.

## [2.0.1] - 2026-10-29

### Fixed

- Installations coming from Intel AI Studio keep receiving updates: a pre-rename
  `update_repo` value in `config.json` is treated as `Asahi-Prv/locarc` instead of being
  used verbatim.
- The old repository name now hosts a compatibility release, so v1.14.x builds that only
  know `Asahi-Prv/i-AI-Studio` can still discover and install LocArc automatically.

## [2.0.0] - 2026-10-29

### Changed

- Renamed the app from **Intel AI Studio** to **LocArc**. The Windows executable is now
  `LocArc.exe`, Linux uses `LocArc`, release assets use the `LocArc-*` names, and the repository
  moved to `Asahi-Prv/locarc`.
- Existing data keeps working: the `data` folder layout is unchanged, the `AI_STUDIO_DATA`
  environment variable remains supported as an alias for `LOCARC_DATA`, and the Linux
  `install.sh` copies data from `~/.local/share/intel-ai-studio` on first install.
- The first LocArc release also ships the legacy `Intel-AI-Studio-*` asset names and app layout
  so builds from before the rename can update themselves once while the old repository name is
  still active.

## [1.14.2] - 2026-10-26

### Fixed

- Model loads no longer hang forever when another application already serves the REST port:
  on Windows a foreign listener that set `SO_REUSEADDR` (OVMS does) does not block `bind()`, so
  the port check passed, a second OVMS started, and the ready probe kept querying the other
  server — the UI stayed on "Loading..." while OVMS logged AVAILABLE. The check now connects to
  the port first and names the other OVMS and its models in the error; the ready probe also
  fails fast with that message when a different server answers on the port (instead of waiting
  for the 300 s timeout).

## [1.14.1] - 2026-10-26

### Fixed

- Automatic chat titles work again: the UI catalog never defined `chat.new_title`, so
  `isDefaultTitle()` compared against `undefined` and always failed — the provisional
  40-character title was never set, titling was never scheduled, and chats kept the
  "新しいチャット"/"New chat" title.

### Changed

- Automatic titling runs as soon as the first reply finishes instead of after 5 seconds of idle,
  and the in-flight title request is cancelled when a new message is sent, so it never competes
  with prompts for OVMS's single inference slot. Chats still on the default title are titled when
  they are opened.

## [1.14.0] - 2026-10-24

### Changed

- UI redesign: the app now uses a monochrome "wireframe" theme on a white background.
  The former blue/green/pink palette is replaced by a single grayscale ramp, and structure
  is expressed with hairline outlines instead of filled panels and shadows. Primary
  actions — and loaded/selected states — are the only solid-black elements; warnings and
  provisional states use dashed borders, and focus rings are dashed outlines.
- The chat composer is now a single outlined rounded box containing the message input, the
  parameter toggle and the send button, in the style of ChatGPT. User messages get a
  solid-black avatar while the assistant keeps an outlined one, so the roles stay
  distinguishable without color.
- Native controls (select dropdowns, checkboxes, scrollbars) render light via
  `color-scheme: light`, matching the new palette.

## [1.13.3] - 2026-10-19

### Fixed

- Model search quality: a plain Hugging Face query is dominated by the far more popular PyTorch
  repos, so the first page rarely contained IR files (0 hits for `qwen3`, `llama 3`, `whisper`).
  Search now uses the `openvino` tag and the official `OpenVINO` org as primary sources (with the
  plain search as a fallback for narrow queries), verifies a matching `.xml`/`.bin` pair, and
  re-ranks by query relevance, official origin, then popularity.

## [1.13.2] - 2026-10-19

### Fixed

- Device detection is cached per runtime but was never refreshed, so an NPU (or GPU) that became
  available after the first probe — for example after installing the Intel NPU driver — stayed
  invisible. Opening the load dialog now re-detects, and a new **Re-detect** button forces a
  refresh.

## [1.13.1] - 2026-10-11

### Fixed

- Linux: installing an OVMS runtime failed with "'…/libopenvino_tokenizers.so' is a link to an
  absolute path". The official packages ship absolute symlinks (Docker `/ovms` layout); they are
  now rewritten to equivalent relative links, while extraction still rejects paths that escape the
  destination.
- Linux: the app opened in the browser instead of a native window. It now uses the distribution's
  Python + WebKitGTK for a real window (install `python3-gi` and `gir1.2-webkit2-4.1`), falling
  back to the browser only when WebKitGTK is missing.

## [1.13.0] - 2026-10-11

### Added

- Linux support: releases now include a portable `Intel-AI-Studio-linux-x64.tar.gz` (Ubuntu 24.04)
  with a per-user `install.sh`/`uninstall.sh` and an application-menu entry.
- One-click self-update now works on Linux via a detached POSIX `sh` helper, in addition to the
  Windows PowerShell helper.

### Changed

- CI runs the test suite on Windows and Linux; the *Build apps* workflow builds, smoke-tests and
  publishes both platforms with a combined `SHA256SUMS.txt`.
- Free-RAM detection for the load-option recommendation works on Linux (`os.sysconf`).
- Docs: Linux install/build/update instructions; release notes cover both platforms.

## [1.12.2] - 2026-10-10

### Fixed

- Model search: double-clicking Download no longer starts duplicate downloads. Buttons are
  greyed out (“Downloaded” / “Downloading…”) for models already in the library or with a
  download in flight, and the API rejects parallel downloads of the same repo and repos that
  are already in the library (HTTP 409).

## [1.12.1] - 2026-10-10

### Changed

- The NPU / channel-wise advice moved from the download flow to the load dialog: selecting NPU
  shows a CW tip, or a specific warning when the model is detected as non-CW quantized (from its
  name and saved origin). The download-time confirmation and the per-result warning line were
  removed; search results keep the INT4/CW badges and the card note is softer.

### Added

- `GET /api/model/load_options` now returns the detected quantization (`quant`, `cw`).

## [1.12.0] - 2026-10-10

### Added

- Model search detects the weight quantization (INT4 / INT8 / NF4) and channel-wise (CW)
  builds from the Hugging Face repo name and tags; results show badges (e.g. `INT4` `CW`).
- Non-CW quantized models get an “NPU recommends channel-wise (CW)” hint, and on machines
  with an NPU the download asks for confirmation first. The search card explains the
  `-int4-cw-ov` naming convention.
- Devices are fetched at startup so device-aware hints work before the load dialog opens.

## [1.11.0] - 2026-10-10

### Added

- Chat message actions (appear on hover): copy any message, regenerate the last answer, and edit
  a sent prompt to run it again — editing drops the later messages, a simple form of branching.
  A confirmation warns that the previous branch is not kept.

### Changed

- The confirmation dialog only uses the red “delete” styling when no custom confirm label is set.

## [1.10.1] - 2026-10-10

### Changed

- Tokenizer conversion now shows its progress inside the load dialog (spinner + status text)
  instead of in the task panel behind the overlay; the task only appears in the panel when the
  dialog is closed.

## [1.10.0] - 2026-10-10

### Added

- One-click tokenizer IR conversion for image-generation models that lack
  `openvino_tokenizer.xml` (many community repos, e.g. Z-Image). The load dialog warns and offers
  the conversion; the first run installs `openvino` / `openvino-tokenizers` / `transformers` into
  the selected OVMS runtime's Python (network, a few hundred MB, once per runtime) and the app
  stays small.
- Image-generation guidance: the load dialog marks `image_generation` models and explains the
  image panel, which now has an empty-state hint.

## [1.9.1] - 2026-10-10

### Fixed

- Image generation works through the UI again: OVMS gzip-compresses large JSON replies (the
  base64 image), and the proxy forwarded the raw compressed bytes without the encoding header,
  so the UI saw unparsable data and showed a garbled error. The proxy now asks OVMS for identity
  encoding and forwards the decoded body.
- Settings is back to a single-column layout: the masonry columns could move the tall log card
  out of view in WebView2.

## [1.9.0] - 2026-10-10

### Added

- Model search no longer requires the `openvino` tag and accepts a pasted repo id (`org/name`),
  so official models like `OpenVINO/stable-diffusion-v1-5-int8-ov` (which is not tagged) are
  found.

### Fixed

- Image-generation errors are shown as readable text (JSON error messages are unwrapped)
  instead of `Unexpected token ... is not valid JSON` when a response is not JSON.
- Chat title generation retries with a larger token budget, so thinking models that ignore the
  thinking-off hint still produce a title.

### Changed

- The "Generate title" button moved to the chat header (the parameters panel starts collapsed).
- Settings uses a masonry-style two-column layout, removing the empty gaps left behind after the
  WebUI cards were removed.

## [1.8.1] - 2026-10-10

### Fixed

- Leftover OVMS processes from a force-killed older build are now cleaned up at startup (only
  when their owning manager is gone), so they can no longer hold the REST/gRPC ports and make
  model loads fail.
- Starting a model now reports "<port> is already in use" instead of a raw OVMS exit, so port
  conflicts (for example from a stale process) are obvious.

## [1.8.0] - 2026-10-09

### Changed

- Removed the remaining WebUI-era features now that the app is desktop-only:
  the management-UI login/session/logout, the quit-app API and card (close the window instead),
  and the remote-access UI card. The management UI has always been bound to `127.0.0.1`; remote
  model-API access is still available through OVMS with the API key.

### Fixed

- OVMS is no longer left running when the app exits or restarts: it is stopped explicitly on
  window close and before an update, and a Windows job object kills it even if the manager
  crashes or is force-killed (so its RAM/VRAM is released).
- Image-generation models without a converted tokenizer (`openvino_tokenizer.xml`) now show a
  warning in the load dialog instead of failing silently at generation time.

## [1.7.0] - 2026-10-08

### Added

- Tokens-per-second profiling: live tokens/sec, elapsed time, and token count under each reply,
  both while streaming and when a chat is re-opened.
- Reasoning ("think") blocks are stored with the chat and shown collapsed in history (click to
  expand); they no longer disappear when you revisit a chat.
- Copy button for the OVMS log in Settings (with a WebView2-safe clipboard fallback).
- "Generate title" button in the parameters panel; automatic titling retries without the
  thinking-off hint if a model rejects it.
- Spinner while a model is loading and while the prompt is being evaluated; the image-generation
  button also shows a spinner.

### Changed

- The send button is now an icon (paper plane).
- When OVMS exits during loading, the failure message now includes the last log line, so the
  cause is visible without opening the log tab.

## [1.6.0] - 2026-10-08

### Changed

- Simpler, calmer UI: flatter surfaces (no card/item borders), softer buttons, accent-tinted
  active chat, and model/mode/device details moved into the status-badge tooltip.
- The generation-parameters panel now starts collapsed (the choice is remembered), giving the
  chat more room.
- Chat bubbles no longer repeat a "You/AI" label above every message.
- Typography refresh: Segoe UI Variable / system-ui stack with a Yu Gothic UI fallback, Cascadia
  Mono for code and logs, and a slightly roomier line height.

## [1.5.0] - 2026-10-08

### Changed

- The app now always runs in the native desktop window (WebView2). The browser-based UI mode has
  been removed: both the portable zip and the installer launch the same desktop app, and a
  self-update restarts the desktop window instead of opening a browser tab.
- Installer shortcuts, release notes, and the README no longer mention `--desktop` or a browser UI.

### Removed

- The sidebar "Quit app" shortcut. Closing the window quits the app, and the Settings card still
  has an explicit quit button.

## [1.4.2] - 2026-10-08

### Fixed

- Starting a model no longer opens a command-prompt window. OVMS and the update helper are
  launched with `CREATE_NO_WINDOW`, so console-less windowed/desktop builds no longer get a
  console window per child process.
- Device detection actually works now. OVMS's bundled Python ships no OpenVINO bindings, so the
  previous probe always came back empty (the device list silently fell back to CPU/GPU). The app
  now queries the runtime's `openvino_c.dll` directly, in-process, and only offers the devices the
  machine really reports (NPU appears when present).

## [1.4.1] - 2026-10-08

### Fixed

- Self-update actually applies on Windows now: the updater script was launched with
  `DETACHED_PROCESS`, which stopped PowerShell from running once the app exited. It now uses
  `CREATE_NO_WINDOW`. Builds up to v1.4.0 need one manual update to get this fix.

### Changed

- Desktop (installed) builds hide the browser-only "Quit app" shortcut and use
  window-appropriate wording for the shutdown/update overlays.

## [1.4.0] - 2026-10-08

### Changed

- Configuration and app state are cached by file timestamp, so API calls no longer re-read
  `config.json` on every request (including the auth middleware).
- The load dialog opens immediately: it shows the last known devices and fills in the real
  OpenVINO device list asynchronously, so the first probe no longer blocks it.
- Downloads and installs show up in the task panel immediately instead of after the next poll.
- Deleting models and chats updates the list optimistically and rolls back on failure
  (removing multi-GB model folders no longer freezes the list).
- Refreshed UI: design tokens, animated overlays/toasts/task panel, custom scrollbars,
  focus-visible rings, hover/active feedback, SVG icons, and a responsive two-column Settings
  layout.

## [1.3.0] - 2026-10-06

### Changed

- Smoother UI: the status and task panels only re-render when something actually changed, task
  rows are updated in place (progress bars animate instead of resetting every poll), and polling
  pauses while the tab is hidden.
- Streaming chat repaints on animation frames, auto-scrolls only while you are near the bottom,
  and streams very long answers as plain text before rendering Markdown at the end.
- Auto-generated chat titles now wait for 8 seconds of idle time (and abort after 20 seconds), so
  they no longer occupy the model while you type your next message.
- The model dropdown is only rebuilt when the model list actually changes.

### Added

- JavaScript syntax checks and Markdown renderer tests (QuickJS) in the test suite.

## [1.2.0] - 2026-10-06

### Added

- Native desktop mode: `--desktop` opens the UI in a WebView2 window instead of the browser.
- Windows installer (`Intel-AI-Studio-Setup-x64.exe`, Inno Setup): per-user install with Start
  Menu and optional desktop shortcuts. The portable zip remains available.
- The NPU device option is now only offered when the installed runtime reports an NPU.
- Releases now ship the installer alongside the portable zip, and checksums cover both.

### Fixed

- Self-update no longer hangs when Windows reuses the old process id: the updater waits for the
  executable lock to be released instead of polling a PID.

## [1.1.1] - 2026-10-05

### Changed

- Documented the self-update flow in the README (English/Japanese).

## [1.1.0] - 2026-10-05

### Added

- Self-update for packaged builds: a startup check (at most once a day) plus a one-click update
  that downloads the new release, verifies its SHA-256, replaces the app and restarts it while
  keeping the `data` folder. Source runs show a `git pull` hint instead.
- Update notification: a red dot on the Settings tab and an Updates card in Settings.
- Escape-first ZIP extraction helper shared by runtime installs and updates.

## [1.0.3] - 2026-10-05

### Added

- Markdown rendering for model responses (headings, lists, tables, code blocks, links, emphasis).
- Automatic chat titles: the loaded model suggests a short title after the first exchange.
- Cancellable downloads and runtime installs (cancel button in the task panel).
- Paged OpenVINO IR model search with infinite scrolling and a "Load more" fallback.

### Changed

- The **New Chat** button no longer creates an empty chat immediately; the chat is created when
  the first prompt is sent.
- Enter sends a chat message and Shift+Enter inserts a newline (IME-safe while converting).

## [1.0.2] - 2026-10-05

### Added

- Show the application version in **Settings → Info**.
- Curated release notes generated from conventional commits, with SHA-256 checksums attached
  to each release (`SHA256SUMS.txt`).
- `.github/release.yml` so GitHub's built-in release-note generator groups PRs by label.

### Changed

- Release builds take their version from the git tag (`app/version.py` is rewritten in CI).

## [1.0.1] - 2026-10-05

### Fixed

- Packaged executable: bundled OVMS runtimes now start correctly. OVMS ships an embeddable
  Python whose search paths live in `pythonXY._pth` (stdlib under `python\pythonXY`); those
  entries are now mirrored through `PYTHONPATH`, fixing
  `ModuleNotFoundError: No module named 'encodings'`.
- The configured gRPC port is now applied on OVMS builds that renamed `--grpc_port` to `--port`
  (previously the flag was silently dropped and gRPC stayed disabled).

## [1.0] - 2026-10-05

### Added

- Initial public release.
- OVMS runtime installer: stable (GitHub releases) and weekly builds, `python_on` packages only,
  SHA-256 verification when available.
- Model downloads from Hugging Face (public and gated) and direct URLs (zip/tar auto-extract).
- OpenVINO IR-only model search on Hugging Face (`.xml` + `.bin` pair required), with optional
  downloads that skip non-IR weights.
- Model load/unload with device selection (CPU/GPU/NPU/AUTO), serve-mode auto-detection, and
  LLM load options (KV cache size/precision, context length, prefix caching, ...).
- Streaming chat (thinking content, per-chat generation parameters, persisted history) and
  image generation.
- English / Japanese UI with a runtime language switch.
- Optional management-UI login (PBKDF2, session cookie, rate limiting) and OVMS API key,
  local-first defaults.
- One-click Windows build (PyInstaller spec) with CI lint/tests, executable smoke test, and
  automatic GitHub releases.

[Unreleased]: https://github.com/Asahi-Prv/locarc/compare/v26.12.1...HEAD
[2.0.1]: https://github.com/Asahi-Prv/locarc/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/Asahi-Prv/locarc/compare/v1.14.2...v2.0.0
[1.12.2]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.12.1...v1.12.2
[1.12.1]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.12.0...v1.12.1
[1.12.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.11.0...v1.12.0
[1.11.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.10.1...v1.11.0
[1.10.1]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.10.0...v1.10.1
[1.10.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.9.1...v1.10.0
[1.9.1]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.9.0...v1.9.1
[1.9.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.8.1...v1.9.0
[1.8.1]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.8.0...v1.8.1
[1.8.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.7.0...v1.8.0
[1.7.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.4.2...v1.5.0
[1.4.2]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.4.1...v1.4.2
[1.4.1]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.4.0...v1.4.1
[1.4.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.0.3...v1.1.0
[1.0.3]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/Asahi-Prv/i-AI-Studio/compare/v1.0...v1.0.1
[1.0]: https://github.com/Asahi-Prv/i-AI-Studio/releases/tag/v1.0
