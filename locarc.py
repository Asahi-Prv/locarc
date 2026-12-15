"""Entry point for LocArc (also used by PyInstaller)."""
import sys

from app.main import main

if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "--npu-probe":
        # Child-process NPU compile probe (see app.genai_engine.Engine.load):
        # load once in this throwaway process and report via exit code.
        from app.genai_engine import run_probe

        sys.exit(run_probe(sys.argv[2], sys.argv[3]))
    main()
