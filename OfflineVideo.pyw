from __future__ import annotations

import sys
from pathlib import Path


def _bootstrap_src() -> None:
    base_dir = Path(__file__).resolve().parent
    src_dir = str(base_dir / "src")
    if src_dir in sys.path:
        sys.path.remove(src_dir)
    sys.path.insert(0, src_dir)


if __name__ == "__main__":
    _bootstrap_src()
    from offline_video.ui.app import main

    raise SystemExit(main())
