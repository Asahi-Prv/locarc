"""OVMS release discovery and asset selection (stable + weekly).

Platform-independent: callers pass the (os_part, ext) chain this host may run
(best first), built by :mod:`app.ovms` from the Windows check or
:mod:`app.ovms_linux`. The modules stay free of process/install state so the
listing is trivial to exercise with a fake ``chain``.
"""
from __future__ import annotations

import re
import time
from urllib.parse import quote

import httpx

from .i18n import tr

GITHUB_RELEASES = "https://api.github.com/repos/openvinotoolkit/model_server/releases"
WEEKLY_BASE = "https://storage.openvinotoolkit.org/repositories/openvino_model_server/packages/weekly/"
FILETREE_URL = "https://storage.openvinotoolkit.org/filetree.json"

ASSET_RE = re.compile(r"^ovms_(windows|ubuntu24|ubuntu22|redhat)_([0-9][\w.]*)_python_on\.(zip|tar\.gz)$")
# Weekly builds switched to unified packages with 2026.5.0.eec7daac4 (October 2026):
# Python is optional at runtime, so the python_on/off split is gone and the names
# carry no version: ovms_windows.zip / ovms_ubuntu24.tar.gz.
UNIFIED_ASSET_RE = re.compile(r"^ovms_(windows|ubuntu24|ubuntu26|ubuntu22|redhat9?)\.(zip|tar\.gz)$")

ALLOWED_URL_PREFIXES = (
    "https://github.com/openvinotoolkit/model_server/releases/download/",
    "https://storage.openvinotoolkit.org/repositories/openvino_model_server/packages/",
)

UA = {"User-Agent": "locarc"}
_FILETREE_TTL = 1800
_filetree_cache: dict = {"t": 0.0, "data": None}
_latest_version_cache: dict = {"t": 0.0, "value": None}


def is_allowed_url(url: str) -> bool:
    return (url or "").startswith(ALLOWED_URL_PREFIXES)


def _sha256_name(names: set[str], fname: str, ext: str) -> str | None:
    for candidate in (fname + ".sha256", fname.rsplit(f".{ext}", 1)[0] + ".sha256"):
        if candidate in names:
            return candidate
    return None


def _asset_sha_url(download_url: str, sha_name: str | None) -> str | None:
    if sha_name is None:
        return None
    return download_url.rsplit("/", 1)[0] + "/" + quote(sha_name)


def parse_asset(name: str, version_hint: str) -> tuple[str, str, str] | None:
    """(os_part, version, ext) from a stable or unified asset name."""
    match = ASSET_RE.match(name)
    if match:
        return match.group(1), match.group(2), match.group(3)
    match = UNIFIED_ASSET_RE.match(name)
    if match:  # unified names carry no version; use the release/dir version
        return match.group(1), version_hint, match.group(2)
    return None


def best_asset(assets: list[dict], version_hint: str,
               chain: list[tuple[str, str]]) -> tuple[dict, str, str, str] | None:
    """Asset a host prefers most for this release/directory (None when unsupported)."""
    best: tuple[int, dict, str, str, str] | None = None
    for asset in assets:
        parsed = parse_asset(asset.get("name", ""), version_hint)
        if parsed is None:
            continue
        os_part, version, ext = parsed
        try:
            rank = chain.index((os_part, ext))
        except ValueError:
            continue
        if best is None or rank < best[0]:
            best = (rank, asset, os_part, version, ext)
    if best is None:
        return None
    _rank, asset, os_part, version, ext = best
    return asset, os_part, version, ext


def stable_versions(chain: list[tuple[str, str]]) -> list[dict]:
    with httpx.Client(timeout=30, headers={**UA, "Accept": "application/vnd.github+json"}) as c:
        r = c.get(GITHUB_RELEASES, params={"per_page": 15})
        r.raise_for_status()
        out = []
        for rel in r.json():
            if rel.get("draft"):
                continue
            assets = rel.get("assets", [])
            names = {a["name"] for a in assets}
            tag = (rel.get("tag_name") or "").lstrip("v")
            best = best_asset(assets, tag, chain)
            if best is None:
                continue
            a, _os_part, version, ext = best
            sha = _sha256_name(names, a["name"], ext)
            out.append({
                "channel": "stable",
                "label": f"{rel.get('tag_name')} ({version})",
                "version": version,
                "url": a["browser_download_url"],
                "size": a["size"],
                "sha256_url": _asset_sha_url(a["browser_download_url"], sha),
                "published_at": rel.get("published_at"),
            })
        return out


def filetree() -> dict:
    now = time.time()
    if _filetree_cache["data"] is None or now - _filetree_cache["t"] > _FILETREE_TTL:
        with httpx.Client(timeout=60, headers=UA) as c:
            r = c.get(FILETREE_URL)
            r.raise_for_status()
            _filetree_cache["data"] = r.json()
            _filetree_cache["t"] = now
    return _filetree_cache["data"]


def latest_version() -> str | None:
    """Base version of the ``latest`` weekly alias, from its version.txt (cached)."""
    now = time.time()
    if _latest_version_cache["value"] is None or now - _latest_version_cache["t"] > _FILETREE_TTL:
        try:
            with httpx.Client(timeout=15, headers=UA) as c:
                r = c.get(WEEKLY_BASE + "latest/version.txt")
                r.raise_for_status()
                m = re.search(r"\b(\d{4}\.\d+\.\d+)", r.text)
                if m:
                    _latest_version_cache["value"] = m.group(1)
                    _latest_version_cache["t"] = now
        except Exception:
            pass
    return _latest_version_cache["value"]


def dir_version(dir_name: str) -> str | None:
    """Base version from a weekly directory name: ``2026.5.0.3b33556ed`` -> ``2026.5.0``."""
    m = re.match(r"^(\d{4}\.\d+\.\d+)(?:[._][0-9a-f]+)?$", dir_name)
    return m.group(1) if m else None


def weekly_versions(chain: list[tuple[str, str]], lang: str | None = None) -> list[dict]:
    node = filetree()
    for part in ("repositories", "openvino_model_server", "packages", "weekly"):
        node = next((ch for ch in node.get("children", []) if ch.get("name") == part), None)
        if node is None:
            raise RuntimeError(tr(lang, "err.weekly_structure"))
    out = []
    for d in node.get("children", []):
        if d.get("type") != "directory":
            continue
        dir_name = d["name"]
        names = {f["name"] for f in d.get("children", [])}
        # Unified assets carry no version: use version.txt for `latest`, else the dir name.
        if dir_name == "latest":
            version_hint = latest_version() or ""
        else:
            version_hint = dir_version(dir_name) or ""
        best = best_asset(d.get("children", []), version_hint, chain)
        if best is None:
            continue
        f, _os_part, version, ext = best
        fname = f.get("name", "")
        base = WEEKLY_BASE + quote(dir_name)
        sha = _sha256_name(names, fname, ext)
        out.append({
            "channel": "weekly",
            "label": f"{dir_name} -> {version}" if dir_name == "latest" and version else dir_name,
            "version": version,
            "url": base + "/" + quote(fname),
            "size": f.get("size"),
            "sha256_url": base + "/" + quote(sha) if sha else None,
            "published_at": f.get("last modified"),
        })
    out.sort(key=lambda e: e.get("published_at") or "", reverse=True)
    return out
