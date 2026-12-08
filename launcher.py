"""Single entry point for the installed UI and its isolated worker processes."""

from __future__ import annotations

import sys


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "--batch-worker":
        sys.argv.pop(1)
        from roilook.worker import main as worker_main
        return worker_main()
    if command == "--preview-worker":
        sys.argv.pop(1)
        from roilook.preview import main as preview_main
        return preview_main()
    if command == "--live-worker":
        sys.argv.pop(1)
        from roilook.live_worker import main as live_main
        return live_main()
    if command == "--fullbody-worker":
        sys.argv.pop(1)
        from roilook.fullbody_worker import main as fullbody_main
        return fullbody_main()
    if command == "--multichar-cli":
        sys.argv.pop(1)
        from roilook.multichar_cli import main as multichar_main
        return multichar_main()
    if command == "--health-check":
        from PySide6.QtWidgets import QApplication
        from roilook.app import MainWindow
        app = QApplication([])
        window = MainWindow()
        healthy = window.windowTitle().startswith("ร้อยลุค Studio") and window.tabs.count() == 10
        window.close()
        app.quit()
        return 0 if healthy else 1
    from roilook.app import main as app_main
    return app_main()


if __name__ == "__main__":
    raise SystemExit(main())
