"""Set up Tesseract OCR for MD Studio (Windows, first run only).

Tesseract is the fallback engine: Windows OCR is used first when it is
available. This script tries several routes and prints the exact reason each
one failed, so a blocked network is obvious instead of a generic error.

Routes, in order:
  1. winget  (winget install UB-Mannheim.TesseractOCR)
  2. the UB Mannheim installer over HTTPS with a browser user agent
  3. Chocolatey, if it is installed
  4. a printed manual instruction with the exact link
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
TARGET = BASE / "tesseract"
MARKER = BASE / ".ocr-ready"

INSTALLER_URL = "https://digi.bib.uni-mannheim.de/tesseract/tesseract-ocr-w64-setup-5.4.0.20240606.exe"
MIRROR_URL = "https://digi.bib.uni-mannheim.de/tesseract/tesseract-ocr-w64-setup-5.3.3.20231005.exe"
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def find_existing() -> str | None:
    """Return a working tesseract command if one is already usable."""
    candidates = [
        os.environ.get("TESSERACT_CMD", ""),
        str(TARGET / "tesseract.exe"),
        str(TARGET / "Library" / "bin" / "tesseract.exe"),
        "C:\\Program Files\\Tesseract-OCR\\tesseract.exe",
        "C:\\Program Files (x86)\\Tesseract-OCR\\tesseract.exe",
        "tesseract",
    ]
    for exe in candidates:
        if not exe:
            continue
        try:
            result = subprocess.run([exe, "--list-langs"], capture_output=True, timeout=30)
            text = (result.stdout + result.stderr).decode("utf-8", "replace")
            if "ara" in text or "eng" in text:
                return exe
        except Exception:
            continue
    return None


def windows_ocr_status() -> tuple[bool, str]:
    """(has_arabic, human readable detail) for the Windows OCR engine."""
    module = None
    import_error = ""
    for name in ("winrt.windows.media.ocr", "winsdk.windows.media.ocr"):
        try:
            module = __import__(name, fromlist=["OcrEngine"])
            break
        except Exception as exc:  # noqa: BLE001
            import_error += f"{name}: {type(exc).__name__}: {exc}\n    "
    if module is None:
        return False, "the Windows OCR Python binding could not be imported:\n    " + import_error.strip()

    try:
        engine = module.OcrEngine
        tags = [str(lang.language_tag) for lang in engine.available_recognizer_languages]
    except ModuleNotFoundError as exc:
        return False, ("the binding is incomplete: %s is missing. Reinstall it with "
                       "pip install --only-binary=:all: -r requirements-ocr-windows.txt" % exc.name)
    except Exception as exc:  # noqa: BLE001
        return False, f"the binding imported but the language list could not be read: {type(exc).__name__}: {exc}"

    if not tags:
        return False, "Windows OCR reports no recognizer languages installed at all."
    arabic = [t for t in tags if t.lower().startswith("ar")]
    if arabic:
        return True, "recognizer languages: " + ", ".join(tags)
    return False, "recognizer languages: " + ", ".join(tags) + " (no Arabic)"


def _run(cmd: list[str], timeout: int = 900) -> tuple[bool, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except FileNotFoundError:
        return False, "not installed"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace").strip()
    return proc.returncode == 0, (out.splitlines()[-1] if out else f"exit code {proc.returncode}")


def try_winget() -> tuple[bool, str]:
    ok, detail = _run([
        "winget", "install", "--id", "UB-Mannheim.TesseractOCR", "-e", "--silent",
        "--accept-package-agreements", "--accept-source-agreements",
    ])
    if ok and find_existing():
        return True, "installed with winget"
    return False, detail


def download(url: str, destination: Path) -> None:
    request = urllib.request.Request(url, headers={
        "User-Agent": BROWSER_UA,
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://github.com/UB-Mannheim/tesseract/wiki",
    })
    with urllib.request.urlopen(request, timeout=120) as response, open(destination, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        step = 0
        while True:
            chunk = response.read(1024 * 256)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                pct = int(done * 100 / total)
                if pct >= step + 20:
                    step = pct - (pct % 20)
                    print("    %d%%" % pct, flush=True)


def try_download(url: str, label: str) -> tuple[bool, str]:
    print("  Downloading from %s ..." % label, flush=True)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            installer = Path(tmp) / "tesseract-setup.exe"
            download(url, installer)
            TARGET.mkdir(parents=True, exist_ok=True)
            ok, detail = _run([str(installer), "/S", "/D=%s" % TARGET])
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code} {exc.reason}"
    except urllib.error.URLError as exc:
        return False, f"network error: {exc.reason}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"
    if find_existing():
        return True, "installed from %s" % label
    return False, "installer ran but tesseract.exe was not found (%s)" % detail


def try_choco() -> tuple[bool, str]:
    if not shutil.which("choco"):
        return False, "not installed"
    ok, detail = _run(["choco", "install", "tesseract", "-y", "--no-progress"])
    if ok and find_existing():
        return True, "installed with Chocolatey"
    return False, detail


def main() -> int:
    print("  Checking what OCR this machine already has...")

    arabic, detail = windows_ocr_status()
    if arabic:
        print("  Windows OCR has Arabic (%s)." % detail)
        print("  Tesseract is not needed. Not downloading it.")
        MARKER.write_text("windows", encoding="utf-8")
        return 0
    print("  Windows OCR cannot do Arabic here: %s" % detail)

    existing = find_existing()
    if existing:
        print("  Tesseract already available: %s" % existing)
        MARKER.write_text("ok", encoding="utf-8")
        return 0

    if os.name != "nt":
        print("  Automatic setup is for Windows. Install Tesseract and put it on PATH.")
        return 0

    attempts = [
        ("winget", try_winget),
        ("UB Mannheim installer", lambda: try_download(INSTALLER_URL, "digi.bib.uni-mannheim.de")),
        ("alternate version", lambda: try_download(MIRROR_URL, "digi.bib.uni-mannheim.de (5.3.3)")),
        ("Chocolatey", try_choco),
    ]
    for name, attempt in attempts:
        print("  Trying %s ..." % name, flush=True)
        ok, detail = attempt()
        if ok:
            print("  Tesseract ready: %s" % detail)
            MARKER.write_text("ok", encoding="utf-8")
            return 0
        print("    failed: %s" % detail)

    print("")
    print("  Tesseract could not be installed automatically.")
    print("  This is not fatal: MD Studio still works, and Windows OCR is used for English text.")
    print("  To add Tesseract by hand, install it from:")
    print("    https://github.com/UB-Mannheim/tesseract/wiki")
    print("  then run install.bat again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
