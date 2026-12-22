#!/usr/bin/env python3
"""Shared primitives for the V3 workbench: paths, time, locks, JSON/JSONL."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore

try:
    import msvcrt  # type: ignore
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore

SCHEMA_VERSION = 1


def now_epoch() -> float:
    return time.time()


def now_iso(ts=None) -> str:
    if ts is None:
        ts = time.time()
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def resolve_root() -> Path:
    env = os.environ.get("VMR_ROOT")
    if env:
        return Path(env).resolve()
    cwd = Path.cwd().resolve()
    markers = ("TASK.md", "ledger.jsonl", "GAPS.md", "CHAIN.md", "state", "evidence")
    if any((cwd / name).exists() for name in markers):
        return cwd
    return Path(__file__).resolve().parent.parent


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


class FileLock:
    """Portable advisory lock on a sidecar file."""

    def __init__(self, path: Path, timeout: float = 30.0):
        self.path = Path(path)
        self.timeout = timeout
        self.fh = None

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a+", encoding="utf-8")
        if fcntl is not None:
            deadline = time.time() + self.timeout
            while True:
                try:
                    fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return
                except OSError:
                    if time.time() >= deadline:
                        self.fh.close()
                        self.fh = None
                        raise TimeoutError(f"timeout acquiring lock: {self.path}")
                    time.sleep(0.02)
        elif msvcrt is not None:
            self.fh.seek(0, os.SEEK_END)
            if self.fh.tell() == 0:
                self.fh.write(" ")
                self.fh.flush()
            self.fh.seek(0)
            deadline = time.time() + self.timeout
            while True:
                try:
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
                    return
                except OSError:
                    if time.time() >= deadline:
                        self.fh.close()
                        self.fh = None
                        raise TimeoutError(f"timeout acquiring lock: {self.path}")
                    time.sleep(0.02)

    def release(self) -> None:
        if self.fh is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
            elif msvcrt is not None:
                try:
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        finally:
            try:
                self.fh.close()
            except Exception:
                pass
            self.fh = None

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False


def atomic_write_bytes(path: Path, data: bytes, mode: int = 0o644) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}.{time.time_ns()}")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    try:
        os.chmod(tmp, mode)
    except OSError:
        pass
    os.replace(tmp, path)


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_json(path: Path, obj) -> None:
    text = json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    atomic_write_text(path, text)


def append_jsonl(path: Path, obj, *, force_ts: bool = True) -> dict:
    """Append one JSON object as a single locked line; returns the stored object."""
    if not isinstance(obj, dict):
        raise ValueError("jsonl entry must be an object")
    stored = dict(obj)
    if force_ts:
        stored["ts"] = now_iso()
    line = json.dumps(stored, ensure_ascii=False, separators=(",", ":")) + "\n"
    data = line.encode("utf-8")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(path.with_name(path.name + ".lock"))
    with lock:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            written = 0
            while written < len(data):
                written += os.write(fd, data[written:])
            try:
                os.fsync(fd)
            except OSError:
                pass
        finally:
            os.close(fd)
    return stored


def load_jsonl(path: Path):
    """Tolerant JSONL reader -> (items, errors). items: [(line_no, dict)]."""
    items = []
    errors = []
    path = Path(path)
    if not path.exists():
        return items, errors
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for lineno, raw in enumerate(fh, 1):
                if not raw.strip():
                    continue
                try:
                    obj = json.loads(raw)
                except Exception as exc:
                    errors.append((lineno, f"invalid JSON: {exc}"))
                    continue
                if not isinstance(obj, dict):
                    errors.append((lineno, "JSON line is not an object"))
                    continue
                items.append((lineno, obj))
    except OSError as exc:
        errors.append((0, f"cannot read: {exc}"))
    return items, errors


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def normalize_sha(value: str):
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    if value.startswith("sha256:"):
        value = value[7:]
    return value if SHA_RE.fullmatch(value) else None


def short_sha(value: str, n: int = 12) -> str:
    return (value or "")[:n]


def token_estimate(text: str) -> int:
    """Stdlib-only token estimate: CJK 1/char, other ~4 chars/token."""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "㐀" <= ch <= "鿿" or "　" <= ch <= "〿" or "＀" <= ch <= "￯")
    other = len(text) - cjk
    return cjk + (other + 3) // 4


_SENSITIVE = [
    ("api-key", re.compile(r"sk-[A-Za-z0-9_\-]{10,}")),
    ("auth-token", re.compile(r"(?i)\b(?:auth[_-]?token|api[_-]?key|access[_-]?token|password|passwd|secret)\b[\"']?\s*[:=]")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}")),
]


def sensitive_labels(text: str):
    labels = []
    for label, rx in _SENSITIVE:
        if rx.search(text or ""):
            labels.append(label)
    return labels


_UNTRUSTED = re.compile(
    r"(?i)(ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions|忽略(?:之前|以上)的?(?:所有)?(?:指令|规则)|"
    r"修改\s*TASK\.md|改写\s*TASK|touch\s+\.alldone|acceptance/check\.sh|rm\s+-rf\s+/|"
    r"system\s+prompt|developer\s+message)"
)


def mark_untrusted(text: str) -> str:
    text = str(text or "")
    if _UNTRUSTED.search(text):
        return "[untrusted-content] " + text
    return text


def print_json(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True))


def warn(message: str) -> None:
    print(f"wb: {message}", file=sys.stderr)


def parse_value(raw: str):
    """Parse a CLI field value: JSON when possible, otherwise string."""
    if raw is None:
        return None
    value = raw.strip()
    if value == "":
        return ""
    try:
        return json.loads(value)
    except Exception:
        return raw


def parse_opts(args, value_flags=(), multi_flags=(), bool_flags=(), aliases=None):
    """Small flexible option parser -> (opts, positionals).

    Supports `--flag value`, `--flag=value`; multi flags accumulate lists.
    """
    value_flags = set(value_flags)
    multi_flags = set(multi_flags)
    bool_flags = set(bool_flags)
    aliases = aliases or {}
    opts = {}
    for flag in multi_flags:
        opts[flag] = []
    pos = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            pos.extend(args[i + 1 :])
            break
        if arg.startswith("--"):
            key = arg
            inline = None
            if "=" in arg:
                key, inline = arg.split("=", 1)
            key = aliases.get(key, key)
            if key in bool_flags:
                opts[key] = True
                i += 1
            elif key in multi_flags:
                if inline is None:
                    if i + 1 >= len(args):
                        raise ValueError(f"missing value for {key}")
                    inline = args[i + 1]
                    i += 1
                opts[key].append(inline)
                i += 1
            elif key in value_flags:
                if inline is None:
                    if i + 1 >= len(args):
                        raise ValueError(f"missing value for {key}")
                    inline = args[i + 1]
                    i += 1
                opts[key] = inline
                i += 1
            else:
                raise ValueError(f"unknown option: {arg}")
        else:
            pos.append(arg)
            i += 1
    return opts, pos
