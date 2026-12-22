#!/usr/bin/env python3
"""Content-addressed evidence blobs + append-only index."""
from __future__ import annotations

import os
import shutil
import sys
import uuid
from pathlib import Path

from .common import (
    FileLock,
    SCHEMA_VERSION,
    append_jsonl,
    atomic_write_bytes,
    ensure_dir,
    load_jsonl,
    normalize_sha,
    now_iso,
    sha256_file,
)

DEFAULT_COPY_MAX_BYTES = 50 * 1024 * 1024
DEFAULT_SOFT_QUOTA_MB = 10240


def blobs_dir(root: Path) -> Path:
    return Path(root) / "evidence" / "blobs"


def index_path(root: Path) -> Path:
    return Path(root) / "evidence" / "INDEX.jsonl"


def load_index(root: Path):
    items, errors = load_jsonl(index_path(root))
    entries = [obj for _, obj in items]
    return entries, errors


def find_entry(entries, sha: str):
    for entry in entries:
        if entry.get("sha256") == sha:
            return entry
    return None


def _copy_to_blob(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}")
    with open(src, "rb") as in_fh, open(tmp, "wb") as out_fh:
        shutil.copyfileobj(in_fh, out_fh, length=1024 * 1024)
        out_fh.flush()
        os.fsync(out_fh.fileno())
    os.replace(tmp, dest)


def add_blob(root: Path, src, mode=None, exp_id=None, kind=None, desc=None, quiet=False):
    """Add an evidence file to the index. Returns (entry, warnings)."""
    root = Path(root)
    src_path = Path(src)
    if not src_path.is_file():
        raise FileNotFoundError(f"evidence file not found: {src_path}")
    size = src_path.stat().st_size
    try:
        max_copy = int(os.environ.get("VMR_BLOB_COPY_MAX_BYTES", str(DEFAULT_COPY_MAX_BYTES)))
    except ValueError:
        max_copy = DEFAULT_COPY_MAX_BYTES
    if mode is None:
        mode = "copy" if size <= max_copy else "ref"
    mode = mode.lower()
    if mode not in ("copy", "ref", "move", "link"):
        raise ValueError(f"unknown blob mode: {mode}")

    sha = sha256_file(src_path)
    if not sha:
        raise OSError(f"cannot hash evidence file: {src_path}")

    warnings = []
    storage = "blob"
    mutable = False
    dest = blobs_dir(root) / sha
    if mode == "ref":
        storage = "ref"
        mutable = True
        warnings.append("ref mode stores metadata + hash only; original path may change or disappear")
    elif mode == "copy":
        if not dest.exists():
            _copy_to_blob(src_path, dest)
        # If blob already existed, trust content addressing; index still records the hash.
    elif mode == "move":
        if not dest.exists():
            _copy_to_blob(src_path, dest)
        try:
            if src_path.resolve() != dest.resolve():
                src_path.unlink()
        except OSError as exc:
            warnings.append(f"blob copied but could not remove source: {exc}")
    elif mode == "link":
        ensure_dir(dest.parent)
        if not dest.exists():
            try:
                os.link(src_path, dest)
            except OSError as exc:
                raise OSError(f"hardlink failed: {exc}")
        storage = "hardlink"
        mutable = True
        warnings.append("hardlink is not an immutable snapshot; later writes to the source change the blob")

    entries, _ = load_index(root)
    existing = find_entry(entries, sha)
    if existing is not None:
        # Hash idempotency: do not append a duplicate index row.
        return existing, warnings

    entry = {
        "schema_version": SCHEMA_VERSION,
        "sha256": sha,
        "size": size,
        "exp_id": exp_id,
        "kind": kind,
        "desc": desc,
        "path": str(src_path),
        "storage": storage,
        "mutable": mutable,
    }
    stored = append_jsonl(index_path(root), entry)
    if not quiet:
        try:
            total = sum(p.stat().st_size for p in blobs_dir(root).glob("*") if p.is_file())
            quota_mb = float(os.environ.get("VMR_EVIDENCE_SOFT_QUOTA_MB", str(DEFAULT_SOFT_QUOTA_MB)))
            if total > quota_mb * 1024 * 1024:
                warnings.append(f"evidence soft quota exceeded: {total // (1024 * 1024)}MB > {int(quota_mb)}MB")
        except OSError:
            pass
    return stored, warnings


def resolve_blob_path(root: Path, ref: str) -> Path:
    raw = str(ref or "").strip()
    sha = normalize_sha(raw)
    if sha is None:
        raise ValueError(f"not a sha256 reference: {ref}")
    target = blobs_dir(root) / sha
    if target.exists():
        return target
    # Allow unique short prefix for CLI convenience.
    prefix = sha
    matches = []
    directory = blobs_dir(root)
    if directory.exists():
        for path in directory.iterdir():
            if path.is_file() and path.name.startswith(prefix):
                matches.append(path)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(f"ambiguous sha prefix: {ref}")
    raise FileNotFoundError(f"blob not found: {ref}")


def read_blob_slice(path: Path, offset: int = 0, length=None) -> bytes:
    if offset is None:
        offset = 0
    if offset < 0:
        raise ValueError("offset must be >= 0")
    if length is not None and length < 0:
        raise ValueError("len must be >= 0")
    with open(path, "rb") as fh:
        fh.seek(offset)
        return fh.read() if length is None else fh.read(length)


def normalize_evidence_ref(root: Path, ref: str, *, exp_id=None, kind=None, desc=None, warnings=None):
    """Resolve a sha256 ref or add a file; returns canonical `sha256:<hex>`."""
    raw = str(ref or "").strip()
    if raw.startswith("sha256:"):
        sha = normalize_sha(raw)
        if sha is None:
            raise ValueError(f"invalid sha256 ref: {ref}")
        path = blobs_dir(root) / sha
        if not path.exists():
            raise FileNotFoundError(f"blob not found: {raw}")
        return f"sha256:{sha}"
    entry, blob_warnings = add_blob(root, raw, exp_id=exp_id, kind=kind, desc=desc, quiet=True)
    if warnings is not None:
        warnings.extend(blob_warnings)
    return f"sha256:{entry['sha256']}"
