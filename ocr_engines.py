"""OCR engines for MD Studio: Windows OCR (Windows.Media.Ocr) and Tesseract.

Windows OCR is built into Windows 10 and 11 and is the engine PowerToys Text
Extractor uses. It needs a recognition language installed (Arabic comes with
the Arabic language pack). Tesseract is the fallback and ships with Arabic and
English data in tessdata/.

Nothing here is required for the app to start: every entry point reports what
is available instead of raising.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

_WINRT = None


def _winrt_modules():
    """Import the WinRT projection, whichever package is installed."""
    global _WINRT
    if _WINRT is not None:
        return _WINRT
    candidates = []
    # The modular PyWinRT packages are the maintained ones and publish wheels
    # for every supported Python, so they are tried first. winsdk is only a
    # last resort: its latest release has no wheel for Python 3.13.
    try:
        from winrt.windows.media.ocr import OcrEngine as W_OcrEngine
        from winrt.windows.globalization import Language as W_Language
        from winrt.windows.graphics.imaging import BitmapDecoder as W_Decoder
        from winrt.windows.storage import StorageFile as W_StorageFile, FileAccessMode as W_FileAccessMode
        candidates = [W_OcrEngine, W_Language, W_Decoder, W_StorageFile, W_FileAccessMode]
    except Exception:
        try:
            from winsdk.windows.media.ocr import OcrEngine as W_OcrEngine
            from winsdk.windows.globalization import Language as W_Language
            from winsdk.windows.graphics.imaging import BitmapDecoder as W_Decoder
            from winsdk.windows.storage import StorageFile as W_StorageFile, FileAccessMode as W_FileAccessMode
            candidates = [W_OcrEngine, W_Language, W_Decoder, W_StorageFile, W_FileAccessMode]
        except Exception:
            candidates = []
    _WINRT = candidates
    return _WINRT


# --------------------------------------------------------------------------
# Windows OCR
# --------------------------------------------------------------------------
_win_cache: dict | None = None


def windows_ocr_info() -> dict:
    """What Windows OCR can do on this machine."""
    global _win_cache
    if _win_cache is not None:
        return _win_cache

    info = {"available": False, "languages": [], "arabic": False, "reason": ""}
    if os.name != "nt":
        info["reason"] = "Windows OCR only exists on Windows."
        _win_cache = info
        return info

    modules = _winrt_modules()
    if not modules:
        info["reason"] = "The Windows OCR Python binding is not installed (pip install winrt-runtime winrt-Windows.Media.Ocr ...)."
        _win_cache = info
        return info

    OcrEngine = modules[0]
    try:
        langs = [str(lang.language_tag) for lang in OcrEngine.available_recognizer_languages]
    except ModuleNotFoundError as exc:
        info["reason"] = (
            "The Windows OCR binding is incomplete: %s is missing. "
            "Reinstall it with: pip install --only-binary=:all: -r requirements-ocr-windows.txt"
            % exc.name
        )
        info["binding_error"] = exc.name
        _win_cache = info
        return info
    except Exception as exc:  # noqa: BLE001
        info["reason"] = f"Could not read the Windows OCR language list: {type(exc).__name__}: {exc}"
        _win_cache = info
        return info

    info["languages"] = langs
    info["arabic"] = any(tag.lower().startswith("ar") for tag in langs)
    info["available"] = bool(langs)
    if not langs:
        info["reason"] = "Windows OCR has no recognition language installed."
    elif not info["arabic"]:
        info["reason"] = "Windows OCR is installed but has no Arabic language pack."
    _win_cache = info
    return info


async def _windows_ocr_async(path: Path, language_tag: str | None) -> str:
    modules = _winrt_modules()
    OcrEngine, Language, BitmapDecoder, StorageFile, FileAccessMode = modules

    file = await StorageFile.get_file_from_path_async(str(path))
    stream = await file.open_async(FileAccessMode.READ)
    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()

    engine = None
    if language_tag:
        try:
            engine = OcrEngine.try_create_from_language(Language(language_tag))
        except Exception:
            engine = None
    if engine is None:
        engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise RuntimeError("Windows OCR could not create an engine for this language.")

    result = await engine.recognize_async(bitmap)
    return "\n".join(line.text for line in result.lines).strip()


def windows_ocr_image(path: Path, language_tag: str | None = None) -> str:
    return asyncio.run(_windows_ocr_async(path, language_tag))


# --------------------------------------------------------------------------
# Tesseract
# --------------------------------------------------------------------------
def _candidate_tesseract() -> list[Path]:
    return [
        BASE_DIR / "tesseract" / "tesseract.exe",
        BASE_DIR / "tesseract" / "tesseract",
        BASE_DIR / "tesseract" / "Library" / "bin" / "tesseract.exe",
        Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
        Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
    ]


_tess_cache: dict | None = None


def tesseract_info() -> dict:
    global _tess_cache
    if _tess_cache is not None:
        return _tess_cache

    info = {"available": False, "exe": None, "langs": [], "use": "", "tessdata": "", "arabic": False}
    cmd = os.environ.get("TESSERACT_CMD")
    candidates: list[str] = []
    if cmd and Path(cmd).exists():
        candidates.append(cmd)
    candidates += [str(p) for p in _candidate_tesseract() if p.exists()]
    on_path = shutil.which("tesseract")
    if on_path:
        candidates.append(on_path)

    for exe in candidates:
        env = dict(os.environ)
        local_data = BASE_DIR / "tessdata"
        if local_data.is_dir():
            env["TESSDATA_PREFIX"] = str(local_data)
        try:
            out = subprocess.run([exe, "--list-langs"], capture_output=True, timeout=30, env=env)
            text = (out.stdout + out.stderr).decode("utf-8", "replace")
            langs = {line.strip() for line in text.splitlines()[1:] if line.strip() and " " not in line.strip()}
        except Exception:
            continue
        if not langs:
            continue
        info.update({
            "available": True,
            "exe": exe,
            "langs": sorted(langs),
            "use": "ara+eng" if {"ara", "eng"} <= langs else ("ara" if "ara" in langs else "eng"),
            "tessdata": env.get("TESSDATA_PREFIX", ""),
            "arabic": "ara" in langs,
        })
        break
    _tess_cache = info
    return info


def tesseract_image(path: Path) -> tuple[str, float]:
    info = tesseract_info()
    if not info["available"]:
        raise RuntimeError("Tesseract is not installed.")
    env = dict(os.environ)
    if info["tessdata"]:
        env["TESSDATA_PREFIX"] = info["tessdata"]
    started = time.time()
    proc = subprocess.run(
        [info["exe"], str(path), "stdout", "-l", info["use"], "--psm", "3"],
        capture_output=True, timeout=900, env=env,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[:300])
    return proc.stdout.decode("utf-8", "replace").strip(), time.time() - started


# --------------------------------------------------------------------------
# Engine selection
# --------------------------------------------------------------------------
def describe() -> dict:
    win = windows_ocr_info()
    tess = tesseract_info()
    return {
        "windows": {
            "available": win["available"],
            "arabic": win["arabic"],
            "languages": win["languages"],
            "reason": win["reason"],
        },
        "tesseract": {
            "available": tess["available"],
            "arabic": tess["arabic"],
            "languages": tess["langs"],
            "mode": tess["use"],
            "reason": "" if tess["available"] else "Tesseract is not installed.",
        },
    }


NO_ARABIC_NOTE = ("Windows OCR has no Arabic language pack on this machine, so only English text "
                  "will be read. Add Arabic to Windows language settings for Arabic pages.")


def default_engine() -> str:
    """Windows OCR with Arabic first, then Tesseract, then Windows OCR without Arabic."""
    win = windows_ocr_info()
    if win["available"] and win["arabic"]:
        return "windows"
    if tesseract_info()["available"]:
        return "tesseract"
    if win["available"]:
        return "windows"
    return ""


def pick_engine(requested: str | None) -> tuple[str, str]:
    """Resolve 'auto' or a named engine to a usable engine.

    Returns (engine, note). engine is 'windows', 'tesseract' or '' when
    nothing can run. Windows OCR without Arabic is still better than no OCR at
    all, so it is used with a note instead of refusing.
    """
    info = describe()
    requested = (requested or "auto").lower()
    win_ok = info["windows"]["available"]
    win_arabic = info["windows"]["arabic"]
    tess_ok = info["tesseract"]["available"]

    if requested == "windows":
        if win_ok:
            return "windows", ("" if win_arabic else NO_ARABIC_NOTE)
        if tess_ok:
            return "tesseract", "Windows OCR is not available here, so Tesseract was used."
        return "", ("Neither Windows OCR nor Tesseract is available. Run setup_ocr.bat, or add a "
                    "language pack for Windows OCR.")

    if requested == "tesseract":
        if tess_ok:
            return "tesseract", ""
        if win_ok:
            note = "Tesseract is not installed, so Windows OCR was used."
            if not win_arabic:
                note += " " + NO_ARABIC_NOTE
            return "windows", note
        return "", "Neither Tesseract nor Windows OCR is available. Run setup_ocr.bat."

    if win_ok and win_arabic:
        return "windows", ""
    if tess_ok:
        note = ""
        if win_ok and not win_arabic:
            note = "Windows OCR has no Arabic here, so Tesseract was used."
        return "tesseract", note
    if win_ok:
        return "windows", NO_ARABIC_NOTE
    return "", ("No OCR engine is available. Run setup_ocr.bat to add Tesseract, or add a language "
                "pack so Windows OCR can work.")


def ocr_image(path: Path, engine: str) -> tuple[str, float, str]:
    """Run one engine on one image. Returns (text, seconds, fallback_note).

    If Windows OCR is asked for and fails at runtime, the same image is retried
    with Tesseract and the note explains what happened.
    """
    if engine == "windows":
        started = time.time()
        try:
            text = windows_ocr_image(path, "ar-SA" if windows_ocr_info()["arabic"] else None)
            return text, time.time() - started, ""
        except Exception as exc:  # noqa: BLE001 - fall back, never fail the page
            if not tesseract_info()["available"]:
                raise RuntimeError(
                    "Windows OCR failed (%s: %s) and Tesseract is not installed." % (type(exc).__name__, exc)
                ) from exc
            text, seconds = tesseract_image(path)
            note = "Windows OCR failed (%s: %s), so Tesseract was used instead." % (type(exc).__name__, exc)
            return text, seconds, note
    text, seconds = tesseract_image(path)
    return text, seconds, ""


def ocr_pdf_pages(path: Path, engine: str, progress=None, max_pages: int = 300) -> tuple[str, int, str]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path))
    total = min(len(doc), max_pages)
    chunks: list[str] = []
    note = ""
    try:
        for index in range(total):
            page = doc[index]
            image = page.render(scale=200 / 72).to_pil()
            tmp = Path(tempfile.mkstemp(suffix=".png")[1])
            try:
                image.save(tmp)
                text, _, page_note = ocr_image(tmp, engine)
                if page_note and not note:
                    note = page_note
            finally:
                tmp.unlink(missing_ok=True)
            if text:
                chunks.append(text)
            if progress:
                progress(index + 1, total)
    finally:
        doc.close()
    return "\n\n".join(chunks), total, note
