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
  <a href="#browser-extension">Browser extension</a> ·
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
    <td>Audio, video, images, PDF, Word, Excel, PowerPoint, LibreOffice files, web pages, notebooks, EPUB and Markdown. One file, 20 different ones at once, or a whole ZIP</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/compress.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Compress</b></td>
    <td>Video, audio, images and PDF. Pick small, medium or large, or set the size you need</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/edit.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Edit PDFs</b></td>
    <td>Change text and images, fill in forms, sign, highlight, comment, redact, translate</td>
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
    <td>Transcripts, subtitles and lecture notes from recordings, videos and online calls</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/scan.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>OCR</b></td>
    <td>Scans and photos as Word files with headings, lists, tables, pictures and formulas, or as a PDF you can search. Unsure places are shown next to the scan</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/pages.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Paperwork</b></td>
    <td>Translate documents, fill in forms, read letters and invoices, compare versions, repair damaged files and films</td>
  </tr>
  <tr>
    <td width="48" align="center"><img src="docs/images/icons/download.svg" width="24" height="24" alt=""></td>
    <td nowrap><b>Download</b></td>
    <td>Video and audio from YouTube, Instagram, TikTok and other sites, also whole playlists</td>
  </tr>
</table>

The interface is in English, Polish, German and Spanish. It follows the dark or light mode of your system, and you can [pick a colour](#make-it-yours).

### Convert one file or twenty

Drop files of different kinds on the main page. OmniConv sorts them by type and each type gets its own format. Download the results one by one or as a ZIP.

A file without an extension, or with one that OmniConv does not know, is recognised by its content. If OmniConv cannot use a file, it says what the file is and what you can do with it.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/convert-dark.webp">
    <img src="docs/images/convert-light.webp" alt="Seven files are dropped on the page, sorted by type, given new formats, converted together and offered as one ZIP">
  </picture>
</p>

If a new format cannot hold everything from the old file, such as subtitles, extra sound tracks or more pages, the result tells you what was left out. With an NVIDIA card you can encode MP4, MOV and MKV videos on the card.

### Say it once for all files

Drop a pile of files and write what should happen to them, for example "choose the invoices, number them and merge into one PDF". You see the steps before anything starts, and you can change them. Try them on two files first, then run the rest.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/order-dark.webp">
    <img src="docs/images/order-light.webp" alt="Six scans are dropped, one sentence asks to choose the invoices, number and merge them, the steps appear and one PDF comes out">
  </picture>
</p>

A file that cannot be read does not stop the others. The result says which files were left out and why. This needs a language model.

### Make files smaller

You see the expected size before you start. A PDF can also be made smaller without any loss of quality.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/compress-dark.webp">
    <img src="docs/images/compress-light.webp" width="620" alt="A video is dropped, the Small level is picked and the file goes from 7.1 MB to 1.7 MB">
  </picture>
</p>

### Edit a PDF, or let the assistant do it

Click any text on the page and type. Highlight, comment, sign and fill in forms. **Remove for good** takes the text under it out of the file, so nobody can copy it. **Cover** can do the same and asks about it when you save. Pages can be dragged to a new place, rotated, copied and removed.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/edit-dark.webp">
    <img src="docs/images/edit-light.webp" width="49%" alt="A heading in a PDF is changed by typing and a line of text is highlighted">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/organize-dark.webp">
    <img src="docs/images/organize-light.webp" width="49%" alt="A page of a PDF is dragged to a new place, another one is rotated and one is removed">
  </picture>
</p>

You can also tell the assistant what to change, for example to translate a page, fix typos or find personal data to redact. It shows every change first, and nothing happens until you press **Apply**.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/translate-dark.webp">
    <img src="docs/images/translate-light.webp" alt="The assistant translates a PDF page to Spanish and keeps its layout, also inside the diagram">
  </picture>
</p>

### Flashcards that you can check

Drop your material and the cards appear while it is being read. Open a card and OmniConv shows the sentence it was made from, highlighted on its page. Pick chapters or describe what you need, then edit the cards, find repeats and export a deck to Anki.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/cards-dark.webp">
    <img src="docs/images/cards-light.webp" width="49%" alt="Flashcards are made from a PDF, then one card is opened and its source sentence is shown on the page">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/occlusion-dark.svg">
    <img src="docs/images/occlusion-light.svg" width="49%" alt="Animation: a covered label on a diagram of an orbit is asked about, then revealed">
  </picture>
</p>

Formulas work, and you can cover the labels on a diagram to learn them one by one in Anki.

### Lecture notes with a way back

Drop an audio file or a film on the Recordings page, with slides if you have them. You get one note, and every part links to the moment in the recording and to the page.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/lecture-dark.svg">
    <img src="docs/images/lecture-light.svg" alt="Animation: parts of a recording and pages of a PDF join into one note with times and page numbers">
  </picture>
</p>

Already recorded on a voice recorder? Add the file, listen as fast as you like and press the star where it matters. Your moments get their own part in the note, the same as when you record a lecture live.

Click a time in the note and the recording starts there, with the words that were said.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/note-dark.webp">
    <img src="docs/images/note-light.webp" alt="A lecture recording and a PDF are dropped, a note is written, and a click on 0:27 plays that moment with its transcript">
  </picture>
</p>

### Notes from an online call

In Google Meet or Microsoft Teams in the browser, click the [extension](#browser-extension) icon and then **Record this call**. When the call ends you get a note with the decisions, the tasks and the open questions. Every point links to the moment when it was said.

The sound of the call and your microphone stay on your computer. Nobody joins the call as a bot, so tell everyone that you are recording. In many countries you need their consent.

### Translate a whole document

Pick a language and get the same kind of file back: Word, PowerPoint, Excel, PDF, EPUB, Markdown, a web page or subtitles, with headings, tables, links and formulas in place. A photo or a scan becomes an editable, translated Word file, a PDF or the same picture in another language. OmniConv compares every number, date and marked word with the original and gives you a list of places to check. You can keep your own glossary.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/document-dark.webp">
    <img src="docs/images/document-light.webp" alt="A photo of a page in German is dropped, Translation is chosen, and an editable Word file in English appears next to the photo">
  </picture>
</p>

### Paperwork

Drop a form and the files that hold the answers. You see where every answer comes from, and only what you approve is written.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/form-dark.webp">
    <img src="docs/images/form-light.webp" alt="A membership form and an insurance policy are dropped, the answers are shown with their place in the policy, and the filled form is saved">
  </picture>
</p>

Two versions of a contract? Changed amounts, dates, terms and names come first, each with one plain sentence.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/changes-dark.webp">
    <img src="docs/images/changes-light.webp" alt="Two versions of a rental agreement are dropped, four important changes are listed and then shown on both pages">
  </picture>
</p>

| | |
|:--|:--|
| **Fill in a form** | Drop a form (PDF, Word, a scan or a photo) and files that hold the answers. Every answer shows where it comes from. A field without a source stays empty. If the work is interrupted, it goes on from the last answer |
| **What to do with a letter** | Who writes, what they want and until when, with a quote for every fact. The last day is counted by code from the law. You get a calendar file and a draft reply |
| **Read invoices** | Invoices from KSeF, PDF files, scans and photos: a readable view, checks of tax numbers and sums, a warning about another account than before, a QR code for the transfer, one Excel file |
| **Compare two documents** | Any two files, also a scan with a Word file. Changed amounts, dates, terms and names come first |
| **Split a pile of scans** | One long scan becomes separate files with names and dates. Every page is counted |
| **Check before you send** | Shows hidden comments, authors, locations, hidden sheets and text under black boxes, and makes a clean copy |
| **Repair a file** | Opens damaged PDF, Office, EPUB, ZIP and image files again and says what was lost |
| **Rescue a film** | A recording that was cut off when the battery died can open again. If it has no table of contents, add one good film from the same phone or camera. You see how many minutes came back and where the picture is damaged |

OmniConv never changes your original file. It is not legal or tax advice, so read the result before you use it.

### Get ready for a test

Open a set of files in the library. OmniConv makes a practice test from them, checks your answers and shows the page behind each one. You can also explain a topic in your own words and see what is wrong or missing, add old tests to find topics that keep coming back, and open a map of the main ideas. What went badly becomes flashcards for Anki.

From the same files you can also make:

- **a cheat sheet**: formulas, definitions and important numbers on one printed page
- **a page about one topic**: everything that your files say about it, with a link at every sentence
- **a list worth checking**: sentences from different files that do not agree, side by side
- **a list of gaps**: what the lecture says and your own notes do not

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/gaps-dark.webp">
    <img src="docs/images/gaps-light.webp" alt="Notes and a lecture are dropped, the missing facts are listed, and a click opens the page with the sentence highlighted">
  </picture>
</p>

You can also ask one question to all files at once.

### A bibliography from your files

Drop the articles and books you used. OmniConv takes the authors, title, year, journal and DOI from the files and writes the list in the style you need: APA, ISO 690, MLA or IEEE. Copy it, or save it as Word, BibTeX or RIS. What it cannot find stays empty for you to fill in.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/refs-dark.webp">
    <img src="docs/images/refs-light.webp" alt="Three articles are dropped, their entries appear with authors, years and journals, and the style changes from APA to IEEE">
  </picture>
</p>

### Photos

Remove the background, erase a thing that you mark with a brush, or lift a signature from paper. The original stays as it was.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/photo-dark.webp">
    <img src="docs/images/photo-light.webp" width="620" alt="A photo of a horse is dropped, the background disappears, and a slider shows the picture before and after">
  </picture>
</p>

### Make it yours

Pick one of six colours in **Settings**, or choose your own. OmniConv works out the shades for the dark and the light mode and keeps the text easy to read. Pages of your documents stay white.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/colours-dark.webp">
    <img src="docs/images/colours-light.webp" width="620" alt="The colour of the app changes from graphite to blue, green, plum and clay, then from dark to light">
  </picture>
</p>

### More tools

| | |
|:--|:--|
| **Search everything** | <kbd>Ctrl</kbd> + <kbd>K</kbd> finds a word or an idea in files, recordings, notes, cards and conversations, and opens the exact page or minute |
| **Recordings** | Turn an audio file into a note or text, cut out silence, reduce noise in speech, tell speakers apart, make a PDF from the slides in a video, translate subtitles, record a lecture with live text |
| **Paper** | Turn photos into a clean scan, flatten a bent page, read handwriting together with formulas |
| **Listen** | Make an MP3 with chapters from a document, read by a voice on your computer |
| **Table from files** | Name the columns, drop thirty invoices and get an Excel file. Every value shows where it came from |
| **Personal data** | Find ID numbers, addresses, phones and accounts in a PDF and remove them for good |
| **Recipes** | Save a few steps as one button, or write what you want and let the model plan the steps. Heavy jobs can wait for the night |
| **Without opening the app** | A watched folder, the Windows right-click menu, and **Share** on an Android phone |

### Made to keep working

- **Big jobs wait for their turn.** Reading scans, speech and the language model share one memory guard. When memory is short, the next job waits instead of failing.
- **A broken PDF cannot close the app.** Every new PDF is first opened in a separate process with a time and memory limit. If it fails there, you get a message and an offer to repair the file.
- **Originals are never changed.** Every result is a new file.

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
| 12 GB of graphics memory | `google/gemma-4-12b-qat` | 7.2 GB |
| 6 GB of graphics memory, or 16 GB of RAM | `google/gemma-4-e4b` | 6.3 GB |
| 8 GB of RAM | `mistralai/ministral-3-3b` | 3.0 GB |

Smaller models are faster to download, but they make more mistakes. The same model also reads handwriting and difficult scans, so one download is enough. NVIDIA, AMD and Intel cards all count. **Settings → AI** shows what your computer can do and what is missing.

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
| Microsoft Office or LibreOffice | Word, Excel and PowerPoint files to PDF |
| Chrome or Edge | Web pages, notebooks and SVG drawings that look the same in the PDF or picture |
| Ghostscript | The strongest PDF compression |
| Whisper | Speech to text. OmniConv asks before it downloads the model: `large-v3` (3.1 GB) or `large-v3-turbo` (1.6 GB) on weaker computers |
| Precise document search | Finds the right place also when the document uses other words than your question. Download it in **Settings** (3.5 GB). It is made for Polish |

The search models are [mmlw-retrieval-roberta-large-v2](https://huggingface.co/sdadas/mmlw-retrieval-roberta-large-v2) and [polish-reranker-roberta-v3](https://huggingface.co/sdadas/polish-reranker-roberta-v3), both under the Gemma licence.

</details>

## Use it on your phone

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-dark.webp">
    <img src="docs/images/phone-light.webp" alt="Three phones: a picture is converted, a question about a document is answered with a quote, and pages of a PDF are rotated and removed">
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

Devices in your Tailscale network connect without an access code. You can turn this off in **Settings**. The settings of the computer itself (network, results folder, models, start page) are shown and work only at `http://localhost:5000`, and Tailscale Funnel requests are not trusted.

The extension works through the same `https` address and does not ask for permission there.

To use your own domain, put OmniConv behind a reverse proxy with HTTPS and add the domain to `OMNICONV_ALLOWED_HOSTS`. The access code is still required.

</details>

## Browser extension

Ask about the page, PDF or video you have open. A click on a quote jumps to the sentence on the page or to the moment in the video. You can also download media, convert a linked file, save an article as PDF, DOCX, EPUB or Markdown, and collect files from a page.

Select a sentence and it becomes a flashcard with a link back to the page. If a video has no subtitles, click **Listen to the video** in the side panel: OmniConv writes down what it hears, then you can ask about it. In a Google Meet or Teams call its first button [records the call](#notes-from-an-online-call).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/firefox-dark.webp">
    <img src="docs/images/firefox-light.webp" alt="A question about an article is asked in the side panel, and a click on the quote highlights the sentence on the page">
  </picture>
</p>

To add it, open OmniConv in Firefox on the same computer, go to **Settings → Browser** and click **Add to Firefox**. In Chrome and Edge the same place shows three short steps, because the extension is not in their stores.

| Shortcut in Firefox | In Chrome and Edge | What it does |
|:--|:--|:--|
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>A</kbd> | <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>Q</kbd> | Ask about this page |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>O</kbd> | the same | Open the menu |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>S</kbd> | the same | Copy text from a part of the screen |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>C</kbd> | <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>F</kbd> | Make a flashcard from the selected text |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>D</kbd> | not set | Download the video from this page |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>M</kbd> | not set | Download it as MP3 |

## Supported formats

| From | To |
|:--|:--|
| **PDF** | DOCX, XLSX, CSV, TXT, MD, HTML, EPUB, CBZ, page images |
| **Word** (DOCX, DOC) | PDF, TXT, MD, HTML, EPUB |
| **PowerPoint** (PPTX, PPT) | PDF, DOCX, TXT, MD, HTML |
| **Tables** (XLSX, XLS, ODS, CSV, TSV) | PDF, XLSX, CSV, MD, HTML |
| **LibreOffice and RTF** (ODT, ODP, RTF) | PDF, DOCX, TXT, MD, HTML, EPUB |
| **Web page** (HTML) | PDF, DOCX, MD, TXT, EPUB |
| **Jupyter notebook** (IPYNB) | PDF, HTML, DOCX, MD, PY |
| **Text** (TXT) | PDF, DOCX, MD, HTML, EPUB, TXT in UTF-8 |
| **EPUB** | PDF, DOCX, TXT, MD, HTML |
| **Markdown** | PDF, DOCX, HTML, EPUB, TXT |
| **Drawings** (SVG) | PNG, JPG, WEBP, PDF |
| **Images** | JPG, PNG, WEBP, GIF, BMP, TIFF, ICO, PDF |
| **Audio** | MP3, WAV, M4A, FLAC, OGG, OPUS, AIFF |
| **Video** | MP4, WEBM, MKV, MOV, AVI, GIF, or only the sound as MP3, WAV, AAC, OGG |
| **Scans and photos** (OCR) | TXT, DOCX, MD, HTML, searchable PDF; XLSX with the tables from the page |
| **Speech** in audio and video | TXT, DOCX, MD, SRT and VTT subtitles |

<details>
<summary><b>All input extensions</b></summary>
<br>

| | |
|:--|:--|
| Audio | MP3, WAV, OGG, FLAC, M4A, AAC, AC3, ALAC, DTS, EAC3, TTA, WV, AIFF, APE, WMA, OPUS |
| Video | MP4, AVI, MKV, MOV, WMV, FLV, WEBM, 3GP, MPEG, MPG, M4V, TS, MTS, VOB |
| Images | JPG, JPEG, PNG, GIF, BMP, TIFF, TIF, WEBP, ICO, HEIC, HEIF, AVIF, PSD, SVG |
| Documents | PDF, DOCX, DOC, ODT, RTF, TXT, PPTX, PPT, ODP, XLSX, XLS, ODS, CSV, TSV, HTML, HTM, IPYNB, EPUB, MD, MARKDOWN |
| Archives | ZIP, TAR, GZ, TGZ, BZ2, TBZ2, XZ, TXZ |

</details>

## Privacy

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/local-dark.svg">
    <img src="docs/images/local-light.svg" width="720" alt="Animation: a file goes to OmniConv and comes back as an answer, all inside your computer">
  </picture>
</p>

Your files, questions and transcripts stay on your computer. OmniConv has no account, no ads and no tracking. It uses the internet only for things you ask for, such as downloading a video or a model, and to keep [yt-dlp](https://github.com/yt-dlp/yt-dlp) up to date, which you can turn off.

Converted and compressed files are deleted after 24 hours, or after the time you pick in **Settings**. Everything else stays until you delete it: downloaded videos, PDF files, notes, flashcard decks, the library and conversations.

## Configuration

Most options are in **Settings**. The rest are environment variables, which you can also put in a `.env` file next to `run.py`.

<details>
<summary><b>All variables</b></summary>
<br>

| Variable | Default | Description |
|:--|:--|:--|
| `OMNICONV_PORT` | `5000` | Port of the app |
| `OMNICONV_MAX_UPLOAD_MB` | `10240` | Largest upload in MB |
| `OMNICONV_RETENTION_HOURS` | `24` | How long converted and compressed files are kept. `0` keeps them forever. The value picked in Settings comes first |
| `OMNICONV_ALLOWED_HOSTS` | empty | Extra host names for a reverse proxy, separated by commas |
| `OMNICONV_ALLOW_PRIVATE_URLS` | `0` | `1` lets the app download from addresses in your own network |
| `OMNICONV_NO_UPDATE` | empty | `1` turns off yt-dlp updates |
| `OMNICONV_LMSTUDIO_AUTOSTART` | `1` | `0` stops OmniConv from starting the LM Studio server |
| `LMSTUDIO_API_URL` | `http://127.0.0.1:1234/api/v1/chat` | Address of LM Studio |
| `LLM_MODEL` | `google/gemma-4-26b-a4b-qat` | Language model for every task. When it is empty, the app uses a model that you have |
| `LLM_OCR_MODEL` | `qwen/qwen3.5-9b` | Model that reads scans and photos. When it is empty and this model is not downloaded, the language model reads them |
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
uv run python scripts/build_extension.py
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
extensions/            browser extension, Chrome files are built from the Firefox ones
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
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Version 7.1.1
```

The result is in `installer\dist`.

</details>

Built with [FFmpeg](https://ffmpeg.org/), [PyMuPDF](https://pymupdf.readthedocs.io/), [RapidOCR](https://github.com/RapidAI/RapidOCR), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [LM Studio](https://lmstudio.ai/), [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [spotDL](https://github.com/spotDL/spotify-downloader).

## License

The code of OmniConv is under the [MIT License](LICENSE).

The libraries it installs keep their own licenses. PyMuPDF, pdf2docx and EbookLib are under the GNU AGPL 3.0, so a version of the app that you distribute or run for others together with them has to follow that license too. The files in `app/static/vendor` are listed in [LICENSES.md](app/static/vendor/LICENSES.md).
