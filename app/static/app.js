"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));

const DEFAULT_PARAMS = { temperature: 0.7, top_p: 0.95, top_k: 40, max_tokens: 4096,
                         repetition_penalty: 1.0, system_prompt: "", suppress_thinking: false,
                         template_kwargs: "" };

const state = {
  cfg: {},
  versions: [],
  versionsChannel: null,   // channel the version list was fetched for (null = never)
  installed: [],
  models: [],
  status: {},
  tasks: [],
  chats: [],        // session meta list
  chat: null,       // current chat object {id,title,messages,params,...}
  hfSearch: [],     // Hugging Face search results (OpenVINO IR only)
  hfSearchNext: null,
  hfSearchQuery: "",
  devices: [],        // last known device list for the selected runtime
  update: null,       // last update-check result
  _updateTaskId: null,
  sending: false,
  abort: null,      // AbortController while streaming
  stream: null,     // in-flight reply: {chatId, chat, el, abort}; survives view/chat switches
  pendingFiles: [], // composer attachments not sent yet: {kind, name, mime, size, data}
  stickBottom: true,        // chat autoscroll follows new output while true
  _statusSig: "",           // last rendered server status (skip DOM work when unchanged)
  _modelSelectSig: "",
  _taskEls: new Map(),      // task id -> cached DOM refs
  _titleAbort: null,        // AbortController while a title is being generated
  _tokenizerTask: null,     // running tokenizer conversion {id, model}
  _ldQuant: null,           // quant/cw of the model in the load dialog {quant, cw}
  _ldStep: 1,               // load dialog wizard step (1 = basics, 2 = LLM tuning)
  _hfStarting: new Set(),   // repos whose download POST is in flight
  _pendSig: "",             // last rendered set of pending download repos
};

// ------------------------------------------------------------ helpers

async function api(path, opts = {}) {
  const headers = { "Accept-Language": LANG, ...(opts.headers || {}) };
  const o = { ...opts, headers };
  if (o.body !== undefined && typeof o.body !== "string") {
    headers["Content-Type"] = "application/json";
    o.body = JSON.stringify(o.body);
  }
  const r = await fetch(path, o);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { msg = (await r.json()).detail || msg; } catch { /* ignore */ }
    throw new Error(msg);
  }
  return r.json();
}

// ------------------------------------------------------------ language switch

const langBtn = $("#btnLang");
if (langBtn) {
  langBtn.textContent = LANG === "ja" ? "English" : "日本語";
  langBtn.addEventListener("click", () => setLang(LANG === "ja" ? "en" : "ja"));
}

// ------------------------------------------------------------ theme switch

const THEME_ORDER = ["system", "light", "dark"];
const darkQuery = matchMedia("(prefers-color-scheme: dark)");
const themeBtn = $("#btnTheme");
let themeMode = localStorage.getItem("theme");
if (!THEME_ORDER.includes(themeMode)) themeMode = "system";

const THEME_ICON = {
  system: '<path fill-rule="evenodd" d="M2 4h20v12H2V4zm2 2v8h16V6H4z"/><path d="M8 18h8v2H8z"/>',
  light: '<path d="M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM11 1h2v4h-2zm0 18h2v4h-2zM1 11h4v2H1zm18 0h4v2h-4z"/>',
  dark: '<path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z"/>',
};

function applyTheme(mode) {
  themeMode = mode;
  const dark = mode === "dark" || (mode === "system" && darkQuery.matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  if (themeBtn) {
    themeBtn.querySelector("svg").innerHTML = THEME_ICON[mode];
    $("#themeLabel").textContent = t(`nav.theme_${mode}`);
  }
}

if (themeBtn) {
  themeBtn.addEventListener("click", () => {
    const next = THEME_ORDER[(THEME_ORDER.indexOf(themeMode) + 1) % THEME_ORDER.length];
    localStorage.setItem("theme", next);
    applyTheme(next);
  });
  darkQuery.addEventListener("change", () => {
    if (themeMode === "system") applyTheme("system");  // follow OS theme live
  });
  applyTheme(themeMode);
}

// ------------------------------------------------------------ modal dialog

function confirmDlg(message, okLabel) {
  return new Promise(resolve => {
    const ov = $("#modalOverlay");
    $("#modalMsg").textContent = message;
    $("#modalOk").textContent = okLabel || t("common.delete");
    $("#modalOk").classList.toggle("danger", !okLabel);
    ov.classList.remove("hidden");
    const done = v => {
      ov.classList.add("hidden");
      $("#modalOk").onclick = $("#modalCancel").onclick = null;
      resolve(v);
    };
    $("#modalOk").onclick = () => done(true);
    $("#modalCancel").onclick = () => done(false);
  });
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function fmtBytes(n) {
  if (!n || n <= 0) return "0 B";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(n >= 100 || i === 0 ? 0 : 1)} ${u[i]}`;
}

let toastTimer = null;
function toast(msg, isErr = false) {
  const tEl = $("#toast");
  tEl.textContent = msg;
  tEl.className = isErr ? "err" : "";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => tEl.classList.add("hidden"), 4000);
}

function channel() {
  return (document.querySelector('input[name="channel"]:checked') || {}).value || "stable";
}

// ------------------------------------------------------------ paint scheduling

let _rafId = 0;
let _rafFn = null;
function scheduleFrame(fn) {
  _rafFn = fn;  // coalesce multiple updates into one frame
  if (_rafId) return;
  _rafId = requestAnimationFrame(() => {
    _rafId = 0;
    const pending = _rafFn;
    _rafFn = null;
    if (pending) pending();
  });
}

function chatNearBottom(log) {
  return (log.scrollHeight - log.scrollTop - log.clientHeight) < 120;
}

$("#chatLog").addEventListener("scroll", () => {
  state.stickBottom = chatNearBottom($("#chatLog"));
}, { passive: true });

// ------------------------------------------------------------ views

$$(".tabbtn").forEach(b => b.addEventListener("click", () => {
  if (!b.dataset.view) return;  // buttons without a view (quit, language) do nothing here
  showView(b.dataset.view);
}));

function showView(v) {
  $$(".tabbtn").forEach(x => x.classList.toggle("active", x.dataset.view === v));
  $$(".view").forEach(x => x.classList.toggle("active", x.id === "view-" + v));
  if (v === "models") loadModels();
  if (v === "stats") loadStats();
  if (v === "settings") {
    loadInstalled(); loadLogs();
    // auto-fetch the version list on first visit / channel switch (cheap to skip
    // when the list for the current channel is already loaded)
    if (!state.versions.length || state.versionsChannel !== channel()) fetchVersions();
  }
}

// ------------------------------------------------------------ config

function secretField(sel, isSet, placeholder) {
  const el = $(sel);
  el.value = "";
  el.dataset.forceClear = "";
  el.placeholder = isSet ? t("settings.secret_set_placeholder") : placeholder;
}

async function loadConfig() {
  state.cfg = await api("/api/config");
  $("#cfgBind").value = state.cfg.bind_address || "127.0.0.1";
  secretField("#cfgToken", state.cfg.hf_token_set, t("settings.hf_token_placeholder"));
  secretField("#cfgOvmsKey", state.cfg.ovms_api_key_set, "API_KEY");
  $("#cfgRest").value = state.cfg.rest_port || 8000;
  $("#cfgGrpc").value = state.cfg.grpc_port || 9000;
  $("#cfgExtra").value = state.cfg.extra_args || "";
  $("#cfgKeepRuntimes").value = state.cfg.keep_runtimes ?? 3;
  $("#cfgVersion").textContent = state.cfg.app_version || "-";
  $("#updCurrent").textContent = state.cfg.app_version || "-";
  $("#chkUpdateCheck").checked = state.cfg.update_check_enabled !== false;
  $("#chkStatsEnabled").checked = state.cfg.stats_enabled !== false;
  $("#cfgGraphCache").checked = state.cfg.graph_cache !== false;
  $("#cfgDataDir").textContent = state.cfg.data_dir || "-";
  $("#cfgModelsDir").textContent = state.cfg.models_dir || "-";
  // carried-over Intel AI Studio installs (pre-rename exe/folder) get a reinstall notice
  $("#legacyBanner").classList.toggle("hidden", !state.cfg.legacy_install);
}

$("#btnLegacyDismiss").addEventListener("click", () => {
  $("#legacyBanner").classList.add("hidden");
});

$("#btnClearToken").addEventListener("click", () => {
  $("#cfgToken").value = ""; $("#cfgToken").dataset.forceClear = "1";
  toast(t("settings.hf_cleared"));
});
$("#btnClearOvmsKey").addEventListener("click", () => {
  $("#cfgOvmsKey").value = ""; $("#cfgOvmsKey").dataset.forceClear = "1";
  toast(t("settings.key_cleared"));
});

$("#btnCfgSave").addEventListener("click", async () => {
  const body = {
    bind_address: $("#cfgBind").value.trim() || "127.0.0.1",
    rest_port: Number($("#cfgRest").value) || 8000,
    grpc_port: Number($("#cfgGrpc").value) || 9000,
    extra_args: $("#cfgExtra").value,
    graph_cache: $("#cfgGraphCache").checked,
  };
  const keepRt = parseInt($("#cfgKeepRuntimes").value, 10);
  body.keep_runtimes = Number.isFinite(keepRt) ? Math.max(0, Math.min(50, keepRt)) : 3;
  // secrets: send only when changed (or explicitly cleared)
  const tok = $("#cfgToken"), key = $("#cfgOvmsKey");
  if (tok.value.trim() || tok.dataset.forceClear) body.hf_token = tok.value.trim();
  if (key.value.trim() || key.dataset.forceClear) body.ovms_api_key = key.value.trim();
  try {
    state.cfg = await api("/api/config", { method: "POST", body });
    $("#cfgSaved").textContent = t("settings.saved");
    setTimeout(() => { $("#cfgSaved").textContent = ""; }, 3000);
    loadConfig();
  } catch (e) { toast(e.message, true); }
});

// ------------------------------------------------------------ self-update

async function loadUpdate(force = false) {
  const status = $("#updStatus");
  $("#btnUpdateCheck").disabled = true;
  status.textContent = t("settings.update_checking");
  try {
    state.update = await api(`/api/update/check?force=${force ? 1 : 0}`);
    renderUpdate();
  } catch (e) {
    state.update = null;
    status.textContent = t("settings.update_failed", { msg: e.message });
  } finally {
    $("#btnUpdateCheck").disabled = false;
  }
}

function renderUpdate() {
  const info = state.update;
  if (!info) return;
  $("#updCurrent").textContent = info.current || "-";
  const dot = $("#settingsDot");
  const runBtn = $("#btnUpdateRun");
  const link = $("#updReleaseLink");
  const status = $("#updStatus");
  const sourceNote = info.frozen ? "" : ` / ${t("settings.update_source_note")}`;
  // system-package installs (e.g. the .deb) cannot replace themselves -> point
  // at a manual download instead of showing a button that would fail
  const managedNote = info.frozen && !info.self_update ? ` / ${t("settings.update_managed_note")}` : "";
  if (info.available) {
    status.textContent = t("settings.update_available", { v: info.latest }) + sourceNote + managedNote;
    runBtn.textContent = t("settings.update_btn", { v: info.latest });
    runBtn.classList.toggle("hidden", !info.self_update);
    if (info.html_url) link.href = info.html_url;
    link.classList.toggle("hidden", !info.html_url);
    dot.classList.remove("hidden");
    if (sessionStorage.getItem("upd-toast") !== info.latest) {
      sessionStorage.setItem("upd-toast", info.latest);
      toast(t("settings.update_toast", { v: info.latest }));
    }
  } else {
    status.textContent = t("settings.update_latest") + sourceNote + managedNote;
    runBtn.classList.add("hidden");
    link.classList.add("hidden");
    dot.classList.add("hidden");
  }
}

$("#btnUpdateCheck").addEventListener("click", () => loadUpdate(true));

$("#chkUpdateCheck").addEventListener("change", async () => {
  try {
    state.cfg = await api("/api/config", { method: "POST", body: {
      update_check_enabled: $("#chkUpdateCheck").checked,
    }});
  } catch (e) { toast(e.message, true); }
});

$("#btnUpdateRun").addEventListener("click", async () => {
  const info = state.update;
  if (!info || !info.available || !info.self_update) return;
  const label = t("settings.update_btn", { v: info.latest });
  if (!(await confirmDlg(t("settings.update_confirm", { v: info.latest }), label))) return;
  try {
    const r = await api("/api/update/run", { method: "POST", body: { tag: info.tag } });
    state._updateTaskId = r.task_id;
    $("#btnUpdateRun").disabled = true;
    toast(t("settings.update_running"));
    loadTasks();
  } catch (e) { toast(e.message, true); }
});

function showUpdateRestartOverlay() {
  if ($("#updateOverlay")) return;
  const note = document.createElement("div");
  note.id = "updateOverlay";
  note.className = "fullscreen-note";
  note.textContent = t("settings.update_restarting");
  document.body.appendChild(note);
}

// ------------------------------------------------------------ OVMS runtime (settings)

const VERSIONS_MAX = 10;

async function fetchVersions() {
  const ch = channel();
  const sel = $("#selVersion");
  sel.innerHTML = `<option value="">${esc(t("settings.version_fetching"))}</option>`;
  state.versionsChannel = ch;
  try {
    const all = await api(`/api/ovms/versions?channel=${ch}`);
    state.versions = all.slice(0, VERSIONS_MAX);
    if (!all.length) {
      sel.innerHTML = `<option value="">${esc(t("settings.version_not_found"))}</option>`;
      return;
    }
    renderVersionOptions();
    $("#installHint").textContent = t("settings.versions_shown",
      { shown: state.versions.length, total: all.length });
  } catch (e) {
    sel.innerHTML = `<option value="">${esc(t("settings.version_fetch_failed"))}</option>`;
    if (state.versionsChannel === ch) $("#installHint").textContent = e.message;
  }
}

// versions already on disk and intact (installing them again is refused)
function installedHealthy() {
  return new Set(state.installed.filter(r => r.exe_ok && r.channel === state.versionsChannel)
    .map(r => r.version));
}

function renderVersionOptions() {
  if (!state.versions.length) return;
  const inst = installedHealthy();
  $("#selVersion").innerHTML = state.versions.map((v, i) => {
    const date = (v.published_at || "").slice(0, 10);
    const have = inst.has(v.label);
    return `<option value="${i}"${have ? " disabled" : ""}>${esc(v.label)} — ${fmtBytes(v.size)}${date ? " — " + date : ""}${have ? " — " + t("settings.installed_tag") : ""}</option>`;
  }).join("");
}

$("#btnVersions").addEventListener("click", fetchVersions);
$$('input[name="channel"]').forEach(r => r.addEventListener("change", fetchVersions));

$("#btnInstall").addEventListener("click", async () => {
  const v = state.versions[Number($("#selVersion").value)];
  if (!v) { toast(t("settings.choose_version"), true); return; }
  if (installedHealthy().has(v.label)) { toast(t("settings.already_installed"), true); return; }
  try {
    await api("/api/ovms/install", { method: "POST", body: v });
    toast(t("settings.install_started", { label: v.label }));
    loadTasks();
  } catch (e) { toast(e.message, true); }
});

// recommended path for beginners: always the latest stable build
$("#btnInstallRecommended").addEventListener("click", async () => {
  const b = $("#btnInstallRecommended");
  b.disabled = true;
  try {
    const r = await api("/api/ovms/install_latest", { method: "POST", body: { channel: "stable" } });
    toast(t("settings.install_started_tasks", { label: r.label }));
    loadTasks();
  } catch (e) { toast(e.message, true); }
  b.disabled = false;
});

async function loadInstalled() {
  state.installed = await api("/api/ovms/installed");
  // auto-select the newest usable runtime when nothing valid is selected
  const ok = state.installed.filter(r => r.exe_ok);
  const selValid = ok.some(r => r.id === state.cfg.selected_runtime);
  if (!selValid && ok.length) {
    try {
      state.cfg = await api("/api/ovms/select", { method: "POST", body: { id: ok[0].id } });
      toast(t("settings.runtime_auto", { label: ok[0].label }));
    } catch { /* ignore */ }
  }
  const badge = $("#runtimeStatus");
  if (ok.length) {
    badge.textContent = state.cfg.selected_runtime
      ? `${t("status.selected")}: ${state.cfg.selected_runtime}` : t("status.none_selected");
    badge.className = state.cfg.selected_runtime ? "badge on" : "badge starting";
  } else {
    badge.textContent = t("status.not_installed");
    badge.className = "badge off";
  }
  renderSetup();
  const el = $("#installedList");
  if (!state.installed.length) {
    el.innerHTML = `<span class="muted">${esc(t("settings.installed_none"))}</span>`;
    $("#runtimeTotal").textContent = "";
    return;
  }
  $("#runtimeTotal").textContent = t("settings.total_size",
    { size: fmtBytes(state.installed.reduce((a, r) => a + (r.size || 0), 0)) });
  const sel = state.cfg.selected_runtime;
  el.innerHTML = state.installed.map(r => {
    const broken = (r.missing || []).length > 0;
    return `
    <div class="item">
      <div class="top">
        <label>
          <input type="radio" name="runtime" value="${esc(r.id)}" ${r.id === sel ? "checked" : ""} ${r.exe_ok ? "" : "disabled"}>
          <span class="name">${esc(r.label)}</span>
        </label>
        <span class="tag">${esc(r.channel)}</span>
        ${r.size ? `<span class="tag">${esc(fmtBytes(r.size))}</span>` : ""}
        ${r.id === sel ? `<span class="tag selected">${esc(t("status.selected"))}</span>` : ""}
        ${broken ? `<span class="tag unknown" title="${esc(r.missing.join(", "))}">${esc(t("settings.broken_short"))}</span>`
                 : (r.exe_ok ? "" : `<span class="tag unknown">${esc(t("status.no_exe"))}</span>`)}
        <span class="actions">
          <button class="btn small danger" data-del-runtime="${esc(r.id)}">${esc(t("common.delete"))}</button>
        </span>
      </div>
      <div class="sub">${esc(r.id)}${broken ? ` — ${esc(t("settings.runtime_broken", { files: r.missing.join(", ") }))}` : ""}</div>
    </div>`;
  }).join("");
  $$('input[name="runtime"]', el).forEach(radio => radio.addEventListener("change", async () => {
    try {
      state.cfg = await api("/api/ovms/select", { method: "POST", body: { id: radio.value } });
      loadInstalled();
      toast(t("settings.runtime_selected", { id: radio.value }));
    } catch (e) { toast(e.message, true); }
  }));
  $$("[data-del-runtime]", el).forEach(b => b.addEventListener("click", async () => {
    if (!(await confirmDlg(t("settings.confirm_delete_runtime", { id: b.dataset.delRuntime })))) return;
    try { await api(`/api/ovms/runtime/${encodeURIComponent(b.dataset.delRuntime)}`, { method: "DELETE" }); loadInstalled(); }
    catch (e) { toast(e.message, true); }
  }));
  renderVersionOptions();  // refresh the "installed" markers in the version dropdown
}

// pick up runtimes installed or replaced outside the app without a restart
$("#btnRefreshRuntimes").addEventListener("click", () => loadInstalled());
window.addEventListener("focus", () => {
  if ($("#view-settings")?.classList.contains("active")) loadInstalled();
});

// ------------------------------------------------------------ models

const KIND_LABEL = {
  text_generation: ["models.kind_llm", "llm"],
  image_generation: ["models.kind_image", "gen"],
  embeddings: ["models.kind_embeddings", "gen"],
  rerank: ["models.kind_rerank", "gen"],
  text2speech: ["models.kind_tts", "gen"],
  speech2text: ["models.kind_stt", "gen"],
  classic: ["models.kind_classic", "classic"],
  unknown: ["models.kind_unknown", "unknown"],
};
const MODE_ENDPOINT = {
  embeddings: "POST /v3/embeddings",
  rerank: "POST /v3/rerank",
  text2speech: "POST /v3/audio/speech",
  speech2text: "POST /v3/audio/transcriptions",
};

function kindLabel(m) {
  const entry = KIND_LABEL[m.kind] || KIND_LABEL.unknown;
  return [t(entry[0]), entry[1]];
}

async function loadModels() {
  state.models = await api("/api/models");
  renderModelSelect();
  renderSetup();
  renderModelsList();
}

function renderModelsList() {
  const el = $("#modelsList");
  if (!state.models.length) {
    el.innerHTML = `<span class="muted">${esc(t("common.none"))}</span>`;
    return;
  }
  el.innerHTML = state.models.map(m => {
    const [lbl, cls] = kindLabel(m);
    const origin = m.origin ? `<div class="sub">${esc(m.source)}: ${esc(m.origin)}</div>` : "";
    return `
    <div class="item">
      <div class="top">
        <span class="name">${esc(m.name)}</span>
        <span class="tag ${cls}">${esc(lbl)}</span>
        <span class="sub">${fmtBytes(m.size)} / ${esc(t("common.files", { n: m.files }))}</span>
        <span class="actions">
          <button class="btn small" data-use="${esc(m.name)}">${esc(t("common.load"))}</button>
          <button class="btn small danger" data-del="${esc(m.name)}">${esc(t("common.delete"))}</button>
        </span>
      </div>
      ${origin}
    </div>`;
  }).join("");
  $$("[data-use]", el).forEach(b => b.addEventListener("click", () => openLoadDialog(b.dataset.use)));
  $$("[data-del]", el).forEach(b => b.addEventListener("click", async () => {
    if (!(await confirmDlg(t("models.confirm_delete", { name: b.dataset.del })))) return;
    deleteModel(b.dataset.del);
  }));
}

// Optimistic: huge model folders can take a while to delete server-side.
async function deleteModel(name) {
  const idx = state.models.findIndex(m => m.name === name);
  if (idx < 0) return;
  const [removed] = state.models.splice(idx, 1);
  renderModelsList();
  renderModelSelect();
  renderSetup();
  try {
    await api(`/api/models/${encodeURIComponent(name)}`, { method: "DELETE" });
  } catch (e) {
    state.models.splice(idx, 0, removed);
    renderModelsList();
    renderModelSelect();
    renderSetup();
    toast(e.message, true);
  }
  loadModels().catch(() => {});
}

function renderModelSelect() {
  const sel = $("#selModel");
  const loaded = state.status.running ? state.status.model : null;
  const cur = loaded || state.cfg.selected_model || sel.value;
  const sig = state.models.map(m => `${m.name}:${m.kind}:${m.size}`).join("|") + `||${cur}`;
  if (sig === state._modelSelectSig) return;  // rebuilding the select on every poll is janky
  state._modelSelectSig = sig;
  if (!state.models.length) {
    sel.innerHTML = `<option value="">${esc(t("chat.no_models"))}</option>`;
    return;
  }
  sel.innerHTML = state.models.map(m => {
    const [lbl] = kindLabel(m);
    return `<option value="${esc(m.name)}" ${m.name === cur ? "selected" : ""}>${esc(m.name)}  [${esc(lbl)}] ${fmtBytes(m.size)}</option>`;
  }).join("");
}

$("#btnModelsReload").addEventListener("click", () => loadModels().catch(e => toast(e.message, true)));

$("#btnHF").addEventListener("click", async () => {
  const repo = $("#hfRepo").value.trim();
  if (!repo) { toast(t("models.enter_repo"), true); return; }
  try {
    await api("/api/models/download_hf", { method: "POST", body: {
      repo_id: repo,
      revision: $("#hfRev").value.trim() || null,
      allow_patterns: $("#hfAllow").value.trim() || null,
    }});
    toast(t("models.download_started", { id: repo }));
    loadTasks();
  } catch (e) { toast(e.message, true); }
});

$("#btnURL").addEventListener("click", async () => {
  const url = $("#urlInput").value.trim();
  if (!url) { toast(t("models.enter_url"), true); return; }
  try {
    await api("/api/models/download_url", { method: "POST", body: {
      url, name: $("#urlName").value.trim() || null, extract: $("#urlExtract").checked,
    }});
    toast(t("models.download_started", { id: url.slice(0, 60) }));
    loadTasks();
  } catch (e) { toast(e.message, true); }
});

// ------------------------------------------------------------ model search (OpenVINO IR only)

function fmtCount(n) {
  return Number(n || 0).toLocaleString();
}

const SEARCH_PAGE_SIZE = 20;

// Repo ids already in the local library (from the saved HF origin).
function downloadedRepoIds() {
  const out = new Set();
  for (const m of state.models) {
    const origin = String(m.origin || "");
    if (m.source === "huggingface" && origin) out.add(origin.split("@")[0]);
  }
  return out;
}

// Repos with a download in flight: an unconfirmed POST or a running task.
function pendingDownloadRepos() {
  const out = new Set(state._hfStarting);
  for (const task of state.tasks) {
    if (task.kind === "model" && task.status === "running" && task.repo) out.add(task.repo);
  }
  return out;
}

function searchItemHtml(m, doneSet, pendSet) {
  const quant = String(m.quant || "").toUpperCase();
  const pending = pendSet.has(m.repo_id);
  const done = !pending && doneSet.has(m.repo_id);
  const dlButton = (pending || done)
    ? `<button class="btn small" disabled>${esc(t(pending ? "search.downloading" : "search.downloaded"))}</button>`
    : `<button class="btn small primary" data-dl-repo="${esc(m.repo_id)}">${esc(t("models.download"))}</button>`;
  return `
    <div class="item">
      <div class="top">
        <span class="name">${esc(m.repo_id)}</span>
        <span class="tag llm">${esc(t("search.ir_badge"))}</span>
        ${quant ? `<span class="tag">${esc(quant)}</span>` : ""}
        ${m.cw ? `<span class="tag cw">CW</span>` : ""}
        ${m.pipeline_tag ? `<span class="tag">${esc(m.pipeline_tag)}</span>` : ""}
        ${m.gated ? `<span class="tag unknown">${esc(t("search.gated"))}</span>` : ""}
        <span class="actions">
          <a class="btn small" href="https://huggingface.co/${esc(encodeURI(m.repo_id))}" target="_blank" rel="noopener noreferrer">${esc(t("search.open_hf"))}</a>
          ${dlButton}
        </span>
      </div>
      <div class="sub">${esc(t("search.stats", {
        downloads: fmtCount(m.downloads), likes: fmtCount(m.likes),
        files: fmtCount(m.files), date: (m.last_modified || "").slice(0, 10),
      }))}</div>
    </div>`;
}

async function searchModels() {
  const q = $("#hfSearchQuery").value.trim();
  const el = $("#hfSearchResults");
  if (!q) { toast(t("search.enter_query"), true); return; }
  const btn = $("#btnHfSearch");
  btn.disabled = true;
  el.innerHTML = `<span class="muted">${esc(t("search.searching"))}</span>`;
  state.hfSearch = [];
  state.hfSearchNext = null;
  state.hfSearchQuery = q;
  $("#btnHfSearchMore").classList.add("hidden");
  try {
    const r = await api(`/api/models/search?q=${encodeURIComponent(q)}`
      + `&sort=${encodeURIComponent($("#hfSearchSort").value)}&limit=${SEARCH_PAGE_SIZE}`);
    state.hfSearch = r.results || [];
    state.hfSearchNext = r.next || null;
    renderSearchResults();
  } catch (e) {
    el.innerHTML = `<span class="muted">${esc(t("search.failed", { msg: e.message }))}</span>`;
    toast(e.message, true);
  } finally {
    btn.disabled = false;
  }
}

async function loadMoreSearch() {
  if (!state.hfSearchNext || $("#btnHfSearchMore").disabled) return;
  const btn = $("#btnHfSearchMore");
  btn.disabled = true;
  btn.textContent = t("search.loading_more");
  try {
    const r = await api(`/api/models/search?q=${encodeURIComponent(state.hfSearchQuery)}`
      + `&sort=${encodeURIComponent($("#hfSearchSort").value)}&limit=${SEARCH_PAGE_SIZE}`
      + `&cursor=${encodeURIComponent(state.hfSearchNext)}`);
    const seen = new Set(state.hfSearch.map(m => m.repo_id));
    state.hfSearch = state.hfSearch.concat((r.results || []).filter(m => !seen.has(m.repo_id)));
    state.hfSearchNext = r.next || null;
    renderSearchResults();
  } catch (e) {
    toast(t("search.next_page_failed", { msg: e.message }), true);
  } finally {
    btn.disabled = false;
    btn.textContent = t("search.load_more");
  }
}

function renderSearchResults() {
  const el = $("#hfSearchResults");
  const items = state.hfSearch || [];
  const moreBtn = $("#btnHfSearchMore");
  if (!items.length) {
    el.innerHTML = `<span class="muted">${esc(t("search.none"))}</span>`;
    moreBtn.classList.add("hidden");
    return;
  }
  const scrollTop = el.scrollTop;
  const doneSet = downloadedRepoIds();
  const pendSet = pendingDownloadRepos();
  state._pendSig = [...pendSet].sort().join("|");
  el.innerHTML = `<div class="muted small">${esc(t("search.results", { n: items.length }))}</div>`
    + items.map(m => searchItemHtml(m, doneSet, pendSet)).join("");
  el.scrollTop = scrollTop;
  $$("[data-dl-repo]", el).forEach(b => b.addEventListener("click", () => downloadSearchResult(b.dataset.dlRepo)));
  moreBtn.classList.toggle("hidden", !state.hfSearchNext);
}

async function downloadSearchResult(repo) {
  if (state._hfStarting.has(repo)) return;
  state._hfStarting.add(repo);
  renderSearchResults();  // grey the button out until the POST settles
  try {
    await api("/api/models/download_hf", { method: "POST", body: {
      repo_id: repo, ir_only: $("#hfIrOnly").checked,
    }});
    toast(t("models.download_started", { id: repo }));
    await loadTasks();  // the running task now keeps the button disabled
  } catch (e) {
    toast(e.message, true);
  } finally {
    state._hfStarting.delete(repo);
    renderSearchResults();
  }
}

$("#btnHfSearch").addEventListener("click", searchModels);
$("#btnHfSearchMore").addEventListener("click", loadMoreSearch);
$("#hfSearchQuery").addEventListener("keydown", e => {
  if (e.key === "Enter") { e.preventDefault(); searchModels(); }
});
// infinite scroll inside the result pane (the button stays as a fallback)
$("#hfSearchResults").addEventListener("scroll", () => {
  const el = $("#hfSearchResults");
  if (!state.hfSearchNext) return;
  if (el.scrollTop + el.clientHeight >= el.scrollHeight - 40) loadMoreSearch();
});

// ------------------------------------------------------------ setup guide

function renderSetup() {
  const okRuntimes = state.installed.filter(r => r.exe_ok);
  const hasRuntime = okRuntimes.length > 0 && okRuntimes.some(r => r.id === state.cfg.selected_runtime);
  const hasModels = state.models.length > 0;
  const need = !hasRuntime || !hasModels;
  $("#setupCard").classList.toggle("hidden", !need);
  if (!need) return;
  const rt = $("#stRuntime");
  rt.className = "step " + (hasRuntime ? "ok" : "ng");
  rt.textContent = hasRuntime
    ? t("setup.runtime_ok", { label: (okRuntimes.find(r => r.id === state.cfg.selected_runtime) || {}).label || "" })
    : t("setup.runtime_missing");
  const mo = $("#stModel");
  mo.className = "step " + (hasModels ? "ok" : "ng");
  mo.textContent = hasModels
    ? t("setup.models_count", { n: state.models.length }) : t("setup.models_missing");
  $("#btnQuickInstall").classList.toggle("hidden", hasRuntime);
  $("#btnGoSettings").classList.toggle("hidden", hasRuntime);
  $("#btnGoModels").classList.toggle("hidden", hasModels);
}

$("#btnQuickInstall").addEventListener("click", async () => {
  const b = $("#btnQuickInstall");
  b.disabled = true;
  try {
    const r = await api("/api/ovms/install_latest", { method: "POST", body: { channel: "stable" } });
    toast(t("settings.install_started_tasks", { label: r.label }));
    loadTasks();
  } catch (e) { toast(e.message, true); }
  b.disabled = false;
});
$("#btnGoSettings").addEventListener("click", () => showView("settings"));
$("#btnGoModels").addEventListener("click", () => showView("models"));

// ------------------------------------------------------------ model load / unload

const LOAD_FIELDS = ["max_prompt_len", "cache_size", "max_num_seqs", "max_num_batched_tokens"];
const LOAD_INPUTS = { max_prompt_len: "#ldMaxLen", cache_size: "#ldCache", max_num_seqs: "#ldSeqs", max_num_batched_tokens: "#ldMBT" };

function refreshLlmOptionVisibility() {
  // max_prompt_len is NPU-only (CPU/GPU plugins reject it)
  const npu = $("#ldDevice").value === "NPU";
  $("#ldMaxLenFld").classList.toggle("hidden", !npu);
  // The NPU prefers channel-wise quantized weights; show the tip on NPU.
  const q = state._ldQuant || {};
  const nonCw = npu && !!q.quant && !q.cw;
  const hint = $("#ldNpuHint");
  hint.classList.toggle("hidden", !npu);
  hint.classList.toggle("warnline", nonCw);
  if (npu) {
    hint.textContent = nonCw
      ? t("load.npu_cw_warn", { precision: String(q.quant).toUpperCase() })
      : t("load.npu_cw_tip");
  }
  renderLdChrome();
}

// Load dialog wizard: step 1 = basics, step 2 = LLM tuning (LLM/auto modes only).
function ldHasAdvanced() {
  const m = $("#ldMode").value;
  return m === "text_generation" || m === "auto";
}

function renderLdChrome() {
  const adv = ldHasAdvanced();
  if (!adv && state._ldStep !== 1) state._ldStep = 1;  // mode without LLM options
  const s = state._ldStep;
  $("#ldStep1").classList.toggle("hidden", s !== 1);
  $("#ldStep2").classList.toggle("hidden", !(adv && s === 2));
  $("#ldBack").classList.toggle("hidden", s === 1);
  $("#ldNext").classList.toggle("hidden", !(adv && s === 1));
  $("#ldOk").classList.toggle("hidden", adv && s === 1);
  const st = $("#ldSteps");
  st.classList.toggle("hidden", !adv);
  if (adv) st.innerHTML =
    `<span class="${s === 1 ? "on" : ""}">${esc(t("load.step_basic"))}</span>`
    + `<span class="arr">→</span>`
    + `<span class="${s === 2 ? "on" : ""}">${esc(t("load.step_advanced"))}</span>`;
}

$("#ldNext")?.addEventListener("click", () => { state._ldStep = 2; renderLdChrome(); });
$("#ldBack")?.addEventListener("click", () => { state._ldStep = 1; renderLdChrome(); });
$("#ldMode").addEventListener("change", refreshLlmOptionVisibility);
$("#ldDevice").addEventListener("change", refreshLlmOptionVisibility);

function fillDeviceOptions(devices, preferred) {
  const sel = $("#ldDevice");
  sel.innerHTML = ["AUTO", ...devices]
    .map(d => `<option value="${esc(d)}">${esc(d)}</option>`).join("");
  const wanted = String(preferred || "").toUpperCase();
  sel.value = (wanted === "AUTO" || devices.includes(wanted)) ? wanted : "AUTO";
}

// Force a re-detect: cached lists go stale when a GPU/NPU driver is installed later.
$("#btnRefreshDevices")?.addEventListener("click", async () => {
  const btn = $("#btnRefreshDevices");
  btn.disabled = true;
  try {
    const r = await api("/api/ovms/devices?refresh=1");
    if (Array.isArray(r.devices) && r.devices.length) {
      state.devices = r.devices;
      fillDeviceOptions(r.devices, $("#ldDevice").value);
      refreshLlmOptionVisibility();
      toast(t("load.devices_refreshed", { list: r.devices.join(", ") }));
    } else {
      toast(t("load.devices_failed"), true);
    }
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
  }
});

// Keeps state.devices warm (fallback list for the load dialog, NPU detection).
async function refreshDevices() {
  try {
    const r = await api("/api/ovms/devices");
    if (Array.isArray(r.devices) && r.devices.length) state.devices = r.devices;
  } catch { /* keep the last known list */ }
}

function applyLoadWarnings(opts) {
  const warnText = (opts.warnings || []).includes("tokenizer_missing")
    ? t("load.warn_tokenizer") : "";
  $("#ldWarnings").textContent = warnText;
  $("#ldWarnRow").classList.toggle("hidden", !warnText);
  $("#ldImageHint").classList.toggle("hidden", opts.kind !== "image_generation");
  // Say what the model was detected as, so "Auto detect" is not a black box.
  const hint = $("#ldKindHint");
  const kindKey = opts.kind && opts.kind !== "unknown" ? `load.kind.${opts.kind}` : "";
  hint.classList.toggle("hidden", !kindKey);
  if (kindKey) hint.textContent = t(kindKey)
    + (opts.kind === "text_generation" && opts.multimodal ? " " + t("load.kind.multimodal") : "")
    + (opts.kind === "text_generation" && (opts.template_vars || []).length
       ? " " + t("load.kind.template_vars", { names: opts.template_vars.join(", ") }) : "");
  state._ldQuant = { quant: opts.quant || "", cw: !!opts.cw };
  refreshLlmOptionVisibility();
}

$("#btnConvertTokenizer")?.addEventListener("click", async () => {
  const model = $("#loadOverlay").dataset.model;
  if (!model) return;
  if (state._tokenizerTask) { toast(t("load.convert_started")); return; }
  const btn = $("#btnConvertTokenizer");
  btn.disabled = true;
  try {
    const r = await api(`/api/models/${encodeURIComponent(model)}/convert_tokenizer`, { method: "POST" });
    state._tokenizerTask = { id: r.task_id, model };
    $("#ldConvertStatus").classList.remove("hidden");
    $("#ldConvertMsg").textContent = t("load.convert_running");
    toast(t("load.convert_started"));
    loadTasks();
  } catch (e) {
    btn.disabled = false;
    toast(e.message, true);
  }
});

async function openLoadDialog(name) {
  const model = (name || $("#selModel").value || "").trim();
  if (!model) { toast(t("chat.select_model"), true); return; }
  let opts = {};
  try { opts = await api(`/api/model/load_options?model=${encodeURIComponent(model)}`); } catch { /* use defaults */ }
  $("#loadModelName").textContent = model;
  // Show cached / last-known devices immediately; the real probe result is filled in below.
  const devices = (Array.isArray(opts.devices) && opts.devices.length) ? opts.devices
    : (Array.isArray(state.devices) && state.devices.length ? state.devices : ["CPU", "GPU"]);
  fillDeviceOptions(devices, opts.device);
  $("#ldMode").value = opts.mode || "auto";
  for (const k of LOAD_FIELDS) $(LOAD_INPUTS[k]).value = opts[k] ?? "";
  $("#ldCachePrec").value = opts.kv_cache_precision || "";
  $("#ldPrefix").checked = opts.enable_prefix_caching !== false;  // default true
  state._ldStep = 1;  // always start the wizard on the basics step
  applyLoadWarnings(opts);
  const tok = state._tokenizerTask;
  const busy = !!(tok && tok.model === model);
  $("#btnConvertTokenizer").disabled = busy;
  $("#ldConvertStatus").classList.toggle("hidden", !busy);
  if (busy) $("#ldConvertMsg").textContent = t("load.convert_running");
  refreshLlmOptionVisibility();
  $("#loadOverlay").dataset.model = model;
  $("#loadOverlay").classList.remove("hidden");
  $("#ldRecommendInfo").textContent = "";
  // First open for this model (no saved preset): start from this PC's values.
  const hasPreset = LOAD_FIELDS.some(k => opts[k] != null) || !!opts.kv_cache_precision;
  if (!hasPreset) applyRecommendation(model, true);
  // Never block the dialog on the OpenVINO device probe. Force a re-detect so a
  // driver installed after the first probe (e.g. the Intel NPU driver) shows up.
  api("/api/ovms/devices?refresh=1").then(r => {
    if (!Array.isArray(r.devices) || !r.devices.length) return;
    state.devices = r.devices;
    const overlay = $("#loadOverlay");
    if (overlay.classList.contains("hidden") || overlay.dataset.model !== model) return;
    fillDeviceOptions(r.devices, $("#ldDevice").value);
    refreshLlmOptionVisibility();
  }).catch(() => { /* keep the fallback list */ });
}

$("#ldCancel").addEventListener("click", () => $("#loadOverlay").classList.add("hidden"));

// Heuristic preset from model size + free RAM. Also runs when the dialog opens
// without a saved preset, so the fields start with sensible values.
async function applyRecommendation(model, quiet = false) {
  if (!model) return false;
  try {
    const r = await api(`/api/model/recommend?model=${encodeURIComponent(model)}`);
    const overlay = $("#loadOverlay");
    if (overlay.classList.contains("hidden") || overlay.dataset.model !== model) return false;
    $("#ldCache").value = r.cache_size;
    $("#ldSeqs").value = r.max_num_seqs;
    $("#ldCachePrec").value = r.kv_cache_precision || "";
    $("#ldRecommendInfo").textContent = t("load.recommend_info", {
      size: r.model_size_gb, ram: r.free_ram_gb, cache: r.cache_size, seqs: r.max_num_seqs,
      u8: r.kv_cache_precision ? t("load.recommend_u8") : "",
    });
    return true;
  } catch (e) {
    if (!quiet) toast(e.message, true);
    return false;
  }
}

$("#ldRecommend").addEventListener("click", () => {
  const model = $("#loadOverlay").dataset.model;
  if (model) applyRecommendation(model);
});

$("#ldOk").addEventListener("click", async () => {
  const model = $("#loadOverlay").dataset.model;
  const body = { model, device: $("#ldDevice").value, mode: $("#ldMode").value };
  for (const k of LOAD_FIELDS) {
    const v = $(LOAD_INPUTS[k]).value;
    if (v !== "") body[k] = Number(v);
  }
  if ($("#ldCachePrec").value) body.kv_cache_precision = $("#ldCachePrec").value;
  if (!$("#ldPrefix").checked) body.enable_prefix_caching = false;
  $("#ldOk").disabled = true;
  try {
    const info = await api("/api/model/load", { method: "POST", body });
    $("#loadOverlay").classList.add("hidden");
    state.cfg.selected_model = model;
    showView("chat");
    toast(t("load.started", { model, mode: info.mode, device: info.device }));
  } catch (e) {
    toast(e.message, true);
  } finally {
    $("#ldOk").disabled = false;
  }
  loadStatus();
});

$("#btnLoad").addEventListener("click", () => openLoadDialog());
$("#btnUnload").addEventListener("click", async () => {
  try { await api("/api/model/unload", { method: "POST" }); toast(t("chat.unloaded_toast")); }
  catch (e) { toast(e.message, true); }
  loadStatus();
});

async function loadStatus() {
  let st;
  try { st = await api("/api/server/status"); } catch { return; }
  const sig = JSON.stringify([st.running, st.ready, st.load_state, st.load_error, st.model,
                              st.mode, st.device, st.pid, st.exit_code, st.started_at,
                              st.multimodal, st.template_vars]);
  if (sig === state._statusSig) return;  // nothing changed -> no DOM work
  state._statusSig = sig;
  state.status = st;
  renderTemplateFields();
  const badge = $("#loadBadge");
  if (st.load_state === "failed") {
    badge.textContent = t("status.failed");
    badge.className = "badge fail";
    if (state._failToastFor !== st.started_at) {
      state._failToastFor = st.started_at;
      toast(t("load.failed_toast", { error: st.load_error || t("load.failed_detail") }), true);
    }
  } else if (st.running && st.ready) {
    badge.textContent = t("status.loaded");
    badge.className = "badge on";
  } else if (st.running) {
    badge.textContent = t("status.loading");
    badge.className = "badge starting";
  } else {
    badge.textContent = t("status.not_loaded");
    badge.className = "badge off";
  }
  $("#btnLoad").classList.toggle("hidden", !!st.running);
  $("#btnUnload").classList.toggle("hidden", !st.running);
  $("#selModel").disabled = !!st.running;
  // details (model/mode/device/PID) live in the badge tooltip to keep the header simple
  badge.title = st.running
    ? `${st.model} / ${st.mode} / ${st.device} / PID ${st.pid}${st.ready ? "" : t("chat.starting")}`
    : "";
  renderModelSelect();
  renderPlayNote();
  renderModeUI();
  // notify when OVMS terminated unexpectedly (exit code surfaced by backend)
  if (!st.running && st.exit_code != null) {
    if (state._exitSeen === undefined) {
      state._exitSeen = st.exit_code;  // don't nag about old crashes on first load
    } else if (state._exitSeen !== st.exit_code) {
      state._exitSeen = st.exit_code;
      if (st.exit_code !== 0 && st.exit_code !== null) {
        toast(t("status.ovms_exited_toast", { code: st.exit_code }), true);
        if ($("#tab-logs")) loadLogs();
      }
    }
  }
}

function renderPlayNote() {
  const st = state.status;
  const note = $("#playNote");
  if (st.load_state === "failed") {
    note.textContent = t("chat.load_failed_note", { error: st.load_error || "?" });
  } else if (st.running && st.ready) {
    note.textContent = st.mode === "classic" ? t("chat.classic_note") : "";
  } else if (st.running) {
    note.textContent = t("chat.loading_note");
  } else {
    note.textContent = t("chat.idle_note");
  }
}

// chat vs image-generation vs API-only, based on loaded mode
function renderModeUI() {
  const st = state.status;
  const loaded = st.running && st.ready;
  const mode = loaded ? st.mode : null;
  const isChat = !loaded || mode === "text_generation";
  const isImage = mode === "image_generation";
  $("#chatLog").classList.toggle("hidden", !!loaded && !isChat);
  $("#composerWrap").classList.toggle("hidden", !!loaded && !isChat);
  $("#paramsSide")?.classList.toggle("hidden", !!loaded && !isChat);
  $("#btnParams")?.classList.toggle("hidden", !!loaded && !isChat);
  // attach button explains what the loaded model can take (text always; images: VLM only)
  const btnAttach = $("#btnAttach");
  if (btnAttach) {
    btnAttach.dataset.i18nTitle = imagesAllowed() ? "chat.attach_title" : "chat.attach_text_only_title";
    btnAttach.title = t(btnAttach.dataset.i18nTitle);
  }
  syncComposer();
  $("#imagePanel").classList.toggle("hidden", !isImage);
  if (loaded && !isChat && !isImage) {
    const ep = MODE_ENDPOINT[mode] || t("chat.endpoint_classic");
    $("#chatLog").classList.remove("hidden");
    $("#chatLog").innerHTML = `<div class="chatcol"><div class="empty-hint">
      <h1>${esc(st.model || "")}</h1>
      <p>${esc(t("chat.mode_unsupported", { mode }))}</p>
      <p>${esc(t("chat.api_endpoint", { endpoint: ep }))}</p>
    </div></div>`;
  } else if (isChat && (!state.chat || !state.chat.messages.length)) {
    renderChat();
  }
}

// ------------------------------------------------------------ image generation

$("#btnGenImg").addEventListener("click", async () => {
  const st = state.status;
  if (!st.running || !st.ready) { toast(t("chat.no_model"), true); return; }
  const prompt = $("#imgPrompt").value.trim();
  if (!prompt) { toast(t("image.enter_prompt"), true); return; }
  const btn = $("#btnGenImg");
  btn.disabled = true; btn.textContent = t("image.generating"); btn.classList.add("busy");
  const t0 = Date.now();
  try {
    const resp = await fetch("/proxy/v3/images/generations", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept-Language": LANG },
      body: JSON.stringify({ model: st.model, prompt, size: $("#imgSize").value, n: 1 }),
    });
    // Never JSON.parse blindly: OVMS (or a proxy) can answer with plain text/HTML.
    const raw = await resp.text();
    let j = null;
    try { j = JSON.parse(raw); } catch { j = null; }
    if (!resp.ok || j === null) {
      const detail = j && j.error ? j.error : (raw || `HTTP ${resp.status}`);
      throw new Error(String(detail).slice(0, 500));
    }
    const item = (j.data || [])[0] || {};
    const src = item.b64_json ? `data:image/png;base64,${item.b64_json}` : item.url;
    if (!src) throw new Error(t("image.no_data"));
    const wrap = document.createElement("div");
    const el = document.createElement("img");
    el.src = src;
    wrap.appendChild(el);
    const cap = document.createElement("div");
    cap.className = "gen-note";
    cap.textContent = t("image.caption", { sec: ((Date.now() - t0) / 1000).toFixed(1), prompt });
    wrap.appendChild(cap);
    const out = $("#imgOut");
    $("#imgHint")?.remove();  // first real result replaces the empty-state hint
    out.insertBefore(wrap, out.firstChild);
  } catch (e) {
    toast(t("image.error", { msg: e.message }), true);
  } finally {
    btn.disabled = false; btn.textContent = t("image.generate"); btn.classList.remove("busy");
  }
});
$("#imgPrompt").addEventListener("keydown", e => {
  if (e.key === "Enter") { e.preventDefault(); $("#btnGenImg").click(); }
});

// ------------------------------------------------------------ usage statistics

const fmtInt = n => Number(n || 0).toLocaleString();

function fmtMs(ms) {
  if (ms == null) return "–";
  return ms >= 1000 ? (ms / 1000).toFixed(2) + " s" : Math.round(ms) + " ms";
}

function fmtTps(v) {
  return v == null ? "–" : Number(v).toFixed(1);
}

function statsWhen(ts) {
  const d = new Date(Number(ts) * 1000);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay ? `${hh}:${mm}` : `${d.getMonth() + 1}/${d.getDate()} ${hh}:${mm}`;
}

function statCard(labelKey, value, sub) {
  return `<div class="stat-card"><div class="v">${esc(value)}</div>
    <div class="k">${esc(t(labelKey))}${sub ? ` · ${esc(sub)}` : ""}</div></div>`;
}

function statsChart(series) {
  const n = series.length;
  if (!n) return "";
  const max = Math.max(1, ...series.map(d => Number(d.tokens_out || 0)));
  const W = Math.max(320, n * 6), H = 90, bw = (W - 4) / n;
  const bars = series.map((d, i) => {
    const h = Math.max(0, Math.round((Number(d.tokens_out || 0) / max) * (H - 20)));
    const tip = `${d.date} · ${fmtInt(d.tokens_out)} tok · ${fmtInt(d.runs)} runs` +
                (d.avg_tps != null ? ` · ${fmtTps(d.avg_tps)} tok/s` : "");
    return `<rect class="bar" x="${(2 + i * bw).toFixed(1)}" y="${H - 16 - h}"
      width="${Math.max(1, bw - 1.5).toFixed(1)}" height="${h}"><title>${esc(tip)}</title></rect>`;
  }).join("");
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${bars}</svg>`;
}

function statsTable(headKeys, rows) {
  const head = headKeys.map(([key, num]) =>
    `<th${num ? ' class="num"' : ""}>${esc(t(key))}</th>`).join("");
  return `<table class="stats-table"><thead><tr>${head}</tr></thead><tbody>${rows.join("")}</tbody></table>`;
}

function statsStatusBadge(r) {
  if (r.ok) return `<span class="badge on">${esc(t("stats.status_ok"))}</span>`;
  if (r.cancelled) return `<span class="badge">${esc(t("stats.status_cancelled"))}</span>`;
  return `<span class="badge fail">${esc(t("stats.status_failed"))}</span>`;
}

function renderStats(s) {
  const tot = s.totals || {};
  const rate = tot.runs ? Math.round((tot.ok / tot.runs) * 100) : null;
  $("#statsCards").innerHTML =
    statCard("stats.runs", fmtInt(tot.runs)) +
    statCard("stats.success", rate == null ? "–" : rate + " %") +
    statCard("stats.tokens_out", fmtInt(tot.tokens_out)) +
    statCard("stats.avg_tps", fmtTps(tot.avg_tps), t("stats.tok_s")) +
    statCard("stats.avg_ttft", fmtMs(tot.avg_ttft_ms));

  const hasData = Number(tot.runs) > 0;
  $("#statsChartNote").classList.toggle("hidden", !hasData);
  $("#statsChart").innerHTML = hasData ? statsChart(s.series || []) : "";

  const models = s.models || [];
  $("#statsModels").innerHTML = models.length
    ? statsTable([["stats.col_model"], ["stats.col_device"], ["stats.col_runs", 1],
                  ["stats.col_tps", 1], ["stats.col_ttft", 1], ["stats.col_tokens", 1]],
        models.map(m => `<tr>
          <td class="model" title="${esc(m.model)}">${esc(m.model)}</td>
          <td>${m.device ? `<span class="badge">${esc(m.device)}</span>` : "–"}</td>
          <td class="num">${fmtInt(m.runs)}${m.ok !== m.runs ? ` <span class="muted">(${fmtInt(m.ok)})</span>` : ""}</td>
          <td class="num">${fmtTps(m.avg_tps)}</td>
          <td class="num">${fmtMs(m.avg_ttft_ms)}</td>
          <td class="num">${fmtInt(m.tokens_out)}</td></tr>`))
    : `<p class="muted small">${esc(t("stats.no_data"))}</p>`;

  const recent = s.recent || [];
  $("#statsRecent").innerHTML = recent.length
    ? statsTable([["stats.col_time"], ["stats.col_model"], ["stats.col_device"], ["stats.col_tokens", 1],
                  ["stats.col_tps", 1], ["stats.col_ttft", 1], ["stats.col_status"]],
        recent.map(r => `<tr>
          <td>${esc(statsWhen(r.ts))}</td>
          <td class="model" title="${esc(r.model || "")}">${esc(r.model || "–")}</td>
          <td>${r.device ? `<span class="badge">${esc(r.device)}</span>` : "–"}</td>
          <td class="num">${r.completion_tokens == null ? "–" : (r.tokens_approx ? "~" : "") + fmtInt(r.completion_tokens)}</td>
          <td class="num">${fmtTps(r.tps)}</td>
          <td class="num">${fmtMs(r.ttft_ms)}</td>
          <td>${statsStatusBadge(r)}</td></tr>`))
    : `<p class="muted small">${esc(t("stats.no_data"))}</p>`;
}

async function loadStats() {
  const days = Number($("#selStatsDays").value) || 30;
  try {
    renderStats(await api(`/api/stats/summary?days=${days}`));
  } catch (e) { toast(e.message, true); }
}

$("#btnStatsReload").addEventListener("click", loadStats);
$("#selStatsDays").addEventListener("change", loadStats);
$("#chkStatsEnabled").addEventListener("change", async () => {
  try {
    await api("/api/config", { method: "POST", body: { stats_enabled: $("#chkStatsEnabled").checked } });
    toast(t("stats.saved"));
  } catch (e) { toast(e.message, true); loadConfig(); }
});
$("#btnStatsClear").addEventListener("click", async () => {
  if (!await confirmDlg(t("stats.clear_confirm"), t("common.clear"))) return;
  try {
    await api("/api/stats", { method: "DELETE" });
    toast(t("stats.cleared"));
    loadStats();
  } catch (e) { toast(e.message, true); }
});

async function loadLogs() {
  try {
    const r = await api("/api/server/logs?tail=300");
    const el = $("#logs");
    el.textContent = r.lines.join("\n");
    el.scrollTop = el.scrollHeight;
  } catch { /* ignore */ }
}
$("#btnLogsReload").addEventListener("click", loadLogs);

async function copyText(text, okMessage) {
  let copied = false;
  try {
    await navigator.clipboard.writeText(text);
    copied = true;
  } catch { /* fall back to execCommand (WebView2 may deny the async API) */ }
  if (!copied) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { copied = document.execCommand("copy"); } catch { copied = false; }
    ta.remove();
  }
  toast(copied ? okMessage : t("chat.copy_failed"), !copied);
}

async function copyLogs() {
  const text = ($("#logs").textContent || "").trim();
  if (!text) { toast(t("settings.logs_empty"), true); return; }
  await copyText(text, t("settings.logs_copied"));
}
$("#btnLogsCopy")?.addEventListener("click", copyLogs);

// ------------------------------------------------------------ tasks panel

const _doneHandled = new Set();

function createTaskEl(task) {
  const el = document.createElement("div");
  el.className = "task " + task.status;
  el.innerHTML = `
    <div class="t-row">
      <span class="t-title"></span>
      <span class="t-msg"></span>
      <button class="btn small hidden" data-cancel>${esc(t("task.cancel"))}</button>
    </div>
    <div class="progress"><div style="width:0%"></div></div>`;
  const refs = {
    el,
    title: el.querySelector(".t-title"),
    msg: el.querySelector(".t-msg"),
    bar: el.querySelector(".progress"),
    fill: el.querySelector(".progress > div"),
    cancel: el.querySelector("[data-cancel]"),
  };
  refs.cancel.addEventListener("click", async () => {
    refs.cancel.disabled = true;
    try { await api(`/api/tasks/${task.id}/cancel`, { method: "POST" }); }
    catch (e) { toast(e.message, true); }
    loadTasks();
  });
  return refs;
}

function updateTaskEl(refs, task) {
  const pct = task.progress == null ? null : Math.round(task.progress * 100);
  const indeterminate = pct == null && task.status === "running";
  const cls = "task " + task.status;
  if (refs.el.className !== cls) refs.el.className = cls;
  if (refs.title.textContent !== task.title) refs.title.textContent = task.title;
  const bytesText = task.total_bytes ? ` ${fmtBytes(task.downloaded_bytes)} / ${fmtBytes(task.total_bytes)}` : "";
  const msg = task.status === "error"
    ? t("task.error", { msg: task.error })
    : task.message + (task.status === "done" ? "" : bytesText);
  if (refs.msg.textContent !== msg) refs.msg.textContent = msg;
  const barClass = indeterminate ? "progress indeterminate" : "progress";
  if (refs.bar.className !== barClass) refs.bar.className = barClass;
  const width = indeterminate ? "30%" : (pct == null ? "0%" : pct + "%");
  if (refs.fill.style.width !== width) refs.fill.style.width = width;  // animates via CSS transition
  refs.cancel.classList.toggle("hidden", task.status !== "running");
  refs.cancel.disabled = false;
}

async function loadTasks() {
  try { state.tasks = await api("/api/tasks"); } catch { return; }
  // keep the search list in sync with download progress (disable/enable buttons)
  const pendSig = [...pendingDownloadRepos()].sort().join("|");
  if (pendSig !== state._pendSig && (state.hfSearch || []).length) renderSearchResults();
  const now = Date.now() / 1000;
  const dialogOpen = !$("#loadOverlay").classList.contains("hidden");
  const tokId = state._tokenizerTask ? state._tokenizerTask.id : null;
  const visible = state.tasks.filter(t2 =>
    (t2.status === "running" || (t2.finished_at && now - t2.finished_at < 15))
    && !(tokId && t2.id === tokId && dialogOpen));  // shown inline in the load dialog
  const panel = $("#taskPanel");
  const list = $("#taskList");
  const seen = new Set();
  for (const task of visible) {
    seen.add(task.id);
    let refs = state._taskEls.get(task.id);
    if (!refs) {
      refs = createTaskEl(task);
      state._taskEls.set(task.id, refs);
      list.appendChild(refs.el);
    }
    updateTaskEl(refs, task);
  }
  for (const [tid, refs] of [...state._taskEls]) {
    if (!seen.has(tid)) { refs.el.remove(); state._taskEls.delete(tid); }
  }
  const order = visible.map(x => x.id).join();
  if (panel.dataset.order !== order) {
    panel.dataset.order = order;
    for (const task of visible) list.appendChild(state._taskEls.get(task.id).el);
  }
  panel.classList.toggle("hidden", !visible.length);
  for (const task of state.tasks) {
    if (task.kind !== "update" || task.id !== state._updateTaskId) continue;
    if (task.status === "done") {
      state._updateTaskId = null;
      showUpdateRestartOverlay();
    } else if (task.status === "error") {
      state._updateTaskId = null;
      $("#btnUpdateRun").disabled = false;
      toast(t("task.error", { msg: task.error }), true);
    }
  }
  // tokenizer conversion: progress and completion live inside the load dialog
  if (state._tokenizerTask) {
    const tok = state._tokenizerTask;
    const task = state.tasks.find(x => x.id === tok.id);
    if (!task) {
      state._tokenizerTask = null;
      $("#ldConvertStatus").classList.add("hidden");
      $("#btnConvertTokenizer").disabled = false;
    } else if (task.status === "running") {
      if (dialogOpen && $("#loadOverlay").dataset.model === tok.model) {
        $("#ldConvertMsg").textContent = task.message || "";
      }
    } else {
      state._tokenizerTask = null;
      $("#ldConvertStatus").classList.add("hidden");
      $("#btnConvertTokenizer").disabled = false;
      if (task.status === "error") toast(t("task.error", { msg: task.error }), true);
      if (task.status === "done") toast(t("load.convert_done"));
      if (dialogOpen && $("#loadOverlay").dataset.model === tok.model) {
        api(`/api/model/load_options?model=${encodeURIComponent(tok.model)}`)
          .then(applyLoadWarnings).catch(() => {});
      }
    }
  }
  let needModels = false, needInstalled = false;
  for (const task of state.tasks) {
    if ((task.status !== "done" && task.status !== "cancelled") || _doneHandled.has(task.id)) continue;
    _doneHandled.add(task.id);
    if (task.kind === "model") needModels = true;
    if (task.kind === "ovms") needInstalled = true;
  }
  if (needModels) {
    loadModels().then(() => {  // grey out buttons for freshly downloaded models
      if ((state.hfSearch || []).length) renderSearchResults();
    });
  }
  if (needInstalled) loadInstalled();
}

// ------------------------------------------------------------ composer attachments
// Text files are inlined into the prompt as fenced blocks; images are kept as
// data URLs and sent as OpenAI-style image_url parts (multimodal models).

const MAX_ATTACHMENTS = 6;        // total files per message
const MAX_IMAGES = 4;             // images per message
const MAX_TEXT_BYTES = 512 * 1024;      // text files are truncated beyond this
const MAX_DATA_CHARS = 8 * 1024 * 1024; // base64 data URL cap per attachment
const IMAGE_LONG_EDGE = 1568;     // larger images are downscaled for the model
const IMAGE_KEEP_BYTES = 4 * 1024 * 1024;

const DOC_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 2h8l6 6v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zm7 1.5V9h5.5L13 3.5z"/></svg>';

const TEXT_EXTS = new Set(("txt md markdown csv tsv log json yaml yml xml html htm css js mjs cjs "
  + "ts tsx jsx py rb php java kt kts c h cc cpp hpp cs go rs swift m mm sql sh bash zsh "
  + "bat cmd ps1 psm1 ini cfg conf toml env diff patch lock gitignore properties").split(" "));
const TEXT_MIMES = new Set(["application/json", "application/xml", "application/yaml",
  "application/x-yaml", "application/javascript", "application/ecmascript",
  "application/x-sh", "application/toml", "application/sql"]);

// Image input needs a VLM. Unknown (old backend cache / not loaded yet) counts
// as allowed; the send-time guard still catches a non-VLM model loaded later.
function imagesAllowed() {
  const st = state.status;
  if (!st.running || !st.ready) return true;
  return st.mode === "text_generation" && st.multimodal !== false;
}

function classifyFile(file) {
  const type = file.type || "";
  if (type.startsWith("image/")) return "image";
  const name = file.name || "";
  const ext = name.includes(".") ? name.split(".").pop().toLowerCase() : "";
  if (TEXT_EXTS.has(ext)) return "text";
  if (type.startsWith("text/") || TEXT_MIMES.has(type)) return "text";
  if (!ext && !type) return "text";  // extension-less files (Makefile, LICENSE...); NUL check guards
  return "binary";
}

function loadImageEl(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("image decode failed"));
    img.src = url;
  });
}

function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(new Error("read failed"));
    r.readAsDataURL(file);
  });
}

// Keep small images as-is; downscale big ones so prompt payloads stay sane.
async function imageToDataUrl(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = await loadImageEl(url);
    const long = Math.max(img.naturalWidth || 0, img.naturalHeight || 0);
    if (long <= IMAGE_LONG_EDGE && file.size <= IMAGE_KEEP_BYTES) {
      return await fileToDataUrl(file);
    }
    const scale = Math.min(1, IMAGE_LONG_EDGE / Math.max(1, long));
    const w = Math.max(1, Math.round((img.naturalWidth || long) * scale));
    const h = Math.max(1, Math.round((img.naturalHeight || long) * scale));
    const cv = document.createElement("canvas");
    cv.width = w;
    cv.height = h;
    cv.getContext("2d").drawImage(img, 0, 0, w, h);
    const type = file.type === "image/png" ? "image/png" : "image/jpeg";
    return cv.toDataURL(type, 0.9);
  } finally {
    URL.revokeObjectURL(url);
  }
}

async function addFiles(list) {
  const files = Array.from(list || []);
  if (!files.length) return;
  if (!state.status.running) {  // idle: nothing to attach to (paste / drop path)
    toast(t("chat.no_model"), true);
    return;
  }
  for (const f of files) {
    if (state.pendingFiles.length >= MAX_ATTACHMENTS) {
      toast(t("chat.attach_too_many", { n: MAX_ATTACHMENTS }), true);
      break;
    }
    const kind = classifyFile(f);
    try {
      if (kind === "image") {
        if (!imagesAllowed()) {
          toast(t("chat.attach_image_blocked"), true);
          continue;
        }
        if (state.pendingFiles.filter(x => x.kind === "image").length >= MAX_IMAGES) {
          toast(t("chat.attach_too_many", { n: MAX_IMAGES }), true);
          break;
        }
        const data = await imageToDataUrl(f);
        if (data.length > MAX_DATA_CHARS) {
          toast(t("chat.attach_too_big", { name: f.name, limit: "6 MB" }), true);
          continue;
        }
        state.pendingFiles.push({ kind: "image", name: f.name,
          mime: f.type || "image/png", size: Math.round(data.length * 0.75), data });
      } else if (kind === "text") {
        let raw = await f.slice(0, MAX_TEXT_BYTES + 1).text();
        if (raw.includes("\u0000")) {  // binary masquerading as text
          toast(t("chat.attach_binary", { name: f.name }), true);
          continue;
        }
        const truncated = raw.length > MAX_TEXT_BYTES;
        if (truncated) raw = raw.slice(0, MAX_TEXT_BYTES);
        const data = truncated ? raw + `\n\u2026 (${t("chat.attach_truncated")})` : raw;
        state.pendingFiles.push({ kind: "text", name: f.name,
          mime: f.type || "text/plain", size: data.length, data });
      } else {
        toast(t("chat.attach_binary", { name: f.name }), true);
      }
    } catch {
      toast(t("chat.attach_read_failed", { name: f.name }), true);
    }
  }
  renderAttachRow();
}

function renderAttachRow() {
  const row = $("#attachRow");
  row.classList.toggle("hidden", !state.pendingFiles.length);
  row.innerHTML = "";
  state.pendingFiles.forEach((a, i) => {
    const chip = document.createElement("span");
    chip.className = "attach-chip";
    if (a.kind === "image") {
      const img = document.createElement("img");
      img.src = a.data;
      img.alt = a.name || "image";
      chip.appendChild(img);
    } else {
      const doc = document.createElement("span");
      doc.className = "doc";
      doc.innerHTML = DOC_SVG;
      chip.appendChild(doc);
    }
    const name = document.createElement("span");
    name.className = "n";
    name.textContent = a.name || "file";
    name.title = `${a.name || ""} · ${fmtBytes(a.size)}`;
    const x = document.createElement("button");
    x.type = "button";
    x.className = "x";
    x.textContent = "×";
    x.title = t("common.delete");
    x.addEventListener("click", () => {
      state.pendingFiles.splice(i, 1);
      renderAttachRow();
    });
    chip.append(name, x);
    row.appendChild(chip);
  });
}

// Stored user message -> OpenAI-compatible API content. Text attachments become
// fenced blocks inside the text; images become image_url content parts.
function messageContentParts(m) {
  const atts = m.attachments || [];
  const images = atts.filter(a => a.kind === "image" && a.data);
  let text = m.content || "";
  for (const a of atts) {
    if (a.kind !== "text") continue;
    const block = `--- file: ${a.name || "file"} ---\n\u0060\u0060\u0060\u0060\n${a.data || ""}\n\u0060\u0060\u0060\u0060`;
    text = text ? `${text}\n\n${block}` : block;
  }
  if (!images.length) return text;
  const parts = [];
  if (text) parts.push({ type: "text", text });
  for (const img of images) parts.push({ type: "image_url", image_url: { url: img.data } });
  return parts;
}

function buildApiMessages(messages, systemPrompt) {
  const out = [];
  if (systemPrompt) out.push({ role: "system", content: systemPrompt });
  for (const m of messages) {
    if (m.role === "user" && (m.attachments || []).length) {
      out.push({ role: "user", content: messageContentParts(m) });
    } else {
      out.push({ role: m.role, content: m.content });
    }
  }
  return out;
}

function attachmentsEl(atts) {
  const wrap = document.createElement("div");
  wrap.className = "attach";
  for (const a of atts) {
    if (a.kind === "image" && a.data) {
      const img = document.createElement("img");
      img.src = a.data;
      img.alt = a.name || "image";
      img.title = a.name || "";
      img.addEventListener("click", () => window.open(a.data, "_blank", "noopener"));
      wrap.appendChild(img);
    } else {
      const chip = document.createElement("span");
      chip.className = "attach-chip";
      const doc = document.createElement("span");
      doc.className = "doc";
      doc.innerHTML = DOC_SVG;
      const name = document.createElement("span");
      name.className = "n";
      name.textContent = a.name || (a.kind === "text" ? "file" : "attachment");
      chip.title = a.kind === "text" ? String(a.data || "").slice(0, 500) : (a.mime || "");
      chip.append(doc, name);
      wrap.appendChild(chip);
    }
  }
  return wrap;
}

$("#btnAttach").addEventListener("click", () => $("#composerFile").click());
$("#composerFile").addEventListener("change", e => {
  addFiles(e.target.files);
  e.target.value = "";  // allow picking the same file again
});
$("#pgInput").addEventListener("paste", e => {
  const files = Array.from((e.clipboardData || {}).files || []);
  if (!files.length) return;
  e.preventDefault();
  addFiles(files);
});
{  // drag & drop onto the composer
  const wrap = $("#composerWrap");
  const box = $("#composer");
  ["dragenter", "dragover"].forEach(ev => wrap.addEventListener(ev, e => {
    e.preventDefault();
    box.classList.add("dropping");
  }));
  ["dragleave", "drop"].forEach(ev => wrap.addEventListener(ev, e => {
    e.preventDefault();
    box.classList.remove("dropping");
  }));
  wrap.addEventListener("drop", e => {
    const files = (e.dataTransfer || {}).files;
    if (files && files.length) addFiles(files);
  });
}

// ------------------------------------------------------------ chats

async function loadChatList(selectId = null) {
  state.chats = await api("/api/chats");
  renderChatList(selectId);
}

function renderChatList(selectId = null) {
  const el = $("#chatSessions");
  if (!state.chats.length) {
    el.innerHTML = `<div class="muted sess-empty">${esc(t("chat.no_sessions"))}</div>`;
    return;
  }
  const cur = selectId || (state.chat && state.chat.id);
  const genId = state.stream && state.stream.chatId;
  el.innerHTML = state.chats.map(c => `
    <div class="sess ${c.id === cur ? "active" : ""} ${c.id === genId ? "gen" : ""}" data-chat="${esc(c.id)}" title="${esc(c.title)}">
      ${c.id === genId ? `<span class="gen" title="${esc(t("chat.generating"))}"></span>` : ""}
      <span class="t">${esc(c.title)}${c.model ? `<span class="m">${esc(c.model)}</span>` : ""}</span>
      <button class="x" data-del-chat="${esc(c.id)}" title="${esc(t("common.delete"))}">×</button>
    </div>`).join("");
  $$("[data-chat]", el).forEach(s => s.addEventListener("click", async e => {
    if (e.target.dataset.delChat) return;
    await openChat(s.dataset.chat);
  }));
  $$("[data-del-chat]", el).forEach(b => b.addEventListener("click", async e => {
    e.stopPropagation();
    if (!(await confirmDlg(t("chat.confirm_delete")))) return;
    deleteChat(b.dataset.delChat);
  }));
}

// Optimistic: the session disappears from the sidebar immediately.
async function deleteChat(id) {
  const idx = state.chats.findIndex(c => c.id === id);
  const removed = idx >= 0 ? state.chats.splice(idx, 1)[0] : null;
  if (state.stream && state.stream.chatId === id) {
    state.stream.chat._deleted = true;  // never resurrect the file when the stream winds down
    if (state.abort) state.abort.abort();
  }
  if (state.chat && state.chat.id === id) { state.chat = null; renderChat(); }
  renderChatList();
  try {
    await api(`/api/chats/${id}`, { method: "DELETE" });
  } catch (err) {
    if (removed) state.chats.splice(idx, 0, removed);
    renderChatList();
    toast(err.message, true);
  }
  loadChatList();
}

async function openChat(id) {
  showView("chat");
  cancelPendingTitle();
  if (state.stream && state.stream.chatId === id) {
    // The streaming object is authoritative for this chat: the file may lag
    // behind, and replaying it would drop the in-flight exchange.
    state.chat = state.stream.chat;
  } else {
    try {
      state.chat = await api(`/api/chats/${id}`);
    } catch (e) { toast(e.message, true); return; }
  }
  applyParamsToUI(state.chat.params || DEFAULT_PARAMS);
  setParamsSaveState("");
  renderChat();
  loadChatList(id);
  maybeAutoTitle(state.chat);  // a chat closed before its title was generated gets one now
}

// ------------------------------------------------------------ history backup

function exportFileName() {
  const d = new Date();
  const p = n => String(n).padStart(2, "0");
  return `locarc-chats-${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}`
    + `-${p(d.getHours())}${p(d.getMinutes())}.json`;
}

// Ask for the destination first when the engine supports the File System Access
// API (Chromium browsers / WebView2); the user picks any folder and file name.
// Returns a writable handle, false when the user cancelled, or null to fall back
// to a regular download (the desktop windows then show their own Save-as dialog).
async function pickExportTarget(name) {
  if (typeof window.showSaveFilePicker !== "function") return null;
  try {
    return await window.showSaveFilePicker({
      suggestedName: name,
      types: [{ description: "JSON", accept: { "application/json": [".json"] } }],
    });
  } catch (e) {
    if (e && e.name === "AbortError") return false;
    return null;  // blocked or unsupported here -> use the download path
  }
}

$("#btnChatsExport").addEventListener("click", async () => {
  if (!state.chats.length) { toast(t("chat.export_empty"), true); return; }
  try {
    const target = await pickExportTarget(exportFileName());
    if (target === false) return;  // cancelled in the save dialog
    const bundle = await api("/api/chats/export");
    const json = JSON.stringify(bundle, null, 1);
    if (target) {
      const writable = await target.createWritable();
      await writable.write(json);
      await writable.close();
    } else {
      const blob = new Blob([json], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = exportFileName();
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    }
    toast(t("chat.export_done", { n: bundle.count }));
  } catch (e) { toast(e.message, true); }
});

$("#btnChatsImport").addEventListener("click", () => $("#chatsImportFile").click());

$("#chatsImportFile").addEventListener("change", async e => {
  const file = e.target.files && e.target.files[0];
  e.target.value = "";  // allow picking the same file again
  if (!file) return;
  let data = null;
  try { data = JSON.parse(await file.text()); } catch { /* reported below */ }
  const items = Array.isArray(data) ? data : data && data.chats;
  if (!Array.isArray(items)) { toast(t("chat.import_bad_file"), true); return; }
  if (!(await confirmDlg(t("chat.import_confirm", { n: items.length }), t("chat.import")))) return;
  try {
    const r = await api("/api/chats/import", { method: "POST", body: { chats: items } });
    toast(t("chat.import_done", { added: r.imported, replaced: r.replaced, skipped: r.skipped }));
    await loadChatList();
    // an imported copy may have replaced the chat on screen: show the stored version
    if (state.chat && !state.stream) await openChat(state.chat.id);
  } catch (err) { toast(err.message, true); }
});

$("#btnChatsReset").addEventListener("click", async () => {
  if (state.stream) { toast(t("chat.busy_other")); return; }
  if (!state.chats.length) { toast(t("chat.reset_empty"), true); return; }
  if (!(await confirmDlg(t("chat.reset_confirm", { n: state.chats.length })))) return;
  try {
    const r = await api("/api/chats", { method: "DELETE" });
    state.chat = null;
    await loadChatList();
    renderChat();
    toast(t("chat.reset_done", { n: r.deleted }));
  } catch (e) { toast(e.message, true); }
});

// New chat is lazy: nothing is created until the first prompt is sent.
$("#btnNewChat").addEventListener("click", () => {
  showView("chat");
  cancelPendingTitle();
  state.chat = null;
  setParamsSaveState("");
  renderChat();
  loadChatList();
  $("#pgInput").focus();
});

function renderChat() {
  const log = $("#chatLog");
  const c = state.chat;
  const live = state.stream && c && state.stream.chatId === c.id ? state.stream.el : null;
  if (!c || (!c.messages.length && !live)) {
    log.innerHTML = `<div class="chatcol"><div class="empty-hint">
      <h1>${esc(t("app.name"))}</h1>
      <p>${esc(t("chat.empty_note"))}</p></div></div>`;
    syncComposer();
    return;
  }
  log.innerHTML = `<div class="chatcol"></div>`;
  const col = log.firstChild;
  c.messages.forEach((m, i) => {
    if (m.role === "system") return;
    col.appendChild(msgEl(m.role, m.content, m.think, m.stats, i, m.attachments));
  });
  // A reply that is still streaming lives in a detached element while another
  // chat (or view) is shown; move it back so the user sees live progress as-is.
  if (live) col.appendChild(live);
  log.scrollTop = log.scrollHeight;
  state.stickBottom = true;
  syncComposer();
}

function statsText(stats) {
  if (!stats || !stats.tokens) return "";
  return t("chat.stats", { sec: Number(stats.sec || 0).toFixed(1),
                           tokens: stats.tokens, tps: Number(stats.tps || 0).toFixed(1) });
}

function actionBtn(label, handler) {
  const button = document.createElement("button");
  button.className = "btn small";
  button.textContent = label;
  button.addEventListener("click", handler);
  return button;
}

function msgActions(role, text, el, index) {
  const row = document.createElement("div");
  row.className = "msg-actions";
  row.appendChild(actionBtn(t("chat.copy"), () => copyText(text || "", t("chat.copied"))));
  if (role === "user") {
    row.appendChild(actionBtn(t("chat.edit"), () => beginEdit(el, index)));
  } else if (role === "assistant" && state.chat && index === state.chat.messages.length - 1) {
    row.appendChild(actionBtn(t("chat.regenerate"), regenerateLast));
  }
  return row;
}

function msgEl(role, text, think, stats, index, attachments) {
  const el = document.createElement("div");
  el.className = "msg " + role;
  el.innerHTML = `<div class="who">${role === "user" ? "U" : "AI"}</div>
    <div class="body"><div class="txt"></div><div class="meta muted small"></div></div>`;
  const body = el.querySelector(".body");
  const txt = el.querySelector(".txt");
  const meta = el.querySelector(".meta");
  if (role === "assistant") {
    if (think) {  // stored reasoning stays available, collapsed by default
      const box = document.createElement("details");
      box.className = "thinkbox";
      const summary = document.createElement("summary");
      summary.textContent = t("chat.show_thinking");
      const inner = document.createElement("div");
      inner.className = "think";
      inner.textContent = think;
      box.appendChild(summary);
      box.appendChild(inner);
      body.insertBefore(box, txt);
    }
    txt.innerHTML = renderMarkdown(text);
    meta.textContent = statsText(stats);
  } else {
    if (attachments && attachments.length) body.insertBefore(attachmentsEl(attachments), txt);
    txt.textContent = text;
  }
  if (index !== undefined && index !== null) body.appendChild(msgActions(role, text, el, index));
  return el;
}

// Edit a sent prompt in place; later messages are dropped (simple branching).
function beginEdit(el, index) {
  const chat = state.chat;
  if (!chat || state.sending || !chat.messages[index]) {
    if (state.stream) toast(t("chat.busy_other"));
    return;
  }
  const body = el.querySelector(".body");
  if (body.querySelector(".editor")) return;
  const keepAttachments = chat.messages[index].attachments;
  const editor = document.createElement("div");
  editor.className = "editor";
  const area = document.createElement("textarea");
  area.rows = 3;
  area.value = chat.messages[index].content;
  const row = document.createElement("div");
  row.className = "row row-end";
  const cancel = actionBtn(t("common.cancel"), () => renderChat());
  const save = actionBtn(t("chat.save_resend"), async () => {
    const text = area.value.trim();
    if (!text) return;
    const st = state.status;
    if (!st.running || !st.ready) { toast(t("chat.no_model"), true); return; }
    const truncates = chat.messages.length > index + 1;
    if (truncates && !(await confirmDlg(t("chat.edit_truncates"), t("chat.save_resend")))) return;
    chat.messages = chat.messages.slice(0, index);
    const msg = { role: "user", content: text };
    if (keepAttachments && keepAttachments.length) msg.attachments = keepAttachments;
    chat.messages.push(msg);
    renderChat();
    await streamAssistantReply(chat);
  });
  save.classList.add("primary");
  row.append(cancel, save);
  const txt = body.querySelector(".txt");
  txt.classList.add("hidden");
  editor.append(area, row);
  body.insertBefore(editor, txt);
  area.focus();
  area.setSelectionRange(area.value.length, area.value.length);
}

async function regenerateLast() {
  const chat = state.chat;
  if (!chat || state.sending) {
    if (state.stream) toast(t("chat.busy_other"));
    return;
  }
  const last = chat.messages[chat.messages.length - 1];
  if (!last || last.role !== "assistant") return;
  const st = state.status;
  if (!st.running || !st.ready) { toast(t("chat.no_model"), true); return; }
  chat.messages.pop();
  renderChat();
  await streamAssistantReply(chat);
}

// ------------------------------------------------------------ params sidebar
// Always-visible right sidebar. Changes are per-chat, autosaved, and apply from
// the next message.

const PARAM_INPUTS = {
  temperature: ["#pTemp", "#pvTemp", "#nTemp"],
  top_p: ["#pTopP", "#pvTopP", "#nTopP"],
  top_k: ["#pTopK", "#pvTopK", "#nTopK"],
  max_tokens: ["#pMax", "#pvMax", "#nMax"],
  repetition_penalty: ["#pRep", "#pvRep", "#nRep"],
};

// ------------------------------------------------------------ chat template parameters

// Some chat templates take extra parameters (translation models are the common
// case). The names come from the template itself — the backend introspects the
// Jinja source and reports them in the server status (/api/server/status ->
// template_vars); LocArc knows nothing model-specific. Values are free text and
// are sent as chat_template_kwargs; text that parses as JSON (true/false,
// numbers, [...]/{...}) is sent as that JSON value.
function templateVars() {
  const st = state.status;
  return Array.isArray(st.template_vars) ? st.template_vars : [];
}

function parseTemplateValues() {
  try {
    const parsed = JSON.parse(state.chat?.params?.template_kwargs || "{}");
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

// raw input text -> value for chat_template_kwargs
function templateValueType(raw) {
  const text = String(raw ?? "").trim();
  if (!text) return undefined;
  if (/^[[{"]/.test(text) || /^(true|false|null)$/.test(text) || /^[-+]?\d/.test(text)) {
    try { return JSON.parse(text); } catch { /* not JSON after all */ }
  }
  return String(raw);
}

let _tplNames = [];
function renderTemplateFields(values = null) {
  const block = $("#tplBlock");
  const box = $("#tplFields");
  const names = templateVars();
  if (!names.length) {
    block?.classList.add("hidden");
    if (box) box.innerHTML = "";
    _tplNames = [];
    return;
  }
  block?.classList.remove("hidden");
  if (names.join("\n") !== _tplNames.join("\n")) {
    _tplNames = names.slice();
    box.innerHTML = names.map(name =>
      `<label for="tplF_${esc(name)}">${esc(name)}</label>`
      + `<input id="tplF_${esc(name)}" data-tpl="${esc(name)}" type="text" autocomplete="off">`
    ).join("");
    for (const el of $$("#tplFields input")) el.addEventListener("input", scheduleParamsAutosave);
  }
  const v = values || parseTemplateValues();
  for (const name of names) {
    const el = box.querySelector(`[data-tpl="${name}"]`);  // names are identifiers
    if (el) el.value = v[name] === undefined || v[name] === null ? "" : String(v[name]);
  }
}

function currentTemplateValues() {
  const out = {};
  for (const el of $$("#tplFields input")) {
    if (el.value.trim()) out[el.dataset.tpl] = el.value;
  }
  return out;
}

function currentParams() {
  return {
    temperature: Number($("#pTemp").value),
    top_p: Number($("#pTopP").value),
    top_k: Number($("#pTopK").value),
    max_tokens: Number($("#pMax").value),
    repetition_penalty: Number($("#pRep").value),
    system_prompt: $("#pSystem").value.trim(),
    suppress_thinking: $("#pSuppressThink").checked,
    template_kwargs: JSON.stringify(currentTemplateValues()),
  };
}

function applyParamsToUI(p) {
  const merged = { ...DEFAULT_PARAMS, ...(p || {}) };
  for (const [k, [inp, lab, num]] of Object.entries(PARAM_INPUTS)) {
    if ($(inp)) $(inp).value = merged[k];
    if ($(lab)) $(lab).textContent = merged[k];
    if (num && $(num)) $(num).value = merged[k];
  }
  $("#pSystem").value = merged.system_prompt || "";
  $("#pSuppressThink").checked = !!merged.suppress_thinking;
  let tplValues = {};
  try { tplValues = JSON.parse(merged.template_kwargs || "{}") || {}; } catch { /* keep {} */ }
  renderTemplateFields(tplValues && typeof tplValues === "object" ? tplValues : {});
}

function setParamsSaveState(msg) {
  const el = $("#paramsSaveState");
  if (el) el.textContent = msg || "";
}

let _paramsSaveTimer = null;
function scheduleParamsAutosave() {
  setParamsSaveState(t("params.state_editing"));
  clearTimeout(_paramsSaveTimer);
  _paramsSaveTimer = setTimeout(saveParamsNow, 600);
}

async function saveParamsNow() {
  const c = state.chat;
  const params = currentParams();
  if (c) c.params = params;  // applies from the next send, no server round-trip needed
  if (!c) { setParamsSaveState(t("params.state_no_chat")); return; }
  setParamsSaveState(t("params.state_saving"));
  try {
    await api(`/api/chats/${c.id}`, { method: "PUT", body: {
      title: c.title, model: c.model, params, messages: c.messages,
    }});
    setParamsSaveState(t("params.state_saved"));
  } catch (e) {
    setParamsSaveState(t("params.state_save_failed"));
  }
}

for (const [k, [inp, lab, num]] of Object.entries(PARAM_INPUTS)) {
  $(inp)?.addEventListener("input", () => {
    $(lab).textContent = $(inp).value;
    if (num && $(num)) $(num).value = $(inp).value;
    scheduleParamsAutosave();
  });
  $(num)?.addEventListener("input", () => {
    if ($(num).value === "") return;
    $(inp).value = $(num).value;
    $(lab).textContent = $(num).value;
    scheduleParamsAutosave();
  });
  $(num)?.addEventListener("change", () => {
    // clamp out-of-range values back through the slider
    if ($(num).value === "") { $(num).value = $(inp).value; return; }
    $(inp).value = $(num).value;
    $(num).value = $(inp).value;
    $(lab).textContent = $(inp).value;
    scheduleParamsAutosave();
  });
}
$("#pSystem")?.addEventListener("input", scheduleParamsAutosave);
$("#pSuppressThink")?.addEventListener("change", scheduleParamsAutosave);
$("#btnParams").addEventListener("click", () => {
  const collapsed = $("#view-chat").classList.toggle("params-collapsed");
  localStorage.setItem("paramsCollapsed", collapsed ? "1" : "0");
});
$("#btnParamsReset").addEventListener("click", () => {
  applyParamsToUI(DEFAULT_PARAMS);
  scheduleParamsAutosave();
});
// Start with the parameters panel collapsed for a cleaner chat; the choice sticks.
if (localStorage.getItem("paramsCollapsed") !== "0") $("#view-chat")?.classList.add("params-collapsed");

// ------------------------------------------------------------ send / stream

async function ensureChat() {
  if (state.chat) return state.chat;
  state.chat = await api("/api/chats", { method: "POST" });
  loadChatList(state.chat.id);
  return state.chat;
}

// Saves are queued: a slow early write (prompt) must never land after a later
// one (finished reply) and roll the stored history back.
let _saveQueue = Promise.resolve();
function saveChat(chat) {
  if (!chat || !chat.id) return _saveQueue;
  const body = { title: chat.title, model: chat.model, params: chat.params, messages: chat.messages };
  _saveQueue = _saveQueue.catch(() => {}).then(() => {
    if (chat._deleted) return null;
    return api(`/api/chats/${chat.id}`, { method: "PUT", body })
      .then(() => loadChatList(state.chat ? state.chat.id : null));
  }).catch(e => {
    if (!chat._deleted) toast(t("chat.history_save_failed", { msg: e.message }), true);
  });
  return _saveQueue;
}

// One inference slot: while any chat streams, Send is hidden everywhere and
// Stop is shown; its tooltip clarifies the target when the user looks elsewhere.
// Without a ready model, Send and the attach button are disabled (the textarea
// stays editable so a prompt can be drafted while the model is loading).
function syncComposer() {
  const streaming = !!state.stream;
  const here = streaming && !!state.chat && state.stream.chatId === state.chat.id;
  $("#btnSend").classList.toggle("hidden", streaming);
  $("#btnAbort").classList.toggle("hidden", !streaming);
  $("#btnAbort").title = streaming && !here ? t("chat.stop_other") : t("chat.stop");
  const st = state.status;
  const ready = !!(st.running && st.ready);
  const send = $("#btnSend");
  send.disabled = !ready;
  send.title = ready ? t("chat.send") : t("chat.send_needs_model");
  // attaching already during the load is fine (pre-draft); idle is not
  $("#btnAttach").disabled = !(ready || st.running);
}

async function sendChat() {
  if (state.stream) { toast(t("chat.busy_other")); return; }
  cancelPendingTitle();  // free the single inference slot for the new prompt
  const st = state.status;
  if (!st.running || !st.ready) { toast(t("chat.no_model"), true); return; }
  const input = $("#pgInput");
  const text = input.value.trim();
  const pending = state.pendingFiles;
  if (!text && !pending.length) return;
  // a non-VLM model was loaded after the images were attached -> block here
  if (pending.some(a => a.kind === "image") && !imagesAllowed()) {
    toast(t("chat.attach_image_blocked"), true);
    return;
  }
  input.value = "";

  const chat = await ensureChat();
  chat.params = currentParams();
  const msg = { role: "user", content: text };
  if (pending.length) msg.attachments = pending;
  state.pendingFiles = [];
  renderAttachRow();
  chat.messages.push(msg);
  if (isDefaultTitle(chat.title)) {
    chat.title = (text || pending[0]?.name || text).slice(0, 40);  // provisional; upgraded after the first answer
    chat._autoTitle = true;
  }

  const log = $("#chatLog");
  if (log.querySelector(".empty-hint")) renderChat();
  else log.firstChild.appendChild(msgEl("user", msg.content, undefined, undefined,
                                        chat.messages.length - 1, msg.attachments));
  state.stickBottom = true;  // sending always re-follows the tail
  log.scrollTop = log.scrollHeight;

  await streamAssistantReply(chat);
}

// llm-jp-4.1 (llm-jp-harmony-v1), gpt-oss and similar models stream their
// chain-of-thought as channel markers inside `content`:
//   <|start|>assistant<|channel|>analysis<|message|>...<|start|>assistant<|channel|>final<|message|>...
// Split that into reasoning (shown collapsed) and the final answer; plain text
// from ordinary models passes straight through untouched.
const _HARMONY_TOKENS = [
  "<|start|>", "<|channel|>", "<|message|>", "<|end|>", "<|return|>", "<|call|>",
  "<|constrain|>", "<|endoftext|>", "<|eod|>", "<|sep|>", "<|unk|>", "<|mask|>",
  "<|startoftext|>", "<|cls|>",
];

function makeHarmonySplitter() {
  let buf = "", state = "text", channel = "", pending = "", harmony = false;
  const out = { reasoning: "", content: "" };

  const append = (text) => {
    if (!text) return;
    if (!harmony) { out.content += text; return; }   // ordinary model: keep as-is
    if (state === "channel") { pending += text; return; }
    if (state !== "text") return;                     // role/control text is dropped
    if (channel === "analysis") out.reasoning += text;
    else if (channel === "final" || channel === "") out.content += text;
    // other channels (commentary / tool calls) are not shown in the chat
  };

  const handle = (tok) => {
    harmony = true;
    if (tok === "<|start|>") { state = "role"; return; }
    if (tok === "<|channel|>") { state = "channel"; pending = ""; return; }
    if (tok === "<|message|>") {
      channel = pending.trim().split(/\s+/)[0] || "final";
      state = "text";
      return;
    }
    if (tok === "<|constrain|>") { state = "channel"; return; }  // then " json" before <|message|>
    if (tok === "<|end|>" || tok === "<|return|>" || tok === "<|call|>") {
      channel = ""; state = "text"; return;
    }
    // other special tokens: ignore
  };

  out.feed = (chunk) => {
    buf += chunk;
    for (;;) {
      let at = -1, tok = null;
      for (const t of _HARMONY_TOKENS) {
        const i = buf.indexOf(t);
        if (i >= 0 && (at < 0 || i < at)) { at = i; tok = t; }
      }
      if (at < 0) break;
      append(buf.slice(0, at));
      buf = buf.slice(at + tok.length);
      handle(tok);
    }
    // hold back a possibly-truncated special token at the tail of the buffer
    const lt = buf.lastIndexOf("<|");
    const cut = lt >= 0 && buf.indexOf("|>", lt) < 0
      ? lt
      : (buf.endsWith("<") ? buf.length - 1 : buf.length);
    append(buf.slice(0, cut));
    buf = buf.slice(cut);
  };
  out.flush = () => { append(buf); buf = ""; };
  return out;
}

// Non-streaming helper: pull just the final channel (or the reasoning when the
// model never reached `final`) out of a complete harmony response.
function harmonyFinalText(text) {
  const sp = makeHarmonySplitter();
  sp.feed(String(text || ""));
  sp.flush();
  return (sp.content || sp.reasoning).trim();
}

// Stream one assistant reply for the current tail of chat.messages, then swap
// the live bubble for a finished one that carries the action buttons.
async function streamAssistantReply(chat) {
  const st = state.status;
  chat.model = st.model || chat.model;
  const log = $("#chatLog");
  const col = log.querySelector(".chatcol") || log;
  const aEl = document.createElement("div");
  aEl.className = "msg assistant";
  aEl.innerHTML = `<div class="who">AI</div>
    <div class="body"><div class="think hidden"></div><div class="txt"></div><div class="meta muted small"></div></div>`;
  col.appendChild(aEl);
  const txtEl = aEl.querySelector(".txt");
  const thinkEl = aEl.querySelector(".think");
  const metaEl = aEl.querySelector(".meta");
  txtEl.innerHTML = `<span class="spinner"></span><span class="pending">${esc(t("chat.evaluating"))}</span>`;

  state.sending = true;
  state.abort = new AbortController();
  state.stream = { chatId: chat.id, chat, el: aEl, abort: state.abort };
  syncComposer();
  saveChat(chat);  // persist the prompt immediately, not only when the reply lands

  const reqMessages = buildApiMessages(chat.messages, chat.params.system_prompt);
  const body = {
    model: st.model,
    messages: reqMessages,
    temperature: chat.params.temperature,
    top_p: chat.params.top_p,
    max_tokens: chat.params.max_tokens,
    stream: true,
  };
  if (chat.params.top_k > 0) body.top_k = chat.params.top_k;
  if (chat.params.repetition_penalty !== 1.0) body.repetition_penalty = chat.params.repetition_penalty;
  const templateKw = {};
  if (chat.params.suppress_thinking) templateKw.enable_thinking = false;
  const knownVars = new Set(templateVars());  // don't leak stale params to another model
  for (const [name, raw] of Object.entries(parseTemplateValues())) {
    if (!knownVars.has(name)) continue;
    const value = templateValueType(raw);
    if (value !== undefined) templateKw[name] = value;
  }
  if (Object.keys(templateKw).length) body.chat_template_kwargs = templateKw;

  let finishReason = "";
  let aborted = false;

  let answer = "", think = "", serverThink = "";
  const splitter = makeHarmonySplitter();
  let tokens = 0, firstTokenAt = 0, lastTokenAt = 0, stats = null;
  let lastPaint = 0;
  const paint = (force = false) => {  // runs inside requestAnimationFrame
    const now = performance.now();
    if (!force && now - lastPaint < 150) return;
    lastPaint = now;
    thinkEl.classList.toggle("hidden", !think);
    if (thinkEl.textContent !== think) thinkEl.textContent = think;
    // Long answers stream as plain text to stay smooth; rendered as markdown on completion.
    if (force || answer.length <= 8000) txtEl.innerHTML = renderMarkdown(answer);
    else if (txtEl.textContent !== answer) txtEl.textContent = answer;
    if (tokens && firstTokenAt) {  // live tokens/sec (chunks approximate tokens)
      const sec = Math.max(0.001, ((lastTokenAt || firstTokenAt) - firstTokenAt) / 1000);
      stats = { sec: Number(sec.toFixed(2)), tokens, tps: Number((tokens / sec).toFixed(2)) };
      const text = t("chat.stats", { sec: sec.toFixed(1), tokens, tps: (tokens / sec).toFixed(1) });
      if (metaEl.textContent !== text) metaEl.textContent = text;
    }
    if (state.stickBottom) log.scrollTop = log.scrollHeight;
  };
  const repaint = (force = false) => scheduleFrame(() => paint(force));
  try {
    const resp = await fetch("/proxy/v3/chat/completions", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept-Language": LANG },
      body: JSON.stringify(body),
      signal: state.abort.signal,
    });
    if (!resp.ok) {
      let msg = `${resp.status}`;
      try { msg = await resp.text(); } catch { /* ignore */ }
      throw new Error(msg.slice(0, 500));
    }
    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const ev = buf.slice(0, idx); buf = buf.slice(idx + 2);
        for (const line of ev.split("\n")) {
          if (!line.startsWith("data:")) continue;
          const d = line.slice(5).trim();
          if (d === "[DONE]") continue;
          try {
            const ch = JSON.parse(d).choices?.[0] || {};
            const delta = ch.delta || {};
            if (ch.finish_reason) finishReason = ch.finish_reason;
            if (delta.reasoning_content) serverThink += delta.reasoning_content;
            if (delta.content) splitter.feed(delta.content);
            think = serverThink + splitter.reasoning;
            answer = splitter.content;
            if (delta.reasoning_content || delta.content) {
              tokens += 1;
              const now = performance.now();
              if (!firstTokenAt) firstTokenAt = now;
              lastTokenAt = now;
            }
            repaint();
          } catch { /* partial json */ }
        }
      }
    }
    splitter.flush();
    think = serverThink + splitter.reasoning;
    answer = splitter.content;
    repaint(true);
    // thinking model exhausted the token budget before answering
    if (!answer && think && finishReason === "length") {
      answer = t("chat.token_limit");
      repaint(true);
    }
  } catch (e) {
    aborted = e.name === "AbortError";
    answer = answer || "";
    answer += aborted ? t("chat.aborted") : t("chat.error", { msg: e.message });
    repaint(true);
  } finally {
    state.sending = false;
    state.abort = null;
    state.stream = null;
    syncComposer();
    if (chat._deleted) {
      if (aEl.isConnected) aEl.remove();
    } else {
      chat.messages.push({ role: "assistant", content: answer,
                           think: think || undefined, stats: stats || undefined });
      if (aEl.isConnected) {  // still on screen: swap the live bubble for the finished one
        aEl.replaceWith(msgEl("assistant", answer, think || undefined, stats || undefined,
                              chat.messages.length - 1));
      }
      saveChat(chat);  // the chat that streamed, even when the user moved on meanwhile
      if (!aborted && answer && chat._autoTitle) generateChatTitle(chat);
    }
  }
}

// Ask the loaded model for a short chat title as soon as the first exchange is
// complete. Title generation shares OVMS's single inference slot with the chat,
// so the request is cancelled the moment the user sends something again (it is
// retried after that reply); a pending title can never slow down a prompt.

// Give a chat that still has the default title ("New chat"/"新しいチャット") one
// now — for example one that was left before titling could run.
function maybeAutoTitle(chat) {
  if (!chat || !isDefaultTitle(chat.title)) return;
  const hasUser = chat.messages.some(m => m.role === "user" && m.content);
  const hasAnswer = chat.messages.some(m => m.role === "assistant" && m.content);
  if (!hasUser || !hasAnswer) return;
  chat._autoTitle = true;
  generateChatTitle(chat);
}

function cancelPendingTitle() {
  if (state._titleAbort) {
    state._titleAbort.abort();
    state._titleAbort = null;
  }
}

async function generateChatTitle(chat, force = false) {
  if (!chat || (!chat._autoTitle && !force)) return false;
  if (state.sending) return false;  // never compete with an in-flight reply for the model
  if (state._titleAbort) return false;  // one title request at a time
  const st = state.status;
  if (!st.running || !st.ready) return false;  // keep _autoTitle: retry when the model is back
  const firstUserMsg = chat.messages.find(m => m.role === "user") || {};
  const firstUser = firstUserMsg.content
    || (firstUserMsg.attachments || []).map(a => a.name).filter(Boolean).join(", ");
  const firstAnswer = (chat.messages.find(m => m.role === "assistant") || {}).content || "";
  if (!firstUser || !firstAnswer) return false;
  const controller = new AbortController();
  state._titleAbort = controller;
  const timer = setTimeout(() => controller.abort(), 60000);  // never tie up the model for long
  const payload = {
    model: st.model,
    messages: [
      { role: "system", content: "You create short chat titles." },
      { role: "user", content: "Create a concise title of 3-6 words in the same language as this "
          + "conversation. Reply with the title only, no quotes, no trailing punctuation.\n\n"
          + `User: ${firstUser.slice(0, 800)}\n\nAssistant: ${firstAnswer.slice(0, 800)}` },
    ],
    temperature: 0.2,
    stream: false,
  };
  const request = async (extra, maxTokens) => {
    const resp = await fetch("/proxy/v3/chat/completions", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept-Language": LANG },
      body: JSON.stringify({ ...payload, max_tokens: maxTokens, ...extra }),
      signal: controller.signal,
    });
    if (!resp.ok) return "";
    const data = await resp.json();
    const msg = (((data.choices || [])[0] || {}).message || {});
    return (harmonyFinalText(msg.content) || String(msg.reasoning_content || "").trim());
  };
  try {
    // First ask with thinking disabled (fast); models that reject the template kwarg
    // or still think need a larger budget to reach the actual title.
    let title = await request({ chat_template_kwargs: { enable_thinking: false } }, 24);
    if (!title) title = await request({}, 256);
    title = title.replace(/^["'「『]+|["'」』]+$/g, "").replace(/\s+/g, " ").trim().slice(0, 60);
    if (!title || isDefaultTitle(title)) { chat._autoTitle = false; return false; }
    chat.title = title;
    chat._autoTitle = false;
    await api(`/api/chats/${chat.id}`, { method: "PUT", body: {
      title: chat.title, model: chat.model, params: chat.params, messages: chat.messages,
    }});
    loadChatList(chat.id);
    return true;
  } catch (e) {
    // Cancelled because the user is active again: keep _autoTitle so the next
    // reply retries. Real failures give up quietly (the header button remains).
    if (e.name !== "AbortError") chat._autoTitle = false;
    return false;  // keep the provisional title
  } finally {
    clearTimeout(timer);
    if (state._titleAbort === controller) state._titleAbort = null;
  }
}

$("#btnTitleGen")?.addEventListener("click", async () => {
  const chat = state.chat;
  if (state.stream) { toast(t("chat.busy_other")); return; }
  cancelPendingTitle();  // an explicit request wins over a pending automatic one
  const ok = chat ? await generateChatTitle(chat, true) : false;
  if (!ok) toast(t("chat.title_failed"), true);
});

$("#btnSend").addEventListener("click", sendChat);
$("#btnAbort").addEventListener("click", () => { if (state.abort) state.abort.abort(); });
$("#pgInput").addEventListener("keydown", e => {
  if (e.key !== "Enter") return;
  if (e.isComposing || e.keyCode === 229) return;  // don't send while the IME is converting
  if (e.shiftKey) return;  // Shift+Enter inserts a newline
  e.preventDefault();
  sendChat();
});

// ------------------------------------------------------------ init

let _booted = false;
async function boot() {
  try {
    await loadConfig();
    await Promise.all([loadModels(), loadInstalled(), loadStatus(), loadChatList(), refreshDevices()]);
    if (state.cfg.update_check_enabled !== false) loadUpdate(false);
    if (!state.chat) {
      if (state.chats.length) await openChat(state.chats[0].id); else renderChat();
    }
  } catch (e) {
    toast(e.message, true);
  }
  if (!_booted) {
    _booted = true;
    setInterval(() => { if (!document.hidden) loadTasks(); }, 900);
    setInterval(() => { if (!document.hidden) loadStatus(); }, 1500);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) { loadTasks(); loadStatus(); }  // catch up when the tab is shown again
    });
  }
  loadTasks();
}

(async function init() {
  applyI18n();
  boot();
})();
