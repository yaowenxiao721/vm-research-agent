#!/usr/bin/env python3
"""Deterministic fake Claude CLI for supervisor tests."""
import json
import os
import sys
import time
from pathlib import Path


def arg_value(args, flag, default=None):
    try:
        return args[args.index(flag) + 1]
    except Exception:
        return default


def main(args):
    if "--version" in args:
        print("2.1.259 (Claude Code)")
        return 0

    root = Path.cwd()
    fake_dir = Path(os.environ.get("VMR_FAKE_DIR", str(root / "runs" / "fake")))
    fake_dir.mkdir(parents=True, exist_ok=True)
    scenario = os.environ.get("VMR_FAKE_SCENARIO", "happy")
    prompt = arg_value(args, "-p", "")
    resume_sid = arg_value(args, "--resume", None)

    counter_path = fake_dir / "counter.txt"
    count = 0
    if counter_path.exists():
        try:
            count = int(counter_path.read_text().strip() or "0")
        except Exception:
            count = 0
    count += 1
    counter_path.write_text(str(count))

    with open(fake_dir / "calls.jsonl", "a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "n": count,
                    "resume": resume_sid,
                    "args": args,
                    "prompt_head": prompt[:80],
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    def reply(sid, result="ok", is_error=False, rc=0):
        print(
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success" if not is_error else "error",
                    "session_id": sid,
                    "result": result,
                    "is_error": is_error,
                }
            )
        )
        return rc

    def touch(name):
        (root / name).write_text("touched\n")

    def write_handoff(name="HANDOFF-fake.md"):
        body = (
            "# HANDOFF fake\n\n"
            "进展：测试用交接文件，内容超过 200 字节以保证被识别为有效 HANDOFF。\n"
            "结论：fake claude 验证 supervisor 的 leg / session / handoff 逻辑。\n"
            "下一步：继续。\n"
            "链状态：C1 测试链，最弱环为测试桩。\n"
            "本程指标：预注册 0 / 实验 0 / 负结论 0。\n"
        )
        (root / name).write_text(body + body, encoding="utf-8")

    if scenario == "happy":
        if resume_sid is None:
            if count == 1:
                return reply("sess-1", "boot-1")
            write_handoff()
            touch(".alldone")
            return reply(f"sess-{count}", "boot-2-submitted")
        write_handoff()
        touch(".stop")
        return reply(resume_sid, "continued-1")

    if scenario == "missing-handoff":
        if resume_sid is None:
            if count == 1:
                return reply("sess-1", "boot-1")
            touch(".alldone")
            return reply(f"sess-{count}", "boot-2-submitted")
        touch(".stop")
        return reply(resume_sid, "continued-no-handoff")

    if scenario == "pause":
        if resume_sid is None:
            return reply("sess-1", "boot-1")
        marker = fake_dir / "pause_slept"
        if not marker.exists():
            marker.write_text("started")
            time.sleep(60)
            return reply(resume_sid, "should-not-finish")
        touch(".alldone")
        return reply(resume_sid, "resumed-submitted")

    if scenario == "api-fail":
        marker = fake_dir / "api_failed"
        if not marker.exists():
            marker.write_text("failed")
            return reply(
                "sess-api",
                "API Error: Request rejected (429): rate limit exceeded",
                is_error=True,
                rc=1,
            )
        touch(".alldone")
        return reply(resume_sid or "sess-api", "retried-submitted")

    if scenario == "resume-old":
        touch(".alldone")
        return reply(resume_sid or "sess-new", "resume-old-submitted")

    if scenario == "submit-now":
        touch(".alldone")
        return reply("sess-now", "submitted")

    if scenario == "leg-max":
        if resume_sid is None:
            marker = fake_dir / "legmax_boot_marker"
            if not marker.exists():
                marker.write_text("1")
                state_dir = root / "state"
                state_dir.mkdir(parents=True, exist_ok=True)
                checkpoint = {
                    "schema_version": 1,
                    "leg": 1,
                    "topic": "legmax",
                    "goal": "verify leg max settle",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                    "summary": {"progress": "boot done"},
                    "chain": {
                        "current": "C1",
                        "weakest_link": "write",
                        "weakest_link_changed": False,
                    },
                    "next_prereg": {
                        "weakest_link_step": "write",
                        "hypothesis": "leg max auto handoff hypothesis",
                        "static_basis": "foo.c:1",
                        "observable": "field x",
                        "target_state": "fresh-boot",
                    },
                    "hygiene": {"target_state": "fresh-boot"},
                }
                (state_dir / "checkpoint.json").write_text(
                    json.dumps(checkpoint, ensure_ascii=False), encoding="utf-8"
                )
                return reply("sess-1", "boot-1")
            touch(".alldone")
            return reply("sess-2", "boot-2-submitted")
        if "SETTLE PROMPT" in prompt:
            time.sleep(0.05)
            return reply(resume_sid, "settle-done")
        time.sleep(0.35)
        return reply(resume_sid, "continue")

    if scenario == "api-fail-newleg":
        if count == 1:
            return reply(
                "sess-api-newleg",
                "API Error: Request rejected (429): rate limit exceeded",
                is_error=True,
                rc=1,
            )
        touch(".alldone")
        return reply(resume_sid or "sess-after-newleg", "new-leg-submitted")

    if scenario == "sleep":
        marker = fake_dir / "started"
        marker.write_text("started")
        time.sleep(60)
        return reply("sess-sleep", "should-not-finish")

    return reply(resume_sid or "sess-default", "unknown scenario", is_error=True, rc=2)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
