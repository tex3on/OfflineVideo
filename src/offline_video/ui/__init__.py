from __future__ import annotations

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    from offline_video.ui.app import main as _app_main

    return _app_main(argv)
