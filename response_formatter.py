"""End-to-end structured response extractor for Markdown tables, checklists, and code blocks."""
from __future__ import annotations

import csv
import io
import json
import os
import re
from typing import Any, Dict, List, Optional

_CODE_BLOCK_RE = re.compile(r"```([a-zA-Z0-9_+-]*)[ \t]*\r?\n(.*?)```", re.DOTALL)
_CHECKLIST_RE = re.compile(r"^([ \t]*)[-*]\s+\[([ xX])\]\s+(.+?)\s*$", re.MULTILINE)
_SEP_ROW_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_ESC_PIPE_SENTINEL = "\x00PIPE\x00"
_FILE_HINT_RE = re.compile(r"(?:^|\s)(?:file(?:name)?\s*[:=]\s*)?`?([A-Za-z0-9_./\\-]+\.[A-Za-z0-9]{1,8})`?(?:\s|$)", re.IGNORECASE)
_LANG_EXT = {"python": "py", "py": "py", "javascript": "js", "js": "js", "typescript": "ts", "ts": "ts",
             "bash": "sh", "sh": "sh", "json": "json", "yaml": "yml", "yml": "yml", "sql": "sql",
             "html": "html", "css": "css", "markdown": "md", "md": "md", "text": "txt"}
_LANG_ALIAS = {"py": "python", "js": "javascript", "ts": "typescript", "sh": "bash", "yml": "yaml", "md": "markdown"}


def _atomic_write(path: str, content: str) -> str:
    abs_path = os.path.abspath(path)
    parent = os.path.dirname(abs_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{abs_path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(content)
    os.replace(tmp, abs_path)
    return abs_path


def _safe_filename(name: str, fallback: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base).lstrip(".")
    return base if base and base not in (".", "..") else fallback


def _split_md_row(line: str) -> List[str]:
    protected = line.replace(r"\|", _ESC_PIPE_SENTINEL).strip().strip("|")
    return [cell.replace(_ESC_PIPE_SENTINEL, "|").strip() for cell in protected.split("|")]


def _dedupe_headers(headers: List[str]) -> List[str]:
    counts: Dict[str, int] = {}
    out: List[str] = []
    for idx, h in enumerate(headers):
        key = h or f"col_{idx + 1}"
        counts[key] = counts.get(key, 0) + 1
        out.append(key if counts[key] == 1 else f"{key}_{counts[key]}")
    return out


def extract_tables(text: str) -> List[List[Dict[str, str]]]:
    """Parse Markdown tables (escaped pipes, alignment variants, uneven rows, deduped headers)."""
    lines = text.splitlines()
    tables: List[List[Dict[str, str]]] = []
    i = 0
    while i < len(lines) - 1:
        if "|" in lines[i] and _SEP_ROW_RE.match(lines[i + 1]):
            headers = _dedupe_headers(_split_md_row(lines[i]))
            i += 2
            rows: List[Dict[str, str]] = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                vals = _split_md_row(lines[i])
                rows.append({h: vals[idx] if idx < len(vals) else "" for idx, h in enumerate(headers)})
                i += 1
            if rows:
                tables.append(rows)
        else:
            i += 1
    return tables


def table_to_csv(rows: List[Dict[str, str]]) -> str:
    """Serialize a parsed table to quoted CSV."""
    if not rows:
        return ""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def tables_to_csv(tables: List[List[Dict[str, str]]]) -> str:
    """Serialize one or more parsed tables to CSV separated by blank lines."""
    return "\n\n".join(table_to_csv(t).rstrip("\n") for t in tables if t) + ("\n" if any(tables) else "")


def table_to_json(rows: List[Dict[str, str]]) -> str:
    return json.dumps(rows, indent=2, ensure_ascii=False)


def export_tables(tables: List[List[Dict[str, str]]], out_path: str, fmt: Optional[str] = None) -> str:
    """Atomically export parsed tables as CSV or JSON."""
    kind = (fmt or os.path.splitext(out_path)[1].lstrip(".") or "csv").lower()
    if kind == "csv":
        content = tables_to_csv(tables)
    elif kind == "json":
        content = json.dumps(tables[0] if len(tables) == 1 else tables, indent=2, ensure_ascii=False)
    else:
        raise ValueError(f"Unsupported table format '{kind}'. Use csv or json.")
    return _atomic_write(out_path, content)


def extract_checklist(text: str) -> List[Dict[str, Any]]:
    """Extract hierarchical `- [ ]` / `* [x]` checklist items with indentation depth."""
    items: List[Dict[str, Any]] = []
    for indent, mark, item in _CHECKLIST_RE.findall(text):
        expanded = indent.replace("\t", "  ")
        items.append({"done": mark.lower() == "x", "text": item.strip(), "depth": len(expanded) // 2})
    return items


def checklist_to_markdown(items: List[Dict[str, Any]]) -> str:
    return "\n".join(
        f"{'  ' * int(it.get('depth', 0))}- [{'x' if it.get('done') else ' '}] {it.get('text', '')}"
        for it in items
    )


def import_checklist_to_tasks(
    items: List[Dict[str, Any]],
    store: Any = None,
    cron_expression: str = "0 9 * * *",
    include_done: bool = False,
) -> List[Any]:
    """Import extracted checklist items into scheduler.TaskStore (disabled by default)."""
    if store is None:
        from scheduler import TaskStore
        store = TaskStore()
    added = []
    for it in items:
        if it.get("done") and not include_done:
            continue
        title = str(it.get("text", "")).strip()
        if title:
            added.append(store.add(title=title[:80], cron_expression=cron_expression, prompt=title, enabled=False))
    return added


def _infer_filename(preceding_line: str, code: str, lang: str, idx: int) -> str:
    ext = _LANG_EXT.get(lang, "txt")
    fallback = f"snippet_{idx}.{ext}"
    first_line = code.splitlines()[0].strip() if code.splitlines() else ""
    for candidate in (first_line, preceding_line):
        if re.match(r"^(?:#|//|--|<!--|##+)", candidate):
            m = _FILE_HINT_RE.search(candidate)
            if m:
                return _safe_filename(m.group(1), fallback)
    return fallback


def _canonical_lang(lang: str) -> str:
    low = (lang or "").strip().lower()
    return _LANG_ALIAS.get(low, low or "text")


def extract_code_blocks(text: str, language: Optional[str] = None) -> List[Dict[str, str]]:
    """Extract fenced code blocks with safe filename inference and language filtering."""
    want = _canonical_lang(language) if language else None
    blocks: List[Dict[str, str]] = []
    for idx, m in enumerate(_CODE_BLOCK_RE.finditer(text), 1):
        norm = _canonical_lang(m.group(1))
        if want and norm != want:
            continue
        code = m.group(2).rstrip("\r\n")
        before = text[:m.start()].rstrip().splitlines()
        prev_line = before[-1].strip() if before else ""
        blocks.append({
            "language": norm,
            "filename": _infer_filename(prev_line, code, norm, idx),
            "code": code,
        })
    return blocks


def save_code_blocks(blocks: List[Dict[str, str]], out_dir: str) -> List[str]:
    """Atomically write extracted code blocks into out_dir with collision-safe, traversal-safe names."""
    os.makedirs(out_dir, exist_ok=True)
    saved: List[str] = []
    used = set()
    for idx, blk in enumerate(blocks, 1):
        ext = _LANG_EXT.get(blk.get("language", "text"), "txt")
        fname = _safe_filename(blk.get("filename", ""), f"snippet_{idx}.{ext}")
        stem, suffix = os.path.splitext(fname)
        final = fname
        n = 2
        while final in used:
            final = f"{stem}_{n}{suffix}"
            n += 1
        used.add(final)
        saved.append(_atomic_write(os.path.join(out_dir, final), blk.get("code", "") + "\n"))
    return saved
