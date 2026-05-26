#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import fitz
from google import genai
from google.genai import types


ROOT = Path(__file__).resolve().parent
DEFAULT_PROMPT = ROOT / "prompts" / "prompt.md"
DEFAULT_SCHEMA = ROOT / "schema" / "schema.json"
DEFAULT_OUTPUTS = ROOT / "outputs"
DEFAULT_AUTH = ROOT / "auth" / "google.json"
DEFAULT_MODEL = "gemini-3.1-flash-lite"
API_VERSION = "v1beta"
LOCATION = "global"
DEFAULT_DPI = 220
DEFAULT_MAX_OUTPUT_TOKENS = 50000
DEFAULT_THINKING_LEVEL = "HIGH"
DEFAULT_TEMPERATURE = 1.0
DEFAULT_RETRIES = 5
DEFAULT_RETRY_SLEEP = 2.0
PRICING_SOURCE_URL = "https://ai.google.dev/gemini-api/docs/pricing"
PRICING_CHECKED_ON = "2026-05-26"
USAGE_KEYS = [
    "prompt_token_count",
    "candidates_token_count",
    "total_token_count",
    "thoughts_token_count",
    "cached_content_token_count",
]
PRICING = {
    "gemini-3.1-flash-lite": {
        "input_per_million_tokens_usd": 0.25,
        "output_per_million_tokens_usd": 1.50,
        "cached_input_per_million_tokens_usd": 0.025,
        "pricing_label": "Gemini 3.1 Flash-Lite standard text/image/video pricing",
        "source_url": PRICING_SOURCE_URL,
        "checked_on": PRICING_CHECKED_ON,
        "notes": "Output pricing includes response tokens and thinking tokens.",
    }
}
BOOK_ORDER = [
    "Genesis",
    "Exodus",
    "Leviticus",
    "Numbers",
    "Deuteronomy",
    "Joshua",
    "Judges",
    "Ruth",
    "1 Samuel",
    "2 Samuel",
    "1 Kings",
    "2 Kings",
    "1 Chronicles",
    "2 Chronicles",
    "Ezra",
    "Nehemiah",
    "Esther",
    "Job",
    "Psalms",
    "Psalm",
    "Proverbs",
    "Ecclesiastes",
    "Song of Solomon",
    "Isaiah",
    "Jeremiah",
    "Lamentations",
    "Ezekiel",
    "Daniel",
    "Hosea",
    "Joel",
    "Amos",
    "Obadiah",
    "Jonah",
    "Micah",
    "Nahum",
    "Habakkuk",
    "Zephaniah",
    "Haggai",
    "Zechariah",
    "Malachi",
    "Matthew",
    "Mark",
    "Luke",
    "John",
    "Acts",
    "Romans",
    "1 Corinthians",
    "2 Corinthians",
    "Galatians",
    "Ephesians",
    "Philippians",
    "Colossians",
    "1 Thessalonians",
    "2 Thessalonians",
    "1 Timothy",
    "2 Timothy",
    "Titus",
    "Philemon",
    "Hebrews",
    "James",
    "1 Peter",
    "2 Peter",
    "1 John",
    "2 John",
    "3 John",
    "Jude",
    "Revelation",
]
BOOK_RANK = {book.casefold(): index for index, book in enumerate(BOOK_ORDER)}
SAMPLE_PDFS = {
    "reading": ROOT / "pdfs" / "reading-the-bible-supernaturally-en-index.pdf",
    "piper": ROOT / "pdfs" / "piper-scripture-index.pdf",
}


def read_text(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"missing file: {path}")
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"empty file: {path}")
    return text


def read_json(path: Path) -> Any:
    try:
        return json.loads(read_text(path))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}") from exc


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def resolve(path: str | Path) -> Path:
    value = Path(path).expanduser()
    if not value.is_absolute():
        value = ROOT / value
    return value.resolve()


def display(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path.resolve())


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def clean(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def as_int(value: Any) -> int:
    if value in (None, ""):
        return 0
    return int(value)


def normalized(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(key): normalized(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalized(item) for item in value]
    if isinstance(value, tuple):
        return [normalized(item) for item in value]
    if hasattr(value, "model_dump"):
        return normalized(value.model_dump(mode="json"))
    if hasattr(value, "dict"):
        return normalized(value.dict())
    return str(value)


def api_key(auth: Path) -> tuple[str, str]:
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        value = os.environ.get(name)
        if value:
            return value, name
    for candidate in (auth, DEFAULT_AUTH):
        candidate = resolve(candidate)
        if not candidate.exists():
            continue
        data = read_json(candidate)
        if not isinstance(data, dict):
            raise ValueError(f"auth JSON must be an object: {candidate}")
        value = data.get("token") or data.get("api_key") or data.get("key")
        if value:
            return str(value), display(candidate)
    raise FileNotFoundError("set GEMINI_API_KEY, GOOGLE_API_KEY, or auth/google.json")


def render_pdf(pdf: Path, images: Path, dpi: int, overwrite: bool) -> list[Path]:
    if not pdf.exists():
        raise FileNotFoundError(f"missing PDF: {pdf}")
    images.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf)
    if doc.page_count == 0:
        raise ValueError(f"PDF has no pages: {pdf}")
    matrix = fitz.Matrix(dpi / 72.0, dpi / 72.0)
    paths = []
    for index in range(doc.page_count):
        path = images / f"page-{index + 1:04d}.png"
        if path.exists() and not overwrite:
            paths.append(path)
            continue
        pixmap = doc.load_page(index).get_pixmap(matrix=matrix, alpha=False)
        pixmap.save(str(path))
        paths.append(path)
    doc.close()
    return paths


def thinking(level: str) -> types.ThinkingConfig:
    enum_type = getattr(types, "ThinkingLevel", None)
    if enum_type is not None and hasattr(enum_type, level):
        return types.ThinkingConfig(thinking_level=getattr(enum_type, level))
    return types.ThinkingConfig(thinking_level=level)


def usage(response: Any) -> dict[str, Any]:
    metadata = getattr(response, "usage_metadata", None)
    if metadata is None:
        return {}
    return {
        key: getattr(metadata, key)
        for key in USAGE_KEYS
        if getattr(metadata, key, None) is not None
    }


def cost(model: str, usage_data: dict[str, Any]) -> dict[str, Any]:
    prompt_tokens = as_int(usage_data.get("prompt_token_count"))
    cached_tokens = as_int(usage_data.get("cached_content_token_count"))
    output_tokens = as_int(usage_data.get("candidates_token_count"))
    thinking_tokens = as_int(usage_data.get("thoughts_token_count"))
    billable_input = max(prompt_tokens - cached_tokens, 0)
    billable_output = output_tokens + thinking_tokens
    result: dict[str, Any] = {
        "currency": "USD",
        "estimated": False,
        "prompt_tokens": prompt_tokens,
        "cached_input_tokens": cached_tokens,
        "billable_input_tokens": billable_input,
        "output_tokens": output_tokens,
        "thinking_tokens": thinking_tokens,
        "billable_output_tokens": billable_output,
        "estimated_input_cost_usd": 0.0,
        "estimated_cached_input_cost_usd": 0.0,
        "estimated_output_cost_usd": 0.0,
        "estimated_total_cost_usd": 0.0,
    }
    prices = PRICING.get(model)
    if not prices:
        result["warning"] = f"no pricing configured for {model}"
        return result
    input_cost = billable_input / 1_000_000 * prices["input_per_million_tokens_usd"]
    cached_cost = cached_tokens / 1_000_000 * prices["cached_input_per_million_tokens_usd"]
    output_cost = billable_output / 1_000_000 * prices["output_per_million_tokens_usd"]
    result.update(
        {
            "estimated": True,
            "pricing": prices,
            "estimated_input_cost_usd": round(input_cost, 8),
            "estimated_cached_input_cost_usd": round(cached_cost, 8),
            "estimated_output_cost_usd": round(output_cost, 8),
            "estimated_total_cost_usd": round(input_cost + cached_cost + output_cost, 8),
        }
    )
    return result


def parse_json_text(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return json.loads(text)


def flatten_entries(value: Any) -> list[dict[str, str]]:
    value = normalized(value)
    if value is None:
        return []
    if isinstance(value, dict):
        value = value.get("entries")
    if not isinstance(value, list):
        raise ValueError("model output must be a list")
    rows = []
    for entry in value:
        if not isinstance(entry, dict):
            continue
        book = clean(entry.get("book"))
        refs = entry.get("references", entry.get("entries"))
        if book and isinstance(refs, list):
            for ref in refs:
                if not isinstance(ref, dict):
                    continue
                reference = clean(ref.get("reference"))
                pages = clean(ref.get("pages"))
                if reference and pages:
                    rows.append({"book": book, "reference": reference, "pages": pages})
            continue
        reference = clean(entry.get("reference"))
        pages = clean(entry.get("pages"))
        if book and reference and pages:
            rows.append({"book": book, "reference": reference, "pages": pages})
    return rows


def group_entries(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    groups = []
    by_book = {}
    for row in rows:
        book = row["book"]
        group = by_book.get(book)
        if group is None:
            group = {"book": book, "references": []}
            by_book[book] = group
            groups.append(group)
        group["references"].append({"reference": row["reference"], "pages": row["pages"]})
    return groups


def content(prompt: str, image: Path, page: int, previous: Path | None) -> list[types.Content]:
    text = (
        f"{prompt}\n\n"
        f"Target page number in source PDF: {page}.\n"
        "The TARGET page image is the only page to extract.\n"
        "If the target page begins in the middle of a Bible book, use the previous page "
        "image only to infer the active book heading.\n"
        "Return only JSON that matches the response schema."
    )
    parts = [
        types.Part.from_text(text=text),
        types.Part.from_text(text=f"TARGET PAGE {page}. Extract scripture references from this image."),
        types.Part.from_bytes(data=image.read_bytes(), mime_type="image/png"),
    ]
    if previous is not None:
        parts.extend(
            [
                types.Part.from_text(
                    text=f"Reference only: previous page {page - 1}. Do not extract rows from this image."
                ),
                types.Part.from_bytes(data=previous.read_bytes(), mime_type="image/png"),
            ]
        )
    return [types.Content(role="user", parts=parts)]


def save_response(
    responses: Path,
    page: int,
    attempt: int,
    image: Path,
    previous: Path | None,
    response: Any,
    status: str,
    error: str | None = None,
) -> None:
    name = f"page-{page:04d}-attempt-{attempt:02d}"
    text = (getattr(response, "text", "") or "").strip()
    write_json(
        responses / f"{name}.json",
        {
            "generated_at": now(),
            "page_number": page,
            "attempt_number": attempt,
            "status": status,
            "error": error,
            "image_path": display(image),
            "previous_image_path": display(previous) if previous is not None else None,
            "response_text": text,
            "usage": usage(response),
            "response": normalized(response),
        },
    )
    (responses / f"{name}.txt").write_text(text + "\n", encoding="utf-8")


def extract_page(
    client: genai.Client,
    model: str,
    prompt: str,
    schema: Any,
    responses: Path,
    image: Path,
    previous: Path | None,
    page: int,
    total_pages: int,
    max_output_tokens: int,
    thinking_level: str,
    temperature: float,
    retries: int,
    retry_sleep: float,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=schema,
        max_output_tokens=max_output_tokens,
        temperature=temperature,
        thinking_config=thinking(thinking_level),
    )
    request = content(prompt, image, page, previous)
    last_error = None
    for index in range(retries + 1):
        attempt = index + 1
        try:
            response = client.models.generate_content(model=model, contents=request, config=config)
            parsed = getattr(response, "parsed", None)
            if parsed is not None:
                save_response(responses, page, attempt, image, previous, response, "parsed")
                return flatten_entries(parsed), usage(response)
            text = (getattr(response, "text", "") or "").strip()
            if not text:
                save_response(
                    responses,
                    page,
                    attempt,
                    image,
                    previous,
                    response,
                    "empty-text",
                    "empty response",
                )
                raise ValueError("empty response")
            parsed_text = parse_json_text(text)
            save_response(responses, page, attempt, image, previous, response, "parsed-from-text")
            return flatten_entries(parsed_text), usage(response)
        except Exception as exc:
            last_error = exc
            if index < retries:
                delay = retry_sleep * (2**index)
                print(
                    f"[retry] page {page}/{total_pages}: {exc} (retrying in {delay:.1f}s)",
                    file=sys.stderr,
                    flush=True,
                )
                time.sleep(delay)
    raise RuntimeError(f"page {page} failed after retries: {last_error}") from last_error


def page_record(page: int, image: Path, model: str, rows: list[dict[str, str]], usage_data: dict[str, Any]) -> dict[str, Any]:
    return {
        "page_number": page,
        "image_path": display(image),
        "model": model,
        "entries": rows,
        "usage": normalized(usage_data),
        "cost": cost(model, usage_data),
    }


def existing_page(path: Path, page: int, image: Path, model: str) -> dict[str, Any]:
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError(f"page JSON must be an object: {path}")
    usage_data = data.get("usage", {})
    if not isinstance(usage_data, dict):
        usage_data = {}
    return page_record(page, image, clean(data.get("model")) or model, flatten_entries(data.get("entries", [])), usage_data)


def unique(values: list[Any]) -> list[Any]:
    seen = set()
    result = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def unified(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    by_key = {}
    for page in pages:
        page_number = as_int(page.get("page_number"))
        entries = page.get("entries", [])
        if not isinstance(entries, list):
            raise ValueError(f"page {page_number} entries must be a list")
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            book = clean(entry.get("book"))
            reference = clean(entry.get("reference"))
            pages_value = clean(entry.get("pages"))
            if not book or not reference or not pages_value:
                continue
            key = (book.casefold(), reference.casefold())
            current = by_key.get(key)
            if current is None:
                current = {
                    "book": book,
                    "reference": reference,
                    "pages": pages_value,
                    "page_reference_fragments": [pages_value],
                    "source_page_numbers": [page_number],
                    "occurrence_count": 1,
                }
                by_key[key] = current
                result.append(current)
                continue
            current["page_reference_fragments"] = unique(current["page_reference_fragments"] + [pages_value])
            current["pages"] = "; ".join(current["page_reference_fragments"])
            current["source_page_numbers"] = unique(current["source_page_numbers"] + [page_number])
            current["occurrence_count"] = as_int(current.get("occurrence_count", 1)) + 1
    return result


def book_groups(entries: list[Any]) -> list[dict[str, Any]]:
    groups = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        book = clean(entry.get("book"))
        if not book:
            continue
        if groups and groups[-1]["book"] == book:
            groups[-1]["end_index"] = index
            continue
        groups.append(
            {
                "book": book,
                "rank": BOOK_RANK.get(book.casefold()),
                "start_index": index,
                "end_index": index,
            }
        )
    return groups


def repair_books(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    repairs = []
    previous_book = ""
    previous_rank = None
    for page in pages:
        entries = page.get("entries", [])
        if not isinstance(entries, list):
            continue
        groups = book_groups(entries)
        if previous_book and previous_rank is not None and len(groups) > 1:
            first = groups[0]
            later = [group["rank"] for group in groups[1:] if group.get("rank") is not None]
            first_rank = first.get("rank")
            if first_rank is not None and later and first_rank > min(later) and previous_rank <= min(later):
                start = as_int(first["start_index"])
                end = as_int(first["end_index"])
                old_book = first["book"]
                for entry in entries[start : end + 1]:
                    if isinstance(entry, dict):
                        entry["book"] = previous_book
                repairs.append(
                    {
                        "page_number": as_int(page.get("page_number")),
                        "old_book": old_book,
                        "new_book": previous_book,
                        "entry_count": end - start + 1,
                        "reason": "page-opening book carried over from the previous page",
                    }
                )
                groups = book_groups(entries)
        if groups:
            previous_book = groups[-1]["book"]
            previous_rank = groups[-1]["rank"]
    return repairs


def usage_summary(pages: list[dict[str, Any]]) -> dict[str, int]:
    summary = {key: 0 for key in USAGE_KEYS}
    for page in pages:
        usage_data = page.get("usage", {})
        if not isinstance(usage_data, dict):
            continue
        for key in USAGE_KEYS:
            summary[key] += as_int(usage_data.get(key))
    return summary


def cost_summary(pages: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "currency": "USD",
        "estimated": True,
        "estimated_pages": 0,
        "unpriced_pages": 0,
        "prompt_tokens": 0,
        "cached_input_tokens": 0,
        "billable_input_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
        "billable_output_tokens": 0,
        "estimated_input_cost_usd": 0.0,
        "estimated_cached_input_cost_usd": 0.0,
        "estimated_output_cost_usd": 0.0,
        "estimated_total_cost_usd": 0.0,
        "models_used": [],
        "warnings": [],
    }
    models = []
    for page in pages:
        model = clean(page.get("model"))
        if model:
            models.append(model)
        page_cost = page.get("cost", {})
        if not isinstance(page_cost, dict):
            summary["estimated"] = False
            summary["unpriced_pages"] += 1
            summary["warnings"].append(f"page {page.get('page_number')} has no cost metadata")
            continue
        for key in (
            "prompt_tokens",
            "cached_input_tokens",
            "billable_input_tokens",
            "output_tokens",
            "thinking_tokens",
            "billable_output_tokens",
        ):
            summary[key] += as_int(page_cost.get(key))
        for key in (
            "estimated_input_cost_usd",
            "estimated_cached_input_cost_usd",
            "estimated_output_cost_usd",
            "estimated_total_cost_usd",
        ):
            summary[key] += float(page_cost.get(key, 0.0))
        if page_cost.get("estimated"):
            summary["estimated_pages"] += 1
        else:
            summary["estimated"] = False
            summary["unpriced_pages"] += 1
            warning = clean(page_cost.get("warning"))
            if warning:
                summary["warnings"].append(warning)
    summary["models_used"] = unique(models)
    for key in (
        "estimated_input_cost_usd",
        "estimated_cached_input_cost_usd",
        "estimated_output_cost_usd",
        "estimated_total_cost_usd",
    ):
        summary[key] = round(summary[key], 8)
    if not summary["warnings"]:
        summary.pop("warnings")
    return summary


def run_pdf(args: argparse.Namespace, pdf: Path) -> dict[str, Any]:
    start = time.monotonic()
    pdf = resolve(pdf)
    output_root = resolve(args.output)
    prompt_path = resolve(args.prompt)
    schema_path = resolve(args.schema)
    auth_path = resolve(args.auth)
    run_dir = output_root / pdf.stem
    images = run_dir / "images"
    json_dir = run_dir / "json"
    responses = json_dir / "_responses"
    old_duration = None
    old_repairs = []
    all_pages_path = json_dir / "all-pages.json"
    if all_pages_path.exists():
        try:
            old = read_json(all_pages_path)
            if isinstance(old, dict):
                if old.get("duration_seconds") is not None:
                    old_duration = float(old["duration_seconds"])
                if isinstance(old.get("book_order_repairs"), list):
                    old_repairs = [item for item in old["book_order_repairs"] if isinstance(item, dict)]
        except Exception:
            old_duration = None
            old_repairs = []
    prompt = read_text(prompt_path)
    schema = read_json(schema_path)
    print(f"[1/4] Rendering pages from: {display(pdf)}", flush=True)
    images_list = render_pdf(pdf, images, args.dpi, args.overwrite_images)
    print(f"Saved {len(images_list)} page image(s) to: {display(images)}", flush=True)
    print(
        f"[2/4] Preparing extraction run ({args.model}, {LOCATION}, api={API_VERSION}, "
        f"thinking={args.thinking_level}, max_output_tokens={args.max_output_tokens})",
        flush=True,
    )
    print(f"[3/4] Extracting structured JSON to: {display(json_dir)}", flush=True)
    json_dir.mkdir(parents=True, exist_ok=True)
    responses.mkdir(parents=True, exist_ok=True)
    client = None
    pages = []
    extracted = 0
    for index, image in enumerate(images_list, start=1):
        output = json_dir / f"page-{index:04d}.json"
        previous = images_list[index - 2] if index > 1 else None
        if args.resume and output.exists():
            try:
                record = existing_page(output, index, image, args.model)
                pages.append(record)
                print(f"[skip] page {index}/{len(images_list)}: reusing {output.name}", flush=True)
                continue
            except Exception:
                print(f"[warn] page {index}/{len(images_list)}: regenerating bad JSON", file=sys.stderr)
        if client is None:
            key, source = api_key(auth_path)
            client = genai.Client(api_key=key, http_options=types.HttpOptions(api_version=API_VERSION))
            print(f"[auth] using {source}", flush=True)
        print(f"[start] page {index}/{len(images_list)}: sending {display(image)}", flush=True)
        rows, usage_data = extract_page(
            client,
            args.model,
            prompt,
            schema,
            responses,
            image,
            previous,
            index,
            len(images_list),
            args.max_output_tokens,
            args.thinking_level,
            args.temperature,
            args.retries,
            args.retry_sleep,
        )
        record = page_record(index, image, args.model, rows, usage_data)
        write_json(output, record)
        pages.append(record)
        extracted += 1
        print(
            f"[ok] page {index}/{len(images_list)}: {len(rows)} entries, "
            f"estimated ${record['cost']['estimated_total_cost_usd']:.6f}",
            flush=True,
        )
    pages.sort(key=lambda item: as_int(item.get("page_number")))
    repairs = repair_books(pages)
    if repairs:
        for page in pages:
            page_number = as_int(page.get("page_number"))
            if page_number:
                write_json(json_dir / f"page-{page_number:04d}.json", page)
        print(f"[repair] adjusted {len(repairs)} page-opening book group(s)", flush=True)
    elif args.resume and extracted == 0:
        repairs = old_repairs
    entries = unified(pages)
    usage_data = usage_summary(pages)
    cost_data = cost_summary(pages)
    duration = old_duration if args.resume and extracted == 0 and old_duration is not None else round(time.monotonic() - start, 3)
    aggregate = {
        "generated_at": now(),
        "source_pdf": display(pdf),
        "images_dir": display(images),
        "prompt_file": display(prompt_path),
        "schema_file": display(schema_path),
        "model": args.model,
        "location": LOCATION,
        "api_version": API_VERSION,
        "thinking_level": args.thinking_level,
        "max_output_tokens": args.max_output_tokens,
        "duration_seconds": duration,
        "total_pages": len(pages),
        "total_page_entries": sum(len(page.get("entries", [])) for page in pages if isinstance(page.get("entries"), list)),
        "pricing_reference_by_model": {model: PRICING.get(model, {}) for model in cost_data["models_used"]},
        "usage_summary": usage_data,
        "cost_summary": cost_data,
        "book_order_repairs": repairs,
        "unified_index_summary": {
            "total_unified_entries": len(entries),
            "total_entry_occurrences": sum(as_int(entry.get("occurrence_count", 1)) for entry in entries),
        },
        "unified_index_file": display(json_dir / "unified-index.json"),
        "compact_index_file": display(json_dir / "unified-index-compact.json"),
        "pages": pages,
    }
    write_json(all_pages_path, aggregate)
    write_json(
        json_dir / "unified-index.json",
        {
            "generated_at": aggregate["generated_at"],
            "source_pdf": aggregate["source_pdf"],
            "model": args.model,
            "api_version": API_VERSION,
            "thinking_level": args.thinking_level,
            "duration_seconds": duration,
            "pricing_reference_by_model": aggregate["pricing_reference_by_model"],
            "usage_summary": usage_data,
            "cost_summary": cost_data,
            **aggregate["unified_index_summary"],
            "entries": entries,
        },
    )
    write_json(json_dir / "unified-index-compact.json", group_entries(flatten_entries(entries)))
    print(
        f"[4/4] Done. Unified index: {display(json_dir / 'unified-index.json')} | "
        f"Compact index: {display(json_dir / 'unified-index-compact.json')} | "
        f"Time: {duration:.1f}s | Estimated total: ${cost_data['estimated_total_cost_usd']:.6f}",
        flush=True,
    )
    return aggregate


def run_batch(args: argparse.Namespace) -> int:
    selected = SAMPLE_PDFS.items() if args.target == "all" else [(args.target, SAMPLE_PDFS[args.target])]
    summaries = []
    for label, pdf in selected:
        print(f"\n=== Processing {label}: {pdf.name} ===", flush=True)
        summaries.append(run_pdf(args, pdf))
    output = resolve(args.output) / "run-summary.json"
    write_json(
        output,
        {
            "runs": [
                {
                    "source_pdf": item["source_pdf"],
                    "total_pages": item["total_pages"],
                    "total_page_entries": item["total_page_entries"],
                    "total_unified_entries": item["unified_index_summary"]["total_unified_entries"],
                    "duration_seconds": item["duration_seconds"],
                    "model": item["model"],
                    "usage_summary": item["usage_summary"],
                    "cost_summary": item["cost_summary"],
                    "book_order_repairs": item.get("book_order_repairs", []),
                    "unified_index_file": item["unified_index_file"],
                    "compact_index_file": item["compact_index_file"],
                }
                for item in summaries
            ]
        },
    )
    print(f"\nRun summary: {output}", flush=True)
    return 0


def run_compact(args: argparse.Namespace) -> int:
    groups = group_entries(flatten_entries(read_json(resolve(args.input))))
    write_json(resolve(args.output_path), groups)
    count = sum(len(group["references"]) for group in groups)
    print(f"Wrote {len(groups)} book groups ({count} references) to {resolve(args.output_path)}")
    return 0


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--output", default=str(DEFAULT_OUTPUTS), help="Output directory.")
    parser.add_argument("--prompt", default=str(DEFAULT_PROMPT), help="Prompt markdown path.")
    parser.add_argument("--schema", default=str(DEFAULT_SCHEMA), help="Response schema JSON path.")
    parser.add_argument("--auth", default=str(DEFAULT_AUTH), help="Auth JSON path.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini model name.")
    parser.add_argument("--dpi", type=int, default=DEFAULT_DPI, help="PDF render DPI.")
    parser.add_argument("--max-output-tokens", type=int, default=DEFAULT_MAX_OUTPUT_TOKENS)
    parser.add_argument("--thinking-level", default=DEFAULT_THINKING_LEVEL)
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE)
    parser.add_argument("--retries", type=int, default=DEFAULT_RETRIES)
    parser.add_argument("--retry-sleep", type=float, default=DEFAULT_RETRY_SLEEP)
    parser.add_argument("--resume", action="store_true", help="Reuse existing page JSON.")
    parser.add_argument("--overwrite-images", action="store_true")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extract printed Scripture Index PDFs to JSON.")
    subparsers = parser.add_subparsers(dest="command")
    extract = subparsers.add_parser("extract", help="Process one PDF.")
    extract.add_argument("pdf")
    add_common(extract)
    batch = subparsers.add_parser("batch", help="Process the sample PDFs in pdfs/.")
    batch.add_argument("target", nargs="?", choices=["all", *SAMPLE_PDFS], default="all")
    add_common(batch)
    compact = subparsers.add_parser("compact", help="Convert unified JSON to grouped compact JSON.")
    compact.add_argument("input")
    compact.add_argument("output_path")
    return parser.parse_args()


def main() -> int:
    try:
        args = parse_args()
        if args.command == "extract":
            run_pdf(args, Path(args.pdf))
            return 0
        if args.command == "batch":
            return run_batch(args)
        if args.command == "compact":
            return run_compact(args)
        print("Choose a command: extract, batch, or compact.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("[cancelled] interrupted", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
