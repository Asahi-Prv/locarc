"""NPU probe isolation: a crashing device compile must become a clean error."""
import subprocess
from pathlib import Path

import pytest

from app import genai_engine as gemod


def _fake_model():
    d = Path(gemod.MODELS_DIR) / "fake-probe-model"
    d.mkdir(parents=True, exist_ok=True)
    (d / "openvino_model.xml").write_text("", encoding="utf-8")
    return d


def _fake_run(rc, out="", err=""):
    def _run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, returncode=rc, stdout=out, stderr=err)
    return _run


def test_npu_probe_crash_is_clean_error(monkeypatch):
    _fake_model()
    monkeypatch.setattr(gemod.subprocess, "run",
                        _fake_run(-1073740791, err="LLVM ERROR: Failed to infer"))
    eng = gemod.Engine()
    with pytest.raises(RuntimeError, match="device probe"):
        eng.load("fake-probe-model", "NPU")
    assert eng.status()["load_state"] == "idle"  # never entered loading


def test_npu_probe_success_proceeds_to_real_load(monkeypatch):
    _fake_model()
    calls = []
    monkeypatch.setattr(
        gemod.subprocess, "run",
        lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(
            cmd, returncode=0, stdout="", stderr=""))
    monkeypatch.setattr(gemod.Engine, "_load_worker", lambda self, *a: None)
    eng = gemod.Engine()
    eng.load("fake-probe-model", "NPU")
    assert len(calls) == 1 and "--npu-probe" in calls[0]
    assert eng.status()["load_state"] == "loading"


def test_non_npu_load_skips_probe(monkeypatch):
    _fake_model()
    monkeypatch.setattr(gemod.subprocess, "run", _fake_run(0))
    monkeypatch.setattr(gemod.Engine, "_load_worker", lambda self, *a: None)
    eng = gemod.Engine()
    eng.load("fake-probe-model", "CPU")
    assert eng.status()["load_state"] == "loading"
