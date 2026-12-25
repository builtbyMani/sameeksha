"""Discharge-summary PDF text extraction (WP3, in-memory only).

Dependency choice: ``pypdf`` (BSD-3-Clause, pure Python) is used for
this runtime path instead of PyMuPDF, which is already present in
requirements.txt for the legacy surface but is AGPL-licensed — new
runtime code must not take on that licence obligation. ``pypdf`` is
imported lazily inside :func:`extract_pdf_lines` so the app still
boots when it is absent; the endpoint then returns an honest
503 PDF_PARSER_UNAVAILABLE instead of crashing the OCR router.

Safety locks (pre-merge audit P1-1: caps BEFORE decompression, not
after): bytes are read from ``io.BytesIO`` only (zero disk writes),
no external calls, no LLM.

- Input size is capped here as well as at the endpoint, before
  PdfReader sees the bytes.
- Declared page count (root /Pages /Count) is checked before any
  page is touched, and the page tree is then walked manually with
  node/depth/leaf budgets — ``list(reader.pages)`` is never called,
  so a lying /Count or a huge shared-object page tree is rejected
  by counting, not by materialising every page.
- Each processed page's content stream(s) are size-checked BEFORE
  ``extract_text()``: FlateDecode streams are bounded-decompressed
  with a hard byte budget (zlib ``max_length``), unfiltered streams
  are measured directly, and pypdf's own stream-output limits are
  tightened via ``apply_configuration`` when available (pypdf
  >=6.21, the pinned range) so LZW/RunLength/array/object streams
  are capped inside the library too.
- Extracted text is capped per page during extraction (visitor
  callback aborts past the budget) and in total, with early abort;
  at most ``MAX_PDF_PAGES`` pages are ever processed, under a
  wall-clock deadline checked between pages.

Raw extracted lines are PHI-bearing and must never be echoed in an
API response — callers return only matcher candidates (see
src/api_ocr.py parse-discharge-pdf). Synthetic/demo documents only:
this zero-login surface must never receive real patient documents.
"""
from __future__ import annotations

import contextlib
import io
import re
import time
import zlib
from typing import Any, Optional

MAX_PDF_BYTES = 8 * 1024 * 1024
MAX_PDF_PAGES = 5                # pages actually processed
MAX_PDF_PAGE_COUNT = 100         # declared/counted pages ceiling
MAX_PAGE_TREE_NODES = 1_000
MAX_PAGE_TREE_DEPTH = 20
MAX_CONTENT_STREAMS_PER_PAGE = 20
MAX_PAGE_CONTENT_BYTES = 2_000_000    # decompressed, per page
MAX_TOTAL_CONTENT_BYTES = 6_000_000   # decompressed, all pages read
MAX_CHARS_PER_PAGE = 100_000
MAX_EXTRACTED_CHARS = 200_000
MAX_EXTRACTED_LINES = 500
MAX_LINE_CHARS = 500
MAX_CANDIDATE_LINES = 100
EXTRACTION_DEADLINE_S = 10.0


class PdfParserUnavailable(Exception):
    """pypdf not installed — honest 503, never a fabricated parse."""


class InvalidPdfError(ValueError):
    """Bytes claim to be a PDF but cannot be parsed — HTTP 400."""


class PdfTooLargeError(InvalidPdfError):
    """PDF exceeds a size/page/decompression cap — HTTP 413.

    Subclasses InvalidPdfError so existing callers that only catch
    the base class still fail closed; the endpoint catches this
    first to return 413 instead of 400.
    """


class _CharCapExceeded(Exception):
    """Visitor abort: page text exceeded MAX_CHARS_PER_PAGE."""


@contextlib.contextmanager
def _tightened_pypdf_limits():
    """Cap decompression inside pypdf itself, when supported.

    pypdf >=6.21 exposes apply_configuration with per-filter output
    limits (defaults are 75 MB — far above this demo's budget).
    Older/other builds simply skip this layer; the manual content
    pre-checks below still apply. Never let a configuration API
    difference break parsing of an otherwise valid PDF.
    """
    try:
        from pypdf import apply_configuration
    except Exception:
        yield
        return
    limits = {
        "maximum_declared_stream_length": MAX_PDF_BYTES,
        "array_based_stream_maximum_output_length":
            MAX_PAGE_CONTENT_BYTES,
        "zlib_maximum_output_length": MAX_PAGE_CONTENT_BYTES,
        "lzw_maximum_output_length": MAX_PAGE_CONTENT_BYTES,
        "run_length_maximum_output_length": MAX_PAGE_CONTENT_BYTES,
        "brotli_maximum_output_length": MAX_PAGE_CONTENT_BYTES,
        "jbig2_maximum_output_length": MAX_PAGE_CONTENT_BYTES,
        "image_maximum_buffer_size": MAX_PAGE_CONTENT_BYTES,
        "stream_decoding_work_maximum_length":
            MAX_TOTAL_CONTENT_BYTES * 2,
        "page_tree_maximum_entries": MAX_PAGE_TREE_NODES,
        "page_tree_maximum_depth": MAX_PAGE_TREE_DEPTH,
        "array_maximum_element_count": 10_000,
        "dictionary_maximum_element_count": 10_000,
        "xform_maximum_invocations_per_extraction": 100,
    }
    try:
        with apply_configuration(**limits):
            yield
    except TypeError:
        # Configuration field set differs in this pypdf build; the
        # manual caps remain the enforcement layer.
        yield


def _declared_page_count(reader: Any) -> Optional[int]:
    """Root /Pages /Count without touching the page tree, or None."""
    try:
        pages = reader.root_object["/Pages"].get_object()
        count = pages.get("/Count")
        count = int(count) if count is not None else None
    except Exception:
        return None
    return count if count is not None and count >= 0 else None


def _collect_pages(reader: Any, max_pages: int) -> tuple[list, int]:
    """Walk the page tree with budgets; return (first pages, count).

    Counting stops with PdfTooLargeError past MAX_PDF_PAGE_COUNT
    leaves or MAX_PAGE_TREE_NODES nodes, so a huge/shared page tree
    is rejected by counting references, never by resolving every
    page's content. Only the first ``max_pages`` page objects are
    built (with inherited attributes merged, as pypdf's flatten
    would); the rest are counted, not materialised.
    """
    from pypdf import PageObject

    try:
        root_pages = reader.root_object["/Pages"].get_object()
    except Exception as exc:
        raise InvalidPdfError(
            "uploaded file is not a readable PDF") from exc

    collected: list = []
    leaf_count = 0
    node_count = 0
    # Stack of (node_ref_or_dict, inherited_attrs, depth).
    stack: list[tuple[Any, dict, int]] = [(root_pages, {}, 0)]
    while stack:
        node, inherit, depth = stack.pop()
        node_count += 1
        if node_count > MAX_PAGE_TREE_NODES or depth > MAX_PAGE_TREE_DEPTH:
            raise PdfTooLargeError(
                "PDF page tree exceeds the safety limit")
        ref = None
        try:
            if hasattr(node, "get_object"):
                ref = node if hasattr(node, "idnum") else None
                node = node.get_object()
        except Exception as exc:
            raise InvalidPdfError(
                "uploaded file is not a readable PDF") from exc
        if not hasattr(node, "get"):
            raise InvalidPdfError("uploaded file is not a readable PDF")
        kids = node.get("/Kids")
        node_type = str(node.get("/Type") or "")
        if kids is not None and node_type != "/Page":
            # Branch node: inheritable attributes flow to leaves.
            child_inherit = dict(inherit)
            for key in ("/Resources", "/MediaBox", "/CropBox",
                        "/Rotate"):
                if key in node:
                    child_inherit[key] = node[key]
            try:
                kid_list = list(kids.get_object()
                                if hasattr(kids, "get_object") else kids)
            except Exception as exc:
                raise InvalidPdfError(
                    "uploaded file is not a readable PDF") from exc
            if len(kid_list) > MAX_PAGE_TREE_NODES:
                raise PdfTooLargeError(
                    "PDF page tree exceeds the safety limit")
            for kid in reversed(kid_list):
                stack.append((kid, child_inherit, depth + 1))
            continue
        leaf_count += 1
        if leaf_count > MAX_PDF_PAGE_COUNT:
            raise PdfTooLargeError(
                "PDF page count exceeds the safety limit")
        if len(collected) < max_pages:
            page = PageObject(reader, ref)
            page.update(node)
            for key, value in inherit.items():
                if key not in page:
                    page[key] = value
            collected.append(page)
    return collected, leaf_count


def _stream_decompressed_size(stream: Any, budget: int) -> int:
    """Decompressed size of one content stream, capped at budget+1.

    FlateDecode is bounded-decompressed from the raw (still
    compressed) bytes so allocation never exceeds the budget.
    Unfiltered streams are measured directly. Other filters
    (LZW/RunLength/ASCII85/...) are bounded by the tightened pypdf
    configuration during extract_text; here their raw size is
    checked so an obviously oversize stream is rejected up front.
    Returns a size > budget when the cap is exceeded.
    """
    raw = getattr(stream, "_data", None)
    filters = stream.get("/Filter") if hasattr(stream, "get") else None

    def declared_length() -> int:
        declared = stream.get("/Length") if hasattr(stream, "get") \
            else None
        try:
            return int(declared) if declared is not None else 0
        except (TypeError, ValueError):
            # Indirect/unmeasurable length: fail closed.
            return budget + 1

    if filters is None:
        return len(raw) if raw is not None else declared_length()
    names = [str(filters)] if isinstance(filters, str) else \
        [str(f) for f in filters]
    if raw is not None and names == ["/FlateDecode"]:
        decompressor = zlib.decompressobj()
        try:
            out = decompressor.decompress(bytes(raw), budget + 1)
        except zlib.error:
            # Corrupt stream: extract_text will fail honestly; do
            # not mask it as a size rejection here.
            return 0
        if len(out) > budget or decompressor.unconsumed_tail:
            return budget + 1
        return len(out)
    if raw is not None:
        # ASCII85/Hex decode smaller than raw; LZW/RunLength are
        # capped by _tightened_pypdf_limits during extraction.
        return len(raw)
    return declared_length()


def _page_content_bytes(page: Any, budget: int) -> int:
    """Total decompressed content-stream bytes for a page, pre-extract.

    Raises PdfTooLargeError past the per-page/total budget. A page
    with no /Contents (blank/image-only) measures 0.
    """
    contents = page.get("/Contents") if hasattr(page, "get") else None
    if contents is None:
        return 0
    try:
        resolved = contents.get_object() \
            if hasattr(contents, "get_object") else contents
    except Exception:
        return 0
    streams = list(resolved) if isinstance(resolved, (list, tuple)) \
        else [resolved]
    if len(streams) > MAX_CONTENT_STREAMS_PER_PAGE:
        raise PdfTooLargeError(
            "PDF page content exceeds the safety limit")
    total = 0
    for entry in streams:
        try:
            stream = entry.get_object() \
                if hasattr(entry, "get_object") else entry
        except Exception:
            continue
        if stream is None or not hasattr(stream, "get"):
            continue
        total += _stream_decompressed_size(
            stream, min(MAX_PAGE_CONTENT_BYTES, budget))
        if total > MAX_PAGE_CONTENT_BYTES or total > budget:
            raise PdfTooLargeError(
                "PDF decompressed content exceeds the safety limit")
    return total


def extract_pdf_lines(data: bytes, max_pages: int = MAX_PDF_PAGES) -> dict[str, Any]:
    """Extract text lines from the first ``max_pages`` pages, in memory.

    Returns ``{status, lines, page_count, pages_extracted, truncated,
    lines_truncated, extraction_errors}``. ``truncated`` is true when
    pages beyond ``max_pages`` were not read OR the line/char caps cut
    extraction short, so callers must disclose it (audit P1-3).
    ``status`` is ``"ok"`` or
    ``"ENCRYPTED_PDF_UNSUPPORTED"`` (password-protected PDF whose
    empty-password open failed; a PDF encrypted only with an empty
    user password still extracts). Corrupt/unparseable bytes raise
    :class:`InvalidPdfError`, cap breaches raise
    :class:`PdfTooLargeError`, and a missing pypdf raises
    :class:`PdfParserUnavailable`.
    """
    if len(data) > MAX_PDF_BYTES:
        raise PdfTooLargeError("uploaded PDF exceeds the size limit")
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise PdfParserUnavailable(
            "pypdf is not installed; discharge PDF parsing unavailable"
        ) from exc

    deadline = time.monotonic() + EXTRACTION_DEADLINE_S
    with _tightened_pypdf_limits():
        try:
            reader = PdfReader(io.BytesIO(data))
        except Exception as exc:
            raise InvalidPdfError(
                "uploaded file is not a readable PDF") from exc

        # Encryption check BEFORE touching the page tree: pypdf
        # raises FileNotDecryptedError on page access for a locked
        # file. Declared page count is checked before extraction
        # too (a huge declared count never reaches the tree walk).
        declared = _declared_page_count(reader)
        if declared is not None and declared > MAX_PDF_PAGE_COUNT:
            raise PdfTooLargeError(
                "PDF page count exceeds the safety limit")
        if reader.is_encrypted:
            try:
                opened = reader.decrypt("")
            except Exception:
                opened = 0
            if not opened:
                return {"status": "ENCRYPTED_PDF_UNSUPPORTED",
                        "lines": [], "page_count": None,
                        "pages_extracted": 0, "truncated": False,
                        "lines_truncated": False,
                        "extraction_errors": 0}

        pages, page_count = _collect_pages(
            reader, max(0, max_pages))
        if declared is not None and declared != page_count:
            # Lying /Count: trust the budgeted walk, not the header.
            page_count = max(page_count, min(declared,
                                             MAX_PDF_PAGE_COUNT))

        lines: list[str] = []
        total_chars = 0
        total_content_bytes = 0
        lines_truncated = False
        extraction_errors = 0
        pages_extracted = 0
        for page in pages:
            if time.monotonic() > deadline:
                lines_truncated = True
                break
            # Decompression cap BEFORE extract_text allocates.
            total_content_bytes += _page_content_bytes(
                page, MAX_TOTAL_CONTENT_BYTES - total_content_bytes)
            pages_extracted += 1
            seen_chars = 0

            def _visitor(text: Any, *_args: Any) -> None:
                nonlocal seen_chars
                seen_chars += len(text or "")
                if seen_chars > MAX_CHARS_PER_PAGE:
                    raise _CharCapExceeded()

            try:
                text = page.extract_text(visitor_text=_visitor) or ""
            except _CharCapExceeded:
                # Page skipped whole, disclosed as truncation; other
                # pages still read. Never a partial silent result.
                lines_truncated = True
                extraction_errors += 1
                continue
            except Exception:
                extraction_errors += 1
                continue
            if len(text) > MAX_CHARS_PER_PAGE:
                text = text[:MAX_CHARS_PER_PAGE]
                lines_truncated = True
            for raw in text.splitlines():
                line = raw.strip()[:MAX_LINE_CHARS]
                if not line:
                    continue
                if (len(lines) >= MAX_EXTRACTED_LINES
                        or total_chars + len(line)
                        > MAX_EXTRACTED_CHARS):
                    lines_truncated = True
                    break
                lines.append(line)
                total_chars += len(line)
            if lines_truncated and (
                    len(lines) >= MAX_EXTRACTED_LINES
                    or total_chars >= MAX_EXTRACTED_CHARS):
                break

    if extraction_errors and pages_extracted and not lines \
            and extraction_errors >= pages_extracted:
        raise InvalidPdfError("PDF text could not be extracted")

    # Pages never opened are truncation too: a medicine on page 6 of
    # a 6-page summary was not seen and must be disclosed as such.
    truncated = lines_truncated or page_count > pages_extracted
    return {"status": "ok", "lines": lines, "page_count": page_count,
            "pages_extracted": pages_extracted, "truncated": truncated,
            "lines_truncated": lines_truncated,
            "extraction_errors": extraction_errors}


# A line reaches the matcher only if it carries a dosage-form, unit,
# frequency, route or schedule indicator (word-boundary, case-insens).
# This is deliberately broad for Indian discharge summaries
# ("Tab. Telma-H 40mg OD", "Volini Gel apply locally", "1-0-1") while
# keeping demographic/header lines — which carry none of these — away
# from the matcher entirely (PHI defence-in-depth; raw lines are never
# returned either). A bare brand line with no form/dose/frequency at
# all (e.g. just "Ecosprin") is the accepted miss: widening the filter
# to any capitalised token would feed patient-name lines to the
# matcher, whose matched_text span could then echo PHI.
_MEDICATION_INDICATOR = re.compile(
    r"(?:"
    r"\b(?:tab|tabs|tablet|tablets|cap|caps|capsule|capsules|inj|injection|"
    r"syp|syrup|susp|suspension|gel|cream|ointment|oint|spray|lotion|balm|"
    r"drops|eye\s*drops|ear\s*drops|inhaler|rotacap|powder|sachet|patch|"
    r"suppository|pessary|solution|respules|nebuliser|nebulizer|"
    r"mg|mcg|µg|ug|gm|ml|iu|units?|od|bd|tds|qid|hs|sos|stat|prn|om|on|"
    r"ac|pc|bbf|po|iv|im|sc|oral|orally|locally|topical|topically|apply|"
    r"inhale|after\s+food|before\s+food|at\s+bedtime|once\s+daily|"
    r"twice\s+daily|thrice\s+daily)\b"
    r"|\d+(?:\.\d+)?\s*(?:mg|mcg|µg|ug|gm|g|ml|iu|%)\b"
    r"|\b\d\s*-\s*\d\s*-\s*\d\b"
    r")",
    re.IGNORECASE,
)

# Demographic/administrative labels: excluded even if some other token
# on the line looks medication-like, so PHI lines never reach the
# matcher (and therefore can never surface via matched_text).
_PHI_LABEL = re.compile(
    r"\b(?:patient|uhid|mrn|ip\s*no|op\s*no|phone|mobile|telephone|"
    r"address|dob|date\s+of\s+birth|age\s*/\s*sex|gender|"
    r"admission\s+date|discharge\s+date|consultant|attending)\b"
    r"|\bname\s*:",
    re.IGNORECASE,
)


def medication_candidate_lines_meta(lines: list[str]) -> dict[str, Any]:
    """Medication-like lines plus truncation metadata.

    Exact-duplicate lines are collapsed (a repeated discharge line is
    one mention) and the returned list is capped at
    MAX_CANDIDATE_LINES; ``total_candidate_lines`` counts every
    distinct medication-like line before that cap and
    ``candidate_lines_truncated`` flags when the cap dropped some, so
    the endpoint can disclose it instead of silently losing lines.
    """
    seen: set[str] = set()
    candidates: list[str] = []
    total = 0
    for line in lines:
        text = str(line).strip()
        if not text or _PHI_LABEL.search(text):
            continue
        if not _MEDICATION_INDICATOR.search(text):
            continue
        key = re.sub(r"\s+", " ", text.lower())
        if key in seen:
            continue
        seen.add(key)
        total += 1
        if len(candidates) < MAX_CANDIDATE_LINES:
            candidates.append(text)
    return {"lines": candidates, "total_candidate_lines": total,
            "candidate_lines_truncated": total > len(candidates)}


def medication_candidate_lines(lines: list[str]) -> list[str]:
    """Filter extracted lines to medication-like lines for the matcher."""
    return medication_candidate_lines_meta(lines)["lines"]
