import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "backend", ROOT / "paddleocr-service"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def load_helpers():
    spec = importlib.util.spec_from_file_location("backend_test_helpers", ROOT / "backend" / "tests" / "helpers.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["backend_test_helpers"] = mod
    spec.loader.exec_module(mod)
    return mod
