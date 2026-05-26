# Scripture Index Extractor

Convert printed Scripture Index PDFs into grouped JSON using Gemini vision.

```json
[
  {
    "book": "Genesis",
    "references": [
      {
        "reference": "1:27",
        "pages": "202, 203"
      }
    ]
  }
]
```

## Layout

```text
cli.py              CLI and extraction code
pdfs/               Sample source PDFs
prompts/prompt.md   Extraction prompt
schema/schema.json  Gemini response schema
outputs/            Generated files, ignored by git
```

## Setup

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

Set an API key:

```bash
export GEMINI_API_KEY="..."
```

`GOOGLE_API_KEY` also works. A local `auth/google.json` with `token`, `api_key`,
or `key` is supported and ignored by git.

## Run

Process one PDF:

```bash
python cli.py extract pdfs/piper-scripture-index.pdf
```

Process the PDFs in `pdfs/`:

```bash
python cli.py batch
```

Rebuild JSON from existing page files without API calls:

```bash
python cli.py batch --resume
```

Convert unified JSON into compact grouped JSON:

```bash
python cli.py compact \
  outputs/piper-scripture-index/json/unified-index.json \
  outputs/piper-scripture-index/json/unified-index-compact.json
```

## Outputs

Each PDF writes to `outputs/<pdf-stem>/json/`:

- `page-0001.json`, etc.
- `all-pages.json`
- `unified-index.json`
- `unified-index-compact.json`

`outputs/run-summary.json` records duration, token usage, estimated API cost, and
book-order repairs. The entire `outputs/` folder is ignored by git.
