"""MD Studio launcher: runs the local server and sits in the system tray.

Start it with pythonw so no console window appears:
    pythonw launcher.py

Tray menu: Open MD Studio, Open vault folder, Quit.
Command line: --selftest (start, check, stop), --no-tray (run in the
foreground), --port N (force a port).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import traceback
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
ICON_RUNNING = BASE / "assets" / "mdstudio.ico"
ICON_STOPPED = BASE / "assets" / "mdstudio-stopped.ico"
LOG_PATH = BASE / "md-studio.log"


def log_line(message: str) -> None:
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception:
        pass


def log_exception(exc: BaseException) -> None:
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write("[%s] unhandled error: %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), exc))
            traceback.print_exc(file=handle)
    except Exception:
        pass


def configure_logging() -> None:
    """Set up plain logging ourselves.

    uvicorn's own LOGGING_CONFIG goes through logging.config.dictConfig and has
    raised "Unable to configure formatter 'default'" on new Pythons, so the app
    never hands it a dict to configure. One file handler for the log and one
    stream handler when there is a console (pythonw has none).
    """
    root = logging.getLogger()
    if getattr(root, "_md_studio_configured", False):
        return
    root.setLevel(logging.WARNING)
    formatter = logging.Formatter("[%(asctime)s] %(levelname)s %(name)s: %(message)s")
    try:
        file_handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except Exception:
        pass
    stream = getattr(sys, "stderr", None)
    if stream is not None:
        try:
            stream_handler = logging.StreamHandler(stream)
            stream_handler.setFormatter(formatter)
            root.addHandler(stream_handler)
        except Exception:
            pass
    root._md_studio_configured = True  # noqa: SLF001 - marker on our own root logger


def show_error_dialog(message: str) -> None:
    if os.name != "nt":
        print(message, file=sys.stderr)
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, "MD Studio", 0x10)
    except Exception:
        print(message, file=sys.stderr)


def wait_for_health(port: int, timeout: float = 60.0) -> bool:
    """Poll /api/health until the server answers, the way a user would wait."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            health(port, timeout=2)
            return True
        except Exception:
            time.sleep(0.7)
    return False


def open_when_ready(port: int, timeout: float = 60.0) -> None:
    if wait_for_health(port, timeout):
        webbrowser.open(f"http://{HOST}:{port}/")
    else:
        log_line("browser not opened: health did not answer within %ss" % int(timeout))


def find_free_port(start: int = DEFAULT_PORT, tries: int = 40) -> int:
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((HOST, port))
            except OSError:
                continue
            return port
    raise SystemExit("No free port between %d and %d" % (start, start + tries - 1))


class ServerThread(threading.Thread):
    """uvicorn in a background thread, so the tray stays responsive."""

    def __init__(self, port: int) -> None:
        super().__init__(daemon=True)
        self.port = port
        self.server = None
        configure_logging()
        try:
            self.server = self._make_server(port)
        except (ValueError, KeyError, TypeError) as exc:
            # A future uvicorn could still fail while configuring logging. Log it
            # once, disarm its default config and try exactly once more.
            log_line("uvicorn startup configuration failed: %s: %s" % (type(exc).__name__, exc))
            log_exception(exc)
            try:
                import uvicorn

                uvicorn.config.LOGGING_CONFIG = None
            except Exception:
                pass
            self.server = self._make_server(port)

    @staticmethod
    def _make_server(port: int):
        import uvicorn

        import app as md_app

        # log_config=None: uvicorn skips dictConfig entirely and keeps the
        # handlers we installed above. No access log, it is a local app.
        config = uvicorn.Config(
            md_app.app,
            host=HOST,
            port=port,
            log_config=None,
            access_log=False,
            log_level="warning",
        )
        return uvicorn.Server(config)

    def run(self) -> None:
        self.server.run()

    def wait_ready(self, timeout: float = 30.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if getattr(self.server, "started", False):
                return True
            if not self.is_alive():
                return False
            time.sleep(0.1)
        return False

    def stop(self) -> None:
        self.server.should_exit = True
        self.join(timeout=10)


def health(port: int, timeout: float = 5.0) -> dict:
    with urllib.request.urlopen(f"http://{HOST}:{port}/api/health", timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def vault_folder() -> str:
    try:
        settings = json.loads((BASE / "settings.json").read_text(encoding="utf-8"))
        return (settings.get("vault_dir") or "").strip()
    except Exception:
        return ""


def open_path(path: str) -> None:
    if not path:
        return
    if os.name == "nt":
        os.startfile(path)  # noqa: S606 - opening a local folder on purpose
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def load_image(path: Path):
    from PIL import Image

    return Image.open(path)


def build_menu(icon_holder: dict, server: ServerThread):
    import pystray

    url = f"http://{HOST}:{server.port}/"

    def on_open(icon, item):
        webbrowser.open(url)

    def on_vault(icon, item):
        folder = vault_folder()
        if folder and Path(folder).is_dir():
            open_path(folder)
        else:
            webbrowser.open(url)

    def on_quit(icon, item):
        try:
            server.stop()
        finally:
            icon.icon = load_image(ICON_STOPPED)
            icon.stop()

    return pystray.Menu(
        pystray.MenuItem("Open MD Studio", on_open, default=True),
        pystray.MenuItem("Open vault folder", on_vault),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", on_quit),
    )


def run_tray(server: ServerThread) -> int:
    import pystray

    holder: dict = {}
    icon = pystray.Icon(
        "md-studio",
        icon=load_image(ICON_RUNNING),
        title="MD Studio - running",
        menu=build_menu(holder, server),
    )
    holder["icon"] = icon
    icon.run()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="MD Studio launcher")
    parser.add_argument("--port", type=int, default=0, help="force a port")
    parser.add_argument("--no-tray", action="store_true", help="run without the tray icon")
    parser.add_argument("--selftest", action="store_true", help="start, check the server, stop")
    parser.add_argument("--open", action="store_true", help="open the browser once ready")
    args = parser.parse_args()

    port = args.port or find_free_port()
    log_line("MD Studio starting (Python %s, port %d)" % (sys.version.split()[0], port))
    server = ServerThread(port)
    server.start()
    ready = server.wait_ready()
    if not ready:
        log_line("server did not become ready")
        print("MD Studio could not start its local server.", file=sys.stderr)
        server.stop()
        return 1

    url = f"http://{HOST}:{port}/"
    if args.selftest:
        try:
            info = health(port)
            print("server ok on %s: ocr=%s engine=%s max_mb=%s"
                  % (url, info.get("ocr"), info.get("ocr_engine"), info.get("max_mb")))
        except Exception as exc:  # noqa: BLE001
            print("server did not answer: %s" % exc, file=sys.stderr)
            server.stop()
            return 1
        server.stop()
        print("stopped cleanly")
        return 0

    if args.open:
        threading.Thread(target=open_when_ready, args=(port,), daemon=True).start()

    if args.no_tray:
        print("MD Studio running on %s - press Ctrl+C to stop" % url, flush=True)
        try:
            while server.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            server.stop()
        return 0

    try:
        return run_tray(server)
    except Exception as exc:  # noqa: BLE001 - tray can fail on a locked-down session
        print("Tray icon unavailable (%s); running without it." % exc, file=sys.stderr)
        try:
            while server.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            server.stop()
        return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 - a pythonw crash must not be silent
        log_exception(exc)
        show_error_dialog(
            "MD Studio could not start.\n\n%s: %s\n\nDetails are in:\n%s"
            % (type(exc).__name__, exc, LOG_PATH)
        )
        sys.exit(1)
