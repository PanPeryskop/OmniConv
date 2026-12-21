<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/header-dark.svg">
    <img src="docs/images/header-light.svg" width="880" alt="OmniConv">
  </picture>
</p>

<p align="center">
  Converts files, edits PDFs, answers questions about documents and makes Anki flashcards.<br>
  Everything runs on your own computer, in the browser you already use.
</p>

<p align="center">
  <a href="https://github.com/PanPeryskop/OmniConv/releases/latest">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/images/download-dark.svg">
      <img src="docs/images/download-light.svg" height="48" alt="Download for Windows">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://github.com/PanPeryskop/OmniConv/releases/latest"><img src="https://img.shields.io/github/v/release/PanPeryskop/OmniConv?style=flat-square&label=release&color=555" alt="Latest release"></a>
  <a href="https://github.com/PanPeryskop/OmniConv/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/PanPeryskop/OmniConv/tests.yml?branch=master&style=flat-square&label=tests" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/PanPeryskop/OmniConv?style=flat-square&color=555" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#install">Install</a> ·
  <a href="#use-it-on-your-phone">Phone</a> ·
  <a href="#firefox-extension">Firefox extension</a> ·
  <a href="#supported-formats">Formats</a> ·
  <a href="#configuration">Configuration</a>
</p>

<br>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/ask-dark.webp">
    <img src="docs/images/ask-light.webp" alt="A PDF is dropped into OmniConv, a question is asked, and a click on the quote opens the page with the sentence highlighted">
  </picture>
</p>

<p align="center"><sub>Ask about a file, click the quote, and see the sentence on the page it came from.</sub></p>

## Features

<table>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/convert.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Convert</b></td>
    <td>Audio, video, images, PDF, Word, PowerPoint, EPUB and Markdown. One file, up to 20 at once, or a whole ZIP</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/compress.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Compress</b></td>
    <td>Video, audio, images and PDF. Pick a quality level or the size you need</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/edit.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Edit PDFs</b></td>
    <td>Change text and images, fill in forms, sign, highlight, redact, translate</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/pages.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Organize PDFs</b></td>
    <td>Merge, split, reorder, rotate, protect, unlock, watermark, number pages</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/ask.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Ask a document</b></td>
    <td>Answers come only from your files and show the place they were found in</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/cards.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Anki flashcards</b></td>
    <td>Decks from documents, scans, recordings or pasted text</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/mic.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Speech to text</b></td>
    <td>Transcripts, subtitles and lecture notes from recordings and videos</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/scan.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>OCR</b></td>
    <td>Text from scans and photos, or a PDF you can search</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/download.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Download</b></td>
    <td>Video and audio from YouTube, Instagram, TikTok and other sites, also whole playlists</td>
  </tr>
</table>

The interface is in English, Polish and German, with a dark and a light theme.

### Edit a PDF, or let the assistant do it

Click any text on the page and type. You can also tell the assistant what to change, for example to translate a page, fix typos or find personal data to redact. It shows every change first, and nothing happens until you press **Apply**.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/translate-dark.webp">
    <img src="docs/images/translate-light.webp" alt="The assistant translates a PDF page to Spanish and keeps its layout, also inside the diagram">
  </picture>
</p>

### Flashcards that you can check

Each card shows the page it was made from. Pick chapters or describe what you need, then edit the cards, find repeats and export a deck to Anki. Formulas work, and you can cover the labels on a diagram to learn them one by one in Anki.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/cards-dark.webp">
    <img src="docs/images/cards-light.webp" width="49%" alt="List of flashcards with page numbers and a formula">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/occlusion-dark.svg">
    <img src="docs/images/occlusion-light.svg" width="49%" alt="Animation: a covered label on a diagram of an orbit is asked about, then revealed">
  </picture>
</p>

### Lecture notes and batch conversion

Add a recording and its slides to get one note. Every part links to the moment in the recording and to the page.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/lecture-dark.svg">
    <img src="docs/images/lecture-light.svg" alt="Animation: parts of a recording and pages of a PDF join into one note with times and page numbers">
  </picture>
</p>

Below is the finished note. Next to it is batch conversion: drop a mix of files on the main page and choose a format for each type.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/note-dark.webp">
    <img src="docs/images/note-light.webp" width="49%" alt="Lecture note with a summary, recording times and page numbers">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/batch-dark.webp">
    <img src="docs/images/batch-light.webp" width="49%" alt="Seven files grouped by type, each group with its own output format">
  </picture>
</p>

## Install

1. Download `OmniConv_Setup_<version>.exe` from the [latest release](https://github.com/PanPeryskop/OmniConv/releases/latest).
2. Run it. You do not need admin rights.
3. Open OmniConv from the Start menu. It opens in your browser and stays in the tray.

Setup checks your computer and installs what is missing: Python, FFmpeg, LM Studio and AI models that fit your hardware. The models are large and download in the background. You can leave the AI parts out and still convert, compress, edit PDFs, use OCR and download media.

> [!NOTE]
> The installer is not code-signed, so Windows may show a SmartScreen warning. Click **More info**, then **Run anyway**.

To update, run a newer installer. Your settings and files stay. If something stops working, run **Repair OmniConv** from the Start menu.

### What your computer can run

Conversion, compression, PDF tools and the default OCR work on any 64-bit Windows 10 or 11 computer. Questions, flashcards, notes and the PDF assistant need a language model. Setup picks one for you:

| Your computer | Language model | Download |
|:--|:--|--:|
| 16 GB of graphics memory, or 8 GB with 32 GB of RAM | `google/gemma-4-26b-a4b-qat` | 15.6 GB |
| 6 GB of graphics memory, or 16 GB of RAM | `google/gemma-4-e4b` | 6.3 GB |
| 8 GB of RAM | `mistralai/ministral-3-3b` | 2.2 GB |

Smaller models are faster to download, but they make more mistakes. With at least 6 GB of graphics memory, setup also adds a Qwen3-VL model that reads difficult scans (3.3 or 6.2 GB).

<details>
<summary><b>Run from source</b></summary>
<br>

You need [uv](https://docs.astral.sh/uv/) and FFmpeg. [LM Studio](https://lmstudio.ai/) is needed for the AI features.

```bash
git clone https://github.com/PanPeryskop/OmniConv
cd OmniConv
uv sync
uv run run.py
```

Then open `http://localhost:5000`. On Windows you can also double-click `start.bat`, which runs OmniConv in the tray without a console window. `autostart.bat` starts it with Windows.

For OCR on an NVIDIA card, about 10 times faster, use `uv sync --extra gpu`. It downloads a few GB.

</details>

<details>
<summary><b>Optional programs and models</b></summary>
<br>

| | What it adds |
|:--|:--|
| Microsoft Office or LibreOffice | Word and PowerPoint files to PDF |
| Ghostscript | The strongest PDF compression |
| Whisper | Speech to text. OmniConv asks before it downloads the model: `large-v3` (3.1 GB) or `large-v3-turbo` (1.6 GB) on weaker computers |
| Precise document search | Finds the right place also when the document uses other words than your question. Download it in **Settings** (3.5 GB). It is made for Polish |

The search models are [mmlw-retrieval-roberta-large-v2](https://huggingface.co/sdadas/mmlw-retrieval-roberta-large-v2) and [polish-reranker-roberta-v3](https://huggingface.co/sdadas/polish-reranker-roberta-v3), both under the Gemma licence.

</details>

## Use it on your phone

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-dark.webp">
    <img src="docs/images/phone-light.webp" alt="OmniConv on a phone: conversion, a question about a document and PDF tools">
  </picture>
</p>

OmniConv works on a phone or another computer while the main one does the work. Click **Phone** in the menu, turn access on and scan the QR code. Both devices have to be in the same network. Access is off until you turn it on.

> [!WARNING]
> This connection is plain HTTP. Use it only in a network you trust.

<details>
<summary><b>Access from anywhere, and installing it as an app</b></summary>
<br>

The simplest way is [Tailscale](https://tailscale.com/). On the computer with OmniConv run:

```bash
tailscale serve --bg 5000
```

Then open the address from **Settings → OmniConv as an app** on the phone. On Android choose **Install**. On an iPhone use **Share → Add to Home Screen** in Safari.

Devices in your Tailscale network connect without an access code, and they cannot change settings on the computer with OmniConv. The Firefox extension also works through the `https` address without asking for permission. You can turn this off in **Settings**. Tailscale Funnel requests are not trusted.

To use your own domain, put OmniConv behind a reverse proxy with HTTPS and add the domain to `OMNICONV_ALLOWED_HOSTS`. The access code is still required.

</details>

## Firefox extension

Ask about the page, PDF or video you have open. A click on a quote jumps to the sentence on the page or to the moment in the video. You can also download media, convert a linked file, save an article as PDF, DOCX, EPUB or Markdown, and collect files from a page.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/firefox-dark.webp">
    <img src="docs/images/firefox-light.webp" alt="The side panel answers a question about an article, and the quoted sentence is highlighted on the page">
  </picture>
</p>

To add it, open OmniConv in Firefox on the same computer, go to **Settings** and click **Add to Firefox**.

| Shortcut | What it does |
|:--|:--|
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>A</kbd> | Ask about this page |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>O</kbd> | Open the menu |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>S</kbd> | Copy text from a part of the screen |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>D</kbd> | Download the video from this page |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>M</kbd> | Download it as MP3 |

## Supported formats

| From | To |
|:--|:--|
| **PDF** | DOCX, XLSX, CSV, TXT, MD, HTML, EPUB, CBZ, page images |
| **Word** (DOCX, DOC) | PDF, TXT, MD, HTML, EPUB |
| **PowerPoint** (PPTX, PPT) | PDF, DOCX, TXT, MD, HTML |
| **EPUB** | PDF, DOCX, TXT, MD, HTML |
| **Markdown** | PDF, DOCX, HTML, EPUB, TXT |
| **Images** | JPG, PNG, WEBP, GIF, BMP, TIFF, ICO, PDF |
| **Audio** | MP3, WAV, M4A, FLAC, OGG, AIFF |
| **Video** | MP4, WEBM, MKV, MOV, AVI, GIF, or only the sound as MP3, WAV, AAC, OGG |
| **Scans and photos** (OCR) | TXT, DOCX, MD, HTML, searchable PDF |
| **Speech** in audio and video | TXT, DOCX, MD, SRT and VTT subtitles |

<details>
<summary><b>All input extensions</b></summary>
<br>

| | |
|:--|:--|
| Audio | MP3, WAV, OGG, FLAC, M4A, AAC, AC3, ALAC, DTS, EAC3, TTA, WV, AIFF, APE, WMA, OPUS |
| Video | MP4, AVI, MKV, MOV, WMV, FLV, WEBM, 3GP, MPEG, MPG, M4V, TS, MTS, VOB |
| Images | JPG, JPEG, PNG, GIF, BMP, TIFF, TIF, WEBP, ICO, HEIC, HEIF |
| Documents | PDF, DOCX, DOC, PPTX, PPT, EPUB, MD, MARKDOWN |

</details>

## Privacy

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/local-dark.svg">
    <img src="docs/images/local-light.svg" width="720" alt="Animation: a file goes to OmniConv and comes back as an answer, all inside your computer">
  </picture>
</p>

Your files, questions and transcripts stay on your computer. OmniConv has no account, no ads and no tracking. It uses the internet only for things you ask for, such as downloading a video or a model, and to keep [yt-dlp](https://github.com/yt-dlp/yt-dlp) up to date, which you can turn off.

Results are deleted after 24 hours, or after the time you pick in **Settings**. Flashcard decks, the library and conversations stay until you delete them.

## Configuration

Most options are in **Settings**. The rest are environment variables, which you can also put in a `.env` file next to `run.py`.

<details>
<summary><b>All variables</b></summary>
<br>

| Variable | Default | Description |
|:--|:--|:--|
| `OMNICONV_PORT` | `5000` | Port of the app |
| `OMNICONV_MAX_UPLOAD_MB` | `10240` | Largest upload in MB |
| `OMNICONV_RETENTION_HOURS` | `24` | How long results are kept. The value picked in Settings comes first |
| `OMNICONV_ALLOWED_HOSTS` | empty | Extra host names for a reverse proxy, separated by commas |
| `OMNICONV_ALLOW_PRIVATE_URLS` | `0` | `1` lets the app download from addresses in your own network |
| `OMNICONV_NO_UPDATE` | empty | `1` turns off yt-dlp updates |
| `OMNICONV_LMSTUDIO_AUTOSTART` | `1` | `0` stops OmniConv from starting the LM Studio server |
| `LMSTUDIO_API_URL` | `http://127.0.0.1:1234/api/v1/chat` | Address of LM Studio |
| `LLM_MODEL` | `google/gemma-4-26b-a4b-qat` | Language model for every task except OCR |
| `LLM_OCR_MODEL` | `qwen/qwen3-vl-8b` | Model that reads scans and photos |
| `OCR_DEVICE` | `auto` | `auto`, `gpu` or `cpu` |
| `WHISPER_MODEL` | empty | `large-v3` or `large-v3-turbo`. Empty means it is picked for your graphics card |
| `WHISPER_DEVICE` | `auto` | `auto`, `cuda` or `cpu` |
| `SEARCH_DEVICE` | `auto` | `auto` or `cpu` for the document search models |

`LLM_TEXT_MODEL`, `LLM_FORMATTING_MODEL`, `LLM_ANKI_MODEL` and `LLM_AGENT_MODEL` set a different model for a single task. `python scripts/set_model.py [model]` writes `LLM_MODEL` to `.env` and removes these four.

</details>

## Development

OmniConv is a Flask app with a plain JavaScript interface. The REST API is described at `http://localhost:5000/api/docs`.

```bash
uv run python -m unittest discover -s tests -t .
uvx ruff check app run.py scripts tests
bash tests/e2e/run.sh
```

The browser tests need Node.js and Playwright (`npm install -g playwright`, then `playwright install chromium`).

<details>
<summary><b>Project structure</b></summary>

```
app/
├── routes/            pages and REST API
├── services/          conversion, OCR, PDF, speech, flashcards, questions
├── workers/           separate processes for speech and search models
├── static/            CSS, JavaScript, texts in js/i18n/
└── templates/
extensions/firefox/    browser extension
installer/             Windows installer
tests/                 Python tests and browser tests in e2e/
run.py                 entry point with the tray icon
```

</details>

<details>
<summary><b>Build the installer</b></summary>
<br>

Install Inno Setup 6 with `winget install JRSoftware.InnoSetup`, then run:

```powershell
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Version 5.3.1
```

The result is in `installer\dist`.

</details>

Built with [FFmpeg](https://ffmpeg.org/), [PyMuPDF](https://pymupdf.readthedocs.io/), [RapidOCR](https://github.com/RapidAI/RapidOCR), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [LM Studio](https://lmstudio.ai/), [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [spotDL](https://github.com/spotDL/spotify-downloader).

## License

The code of OmniConv is under the [MIT License](LICENSE).

The libraries it installs keep their own licenses. PyMuPDF, pdf2docx and EbookLib are under the GNU AGPL 3.0, so a version of the app that you distribute or run for others together with them has to follow that license too. The files in `app/static/vendor` are listed in [LICENSES.md](app/static/vendor/LICENSES.md).
