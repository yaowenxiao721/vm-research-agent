#!/usr/bin/env python3
# log.py — ledger 追加器：用系统真实时钟打 ts，带跨进程追加锁。
# 用法:
#   scripts/log.sh '{"kind":"result","note":"..."}'
#   scripts/log.sh kind=result note="S78 identity solved"
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore


def die(message: str) -> None:
    print(f"log.py: {message}", file=sys.stderr)
    raise SystemExit(2)


def main(argv) -> int:
    if len(argv) == 1:
        payload = argv[0]
        try:
            obj = json.loads(payload)
        except Exception as exc:
            die(f"payload 不是合法 JSON: {exc}")
    else:
        obj = {}
        for item in argv:
            if "=" not in item:
                die(f"参数必须是 key=value 或单个 JSON: {item}")
            key, value = item.split("=", 1)
            obj[key] = value
    if not isinstance(obj, dict):
        die("ledger 条目必须是 JSON object")

    # 系统真实时钟覆盖任何传入的 ts（模型没有时钟）
    obj["ts"] = datetime.fromtimestamp(time.time()).astimezone().isoformat(timespec="seconds")
    line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    root = Path(__file__).resolve().parent.parent
    ledger = root / "ledger.jsonl"
    data = line.encode("utf-8")

    fd = os.open(str(ledger), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        # 一次 write，避免并发追加交错
        written = 0
        while written < len(data):
            written += os.write(fd, data[written:])
        try:
            os.fsync(fd)
        except OSError:
            pass
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
    sys.stderr.write(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
