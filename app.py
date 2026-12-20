"""MD Studio - turn files into clean Markdown, on your own machine.

Conversion engine: Microsoft markitdown (https://github.com/microsoft/markitdown).
OCR: Windows OCR (Windows.Media.Ocr) when it has Arabic, otherwise Tesseract 5 (ara+eng),
used for images and for scanned PDFs.
Server: FastAPI + uvicorn, bound to 127.0.0.1 only.

Nothing is uploaded anywhere. There are no accounts, no analytics and no
outbound network calls while the app runs.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import uuid
import webbrowser
import zipfile
from pathlib import Path

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from markitdown import MarkItDown

import ocr_engines

BASE_DIR = Path(__file__).resolve().parent
HOST = "127.0.0.1"
DEFAULT_PORT = 8765

# 500 MB per file. Uploads are streamed to a temp file, so memory use does
# not grow with the file size; this is a sanity limit, not a memory limit.
MAX_FILE_BYTES = 500 * 1024 * 1024
MAX_BATCH_BYTES = 2 * 1024 * 1024 * 1024
MAX_FILES_PER_BATCH = 300
MAX_OCR_PAGES = 300

def _data_dir() -> Path:
    """Where settings and temp files live.

    Running from source: next to the app. Running as a PyInstaller build:
    %LOCALAPPDATA%\MD Studio, because the bundle folder is temporary.
    """
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "MD Studio"
        base.mkdir(parents=True, exist_ok=True)
        return base
    return BASE_DIR


DATA_DIR = _data_dir()
SETTINGS_PATH = DATA_DIR / "settings.json"
WORK_ROOT = Path(tempfile.gettempdir()) / "md-studio-jobs"

SUPPORTED = {
    ".docx": "Word", ".pdf": "PDF", ".xlsx": "Excel", ".xls": "Excel (legacy)",
    ".pptx": "PowerPoint", ".csv": "CSV", ".tsv": "TSV", ".txt": "Text",
    ".md": "Markdown", ".json": "JSON", ".xml": "XML", ".html": "HTML",
    ".htm": "HTML", ".epub": "EPUB", ".ipynb": "Jupyter notebook",
    ".zip": "ZIP archive", ".msg": "Outlook message",
    ".png": "Image", ".jpg": "Image", ".jpeg": "Image",
}
IMAGE_EXT = {".png", ".jpg", ".jpeg"}
NEEDS_WORD = {".doc", ".odt", ".rtf", ".pages"}

ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
LATIN_RE = re.compile(r"[A-Za-z0-9]")
WORD_RE = re.compile(r"[\u0600-\u06FF]+")
REVERSED_HINTS = {"نم", "يف", "نأ", "ىلإ", "نع", "اذه", "يتلا", "عم", "ةرضاحملا"}
NORMAL_HINTS = {"من", "في", "أن", "إلى", "عن", "هذا", "التي", "مع", "المحاضرة"}


class ConvertError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


# --------------------------------------------------------------------------
# Settings (vault folder, front matter toggle, recent list)
# --------------------------------------------------------------------------
_settings_lock = threading.Lock()


def load_settings() -> dict:
    with _settings_lock:
        if SETTINGS_PATH.exists():
            try:
                data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        else:
            data = {}
    data.setdefault("vault_dir", "")
    data.setdefault("front_matter", False)
    data.setdefault("engine", "auto")
    data.setdefault("recent", [])
    return data


def save_settings(data: dict) -> None:
    with _settings_lock:
        SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def vault_status(path_str: str) -> dict:
    if not path_str:
        return {"configured": False, "ok": False, "message": "No folder set."}
    path = Path(path_str).expanduser()
    if not path.exists():
        return {"configured": True, "ok": False, "path": str(path), "message": f"Folder not found: {path}"}
    if not path.is_dir():
        return {"configured": True, "ok": False, "message": f"Not a folder: {path}"}
    try:
        probe = path / f".md-studio-write-test-{uuid.uuid4().hex[:8]}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except Exception as exc:
        return {"configured": True, "ok": False, "message": f"Folder is not writable: {exc}"}
    return {"configured": True, "ok": True, "path": str(path), "message": f"Saving into {path}"}


def save_to_vault_file(source: Path, stem: str, settings: dict) -> dict | None:
    """Copy an already written .md file into the vault folder."""
    vault = (settings.get("vault_dir") or "").strip()
    if not vault:
        return None
    status = vault_status(vault)
    if not status.get("ok"):
        return {"saved": False, "error": status.get("message", "Folder unavailable")}
    folder = Path(vault).expanduser()
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).strip() or "note"
    target = folder / f"{safe}.md"
    counter = 2
    while target.exists():
        target = folder / f"{safe} ({counter}).md"
        counter += 1
    try:
        shutil.copyfile(source, target)
    except Exception as exc:
        return {"saved": False, "error": f"Could not write: {exc}"}
    return {"saved": True, "path": str(target)}


def save_to_vault(markdown: str, stem: str, settings: dict) -> dict | None:
    """Write the .md into the configured folder. Returns info or None."""
    vault = (settings.get("vault_dir") or "").strip()
    if not vault:
        return None
    status = vault_status(vault)
    if not status.get("ok"):
        return {"saved": False, "error": status.get("message", "Folder unavailable")}
    folder = Path(vault).expanduser()
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).strip() or "note"
    target = folder / f"{safe}.md"
    counter = 2
    while target.exists():
        target = folder / f"{safe} ({counter}).md"
        counter += 1
    try:
        target.write_text(markdown, encoding="utf-8")
    except Exception as exc:
        return {"saved": False, "error": f"Could not write: {exc}"}
    return {"saved": True, "path": str(target)}


# --------------------------------------------------------------------------
# OCR (Windows OCR and Tesseract, both optional)
# --------------------------------------------------------------------------
def ocr_engine_names(notes: list[str]) -> list[str]:
    """Which OCR engines actually ran, taken from the notes of one conversion."""
    found: list[str] = []
    for note in notes:
        if note in {"ocr_windows", "ocr_pdf_windows"} and "windows-ocr" not in found:
            found.append("windows-ocr")
        elif note in {"ocr_tesseract", "ocr_pdf_tesseract"} and "tesseract-ocr" not in found:
            found.append("tesseract-ocr")
    return found


def ocr_image_file(path: Path, engine: str) -> tuple[str, float, str]:
    if not engine:
        raise ConvertError(
            "ocr_unavailable",
            "No OCR engine is available. Run setup_ocr.bat to add Tesseract, or add the Arabic "
            "language pack for Windows OCR, then try again.",
            503,
        )
    try:
        return ocr_engines.ocr_image(path, engine)
    except Exception as exc:  # noqa: BLE001
        raise ConvertError("ocr_failed", f"OCR failed ({type(exc).__name__}: {exc})", 500) from exc


def ocr_pdf(path: Path, engine: str, progress=None) -> tuple[str, int, str]:
    if not engine:
        raise ConvertError(
            "ocr_unavailable",
            "This PDF has no text layer and no OCR engine is available. Run setup_ocr.bat once, then try again.",
            503,
        )
    try:
        return ocr_engines.ocr_pdf_pages(path, engine, progress=progress, max_pages=MAX_OCR_PAGES)
    except ConvertError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ConvertError("ocr_failed", f"OCR failed ({type(exc).__name__}: {exc})", 500) from exc


def pdf_page_count(path: Path) -> int:
    try:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(str(path))
        try:
            return len(doc)
        finally:
            doc.close()
    except Exception:
        return 0


# --------------------------------------------------------------------------
# Arabic PDF text order (markitdown's PDF reader returns glyphs left to right)
# --------------------------------------------------------------------------
def _expand_presentation_forms(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if 0xFB50 <= code <= 0xFDFF or 0xFE70 <= code <= 0xFEFF:
            base = unicodedata.normalize("NFKC", ch)
            out.append(base[::-1] if len(base) > 1 else base)
        else:
            out.append(ch)
    return "".join(out)


def _reverse_keep_latin(line: str) -> str:
    reversed_line = line[::-1]
    out, index = [], 0
    while index < len(reversed_line):
        match = re.match(r"[A-Za-z0-9][A-Za-z0-9 .,:/%+\-–]*", reversed_line[index:])
        if match:
            out.append(match.group(0)[::-1])
            index += len(match.group(0))
        else:
            out.append(reversed_line[index])
            index += 1
    return "".join(out)


def _repair_hamza_lam(text: str) -> str:
    return re.sub(r"ا([أإآ])ل", lambda m: "ا" + "ل" + m.group(1), text)


def _tidy_line_end(text: str) -> str:
    stripped = text.strip()
    if stripped and stripped[0] in ".،,؛;:!?؟":
        rest = stripped[1:].lstrip()
        if rest and ARABIC_RE.match(rest):
            return rest + stripped[0]
    return stripped


def fix_rtl_line(line: str) -> str:
    text = _expand_presentation_forms(line.strip())
    if not text:
        return ""
    arabic = len(ARABIC_RE.findall(text))
    latin = len(LATIN_RE.findall(text))
    if arabic < 2 or arabic <= latin:
        return text
    return _tidy_line_end(_repair_hamza_lam(_reverse_keep_latin(text)))


def text_looks_reversed(text: str) -> bool:
    words = WORD_RE.findall(text)
    if not words:
        return False
    return sum(1 for w in words if w in REVERSED_HINTS) > sum(1 for w in words if w in NORMAL_HINTS)


def fix_rtl_text(text: str) -> str:
    lines = [fix_rtl_line(line) for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# --------------------------------------------------------------------------
# Conversion of one file
# --------------------------------------------------------------------------
_engine = MarkItDown()


def _stream_text(path: Path, display_name: str, opts: dict) -> dict:
    """Copy a very large .txt/.md file into a Markdown file in chunks."""
    out_path = Path(tempfile.mkstemp(suffix=".md")[1])
    chars = 0
    words = 0
    carry = ""
    with open(path, "rb") as src, open(out_path, "w", encoding="utf-8") as dst:
        if opts.get("front_matter"):
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
            dst.write('---\nsource: "%s"\nconverted: %s\nengine: markitdown\n---\n\n' % (display_name, stamp))
        while True:
            chunk = src.read(4 * 1024 * 1024)
            if not chunk:
                break
            text = chunk.decode("utf-8", "replace")
            dst.write(text)
            chars += len(text)
            words += len((carry + text).split()) - len(carry.split()) if carry else len(text.split())
            carry = text[-200:]
    return {
        "markdown": None,
        "stream_path": out_path,
        "filename": display_name,
        "ext": path.suffix.lower(),
        "chars": chars,
        "words": words,
        "pages": 0,
        "notes": ["direct_text"],
        "warnings": [],
    }


MAX_ZIP_ENTRIES = 300
MAX_ZIP_DEPTH = 2


def _convert_zip(path: Path, display_name: str, opts: dict, depth: int = 0, progress=None) -> dict:
    """Expand a zip ourselves and convert every entry, then merge into one document."""
    notes: list[str] = ["zip"]
    parts: list[str] = [f"Content from the zip file `{display_name}`"]
    skipped: list[str] = []
    entries_done = 0
    workdir = Path(tempfile.mkdtemp(prefix="mdstudio-zip-"))
    try:
        with zipfile.ZipFile(path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            infos.sort(key=lambda i: i.filename.lower())
            for info in infos[:MAX_ZIP_ENTRIES]:
                name = info.filename
                if name.startswith("__MACOSX/") or "/._" in name or name.startswith("."):
                    continue
                entry_ext = Path(name).suffix.lower()
                if entry_ext == ".zip":
                    if depth + 1 >= MAX_ZIP_DEPTH:
                        parts.append(f"## File: {name}\n\n_Skipped: a zip inside a zip (only one level is expanded)._")
                        skipped.append(name)
                        continue
                    if info.file_size > MAX_FILE_BYTES:
                        parts.append(f"## File: {name}\n\n_Skipped: larger than {MAX_FILE_BYTES // (1024*1024)} MB._")
                        skipped.append(name)
                        continue
                    inner = workdir / f"inner-{entries_done}.zip"
                    with zf.open(info) as src, open(inner, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    try:
                        sub = _convert_zip(inner, name, opts, depth + 1)
                        body = sub["markdown"] or ""
                    except ConvertError as exc:
                        body = f"_Skipped: {exc.message}_"
                        skipped.append(name)
                    parts.append(f"## File: {name}\n\n{body}")
                    entries_done += 1
                    continue
                if entry_ext not in SUPPORTED:
                    reason = "markitdown cannot read this file type"
                    if entry_ext in NEEDS_WORD:
                        reason = "markitdown cannot read this type; save it as .docx first"
                    parts.append(f"## File: {name}\n\n_Skipped: {reason}._")
                    skipped.append(name)
                    continue
                if info.file_size > MAX_FILE_BYTES:
                    parts.append(f"## File: {name}\n\n_Skipped: larger than {MAX_FILE_BYTES // (1024*1024)} MB._")
                    skipped.append(name)
                    continue
                target = workdir / f"entry-{entries_done}{entry_ext}"
                with zf.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                try:
                    result = convert_path(target, name, opts, progress=None)
                    body = result.get("markdown")
                    if body is None and result.get("stream_path"):
                        body = Path(result["stream_path"]).read_text(encoding="utf-8", errors="replace")
                        Path(result["stream_path"]).unlink(missing_ok=True)
                    parts.append(f"## File: {name}\n\n{body.strip()}")
                    notes.extend(result.get("notes", []))
                except ConvertError as exc:
                    parts.append(f"## File: {name}\n\n_Skipped: {exc.message}_")
                    skipped.append(name)
                except Exception as exc:  # noqa: BLE001
                    parts.append(f"## File: {name}\n\n_Skipped: {type(exc).__name__}: {exc}_")
                    skipped.append(name)
                finally:
                    target.unlink(missing_ok=True)
                entries_done += 1
            if len(infos) > MAX_ZIP_ENTRIES:
                parts.append(f"_Only the first {MAX_ZIP_ENTRIES} entries of {len(infos)} were converted._")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    markdown = "\n\n".join(parts).strip()
    if skipped:
        notes.append(f"zip_skipped_{len(skipped)}")
    return {
        "markdown": markdown,
        "filename": display_name,
        "ext": ".zip",
        "chars": len(markdown),
        "words": len(markdown.split()),
        "pages": 0,
        "notes": notes,
        "warnings": [],
    }


def convert_path(path: Path, display_name: str, opts: dict, progress=None) -> dict:
    ext = path.suffix.lower()
    if ext in NEEDS_WORD:
        raise ConvertError(
            "needs_word",
            f"markitdown cannot read '{ext}' files. Open the file in Word, save it as .docx, then convert that.",
            415,
        )
    if ext not in SUPPORTED:
        raise ConvertError(
            "unsupported_type",
            f"'{ext or 'no extension'}' is not a format markitdown reads.",
            415,
        )

    warnings: list[str] = []
    notes: list[str] = []
    pages = 0

    engine, _note = ocr_engines.pick_engine(opts.get("engine", "auto"))

    if ext == ".zip":
        return _convert_zip(path, display_name, opts)

    if ext in IMAGE_EXT:
        text, seconds, fallback_note = ocr_image_file(path, engine)
        if not text:
            raise ConvertError("empty_result", "No text was found in the image.", 422)
        markdown = text
        notes.append("ocr_" + engine if engine else "ocr")
        if fallback_note:
            notes.append("ocr_fallback")
            warnings.append(fallback_note)
        pages = 1
    elif ext in {".txt", ".md"} and path.stat().st_size > 20 * 1024 * 1024:
        # Very large plain-text files are streamed straight to the .md file:
        # markitdown would run charset detection over the whole file, and
        # holding 100 MB+ of text in memory twice is wasteful.
        return _stream_text(path, display_name, opts)
    else:
        try:
            markdown = _engine.convert(str(path)).text_content or ""
        except Exception as exc:  # noqa: BLE001
            raise ConvertError("engine_error", f"markitdown could not read this file ({type(exc).__name__}: {exc})", 422) from exc

        if str(path) in markdown:
            markdown = markdown.replace(str(path), display_name)

        if ext == ".pdf":
            pages = pdf_page_count(path)
            dense_enough = len(markdown.strip()) >= max(40, 25 * max(1, pages))
            if not dense_enough:
                if engine:
                    text, total, fallback_note = ocr_pdf(path, engine, progress=progress)
                    pages = total
                    if text.strip():
                        markdown = text
                        notes.append("ocr_pdf_" + engine)
                        if fallback_note:
                            notes.append("ocr_fallback")
                            warnings.append(fallback_note)
                    else:
                        raise ConvertError("empty_result", "No text was found, even with OCR.", 422)
                else:
                    raise ConvertError(
                        "ocr_unavailable",
                        "This PDF has no text layer and no OCR engine is available. Run setup_ocr.bat once, then try again.",
                        503,
                    )
            elif opts.get("fix_rtl", True) and ARABIC_RE.search(markdown) and text_looks_reversed(markdown):
                markdown = fix_rtl_text(markdown)
                notes.append("rtl_fixed")

    markdown = markdown.replace("\r\n", "\n").strip()
    if not markdown:
        raise ConvertError("empty_result", "No text came out of this file.", 422)

    if opts.get("front_matter"):
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        lines = ["---", f'source: "{display_name}"', f"converted: {stamp}"]
        if pages:
            lines.append(f"pages: {pages}")
        lines.append("engine: markitdown" + "".join(" + " + name for name in ocr_engine_names(notes)))
        lines.append("---")
        markdown = "\n".join(lines) + "\n\n" + markdown

    return {
        "markdown": markdown,
        "filename": display_name,
        "ext": ext,
        "chars": len(markdown),
        "words": len(markdown.split()),
        "pages": pages,
        "notes": notes,
        "warnings": warnings,
    }


# --------------------------------------------------------------------------
# Jobs
# --------------------------------------------------------------------------
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def _new_job(total: int, opts: dict) -> str:
    job_id = uuid.uuid4().hex[:12]
    folder = WORK_ROOT / job_id
    folder.mkdir(parents=True, exist_ok=True)
    with _jobs_lock:
        _jobs[job_id] = {
            "id": job_id,
            "folder": folder,
            "status": "running",
            "total": total,
            "done": 0,
            "files": [],
            "zip": None,
            "merged": None,
            "started": time.time(),
            "opts": opts,
        }
    return job_id


def _job_public(job: dict) -> dict:
    return {
        "id": job["id"],
        "status": job["status"],
        "total": job["total"],
        "done": job["done"],
        "files": job["files"],
        "has_zip": job["zip"] is not None,
        "merged": job.get("merged") is not None,
        "merged_name": job["merged"].name if job.get("merged") else None,
        "elapsed": round(time.time() - job["started"], 1),
    }


def _unique_name(name: str, used: set[str]) -> str:
    candidate = name
    stem, suffix = Path(name).stem, Path(name).suffix
    counter = 2
    while candidate.lower() in used:
        candidate = f"{stem} ({counter}){suffix}"
        counter += 1
    used.add(candidate.lower())
    return candidate


def _merge_outputs(folder: Path, outputs: list[tuple[str, Path]]) -> Path:
    """Join the converted files into one document, one heading per file.

    Shape: "# file name", a blank line, the file's Markdown, then a blank line
    before the next heading. Files are joined in the order they were added.
    """
    merged_path = folder / "all.md"
    parts: list[str] = []
    for md_name, out_path in outputs:
        try:
            body = out_path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        heading = "# " + Path(md_name).stem
        parts.append(heading + "\n\n" + body)
    merged_path.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    return merged_path


def run_job(job_id: str, items: list[tuple[Path, str, str]]) -> None:
    job = _jobs[job_id]
    settings = load_settings()
    used_names: set[str] = set()
    outputs: list[tuple[str, Path]] = []

    for index, (temp_path, display_name, rel_path) in enumerate(items):
        entry = {
            "index": index,
            "name": display_name,
            "rel_path": rel_path,
            "status": "converting",
            "pages_done": 0,
            "pages_total": 0,
            "chars": 0,
            "error": None,
            "vault": None,
            "md_name": None,
        }
        job["files"].append(entry)

        def progress(done: int, total: int, entry=entry) -> None:
            entry["pages_done"] = done
            entry["pages_total"] = total

        try:
            result = convert_path(temp_path, display_name, job["opts"], progress=progress)
            md_name = _unique_name(Path(display_name).stem + ".md", used_names)
            out_path = job["folder"] / md_name
            if result.get("stream_path"):
                shutil.move(result["stream_path"], out_path)
                vault_source = None
            else:
                out_path.write_text(result["markdown"], encoding="utf-8")
                vault_source = result["markdown"]
            outputs.append((md_name, out_path))

            entry.update({
                "status": "done",
                "chars": result["chars"],
                "pages_total": result["pages_total"] if "pages_total" in result else result["pages"],
                "pages_done": result["pages"] if result["pages"] else entry["pages_done"],
                "notes": result["notes"],
                "warnings": result.get("warnings", []),
                "md_name": md_name,
            })

            if vault_source is None:
                vault = save_to_vault_file(out_path, Path(display_name).stem, settings)
            else:
                vault = save_to_vault(vault_source, Path(display_name).stem, settings)
            if vault:
                entry["vault"] = vault
        except ConvertError as exc:
            entry.update({"status": "failed", "error": exc.message})
        except Exception as exc:  # noqa: BLE001
            entry.update({"status": "failed", "error": f"{type(exc).__name__}: {exc}"})
        finally:
            temp_path.unlink(missing_ok=True)
            job["done"] = index + 1

    # one merged document, or a zip of everything that worked
    if outputs and job["opts"].get("merge"):
        job["merged"] = _merge_outputs(job["folder"], outputs)
    elif outputs:
        zip_path = job["folder"] / "md-studio-output.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for md_name, out_path in outputs:
                zf.write(out_path, arcname=md_name)
        job["zip"] = zip_path
        job["single"] = outputs[0][1] if len(outputs) == 1 else None
    job["status"] = "done"
    job["finished"] = time.time()

    # recent list
    settings = load_settings()
    recent = settings.get("recent", [])
    for md_name, _ in outputs[:5]:
        recent.insert(0, {"name": md_name, "time": time.strftime("%Y-%m-%d %H:%M")})
    settings["recent"] = recent[:8]
    save_settings(settings)


# --------------------------------------------------------------------------
# Web app
# --------------------------------------------------------------------------
app = FastAPI(title="MD Studio", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html", media_type="text/html; charset=utf-8")


@app.get("/api/health")
def health() -> dict:
    settings = load_settings()
    engines = ocr_engines.describe()
    chosen, note = ocr_engines.pick_engine(settings.get("engine", "auto"))
    return {
        "ok": True,
        "engine": "markitdown",
        "ocr": bool(chosen),
        "ocr_engine": chosen,
        "ocr_note": note,
        "engines": engines,
        "engine_setting": settings.get("engine", "auto"),
        "max_mb": MAX_FILE_BYTES // (1024 * 1024),
        "vault": vault_status(settings.get("vault_dir", "")),
        "front_matter": settings.get("front_matter", False),
        "recent": settings.get("recent", []),
    }


class SettingsIn(BaseModel):
    vault_dir: str | None = None
    front_matter: bool | None = None
    engine: str | None = None


@app.post("/api/settings")
def update_settings(payload: SettingsIn) -> dict:
    settings = load_settings()
    if payload.vault_dir is not None:
        settings["vault_dir"] = payload.vault_dir.strip()
    if payload.front_matter is not None:
        settings["front_matter"] = bool(payload.front_matter)
    if payload.engine is not None:
        settings["engine"] = payload.engine if payload.engine in {"auto", "windows", "tesseract"} else "auto"
    save_settings(settings)
    chosen, note = ocr_engines.pick_engine(settings.get("engine", "auto"))
    return {
        "ok": True,
        "vault": vault_status(settings["vault_dir"]),
        "front_matter": settings["front_matter"],
        "engine_setting": settings.get("engine", "auto"),
        "engine": chosen,
        "note": note,
    }


@app.post("/api/convert")
async def convert(
    files: list[UploadFile] = File(...),
    paths: list[str] = Form(default=[]),
    fix_rtl: str = Form("1"),
    front_matter: str = Form("0"),
    merge: str = Form("0"),
    engine: str = Form(""),
) -> JSONResponse:
    if len(files) > MAX_FILES_PER_BATCH:
        return JSONResponse(status_code=413, content={"ok": False, "error": {
            "code": "too_many", "message": f"A batch can hold up to {MAX_FILES_PER_BATCH} files."}})

    settings = load_settings()
    engine_choice = engine or settings.get("engine", "auto")
    opts = {"fix_rtl": fix_rtl != "0", "front_matter": front_matter == "1",
            "merge": merge == "1", "engine": engine_choice}
    staged: list[tuple[Path, str, str]] = []
    total = 0
    try:
        for index, upload in enumerate(files):
            name = Path(upload.filename or f"file-{index}").name
            rel = paths[index] if index < len(paths) and paths[index] else name
            suffix = Path(name).suffix.lower()
            fd, temp_name = tempfile.mkstemp(suffix=suffix)
            temp_path = Path(temp_name)
            size = 0
            with os.fdopen(fd, "wb") as out:
                while True:
                    chunk = await upload.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_FILE_BYTES:
                        out.close()
                        temp_path.unlink(missing_ok=True)
                        raise ConvertError(
                            "too_large",
                            f"'{name}' is larger than {MAX_FILE_BYTES // (1024*1024)} MB.",
                            413,
                        )
                    out.write(chunk)
            total += size
            if total > MAX_BATCH_BYTES:
                raise ConvertError("too_large", "This batch is larger than 2 GB in total.", 413)
            staged.append((temp_path, name, rel))
    except ConvertError as exc:
        for temp_path, _, _ in staged:
            temp_path.unlink(missing_ok=True)
        return JSONResponse(status_code=exc.status, content={"ok": False, "error": {"code": exc.code, "message": exc.message}})

    job_id = _new_job(len(staged), opts)
    threading.Thread(target=run_job, args=(job_id, staged), daemon=True).start()
    return JSONResponse(content={"ok": True, "job_id": job_id})


@app.get("/api/jobs/{job_id}")
def job_state(job_id: str) -> JSONResponse:
    job = _jobs.get(job_id)
    if not job:
        return JSONResponse(status_code=404, content={"ok": False, "error": {"code": "no_job", "message": "Unknown job."}})
    return JSONResponse(content={"ok": True, "job": _job_public(job)})


@app.get("/api/jobs/{job_id}/download")
def job_download(job_id: str) -> FileResponse:
    job = _jobs.get(job_id)
    if not job or (not job["zip"] and not job.get("merged")):
        return JSONResponse(status_code=404, content={"ok": False, "error": {"code": "no_zip", "message": "Nothing to download."}})
    merged = job.get("merged")
    if merged is not None:
        return FileResponse(merged, media_type="text/markdown; charset=utf-8", filename=merged.name)
    single = job.get("single")
    if single is not None:
        return FileResponse(single, media_type="text/markdown; charset=utf-8", filename=single.name)
    return FileResponse(job["zip"], media_type="application/zip", filename="md-studio-output.zip")


@app.get("/api/jobs/{job_id}/file/{index}")
def job_file(job_id: str, index: int) -> FileResponse:
    job = _jobs.get(job_id)
    if not job:
        return JSONResponse(status_code=404, content={"ok": False, "error": {"code": "no_job", "message": "Unknown job."}})
    entries = [f for f in job["files"] if f["index"] == index]
    if not entries or not entries[0].get("md_name"):
        return JSONResponse(status_code=404, content={"ok": False, "error": {"code": "no_file", "message": "No file."}})
    path = job["folder"] / entries[0]["md_name"]
    return FileResponse(path, media_type="text/markdown; charset=utf-8", filename=entries[0]["md_name"])


class PasteIn(BaseModel):
    text: str
    title: str = "pasted-note"


@app.post("/api/paste")
def paste(payload: PasteIn) -> JSONResponse:
    text = (payload.text or "").replace("\r\n", "\n").strip()
    if not text:
        return JSONResponse(status_code=400, content={"ok": False, "error": {"code": "empty", "message": "Nothing to convert."}})
    settings = load_settings()
    markdown = text
    if settings.get("front_matter"):
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        markdown = f'---\nsource: "{payload.title}"\nconverted: {stamp}\nengine: markitdown\n---\n\n{text}'
    vault = save_to_vault(markdown, payload.title or "pasted-note", settings)
    return JSONResponse(content={
        "ok": True,
        "markdown": markdown,
        "chars": len(markdown),
        "words": len(markdown.split()),
        "name": (payload.title or "pasted-note") + ".md",
        "vault": vault,
    })


@app.get("/api/engines")
def engines() -> JSONResponse:
    settings = load_settings()
    chosen, note = ocr_engines.pick_engine(settings.get("engine", "auto"))
    return JSONResponse(content={
        "ok": True,
        "engines": ocr_engines.describe(),
        "setting": settings.get("engine", "auto"),
        "chosen": chosen,
        "note": note,
    })


@app.post("/api/compare")
async def compare(file: UploadFile = File(...)) -> JSONResponse:
    """Run every available OCR engine on one image and return both texts."""
    data = await file.read()
    if not data:
        return JSONResponse(status_code=400, content={"ok": False, "error": {"code": "empty", "message": "The file is empty."}})
    suffix = Path(file.filename or "page.png").suffix.lower() or ".png"
    fd, temp_name = tempfile.mkstemp(suffix=suffix)
    temp_path = Path(temp_name)
    results: dict = {"ok": True, "file": Path(file.filename or "page.png").name, "engines": {}}
    image_path = None
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        pages = 0
        if suffix == ".pdf":
            import pypdfium2 as pdfium
            pages = pdf_page_count(temp_path)
            doc = pdfium.PdfDocument(str(temp_path))
            try:
                page_image = doc[0].render(scale=200 / 72).to_pil()
            finally:
                doc.close()
            image_path = Path(tempfile.mkstemp(suffix=".png")[1])
            page_image.save(image_path)
        else:
            image_path = temp_path

        info = ocr_engines.describe()
        for name in ("windows", "tesseract"):
            entry = {"available": info[name]["available"], "arabic": info[name]["arabic"], "reason": info[name]["reason"]}
            if info[name]["available"]:
                try:
                    text, seconds = ocr_engines.ocr_image(image_path, name)
                    entry.update({"text": text, "seconds": round(seconds, 1), "chars": len(text)})
                except Exception as exc:  # noqa: BLE001
                    entry.update({"error": f"{type(exc).__name__}: {exc}"})
            results["engines"][name] = entry
        if pages:
            results["pages"] = pages
        return JSONResponse(content=results)
    finally:
        temp_path.unlink(missing_ok=True)
        if image_path and image_path != temp_path:
            image_path.unlink(missing_ok=True)


def _free_port(start: int = DEFAULT_PORT) -> int:
    for port in range(start, start + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((HOST, port))
            except OSError:
                continue
            return port
    raise SystemExit("No free port between %d and %d" % (start, start + 39))


def main() -> None:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    port = int(os.environ.get("MD_STUDIO_PORT") or _free_port())
    url = f"http://{HOST}:{port}/"
    chosen, _note = ocr_engines.pick_engine(load_settings().get("engine", "auto"))
    print("=" * 62)
    print("  MD Studio  |  markitdown file -> Markdown converter")
    print(f"  Open: {url}")
    print(f"  OCR engine: {chosen or 'none available'}")
    print("  Keep this window open. Close it to stop the app.")
    print("=" * 62, flush=True)

    def _open_browser() -> None:
        time.sleep(1.2)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    if os.environ.get("MD_STUDIO_NO_BROWSER") != "1":
        threading.Thread(target=_open_browser, daemon=True).start()

    import uvicorn

    uvicorn.run(app, host=HOST, port=port, log_level="warning")


if __name__ == "__main__":
    main()
