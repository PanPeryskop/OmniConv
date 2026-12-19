<h1 align="center">OmniConv</h1>

<p align="center">
  <strong>Universal AI-Powered File Converter & Compressor</strong><br>
  Convert audio, video, images, and documents with OCR support - all locally, no cloud needed.
</p>

<p align="center">
  <a href="#-features">Features</a> •
  <a href="#-quick-start">Quick Start</a> •
  <a href="#-supported-formats">Formats</a> •
  <a href="#-tech-stack">Tech Stack</a> •
</p>

---

## Features

| Feature | Description |
|---------|-------------|
| **Audio Conversion** | Convert between MP3, WAV, FLAC, OGG, M4A, AAC, AIFF, WMA and more |
| **Video Conversion** | MP4, AVI, MKV, MOV, WEBM conversions + GIF extraction |
| **E-book Support** | Convert PDF to EPUB and CBZ |
| **YouTube Downloader** | Direct browser download, playlist support, quality selection & realtime progress |
| **Image Conversion** | PNG, JPG, WEBP, GIF, BMP, TIFF, HEIC, ICO support |
| **Document Conversion** | PDF to DOCX with layout preservation. Word and PowerPoint files to PDF (needs Microsoft Office or LibreOffice) |
| **Speech to Text** | Recordings and videos to TXT, DOCX, MD or subtitles (SRT, VTT) with Whisper, on your computer |
| **OCR** | RapidOCR (fast, local, default) or Qwen 3-VL via LM Studio; searchable PDF output with auto page orientation |
| **PDF Tools** | Compress, organize pages (reorder/rotate/delete), split, merge, convert, password protect/unlock, watermark, page numbers, metadata, extract images |
| **Anki Flashcards** | Question and answer or cloze cards from PDF, Word, PowerPoint, EPUB, TXT, MD, scans (OCR), recordings or pasted text; pick chapters and topics or describe the scope, preview, edit, find repeated cards, generate more, write formulas as `$x^2$` and use **bold**, *italics* and `code`, add pictures from the PDF, cover labels on a diagram (native Image Occlusion in Anki), export to `.apkg` (a subdeck per chapter) or CSV. Decks are saved until you delete them |
| **Ask a Document** | Ask questions about PDF, Word, PowerPoint, EPUB, TXT and MD files and recordings, several at once. Answers come only from the files and quote the place they are taken from. Files and conversations stay in the library until you delete them |
| **Lecture Notes** | One note from a recording, or from a recording joined with its slides, with times and slide numbers. Export to DOCX or MD, or turn it into flashcards |
| **Keep Working** | Open a finished file in PDF tools, conversion, compression, flashcards or questions without downloading it first |
| **Shared AI Queue** | Two people can use the language model at the same time. A long task leaves room for short questions |
| **Smart Compression** | Video, audio, images and PDF. PDF: lossless / balanced / strong / max / target size, hybrid Ghostscript + MuPDF engine |
| **Batch Processing** | Convert multiple files or a whole archive at once and download the results as one ZIP |
| **Phone Access** | Open OmniConv on a phone in the same Wi-Fi network with a QR code and an access code (off by default), or install it there as an app |
| **System Integration** | Tray icon, start with Windows |
| **Firefox Extension** | Download media, convert files, and ask about the open page, PDF, video (from its captions) or selected text in the side panel. Quotes jump to the place on the page or in the video. Save articles as PDF, DOCX, EPUB or MD, collect files from a page, read text from a part of the screen, make flashcards |
| **Local** | Conversion, OCR and AI run on your computer. Only downloads, Spotify search and yt-dlp updates use the internet |



---

## Quick Start

### Windows installer

Download `OmniConv_Setup_<version>.exe` from Releases and run it. No admin rights are needed. Setup checks the graphics card and memory, then sets up everything else:

- uv, Python and the libraries, plus GPU OCR on NVIDIA cards
- FFmpeg and LM Studio through winget, if they are missing
- AI models picked for the hardware. They download in the background after setup, and the choice goes into `.env`. Values you set yourself are kept.
- Start menu and desktop shortcuts, start with Windows, and the Firefox extension

"Repair OmniConv" in the Start menu runs the setup steps again. Updating keeps `.env`, `data`, `outputs` and `uploads`. When you uninstall, Setup asks whether to delete them too.

To build the installer, install Inno Setup 6 (`winget install JRSoftware.InnoSetup`), then run:

```powershell
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Version 5.3.0
```

The result is in `installer\dist`.

### Prerequisites

- Python
- FFmpeg (for audio/video processing)
- Ghostscript (optional, strongest PDF compression; without it PDFs are compressed with MuPDF only)

### Installation

```bash
# Clone the repository
git clone https://github.com/PanPeryskop/OmniConv
cd OmniConv

# Create .venv and install dependencies (https://docs.astral.sh/uv/)
uv sync

# Run the application
uv run run.py
```

**GPU OCR (NVIDIA, optional):** install with `uv sync --extra gpu` (PaddlePaddle with CUDA 12.9, a few GB). RapidOCR then runs on the GPU automatically, about 10× faster. Set `OCR_DEVICE` in `.env` to `auto` (default: GPU when available), `gpu` or `cpu`.

**Language model (LM Studio):** flashcards, questions about documents, the PDF agent, translation, OCR correction and formatting share one model, set with `LLM_MODEL` (default `google/gemma-4-26b-a4b-qat`). OCR itself uses `LLM_OCR_MODEL` (default `qwen/qwen3-vl-8b`). `LLM_TEXT_MODEL`, `LLM_FORMATTING_MODEL`, `LLM_ANKI_MODEL` and `LLM_AGENT_MODEL` still work and override the shared model for a single task. `python scripts/set_model.py [model]` writes `LLM_MODEL` to your `.env` and removes these four overrides.

**Speech to text (Whisper):** the model is downloaded once, after you agree: `large-v3` (3.1 GB) on graphics cards with enough memory, otherwise `large-v3-turbo` (1.6 GB). Set `WHISPER_MODEL` in `.env` to choose one yourself.

**Precise document search:** long documents are searched by words out of the box. In Settings you can download two models (3.5 GB, 1.8 GB on disk after setup) that also find the right place when the document uses other words: [mmlw-retrieval-roberta-large-v2](https://huggingface.co/sdadas/mmlw-retrieval-roberta-large-v2) and [polish-reranker-roberta-v3](https://huggingface.co/sdadas/polish-reranker-roberta-v3), both under the Gemma licence and made for Polish. They run next to the language model, need about 2 GB of graphics memory and leave it after 10 minutes without questions. The index is kept in `data/search.db` and disappears together with the file. Without a graphics card it works too, but the first reading of a long document takes a few minutes.

On Windows you can also double-click `start.bat` (runs in the tray, no console window) and `autostart.bat` to launch OmniConv at login. New yt-dlp releases are downloaded in the background once they are at least 2 days old and installed at the next start; pass `--no-update` or set `OMNICONV_NO_UPDATE=1` to turn this off.

### Open in Browser

```
http://localhost:5000
```

### Access from a phone or another computer

OmniConv listens only on your own computer. To open it on another device in the same network, click **Phone** in the menu and turn access on. The device then needs the access code (or the QR code, which contains it). "New code" signs out every connected device. The traffic is plain HTTP, so use it only in a network you trust. For access through a domain, put OmniConv behind a reverse proxy with HTTPS and add the domain to `OMNICONV_ALLOWED_HOSTS`.

Devices in your Tailscale network connect without the code, at `http://<tailscale-ip>:5000` or through `tailscale serve` at `https://<machine>.<tailnet>.ts.net`. They cannot change settings on the computer running OmniConv. You can turn this off in **Settings**. Tailscale Funnel requests are not trusted.

**Install on a phone:** Android installs only pages with an `https` address. Run `tailscale serve --bg 5000` on the computer with OmniConv, then open the address from **Settings → OmniConv as an app** (there is a QR code) on the phone and choose **Install**. On an iPhone use Share → Add to Home Screen in Safari.

To add the extension, open **Settings** in Firefox on a computer and click **Add to Firefox**. The first Firefox extension that connects on this computer is remembered; another one has to be allowed in **Settings**. The extension takes the access code in its options when OmniConv runs on another device. It sends login cookies only to `localhost` or to an HTTPS server.

---

## Supported Formats

<details>
<summary><b>Audio Formats</b></summary>

| Input | Output |
|-------|--------|
| MP3, WAV, OGG, FLAC, M4A, AAC, AC3, ALAC, DTS, EAC3, TTA, WV, AIFF, APE, WMA, OPUS | MP3, WAV, OGG, FLAC, M4A, AIFF |

</details>

<details>
<summary><b>Video Formats</b></summary>

| Input | Output |
|-------|--------|
| MP4, AVI, MKV, MOV, WMV, FLV, WEBM, 3GP, MPEG, MPG, M4V, TS, MTS, VOB | MP4, WEBM, AVI, MKV, MOV, GIF, or audio only: MP3, WAV, AAC, OGG |

</details>

<details>
<summary><b>Image Formats</b></summary>

| Input | Output |
|-------|--------|
| JPG, JPEG, PNG, GIF, BMP, TIFF, WEBP, ICO, HEIC, HEIF | PNG, JPG, WEBP, GIF, BMP, TIFF, ICO, PDF, or OCR to TXT, DOCX, PDF, MD, HTML |

</details>

<details>
<summary><b>Document Formats</b></summary>

| Input | Output |
|-------|--------|
| PDF | DOCX, TXT, XLSX, CSV, MD, HTML, EPUB, CBZ, page images, or OCR to TXT, DOCX, PDF, MD, HTML |
| MD | PDF, DOCX, EPUB, HTML, TXT |

> **OCR Engine Options:**
> - **Qwen 3-VL:** State-of-the-art multimodal AI (high accuracy, slower).
> - **RapidOCR:** Fast, local OCR (default). Works without any extra setup.
> - **AI correction:** Optional post-correction of OCR text with the shared model in LM Studio.

</details>

---

## Tech Stack

| Technology | Purpose |
|------------|---------|
| **Flask** | Web framework |
| **RapidOCR** | Local OCR engine (ONNX Runtime on CPU, PaddlePaddle on NVIDIA GPU) |
| **PyMuPDF** | PDF tools, editor and previews |
| **yt-dlp, spotDL** | Media downloads |
| **Pillow** | Image processing |
| **FFmpeg** | Media encoding/decoding |
| **python-docx** | Document handling |
| **EbookLib** | E-book generation |

---

### Main Converter
Clean, intuitive interface for single file conversion with drag & drop support.

### Batch Conversion
Process multiple files at once - grouped by type with individual format selection.

### Smart Compression
Set your target file size and let the AI optimize quality automatically.

### Conversion History
Track all your conversions with timestamps and easy re-download.

---

## Project Structure

```
OmniConv/
├── app/
│   ├── routes/             # Pages and REST API
│   ├── services/           # Conversion, compression, OCR, PDF, downloads, flashcards
│   ├── utils/              # Files, network access, error texts
│   ├── static/             # CSS, JS, texts in js/i18n/, bundled libraries in vendor/
│   └── templates/
├── extensions/firefox/     # Browser extension
├── installer/              # Windows installer
├── tests/                  # python -m unittest discover -s tests -t .
├── data/                   # Job list, settings and login cookies
├── uploads/, outputs/      # Temporary files and results
└── run.py                  # Entry point with the tray icon
```

---

## Configuration

Environment variables, all optional. They can also be placed in a `.env` file next to `run.py`:

| Variable | Default | Description |
|----------|---------|-------------|
| `OMNICONV_PORT` | `5000` | Port of the app |
| `OMNICONV_MAX_UPLOAD_MB` | `10240` | Largest upload in MB |
| `OMNICONV_RETENTION_HOURS` | `24` | How long results are kept. The value picked in Settings comes first |
| `OMNICONV_ALLOWED_HOSTS` | empty | Extra host names, separated by commas, for a reverse proxy. The access code is still required |
| `OMNICONV_ALLOW_PRIVATE_URLS` | `0` | `1` lets the app download from addresses in your own network |
| `OMNICONV_NO_UPDATE` | empty | `1` turns off yt-dlp updates |
| `OMNICONV_LMSTUDIO_AUTOSTART` | `1` | `0` stops OmniConv from starting the LM Studio server |
| `LLM_MODEL` | `google/gemma-4-26b-a4b-qat` | Shared language model for every task except OCR |
| `LLM_OCR_MODEL` | `qwen/qwen3-vl-8b` | Model that reads scans and photos |
| `LMSTUDIO_API_URL` | `http://127.0.0.1:1234/api/v1/chat` | Address of LM Studio |
| `OCR_DEVICE` | `auto` | `auto`, `gpu` or `cpu` |
| `WHISPER_MODEL` | empty | `large-v3` or `large-v3-turbo`. Empty: picked for your graphics card |
| `WHISPER_DEVICE` | `auto` | `auto`, `cuda` or `cpu` |
| `SEARCH_DEVICE` | `auto` | `auto` or `cpu` for the document search models |

---

## License

The code of OmniConv is released under the [MIT License](LICENSE).

The libraries it installs keep their own licenses. PyMuPDF, pdf2docx and EbookLib are under the GNU AGPL 3.0, so a version of the app that you distribute or run for others together with them has to follow that license too. The files in `app/static/vendor` are listed in [LICENSES.md](app/static/vendor/LICENSES.md).
