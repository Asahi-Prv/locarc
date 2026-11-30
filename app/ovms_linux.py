"""Linux-only helpers for OVMS runtimes.

OS package selection (os-release + glibc), shared-library health via ``ldd``
and orphan reaping via ``/proc``. Kept out of :mod:`app.ovms` so the Windows
path there stays easy to read; importing this module is harmless on Windows and
every function is a no-op unless it is handed a POSIX path.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

_chain_cache: list[str] | None = None
_ldd_cache: dict[tuple[str, int, int], tuple[float, list[str]]] = {}
_LDD_TTL = 60.0


# --------------------------------------------------------------- os-release

def parse_os_release(text: str) -> tuple[str, str]:
    """(ID, VERSION_ID) from os-release content, lowercased (('', '') if absent)."""
    values: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values.get("ID", "").lower(), values.get("VERSION_ID", "")


def distro_info() -> tuple[str, str]:
    try:
        text = Path("/etc/os-release").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", ""
    return parse_os_release(text)


def glibc_version() -> tuple[int, ...]:
    try:
        text = os.confstr("CS_GNU_LIBC_VERSION")  # "glibc 2.39"
    except (AttributeError, OSError, ValueError):
        return ()
    match = re.search(r"(\d+)\.(\d+)", text or "")
    return (int(match.group(1)), int(match.group(2))) if match else ()


def asset_chain_for(distro: str, version: str, glibc: tuple[int, ...]) -> list[str]:
    """OVMS asset OS parts usable on this host, best first.

    Stable releases still publish ``ubuntu22`` / ``redhat`` python_on packages,
    while unified weeklies add ``ubuntu26``. Pick the native build when it exists
    and fall back to an older glibc target, never to a newer one.
    """
    major = 0
    match = re.match(r"(\d+)", version or "")
    if match:
        major = int(match.group(1))

    def glibc_chain() -> list[str]:
        if glibc >= (2, 39):   # ubuntu24.04 baseline (also runs on newer glibc)
            return ["ubuntu24", "ubuntu22"]
        if glibc >= (2, 35):   # ubuntu22.04 baseline
            return ["ubuntu22"]
        return []

    if distro == "ubuntu":
        if major == 22:
            return ["ubuntu22"]
        if major == 24:
            return ["ubuntu24", "ubuntu22"]
        if major >= 26:
            # 26.04 build first; 24.04 remains compatible on newer glibc
            return ["ubuntu26", "ubuntu24", "ubuntu22"]
        return glibc_chain()
    if distro in ("rhel", "redhat", "centos", "rocky", "almalinux", "ol"):
        if major >= 9:
            return ["redhat", "redhat9"]
        return []
    if distro == "fedora":
        return ["redhat", "ubuntu24"] if major >= 39 else []
    return glibc_chain()


def asset_chain() -> list[str]:
    """Cached :func:`asset_chain_for` result for this host."""
    global _chain_cache
    if _chain_cache is None:
        distro, version = distro_info()
        _chain_cache = asset_chain_for(distro, version, glibc_version())
    return list(_chain_cache)


# -------------------------------------------------------------------- ldd

def ldd_path() -> str | None:
    found = shutil.which("ldd")
    if found:
        return found
    for candidate in ("/usr/bin/ldd", "/bin/ldd"):
        if Path(candidate).is_file():
            return candidate
    return None


def parse_ldd_missing(text: str) -> list[str]:
    """Library names ``ldd`` reported as ``=> not found`` (sorted, unique)."""
    missing: set[str] = set()
    for line in (text or "").splitlines():
        line = line.strip()
        if "=>" in line:
            name, rest = line.split("=>", 1)
            if rest.strip().startswith("not found"):
                candidate = name.strip().split()[0] if name.strip() else ""
                if candidate.startswith("lib"):
                    missing.add(candidate)
        elif line.endswith("not found") and line.split()[:1]:
            candidate = line.split()[0].rstrip(":")
            if candidate.startswith("lib"):
                missing.add(candidate)
    return sorted(missing)


def missing_libs(exe: Path) -> list[str]:
    """Shared libraries the dynamic loader could resolve for ``exe``.

    Official OVMS tarballs carry RUNPATH ``$ORIGIN/../lib``, so plain ``ldd``
    mirrors what happens at start (unlike the Windows PE parser, no environment
    mirroring is needed). Cached briefly: runtimes are immutable and
    ``installed()`` is a hot path.
    """
    ldd = ldd_path()
    if ldd is None:
        return []
    try:
        key = (str(exe.resolve()), int(exe.stat().st_mtime_ns), int(exe.stat().st_size))
    except OSError:
        return []
    now = time.time()
    cached = _ldd_cache.get(key)
    if cached and now - cached[0] < _LDD_TTL:
        return list(cached[1])
    try:
        result = subprocess.run([ldd, str(exe)], capture_output=True, text=True,
                               timeout=20, errors="replace", env={**os.environ, "LC_ALL": "C"})
        text = (result.stdout or "") + (result.stderr or "")
        if "not a dynamic executable" in text:
            missing: list[str] = []
        else:
            missing = parse_ldd_missing(text)
    except Exception:
        return []
    _ldd_cache[key] = (now, missing)
    return list(missing)


# ------------------------------------------------------------------ /proc

def parse_proc_stat(text: str) -> tuple[int, str] | None:
    """(ppid, state) from /proc/<pid>/stat (comm may contain spaces/parens)."""
    rparen = (text or "").rfind(")")
    if rparen < 0:
        return None
    fields = text[rparen + 2:].split()
    if len(fields) < 2:
        return None
    try:
        return int(fields[1]), fields[0]
    except ValueError:
        return None


def proc_state(pid: int) -> str:
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    parsed = parse_proc_stat(text)
    return parsed[1] if parsed else ""


def proc_exe(pid: int) -> str:
    try:
        return os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)")
    except OSError:
        return ""


def runtime_ovms_exe(path: str, root: Path) -> bool:
    """True when ``path`` is runtimes/<id>/ovms/bin/ovms under ``root``."""
    candidate = Path(path)
    return (candidate.name == "ovms" and candidate.parent.name == "bin"
            and candidate.parent.parent.name == "ovms"
            and len(candidate.parents) > 3 and candidate.parents[3] == root)


def pid_alive(pid: int) -> bool:
    """POSIX liveness: zombies still answer kill(0), so inspect the state."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return proc_state(pid) != "Z"


def cleanup_orphans(runtimes_root: Path) -> list[int]:
    """Kill OVMS processes whose managing LocArc is gone (Linux /proc scan)."""
    root = runtimes_root.resolve()
    targets: list[int] = []
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return []
    for entry in entries:
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == os.getpid():
            continue
        if not runtime_ovms_exe(proc_exe(pid), root):
            continue
        try:
            text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        parsed = parse_proc_stat(text)
        if parsed is None:
            continue
        ppid, state = parsed
        if state == "Z" or (ppid != 1 and pid_alive(ppid)):
            continue
        try:
            os.kill(pid, signal.SIGTERM)
            targets.append(pid)
        except OSError:
            pass
    deadline = time.time() + 3
    while targets and time.time() < deadline:
        targets = [pid for pid in targets if pid_alive(pid)]
        if targets:
            time.sleep(0.1)
    for pid in targets:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return targets
