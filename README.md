# MD Studio — files to Markdown, on your own machine

Drop files, a batch, or a whole folder into one page and get clean Markdown back: one `.md` per file, zipped, with a copy written into your Obsidian vault if you set one. Images and scanned PDFs go through OCR in Arabic and English.

The conversion engine is **[markitdown](https://github.com/microsoft/markitdown) from Microsoft**. OCR is **Windows OCR** when it has the Arabic language pack, and **Tesseract 5** with the Arabic and English models otherwise. Everything runs locally: no uploads, no accounts, no internet needed while you use it.

---

## How to run it

1. Unzip the folder somewhere simple, for example `C:\MD-Studio`.
2. Double-click **`run.bat`**.
3. First run only, it does three things and needs internet:
   - creates a private Python environment in the folder,
   - installs markitdown and the web server (a few hundred MB, 5 to 10 minutes),
   - downloads and installs Tesseract for OCR if Windows OCR is not available (48 MB, one time).
4. The browser opens at `http://127.0.0.1:8765`.
5. To stop it, close the black console window.

Later runs start in a couple of seconds and work offline.

**Requirement:** Windows and Python 3.10+. If Python is missing, install it from [python.org](https://www.python.org/downloads/windows/) and tick "Add python.exe to PATH", then run `run.bat` again.

---

## OCR

Two engines are built in, and the app picks one automatically:

| Engine | What it needs | Notes |
| --- | --- | --- |
| **Windows OCR** (`Windows.Media.Ocr`) | Windows 10/11, plus an Arabic recognizer if you want Arabic. No download. Installed as an optional step from `requirements-ocr-windows.txt`, binary wheels only. | The engine PowerToys Text Extractor uses. **Never measured here: I have no Windows machine.** |
| **Tesseract 5** (`ara+eng`) | Installed by `run.bat` on first run, 48 MB, once | Measured below. Ships with Arabic and English data in `tessdata/`. |

**How the default is chosen:** if Windows OCR is present with Arabic, it is used and Tesseract is never downloaded (that is the point: no 48 MB install). If Windows OCR is missing or has no Arabic, Tesseract is used. If neither works, the app says so in plain words and tells you to run `setup_ocr.bat`. You can override the choice any time with the "OCR engine" dropdown, and the top bar always shows which engine is active. When a fallback happens the app says which engine it used and why.

Because nobody has measured Windows OCR on Arabic documents, the page has a **Compare OCR engines** button: pick one image or the first page of a PDF, and both engines run on it and are shown side by side with their timings. Use it on your own pages before you rely on either.

### Measured accuracy (my test pages)

Word accuracy after normalising Arabic letter forms, punctuation ignored. Same pages, same method for all three engines.

| Page | Tesseract ara+eng | PaddleOCR (Arabic model) | EasyOCR (ar+en) |
| --- | --- | --- | --- |
| Typed Arabic, 2000 px scan | **88.2%** (2.9 s) | **92.5%** (5.0 s) | 64.5% (19.2 s) |
| Typed English | **100%** (1.2 s) | **100%** (4.2 s) | 87.8% (14.3 s) |
| Two-page scanned Arabic PDF | **72.0%** (5.7 s) | 69.2% (7.8 s) | not measured (ran out of memory on the full page) |
| Arabic and English in the same line | **37.7%** (2.1 s) | 20.0% (2.4 s) | 26.0% (11.1 s) |
| Handwriting (Arabic) | 9.1% (0.8 s) | 13.6% (1.7 s) | not measured |

Install cost: Tesseract 48 MB (once, via `run.bat`); PaddleOCR about 1.3 GB installed and 20 MB of models; EasyOCR about 900 MB of PyTorch plus 100 MB of models.

What that means: **English is the strong case** — Tesseract and PaddleOCR both scored 100% and Tesseract is by far the fastest. For typed Arabic, PaddleOCR is about 4 points ahead but 1.7x slower and 25x larger; on the real scanned PDF Tesseract was slightly ahead. Neither engine handles a line that mixes both scripts well, and neither handles handwriting. Tesseract stays the default because it is accurate enough, fast, and 48 MB instead of 1.3 GB.

Scanned PDFs are detected automatically: if a PDF has almost no text layer, every page is rendered at 200 DPI and OCR'd, with a page counter in the interface.

## Formats

| Format | Result |
| --- | --- |
| `.docx`, `.xlsx`, `.xls`, `.pptx` | good: headings, paragraphs, lists, tables |
| `.csv`, `.tsv` | Markdown table |
| `.txt`, `.md`, `.json`, `.xml`, `.html` | the text, or converted markup |
| `.epub`, `.ipynb`, `.msg` | book text, notebook cells, Outlook message |
| `.zip` | expanded entry by entry: each file is converted with the normal path (images and scanned PDFs get OCR), then merged into one document with a `## File: <path>` section per entry. One zip inside a zip is expanded too; unreadable entries are skipped with a line and the rest still convert. |
| `.pdf` | plain text; if there is no text layer it is OCR'd page by page |
| `.png`, `.jpg`, `.jpeg` | OCR text, Arabic and English |

Not supported by markitdown itself: old `.doc`, `.odt`, `.rtf`, `.pages`, images in `.webp`/`.bmp`/`.tif`/`.gif`, audio, video. The app says so plainly and suggests saving as `.docx`.

---

## Batch, folders, vault

- **Batch:** select or drop many files. Each is converted separately, one `.md` per file, all zipped together with the original names. One bad file fails on its own and the rest still complete.
- **Folder:** drop a folder (or use "Choose folder"). The tree is walked, subfolders included, and every supported file inside is converted.
- **Obsidian vault:** paste your vault path once and press "Save folder". It is remembered between runs. Every conversion is also written into that folder and the interface says "saved to vault" per file. If the folder is missing or not writable, the app says exactly that and the normal download still works.
- **YAML front matter:** optional checkbox; adds source name, date, page count and engine to the top of each `.md` for Obsidian.
- **Merge into one file:** optional checkbox, off by default. Instead of a zip you get a single `all.md` holding every converted file in the order you added them, each one under a `# file name` heading with a blank line between. A one-file batch gives that one `.md`. The result list still shows every file, its warnings and its own download link.
- **Paste text:** paste anything and get it back as Markdown, saved to the vault like any other conversion.
- **Recent conversions:** the last few files with their times.

**Size limit: 500 MB per file, 2 GB per batch.** Uploads stream to a temp file and very large text files are copied in chunks, so memory does not grow with file size. The largest file actually converted here was a 144 MB text file: 4 seconds, downloaded as a 150 MB zip. A 100 MB file took 6 seconds.

---

## Things to know

- **Arabic PDFs with a text layer:** markitdown reads PDFs left to right, so Arabic arrives reversed. The app repairs the order (checkbox on the page). Words containing the lam-alef ligature (ثلاثة, الإغلاق) can still show those two letters swapped. For a perfect Arabic PDF, open it in Word, save as `.docx`, then convert that.
- **PDFs generally** lose formatting, and pieces of one line can land on separate lines. That is markitdown.
- **Nothing is stored:** converted files live in a temp folder; recent conversions is only a list of names and times.
- **Port 8765** in use? The app picks the next free port.

---

## If something goes wrong

| Problem | Fix |
| --- | --- |
| "Python is not installed" | Install Python, tick "Add python.exe to PATH" |
| First-run download failed | Check the internet and run `run.bat` again; it resumes |
| "OCR not installed" in the top bar | Run `setup_ocr.bat`, or install Tesseract from [UB-Mannheim](https://github.com/UB-Mannheim/tesseract/wiki) and run `run.bat` again |
| Windows OCR is listed as not available | The binding (`requirements-ocr-windows.txt`) is optional and installed separately. If it could not be installed, the app still runs on Tesseract; nothing else breaks. |
| Browser did not open | Open `http://127.0.0.1:8765` yourself |
| Page says it cannot reach the server | The console window was closed; run `run.bat` again |
| Install fails on onnxruntime | Install the Microsoft Visual C++ Redistributable (x64) and retry |

---

### Files

```
install.bat        one-click install: environment, libraries, OCR, Startup entry, start
uninstall.bat      removes the Startup entry and stops the app; keeps your vault and settings
start_md_studio.vbs starts the app silently (no console window)
run.bat            starts in a console window, for when you want to read the messages
launcher.py        the tray app: runs the server, tray menu, port fallback
make_icon.py       regenerates assets/mdstudio.ico
MDStudio.spec      PyInstaller recipe for the .exe (built on Windows by CI)
setup_ocr.bat      sets up OCR on its own, if you ever need to re-run it
setup_ocr.py       downloads and installs Tesseract into this folder (48 MB)
app.py             server, conversion, batch, vault, Arabic PDF repair
ocr_engines.py     Windows OCR and Tesseract, engine choice and fallback
index.html         the page (plain HTML/CSS/JS, no build step)
requirements.txt   Python libraries
tessdata/          Arabic and English language files for Tesseract
samples/           test files
```

---

**Shortcuts, the log and diagnose.bat.** install.bat adds MD Studio to the Desktop, the Start Menu and Startup, all pointing at `start_md_studio.vbs` with the app icon, so there is always something to click even when the tray icon is hidden in the Windows 11 overflow. The launcher opens the page itself once `/api/health` answers, and install.bat waits for that answer instead of opening a dead page. Every start and every crash is written to `md-studio.log` next to the app, and a crash also shows a message box with the error and the log path, because `pythonw` has no console. If anything fails, run `diagnose.bat`: it prints the Python version, the packages, the OCR status, starts the app in a console and ends with the log tail, so one window is enough to fix it.
