"""Zero-setup runnable entrypoint for the Hybrid Ops Engine B2B demo."""

from __future__ import annotations

from pathlib import Path
import sys

SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from hybrid_ops.pipeline import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
