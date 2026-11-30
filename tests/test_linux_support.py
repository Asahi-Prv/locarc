"""Linux-only behaviour, testable from any host by patching the platform layer."""
import os
import shutil
from pathlib import Path

import pytest

from app import ovms, ovms_assets, ovms_linux
from app.config import RUNTIMES_DIR


def _patch_platform(monkeypatch, *os_parts: str) -> None:
    monkeypatch.setattr(ovms, "_platform_chain",
                        lambda: [(part, "tar.gz") for part in os_parts])


def _patch_http(monkeypatch, payload):
    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return payload

    class Client:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def get(self, _url, **_kw):
            return Resp()

    monkeypatch.setattr(ovms.httpx, "Client", Client)


def _release(*assets: str) -> dict:
    base = "https://github.com/openvinotoolkit/model_server/releases/download/v2026.4.1/"
    return {
        "tag_name": "v2026.4.1",
        "draft": False,
        "published_at": "2026-10-06T21:12:46Z",
        "assets": [{"name": name, "size": 10, "browser_download_url": base + name}
                   for name in assets],
    }


# ------------------------------------------------------------------ os-release

def test_parse_os_release():
    text = 'ID=ubuntu\nVERSION_ID="22.04"\nID_LIKE=debian\n# comment\n'
    assert ovms_linux.parse_os_release(text) == ("ubuntu", "22.04")
    assert ovms_linux.parse_os_release("") == ("", "")


def test_asset_chain_ubuntu_versions():
    assert ovms_linux.asset_chain_for("ubuntu", "22.04", (2, 35)) == ["ubuntu22"]
    assert ovms_linux.asset_chain_for("ubuntu", "24.04", (2, 39)) == ["ubuntu24", "ubuntu22"]
    assert ovms_linux.asset_chain_for("ubuntu", "26.04", (2, 42)) == ["ubuntu26", "ubuntu24", "ubuntu22"]


def test_asset_chain_glibc_fallback():
    assert ovms_linux.asset_chain_for("debian", "12", (2, 36)) == ["ubuntu22"]
    assert ovms_linux.asset_chain_for("opensuse-leap", "15.6", (2, 39)) == ["ubuntu24", "ubuntu22"]
    assert ovms_linux.asset_chain_for("debian", "11", (2, 31)) == []


def test_asset_chain_redhat_family():
    assert ovms_linux.asset_chain_for("rhel", "9.4", (2, 34)) == ["redhat", "redhat9"]
    assert ovms_linux.asset_chain_for("rocky", "8.9", (2, 28)) == []
    assert ovms_linux.asset_chain_for("fedora", "40", (2, 39)) == ["redhat", "ubuntu24"]


# ------------------------------------------------------------------ listing

def test_stable_uses_ubuntu22_on_ubuntu22(monkeypatch):
    _patch_platform(monkeypatch, "ubuntu22")
    _patch_http(monkeypatch, [_release("ovms_ubuntu24_2026.4.1_python_on.tar.gz",
                                     "ovms_ubuntu22_2026.4.1_python_on.tar.gz",
                                     "ovms_ubuntu22_2026.4.1_python_on.tar.gz.sha256")])
    versions = ovms.list_versions("stable")
    assert len(versions) == 1
    assert versions[0]["url"].endswith("ovms_ubuntu22_2026.4.1_python_on.tar.gz")
    assert versions[0]["sha256_url"].endswith(".sha256")


def test_stable_prefers_ubuntu26(monkeypatch):
    _patch_platform(monkeypatch, "ubuntu26", "ubuntu24")
    _patch_http(monkeypatch, [_release("ovms_ubuntu24.tar.gz", "ovms_ubuntu26.tar.gz",
                                     "ovms_ubuntu26.sha256")])
    versions = ovms.list_versions("stable")
    assert len(versions) == 1
    assert versions[0]["url"].endswith("ovms_ubuntu26.tar.gz")
    assert versions[0]["sha256_url"].endswith("ovms_ubuntu26.sha256")


def test_unsupported_linux_reports_clear_error(monkeypatch):
    monkeypatch.setattr(ovms, "IS_WINDOWS", False)
    _patch_platform(monkeypatch)  # no usable asset
    with pytest.raises(RuntimeError, match="Ubuntu 22.04"):
        ovms.list_versions("stable", lang="en")


def test_weekly_prefers_host_build(monkeypatch):
    dir_a = {"name": "latest", "type": "directory", "children": [
        {"name": "version.txt", "type": "file"},
        {"name": "ovms_ubuntu22.tar.gz", "type": "file", "size": 1},
        {"name": "ovms_ubuntu24.tar.gz", "type": "file", "size": 1},
        {"name": "ovms_ubuntu24.tar.gz.sha256", "type": "file", "size": 1},
    ]}
    tree = {"children": [{"name": "repositories", "type": "directory", "children": [
        {"name": "openvino_model_server", "type": "directory", "children": [
            {"name": "packages", "type": "directory", "children": [
                {"name": "weekly", "type": "directory", "children": [dir_a]},
            ]},
        ]},
    ]}]}
    monkeypatch.setattr(ovms_assets, "filetree", lambda: tree)
    monkeypatch.setattr(ovms_assets, "latest_version", lambda: "2026.5.0")
    _patch_platform(monkeypatch, "ubuntu24", "ubuntu22")
    entries = ovms.list_versions("weekly")
    assert len(entries) == 1
    assert entries[0]["url"].endswith("/latest/ovms_ubuntu24.tar.gz")
    assert entries[0]["sha256_url"].endswith("/ovms_ubuntu24.tar.gz.sha256")


# ------------------------------------------------------------------ libraries

def test_openvino_lib_dir_linux_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(ovms, "IS_WINDOWS", False)
    runtime = tmp_path / "ubuntu24"
    exe = runtime / "ovms" / "bin" / "ovms"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    (runtime / "ovms" / "lib").mkdir()
    (runtime / "ovms" / "lib" / "libopenvino_c.so.2026.5.0").write_bytes(b"")
    assert ovms._openvino_lib_dir(exe) == runtime / "ovms" / "lib"


def test_openvino_lib_dir_windows_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(ovms, "IS_WINDOWS", True)
    exe = tmp_path / "ovms.exe"
    assert ovms._openvino_lib_dir(exe) == tmp_path


def test_probe_devices_uses_package_lib_dir(monkeypatch):
    monkeypatch.setattr(ovms, "IS_WINDOWS", False)
    runtime = RUNTIMES_DIR / "rt-linux-lib"
    exe = runtime / "ovms" / "bin" / "ovms"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    (runtime / "ovms" / "lib").mkdir()
    seen: list[Path] = []

    def fake_library(lib_dir):
        seen.append(lib_dir)
        return ["CPU", "GPU"]

    monkeypatch.setattr(ovms, "_devices_from_library", fake_library)
    assert ovms.probe_devices("rt-linux-lib", refresh=True) == ["CPU", "GPU"]
    assert seen == [runtime / "ovms" / "lib"]


# ------------------------------------------------------------------ health

def test_parse_ldd_missing():
    text = (
        "\tlibopenvino.so.2650 => /opt/ovms/lib/libopenvino.so.2650 (0x00007f)\n"
        "\tlibmissing.so.1 => not found\n"
        "\tlibc.so.6 => /lib/x86_64-linux-gnu/libc.so.6 (0x00007f)\n"
        "\tlinux-vdso.so.1 (0x00007f)\n"
    )
    assert ovms_linux.parse_ldd_missing(text) == ["libmissing.so.1"]


def test_parse_proc_stat_with_parens():
    text = "1234 (ovms (worker)) S 1 1234 1234 0 -1 4194560\n"
    assert ovms_linux.parse_proc_stat(text) == (1, "S")
    assert ovms_linux.parse_proc_stat("") is None


@pytest.mark.skipif(os.name == "nt", reason="ldd is Linux-only")
def test_ldd_health_check_with_real_tool():
    shell = shutil.which("sh")
    assert shell
    assert ovms_linux.missing_libs(Path(shell)) == []


def test_runtime_ovms_exe_layout(tmp_path):
    root = tmp_path / "runtimes"
    good = root / "rt" / "ovms" / "bin" / "ovms"
    assert ovms_linux.runtime_ovms_exe(str(good), root) is True
    assert ovms_linux.runtime_ovms_exe(str(good), tmp_path / "other") is False
    assert ovms_linux.runtime_ovms_exe(str(root / "ovms"), root) is False
    assert ovms_linux.runtime_ovms_exe("", root) is False


def test_runtime_env_prepends_linux_lib_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(ovms, "IS_WINDOWS", False)
    package = tmp_path / "ovms"
    exe = package / "bin" / "ovms"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    (package / "lib").mkdir()
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/extra")
    parts = ovms._runtime_env(exe)["LD_LIBRARY_PATH"].split(os.pathsep)
    assert parts[0] == str(package / "lib")
    assert "/opt/extra" in parts


def test_webkit_window_skips_headless(monkeypatch, capsys):
    from app.main import _run_linux_webkit_window

    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert _run_linux_webkit_window("http://127.0.0.1:8810") is False
    assert "headless" in capsys.readouterr().out


def test_pid_alive_current_process():
    assert ovms._pid_alive(os.getpid()) is True
    assert ovms._pid_alive(99_999_999) is False
