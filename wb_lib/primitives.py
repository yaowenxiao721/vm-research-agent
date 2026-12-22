#!/usr/bin/env python3
"""Optional Markdown + YAML-lite frontmatter primitive registry."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .common import atomic_write_text, now_iso

_SAFE_SCALAR = re.compile(r"^[A-Za-z0-9_.:+/@-]+$")


def primitives_dir(root: Path) -> Path:
    return Path(root) / "primitives"


def parse_frontmatter(text: str):
    """Return (meta, body, warnings) for optional `---` frontmatter."""
    warnings = []
    if not text.startswith("---"):
        return {}, text, warnings
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text, warnings
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        warnings.append("unterminated frontmatter; treating file as plain body")
        return {}, text, warnings
    meta = {}
    for lineno, raw in enumerate(lines[1:end], 2):
        line = raw.rstrip("\r\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0].isspace() or ":" not in line:
            warnings.append(f"frontmatter line {lineno} not key: value; kept ignored")
            continue
        key, raw_value = line.split(":", 1)
        key = key.strip()
        if not key:
            warnings.append(f"frontmatter line {lineno} empty key")
            continue
        value = raw_value.strip()
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            if not inner:
                parsed = []
            else:
                parsed = []
                for item in inner.split(","):
                    token = item.strip()
                    if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
                        token = token[1:-1]
                    parsed.append(token)
            meta[key] = parsed
        elif len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            try:
                meta[key] = json.loads(value) if value[0] == '"' else value[1:-1]
            except Exception:
                meta[key] = value[1:-1]
        elif value.lower() in ("true", "false"):
            meta[key] = value.lower() == "true"
        elif re.fullmatch(r"-?\d+", value):
            meta[key] = int(value)
        elif value.lower() in ("null", "none", "~", ""):
            meta[key] = None if value.lower() != "" else ""
        else:
            meta[key] = value
    body = "".join(lines[end + 1 :])
    return meta, body, warnings


def _format_scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if _SAFE_SCALAR.fullmatch(text):
        return text
    if any(ch in text for ch in (",", "[", "]")):
        return json.dumps(text, ensure_ascii=False)
    if "\n" in text or ":" in text:
        return json.dumps(text, ensure_ascii=False)
    return text


def format_value(value) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(_format_scalar(v) for v in value) + "]"
    return _format_scalar(value)


def format_frontmatter(meta: dict) -> str:
    lines = ["---"]
    for key in sorted(meta.keys()):
        lines.append(f"{key}: {format_value(meta[key])}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def load_primitives(root: Path):
    entries = []
    warnings = []
    directory = primitives_dir(root)
    if not directory.exists():
        return entries, warnings
    for path in sorted(directory.glob("P-*.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            warnings.append({"file": str(path), "message": f"read error: {exc}"})
            continue
        meta, body, fm_warnings = parse_frontmatter(text)
        for message in fm_warnings:
            warnings.append({"file": str(path), "message": message})
        pid = str(meta.get("id") or path.stem)
        entries.append(
            {
                "id": pid,
                "path": str(path),
                "meta": meta,
                "body": body,
                "warnings": fm_warnings,
            }
        )
    return entries, warnings


def _find_primitive(root: Path, pid: str):
    directory = primitives_dir(root)
    candidates = [directory / f"{pid}.md"]
    if directory.exists():
        candidates.extend(sorted(directory.glob("P-*.md")))
    seen = set()
    for path in candidates:
        if not path.exists() or str(path) in seen:
            continue
        seen.add(str(path))
        text = path.read_text(encoding="utf-8", errors="replace")
        meta, body, warnings = parse_frontmatter(text)
        if str(meta.get("id") or path.stem) == pid or path.stem == pid:
            return path, meta, body, warnings
    return None, None, None, None


def get_primitive(root: Path, pid: str):
    path, meta, body, warnings = _find_primitive(root, pid)
    if path is None:
        raise KeyError(f"primitive not found: {pid}")
    return {"id": pid, "path": str(path), "meta": meta, "body": body, "warnings": warnings}


def set_primitive(root: Path, pid: str, updates: dict):
    directory = primitives_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    path, meta, body, warnings = _find_primitive(root, pid)
    if path is None:
        path = directory / f"{pid}.md"
        meta = {"id": pid}
        body = f"# {pid}\n"
    merged = dict(meta)
    merged.update(updates)
    merged["id"] = pid
    if "updated" not in updates:
        merged["updated"] = now_iso()
    text = format_frontmatter(merged) + body
    atomic_write_text(path, text)
    return {"id": pid, "path": str(path), "meta": merged}


def render_index(root: Path) -> Path:
    entries, warnings = load_primitives(root)
    out = [
        "# 原语索引（由 `wb primitive index` 自动生成）",
        "",
        f"- 生成时间: {now_iso()}",
        "- 真值: `primitives/P-*.md`；本文件可重建。",
        "",
        "| ID | 状态 | 边界 | Surface | 摘要 | 证据 |",
        "|---|---|---|---|---|---|",
    ]
    for entry in entries:
        meta = entry["meta"]
        summary = meta.get("summary") or ""
        if not summary:
            for line in entry["body"].splitlines():
                if line.strip() and not line.strip().startswith("#"):
                    summary = line.strip()
                    break
        summary = str(summary).replace("|", "\\|").replace("\n", " ")
        if len(summary) > 120:
            summary = summary[:119] + "…"

        def cell(key):
            value = meta.get(key, "")
            if isinstance(value, list):
                value = ", ".join(str(x) for x in value)
            return str(value or "-").replace("|", "\\|").replace("\n", " ")

        out.append(
            f"| {entry['id']} | {cell('status')} | {cell('boundary')} | {cell('surface')} | "
            f"{summary or '-'} | {cell('evidence')} |"
        )
    if not entries:
        out.append("| - | - | - | - | （暂无原语） | - |")
    path = primitives_dir(root) / "INDEX.md"
    atomic_write_text(path, "\n".join(out).rstrip() + "\n")
    return path
