# Copyist

Turn photographs and scans of documents into checked, searchable text, on your own computer.

[中文说明](README.zh-CN.md)

Copyist reads a folder of images and PDFs with [Tesseract](https://github.com/tesseract-ocr/tesseract) and, if you wish, an AI model of your choice. You then check each transcription side by side with the picture. It was built for archival and historical research, but works for any pile of photographed pages.

- **Your folder, your files.** Point Copyist at a folder of photos (JPEG, PNG, TIFF, HEIC from iPhones, and more) or PDFs. It writes one Markdown file per page, with the details in front matter. There is no database and no account, and your originals are never changed.
- **Tesseract built in.** Pages are turned upright and straightened automatically. Each change is kept only when it measurably improves the reading.
- **Any model, or none.** Use Claude, OpenAI, Gemini, OpenRouter, DeepSeek, Qwen, or any OpenAI-compatible service. You can also run a model on your own computer with Ollama or LM Studio. Tesseract reads first, and the model reads the image with that draft as a hint. Without a model, nothing leaves your computer.
- **Check side by side.** Zoom and pan the image next to an editor. Compare the Tesseract and model readings, then mark each page checked. Your edits are never overwritten: a later machine reading is kept beside your version for you to compare.
- **Archive references.** Copyist finds call numbers such as `MS/12/3` or `FO 371/12345` on the page, and you can add your own patterns. Confirm a reference for one page and carry it forward to the following pages. You can also import a catalogue (finding aid) as CSV to see titles, dates and suggested matches.
- **Page numbers.** Copyist reads printed page numbers in the margins and suggests them; clear readings can be confirmed all at once. It then points out gaps and repeats, such as a page missed or photographed twice.
- **Library and export.** Search everything you have transcribed, filter by status or reference, and export to Markdown, plain text, CSV or JSON.

## Install

**macOS and Linux:** open Terminal and run:

```sh
curl -fsSL https://raw.githubusercontent.com/azurebao/copyist/main/install.sh | sh
```

The installer sets up Tesseract and its language packs (on macOS through [Homebrew](https://brew.sh), which you need first; on Linux through apt, dnf or pacman). It puts Copyist in its own Python environment in `~/.copyist` and adds a `copyist` command. Run it again to update.

**Windows:** open PowerShell and run:

```powershell
powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/azurebao/copyist/main/install.ps1 | iex"
```

This installs Tesseract and Python with `winget` if needed, and adds Copyist to the Start menu and Desktop.

**By hand:** install Tesseract and Python 3.10 or newer, then:

```sh
pip install https://github.com/azurebao/copyist/archive/refs/heads/main.zip
```

## Use

Start Copyist:

```sh
copyist
```

It opens in your web browser at `http://127.0.0.1:8765`. Keep the terminal window open while you work, and press Ctrl+C there to stop. The app has five tabs:

1. **Read.** Choose a folder, how to read (Tesseract only, model only, or both) and the languages on the pages. Then start. Results go to `copyist-output` inside the folder unless you choose another place.
2. **Check.** Each page is shown beside its transcription. Correct it, set the archive reference, and press **Checked, next** (⌘/Ctrl+Enter). Alt+← and Alt+→ move between pages.
3. **Fix.** Pages that failed or gave no text are listed here. Turn them and try again, read them with a model, type them in, or mark them blank.
4. **Library.** Search and read everything, import a catalogue, and export.
5. **Settings.** Choose the model, default languages, reference patterns, and the instructions sent to the model.

You can also work without the browser:

```sh
copyist ocr "/path/to/photos" --mode tesseract --lang eng+fra
copyist doctor        # check that Tesseract, PDF and HEIC support are installed
```

## Choosing a model

In **Settings → Model**, pick a service, paste its API key and name a model that accepts images. **List models** shows what the service offers, and **Test** sends a small image to confirm the model can read it.

| Service | Address (filled in for you) | Notes |
|---|---|---|
| Claude (Anthropic) | — | Uses the official Anthropic SDK. Default model `claude-opus-5-5`. Leave the key empty to use `ANTHROPIC_API_KEY` or an `ant auth login` sign-in. |
| OpenAI | `https://api.openai.com/v1` | |
| Google Gemini | `https://generativelanguage.googleapis.com/v1beta/openai/` | |
| OpenRouter | `https://openrouter.ai/api/v1` | Many models behind one key. |
| DeepSeek | `https://api.deepseek.com/v1` | Choose a model that accepts images. |
| Qwen (Alibaba Cloud) | `https://dashscope.aliyuncs.com/compatible-mode/v1` | |
| Ollama (on this computer) | `http://localhost:11434/v1` | No key needed. Pull a vision model first. |
| LM Studio (on this computer) | `http://localhost:1234/v1` | No key needed. Load a vision model first. |
| Other | any OpenAI-compatible `/v1` address | |

Keys are stored only in Copyist's settings file on your computer, readable by you alone. Its location depends on the system: `~/Library/Application Support/Copyist` on macOS, `~/.config/copyist` on Linux, and `%APPDATA%\Copyist` on Windows. Keys are never sent back to the browser page.

**Privacy.** With **Tesseract only**, or a model running on your computer, nothing leaves your machine. When a cloud model reads a page, that page image (and the Tesseract draft) is sent to the service you chose, under your account and its terms. Copyist itself sends nothing anywhere else (apart from downloading an OCR language when you ask it to) and listens only on `127.0.0.1`.

## Where the results are

```
your-folder/
  IMG_0001.jpg                 your originals, never changed
  copyist-output/
    IMG_0001.md                one transcription per page
    report.p003.md             page 3 of report.pdf
    exports/                   files from Library → Export
    .copyist/                  what each engine returned, references, catalogue
```

**OCR languages.** The installer adds Tesseract's languages (all of them on macOS if you agree; a common set on Linux; English on Windows). To add one later, use **Settings → Add an OCR language**: it downloads that language from the Tesseract project on GitHub, and nothing else is sent.

Each Markdown file starts with front matter that any Markdown tool (Obsidian, for example) can read:

```yaml
---
source: "IMG_0001.jpg"
status: "checked"
reference: "MS/12/3"
page_number: "12"
engine: "tesseract+model"
model: "claude-opus-5-5"
ocr_language: "eng"
ocr_confidence: 91.4
---
```

You can edit these files in any editor. If a file changes outside Copyist, Copyist notices and does not replace your text.

## Archive references and catalogues

Copyist suggests references it finds in the text. Out of the box it recognises the common slash forms: `MS/12/3`, `HO 45/9876`, `FO 371/12345`. A suggestion counts only after you confirm it.

For other forms, add patterns in **Settings → Archive references**, one regular expression per line:

```
Add MS \d+(?:/\d+)*
J\d{3}-\d{3}-\d{4}
Box (\d+), folder (\d+)
```

The box below the patterns shows what each one finds as you type.

To use a catalogue, open **Library → Catalogue** and import a CSV with a `reference` column. A column named `call number`, `shelfmark` or `档号` also works. `title`, `date` and `description` columns are optional. Ranges such as `MS/12/1-MS/12/9` or `HO 45/1-40` are understood. Pages with a confirmed reference then show the catalogue title. Pages without one get suggestions, from a reference printed on the page or from words they share with catalogue entries.

## Current limitations and plans

This is an early version. The whole workflow works (read, check, store in the library, export), but some material is not handled well yet:

- **Chinese, Japanese and other non-Latin scripts, vertical text and handwriting.** Tesseract reads these poorly, so Chinese recognition is not yet good enough without a model. Read such pages with a model: a cloud service, or one running on your computer in LM Studio or Ollama. Better built-in Chinese recognition, for example with [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR), is the next planned step.
- **Page numbers** are found when printed on their own in the top or bottom margin, or at the end of a capitalised running head ("ANNUAL REPORT 9"). Numbers elsewhere need to be typed in.
- **Complex layouts.** Columns, tables, and several documents photographed together come out in Tesseract's reading order. Check them carefully, or use a model.
- **Local models are slow.** A model running on your own computer can take a minute or more per page.

Problems and suggestions are welcome as GitHub issues.

## Update and uninstall

To update, run the install command again.

To uninstall on macOS or Linux, delete `~/.copyist` and the `copyist` link, which is in `$(brew --prefix)/bin` or `~/.local/bin`. On Windows, delete `%LOCALAPPDATA%\Copyist` and the shortcuts. Your folders and transcriptions are not touched.

## Development

```sh
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/python -m unittest discover -s tests -t .
```

The tests use generated pages and stand-in model services, so they never call a real model.

## Licence

MIT, see [LICENSE](LICENSE). Copyist bundles [marked](https://github.com/markedjs/marked) (MIT; licence in `copyist/static/vendor`). It uses Tesseract (Apache 2.0), Pillow, pillow-heif, pypdfium2 and the Anthropic and OpenAI SDKs, installed separately under their own licences.
