# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for LocArc (onedir, windowed).

Build from the repository root:

    python -m PyInstaller --noconfirm --clean locarc.spec

The output is written to ``dist/LocArc/`` and can be zipped and shipped
as-is. Paths in ``datas`` are resolved relative to this spec file, so the spec
must stay in the repository root.
"""

from PyInstaller.utils.hooks import collect_all

# Inference runs in-process through OpenVINO GenAI, so the runtime (core,
# GenAI and tokenizers, incl. their native plugin DLLs) ships with the app.
_ov_bins, _ov_datas, _ov_hidden = collect_all("openvino")
_genai_bins, _genai_datas, _genai_hidden = collect_all("openvino_genai")
_tok_bins, _tok_datas, _tok_hidden = collect_all("openvino_tokenizers")

a = Analysis(
    ["locarc.py"],
    pathex=[],
    binaries=_ov_bins + _genai_bins + _tok_bins,
    datas=[("app/static", "app/static"), ("app/linux_window.py", "app/linux_window.py")]
    + _ov_datas + _genai_datas + _tok_datas,
    hiddenimports=_ov_hidden + _genai_hidden + _tok_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Training/serving stacks the app never imports; keep them out to stay lean.
    excludes=[
        "transformers",
        "tokenizers",
        "scipy",
        "pandas",
        "sklearn",
        "torch",
        "tensorflow",
        "jax",
        "flax",
        "sentencepiece",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LocArc",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LocArc",
)
