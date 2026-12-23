#!/usr/bin/env python3
# supervisor.py — V2 唯一长跑控制面
#
# 设计要点（参考 ARTEX 的生命周期模型，保持 V2 的轻量文件式状态）：
#   - 一个工作区只有一个 supervisor；生命周期状态只有一个写者。
#   - 状态 = runs/supervisor/state.json（原子快照）+ journal.jsonl（追加事件，事件带完整快照）。
#   - 每程（leg）新会话；同一程崩溃/超时/短 API 等待恢复时保留 session_id 并 --resume。
#   - VMR_LEG_MAX_SECONDS（默认 8h）到时先跑一次 settle turn，再强制结程开新会话。
#   - VMR_API_WAIT_NEW_LEG_SECONDS（默认 30min）或 leg 已超时：等待结束后不再 resume 旧会话。
#   - 结构化 checkpoint（state/checkpoint.json）结程校验；有效时可由 wb handoff render 兜底生成 HANDOFF。
#   - .stop = 本程里程碑结束请求（supervisor 消费后归档；缺 HANDOFF 只告警不阻塞）。
#   - .alldone = 提交待独立验收（进入 SUBMITTED，绝不自行判定 ACCEPTED）。
#   - .halt = 人工停止（永不自动删除；再次启动前需人工移除）。
#   - API 失败只按当前子进程的结构化结果/退出状态判断，不扫描历史日志尾部。
#   - 只按记录的子进程身份和进程组停止进程，不使用全局 pgrep/pkill。
#
# 用法：
#   scripts/supervisor.py run [总预算小时数，默认 12] [额外传给 claude 的参数...]
#   scripts/supervisor.py ctl status|pause|resume|retry|stop|submit|extend|trust-reset|journal
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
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


TERMINAL_STATUSES = ("STOPPED", "SUBMITTED")
ACTIVE_STATUSES = ("RUNNING", "PAUSED", "WAITING_API")

PROTECTED_FILES = (
    "TASK.md",
    "CLAUDE.md",
    "run.sh",
    "acceptance/check.sh",
    "acceptance/ACCEPTANCE.md",
    "scripts/supervisor.py",
    "scripts/ctl.sh",
    "scripts/log.py",
    "scripts/log.sh",
    "prompts/boot.md",
    "prompts/continue.md",
    "prompts/settle.md",
    "prompts/smoke-boot.md",
    "prompts/smoke-continue.md",
    "templates/HANDOFF-TEMPLATE.md",
    "templates/PREREGISTRATION-TEMPLATE.md",
    "templates/PRIMITIVE-TEMPLATE.md",
    "templates/WRITEBACK-TEMPLATE.md",
    ".claude/agents/v3-recon.md",
    ".claude/agents/v3-analyst.md",
    ".claude/agents/v3-verify.md",
    ".claude/agents/v3-experiment.md",
)


class SupervisorError(Exception):
    pass


class LockError(SupervisorError):
    pass


def now_epoch() -> float:
    return time.time()


def now_iso(ts=None) -> str:
    if ts is None:
        ts = time.time()
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def default_state(budget_hours: float, extra_args, status: str = "RUNNING") -> dict:
    now = now_epoch()
    return {
        "version": 2,
        "status": status,
        "seq": 0,
        "created_at": now,
        "updated_at": now,
        "started_at": now,
        "budget_hours": float(budget_hours),
        "deadline_at": now + float(budget_hours) * 3600.0,
        "extra_args": list(extra_args or []),
        "leg": 0,
        "session_id": None,
        "leg_started_at": None,
        "leg_max_seconds": None,
        "leg_settle_started": False,
        "leg_settle_done": False,
        "leg_end_reason": None,
        "leg_ledger_before": None,
        "leg_gaps_mtime": None,
        "active_run_seconds": 0.0,
        "turn_timeout": 5400.0,
        "child": None,
        "paused_reason": None,
        "waiting_reason": None,
        "waiting_until": None,
        "waiting_since": None,
        "api_failures": 0,
        "consecutive_failures": 0,
        "stop_reason": None,
        "submitted_at": None,
        "submitted_reason": None,
        "last_handoff": None,
        "last_handoff_at": None,
        "handoff_missing": False,
        "handoff_auto": False,
        "last_checkpoint": None,
        "last_checkpoint_at": None,
        "checkpoint_missing": False,
        "checkpoint_problems": [],
        "empty_legs": 0,
        "pending_leg_end": False,
        "settle_done": False,
        "last_error": None,
        "supervisor_pid": None,
        "log_file": None,
        "trust_initialized": False,
        "trust_files": [],
    }


def normalize_state(state: dict) -> dict:
    base = default_state(float(state.get("budget_hours") or 12.0), state.get("extra_args") or [])
    for key, value in state.items():
        base[key] = value
    if base.get("extra_args") is None:
        base["extra_args"] = []
    return base


def atomic_write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, sort_keys=True, indent=2)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def read_json_file(path: Path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            obj = json.load(fh)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def count_ledger(root: Path) -> int:
    path = root / "ledger.jsonl"
    try:
        with open(path, "rb") as fh:
            return sum(1 for _ in fh)
    except OSError:
        return 0


def file_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


CHECKPOINT_REQUIRED_PATHS = (
    ("summary", "progress"),
    ("chain", "current"),
    ("chain", "weakest_link"),
    ("chain", "weakest_link_changed"),
    ("next_prereg", "weakest_link_step"),
    ("next_prereg", "hypothesis"),
    ("next_prereg", "static_basis"),
    ("next_prereg", "observable"),
    ("next_prereg", "target_state"),
    ("hygiene", "target_state"),
)
CHECKPOINT_WEAKEST_STEPS = ("read", "leak", "write", "control", "chain")
CHECKPOINT_TARGET_STATES = ("fresh-boot", "primed", "restored", "unknown")


def read_checkpoint(root: Path) -> dict:
    """读取并轻量校验 structured checkpoint（与 wb_lib.checkpoint 同构，不依赖 wb）。

    返回 {exists, ok, path, data, error, problems, mtime, updated_at}。
    """
    path = root / "state" / "checkpoint.json"
    info = {
        "exists": path.exists(),
        "ok": False,
        "path": path,
        "data": None,
        "error": None,
        "problems": [],
        "mtime": file_mtime(path) if path.exists() else 0.0,
        "updated_at": None,
    }
    if not info["exists"]:
        info["problems"] = ["state/checkpoint.json is missing"]
        return info
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        info["error"] = f"invalid checkpoint JSON: {exc}"
        info["problems"] = [info["error"]]
        return info
    if not isinstance(data, dict):
        info["error"] = "checkpoint JSON must be an object"
        info["problems"] = [info["error"]]
        return info
    info["data"] = data
    info["updated_at"] = data.get("updated_at")
    problems = []
    for parts in CHECKPOINT_REQUIRED_PATHS:
        cur = data
        for part in parts:
            cur = cur.get(part) if isinstance(cur, dict) else None
        if cur is None or (isinstance(cur, str) and not cur.strip()) or cur == []:
            problems.append(".".join(parts) + " is missing")
    chain = data.get("chain") if isinstance(data.get("chain"), dict) else {}
    changed = chain.get("weakest_link_changed")
    if changed is not None and not isinstance(changed, bool):
        problems.append("chain.weakest_link_changed must be true/false")
    prereg = data.get("next_prereg") if isinstance(data.get("next_prereg"), dict) else {}
    step = prereg.get("weakest_link_step")
    if isinstance(step, str) and step.strip() and step not in CHECKPOINT_WEAKEST_STEPS:
        problems.append("next_prereg.weakest_link_step must be one of " + "/".join(CHECKPOINT_WEAKEST_STEPS))
    for label, obj, key in (
        ("next_prereg.target_state", prereg, "target_state"),
        ("hygiene.target_state", data.get("hygiene") if isinstance(data.get("hygiene"), dict) else {}, "target_state"),
    ):
        value = obj.get(key)
        if isinstance(value, str) and value.strip() and value not in CHECKPOINT_TARGET_STATES:
            problems.append(label + " must be one of " + "/".join(CHECKPOINT_TARGET_STATES))
    info["problems"] = problems
    info["ok"] = not problems
    return info


def parse_env_file(path: Path) -> dict:
    """解析 lab/api.env 这类简单 KEY=value / export KEY="value" 文件。"""
    result = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return result
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        value = value.strip()
        if value[:1] in ("'", '"'):
            try:
                parts = shlex.split(value, posix=True)
                value = parts[0] if parts else ""
            except ValueError:
                value = value.strip("'\"")
        else:
            match = re.search(r"\s+#", value)
            if match:
                value = value[:match.start()].strip()
        result[key] = value
    return result


def sha256_file(path: Path):
    try:
        import hashlib

        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def compute_trust(root: Path) -> dict:
    return {rel: sha256_file(root / rel) for rel in PROTECTED_FILES}


def load_trust(path: Path):
    obj = read_json_file(path)
    if not obj or not isinstance(obj.get("files"), dict):
        return None
    return obj


def trust_diff(root: Path, manifest: dict) -> list:
    current = compute_trust(root)
    changed = []
    for rel, expected in manifest.get("files", {}).items():
        if current.get(rel) != expected:
            changed.append(rel)
    return changed


class Store:
    def __init__(self, root: Path):
        self.root = root
        self.run_dir = root / "runs"
        self.sup_dir = self.run_dir / "supervisor"
        self.state_path = self.sup_dir / "state.json"
        self.journal_path = self.sup_dir / "journal.jsonl"
        self.trust_path = self.sup_dir / "trust.json"
        self.lock_path = self.sup_dir / "run.lock"
        self.requests_dir = self.sup_dir / "requests"
        self.processed_dir = self.sup_dir / "processed"
        self.consumed_dir = self.sup_dir / "consumed"
        self.turns_dir = self.sup_dir / "turns"

    def ensure_dirs(self) -> None:
        for path in (
            self.run_dir,
            self.sup_dir,
            self.requests_dir,
            self.processed_dir,
            self.consumed_dir,
            self.turns_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def load_state(self):
        state = read_json_file(self.state_path)
        if state is not None:
            return normalize_state(state)
        if self.journal_path.exists():
            try:
                lines = self.journal_path.read_text(encoding="utf-8").splitlines()
            except OSError:
                lines = []
            for line in reversed(lines):
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if isinstance(rec, dict) and isinstance(rec.get("state"), dict):
                    return normalize_state(rec["state"])
        return None

    def save(self, state: dict, event: str | None = None, data: dict | None = None) -> None:
        state["updated_at"] = now_iso()
        if event is not None:
            state["seq"] = int(state.get("seq") or 0) + 1
            rec = {
                "ts": now_iso(),
                "seq": state["seq"],
                "event": event,
                "data": data or {},
                "state": state,
            }
            line = json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
            self.sup_dir.mkdir(parents=True, exist_ok=True)
            with open(self.journal_path, "a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()
                os.fsync(fh.fileno())
        atomic_write_json(self.state_path, state)


class SupervisorLock:
    def __init__(self, path: Path):
        self.path = path
        self.fh = None

    def _lock_pid(self) -> str:
        try:
            self.fh.seek(0)
            return (self.fh.readline() or "").strip()
        except Exception:
            return ""

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a+", encoding="utf-8")
        try:
            if fcntl is not None:
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif msvcrt is not None:
                self.fh.seek(0, os.SEEK_END)
                if self.fh.tell() == 0:
                    self.fh.write(" ")
                    self.fh.flush()
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            self.fh.seek(0)
            self.fh.truncate()
            self.fh.write(f"{os.getpid()}\n")
            self.fh.flush()
            try:
                os.fsync(self.fh.fileno())
            except OSError:
                pass
        except OSError as exc:
            pid = self._lock_pid()
            try:
                self.fh.close()
            except Exception:
                pass
            self.fh = None
            raise LockError(f"supervisor already running (lock={self.path}, pid={pid or '?'}): {exc}")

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


def proc_start_time(pid: int):
    if os.name != "posix":
        return None
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        tail = text.rsplit(")", 1)[1].strip().split()
        # tail[0] = state (field 3), starttime is field 22 -> tail[19]
        if tail[0] == "Z":
            return None
        return tail[19]
    except Exception:
        return None


def pid_alive(pid: int, expected_start=None) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "posix":
        cur = proc_start_time(pid)
        if cur is None:
            return False
        if expected_start is not None and str(expected_start) != str(cur):
            return False
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    try:
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    except Exception:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def parse_json_output(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        return {}
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                continue
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return {}


def classify_api_error(rc: int, parsed: dict, err_text: str):
    is_error = rc != 0 or bool(parsed.get("is_error")) if isinstance(parsed, dict) else rc != 0
    if not is_error:
        return None
    parts = []
    if isinstance(parsed, dict):
        for key in ("result", "error", "subtype", "message"):
            if parsed.get(key):
                parts.append(str(parsed.get(key)))
    parts.append((err_text or "")[-8192:])
    text = "\n".join(parts)
    low = text.lower()

    quota_pat = (
        r"api error:\s*request rejected\s*\(429\)|api error:\s*429|\bhttp\s*429\b|"
        r"status[^\n]{0,20}429|\b429\b|\[1308\]|insufficient\s+balance|balance\s+insufficient|"
        r"余额不足|额度已用尽|quota\s+exceeded|too\s+many\s+requests|rate\s*limit|"
        r"api error:\s*402|\bhttp\s*402\b|status[^\n]{0,20}402"
    )
    auth_pat = r"\b401\b|\b403\b|invalid\s+api\s+key|authentication\s+failed|unauthorized|permission\s+denied"
    net_pat = r"\b529\b|\b503\b|\b502\b|\b504\b|overloaded|service\s+unavailable|connection\s+(reset|refused|timed\s*out)|econn|etimedout|network\s+error"

    if re.search(quota_pat, low):
        return "quota"
    if re.search(auth_pat, low):
        return "auth"
    if re.search(net_pat, low):
        return "network"
    return None


def parse_reset_epoch(text: str):
    match = re.search(r"(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})", text or "")
    if not match:
        return None
    raw = match.group(1).replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S",):
        try:
            dt = datetime.strptime(raw, fmt).astimezone()
            ts = dt.timestamp()
            now = time.time()
            if now < ts <= now + 24 * 3600:
                return ts
        except Exception:
            pass
    return None


class Supervisor:
    def __init__(self, root: Path, budget_hours: float, extra_args):
        self.root = root
        self.budget_hours = float(budget_hours)
        self.extra_args = list(extra_args or [])
        self.store = Store(root)
        self.store.ensure_dirs()
        self.lock = SupervisorLock(self.store.lock_path)
        self.state = None
        self.child_proc = None
        self.child_info = None
        self.signal_received = None
        self._next_trust_check = 0.0
        self._next_disk_check = 0.0
        self._secret_values = []
        self._log_fh = None

        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.log_path = self.store.run_dir / f"runner-{stamp}-{os.getpid()}.log"
        self.child_env = self._build_child_env()
        self.claude_parts = self._resolve_claude()
        self.claude_version = self._detect_claude_version()
        self.ppn = self._supports_ppn(self.claude_version)

    # ---------- env / command ----------
    def _env_float(self, name: str, default: float) -> float:
        raw = os.environ.get(name)
        if raw is None or raw == "":
            return float(default)
        try:
            return float(raw)
        except ValueError:
            return float(default)

    def _build_child_env(self) -> dict:
        # 不复用宿主嵌套 Claude 会话变量；lab/secrets.env 不注入子进程（vmlab 自己 source）。
        base = {}
        for key, value in os.environ.items():
            if key.startswith(("CLAUDE", "ANTHROPIC_", "MCP_")):
                continue
            if key == "VMR_CLEAN_ENV":
                continue
            base[key] = value

        settings_env = {}
        settings_path = self.root / ".claude" / "settings.json"
        settings_obj = read_json_file(settings_path)
        if settings_obj and isinstance(settings_obj.get("env"), dict):
            for key, value in settings_obj["env"].items():
                if isinstance(value, (str, int, float)):
                    settings_env[str(key)] = str(value)
                    base[str(key)] = str(value)

        api_env = parse_env_file(self.root / "lab" / "api.env")
        base.update(api_env)

        # 保证 ~/.local/bin 在 PATH 中（claude 的常见安装位置）
        old_path = base.get("PATH", os.environ.get("PATH", ""))
        local_bin = str(Path.home() / ".local" / "bin")
        path_parts = [p for p in old_path.split(os.pathsep) if p]
        if local_bin not in path_parts:
            path_parts.insert(0, local_bin)
        base["PATH"] = os.pathsep.join(path_parts)

        secrets = []
        for source in (settings_env, api_env):
            for key, value in source.items():
                if re.search(r"TOKEN|KEY|SECRET|PASSWORD", key, re.I) and len(value) >= 6:
                    secrets.append(value)
        self._secret_values = list(dict.fromkeys(secrets))
        return base

    def _resolve_claude(self):
        raw = os.environ.get("CLAUDE_BIN") or ""
        if not raw:
            raw = shutil.which("claude", path=self.child_env.get("PATH")) or ""
        if not raw:
            raw = str(Path.home() / ".local" / "bin" / "claude")
        candidate = Path(raw)
        if candidate.exists():
            parts = [str(candidate)]
        else:
            parts = shlex.split(raw, posix=(os.name != "nt"))
        if not parts:
            parts = [raw]
        if parts[0].endswith(".py"):
            parts = [sys.executable] + parts
        elif not (Path(parts[0]).exists() or shutil.which(parts[0])):
            raise SupervisorError(f"FATAL: claude CLI 不存在: {raw}")
        return parts

    def _detect_claude_version(self):
        try:
            proc = subprocess.run(
                self.claude_parts + ["--version"],
                cwd=str(self.root),
                env=self.child_env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=20,
            )
            if proc.returncode == 0:
                match = re.search(r"(\d+)\.(\d+)\.(\d+)", proc.stdout + " " + proc.stderr)
                if match:
                    return tuple(int(x) for x in match.groups())
        except Exception:
            pass
        return None

    @staticmethod
    def _supports_ppn(version) -> bool:
        if not version:
            return False
        return version >= (2, 1, 259)

    def _claude_command(self, prompt: str, resume_sid=None):
        cmd = list(self.claude_parts)
        cmd += ["-p", prompt, "--dangerously-skip-permissions"]
        if self.ppn:
            cmd += ["--permission-prompts", "none"]
        model = self.child_env.get("ANTHROPIC_MODEL")
        if model:
            cmd += ["--model", str(model)]
        cmd += ["--output-format", "json"]
        if resume_sid:
            cmd += ["--resume", str(resume_sid)]
        cmd += list(self.state.get("extra_args") or [])
        return cmd

    # ---------- logging / redaction ----------
    def _redact(self, text: str) -> str:
        if not text:
            return ""
        out = str(text)
        for secret in self._secret_values:
            if secret:
                out = out.replace(secret, "***")
        out = re.sub(r"sk-[A-Za-z0-9_\-]{10,}", "sk-***", out)
        return out

    def _log(self, message: str) -> None:
        line = f"[{now_iso()}] {self._redact(str(message))}"
        try:
            self.store.run_dir.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass
        try:
            print(line, flush=True)
        except Exception:
            pass

    # ---------- state / trust ----------
    def _save(self, event=None, data=None):
        self.store.save(self.state, event=event, data=data)

    def _set_status(self, status: str, event: str | None = None, **fields):
        self.state["status"] = status
        for key, value in fields.items():
            self.state[key] = value
        self._save(event or "status", {"status": status, **fields})

    def _ensure_trust(self) -> list:
        manifest_path = self.store.trust_path
        manifest = load_trust(manifest_path)
        if manifest is not None:
            changed = trust_diff(self.root, manifest)
            if not changed:
                if not self.state.get("trust_initialized"):
                    self.state["trust_initialized"] = True
                    self.state["trust_files"] = sorted(manifest.get("files", {}).keys())
                    self._save("trust_loaded", {"files": self.state["trust_files"]})
            return changed
        if self.state.get("trust_initialized"):
            return ["<trust manifest missing>"]
        hashes = compute_trust(self.root)
        atomic_write_json(
            manifest_path,
            {
                "created_at": now_iso(),
                "updated_at": now_iso(),
                "files": hashes,
            },
        )
        self.state["trust_initialized"] = True
        self.state["trust_files"] = sorted(hashes.keys())
        self._save("trust_init", {"files": self.state["trust_files"]})
        return []

    def _trust_changed(self) -> list:
        manifest = load_trust(self.store.trust_path)
        if manifest is None:
            if self.state.get("trust_initialized"):
                return ["<trust manifest missing>"]
            return []
        return trust_diff(self.root, manifest)

    def _check_trust_periodically(self, force: bool = False) -> list:
        interval = self._env_float("VMR_TRUST_CHECK_INTERVAL", 5.0)
        now = time.time()
        if not force and now < self._next_trust_check:
            return []
        self._next_trust_check = now + interval
        changed = self._trust_changed()
        if changed and self.state.get("status") not in TERMINAL_STATUSES:
            self._log("TRUST VIOLATION: protected file(s) changed: " + ", ".join(changed))
            self._set_status(
                "STOPPING",
                event="trust_violation",
                stop_reason="trust_violation",
                trust_changed=changed,
            )
        return changed

    # ---------- startup / recovery ----------
    def _archive_marker(self, marker: Path, prefix: str):
        self.store.consumed_dir.mkdir(parents=True, exist_ok=True)
        n = int(self.state.get("seq") or 0) + 1
        dest = self.store.consumed_dir / f"{prefix}-{int(time.time())}-{n}.marker"
        try:
            os.replace(marker, dest)
            return dest
        except OSError:
            return None

    def _prepare_state(self) -> dict:
        state = self.store.load_state()
        fresh = state is None
        if fresh:
            state = default_state(self.budget_hours, self.extra_args)
            if (self.root / ".halt").exists():
                state["status"] = "STOPPED"
                state["stop_reason"] = "human_halt"
            elif (self.root / ".alldone").exists():
                state["status"] = "SUBMITTED"
                state["submitted_at"] = now_iso()
                state["submitted_reason"] = "legacy .alldone"
            self.state = state
            self._save("init", {"status": state["status"], "budget_hours": self.budget_hours})
        else:
            self.state = state

        # 信任根：首次运行自动快照；后续运行校验
        changed = self._ensure_trust()
        if changed:
            self._log("TRUST VIOLATION at startup: " + ", ".join(changed))
            self.state["status"] = "STOPPED"
            self.state["stop_reason"] = "trust_violation"
            self.state["trust_changed"] = changed
            self._save("trust_violation", {"changed": changed})
            return self.state

        halt = self.root / ".halt"
        alldone = self.root / ".alldone"

        # 人工停止优先；永不自动删除 .halt
        if halt.exists():
            if self.state.get("status") != "SUBMITTED":
                if not (
                    self.state.get("status") == "STOPPED"
                    and self.state.get("stop_reason") in ("human_halt", "trust_violation")
                ):
                    self.state["status"] = "STOPPED"
                    self.state["stop_reason"] = "human_halt"
                    self._save("stop_requested", {"source": ".halt", "status": "STOPPED"})
            return self.state

        # .alldone 只表示提交待独立验收；即使上次因 halt/保护性原因停在 STOPPED，也优先识别提交
        if alldone.exists() and self.state.get("status") != "SUBMITTED":
            self.state["status"] = "SUBMITTED"
            self.state["submitted_at"] = now_iso()
            self.state["submitted_reason"] = ".alldone"
            self._save("submitted", {"source": ".alldone"})
            return self.state

        if self.state.get("status") == "SUBMITTED":
            return self.state

        if self.state.get("status") == "STOPPED":
            reason = self.state.get("stop_reason")
            if reason == "trust_violation":
                return self.state
            if fresh:
                return self.state
            # 用户显式再次 ./run.sh：预算/保护性停止后开新一轮（.halt 已在上面拦截）
            now = now_epoch()
            self.state.update(
                {
                    "status": "RUNNING",
                    "stop_reason": None,
                    "budget_hours": self.budget_hours,
                    "deadline_at": now + self.budget_hours * 3600.0,
                    "started_at": now,
                    "extra_args": self.extra_args,
                    "session_id": None,
                    "leg_started_at": None,
                    "leg_max_seconds": None,
                    "leg_settle_started": False,
                    "leg_settle_done": False,
                    "leg_end_reason": None,
                    "pending_leg_end": False,
                    "settle_done": False,
                    "paused_reason": None,
                    "waiting_reason": None,
                    "waiting_until": None,
                    "waiting_since": None,
                    "api_failures": 0,
                    "consecutive_failures": 0,
                    "empty_legs": 0,
                    "handoff_missing": False,
                    "handoff_auto": False,
                    "last_checkpoint": None,
                    "last_checkpoint_at": None,
                    "checkpoint_missing": False,
                    "checkpoint_problems": [],
                    "last_error": None,
                }
            )
            self._save("new_run", {"budget_hours": self.budget_hours, "deadline_at": self.state["deadline_at"]})
            return self.state

        if self.state.get("status") in ("STOPPING", "SETTLING"):
            self.state["status"] = "STOPPED"
            self.state["stop_reason"] = self.state.get("stop_reason") or "interrupted"
            self._save("stopped", {"reason": self.state["stop_reason"], "recovered": True})
            return self.state

        if self.state.get("status") in ("RUNNING", "PAUSED", "WAITING_API"):
            child = self.state.get("child")
            if isinstance(child, dict):
                pid = child.get("pid")
                start = child.get("start_time")
                if isinstance(pid, int) and pid_alive(pid, start):
                    self._log(f"recover: terminating orphan child pid={pid} start={start}")
                    self._terminate_child(None, child, self._env_float("VMR_TERMINATE_GRACE", 20.0))
                    self._save(
                        "orphan_recovered",
                        {"pid": pid, "reason": self.state.get("status")},
                    )
                else:
                    self._save("stale_child_cleared", {"pid": pid})
                self.state["child"] = None
                self._save("child_cleared", {"reason": "startup_recovery"})
            if self.state.get("status") == "RUNNING":
                self._save("resume_after_crash", {"leg": self.state.get("leg"), "session_id": self.state.get("session_id")})
            return self.state

        return self.state

    # ---------- process control ----------
    def _terminate_child(self, proc, info: dict, grace: float) -> None:
        if not isinstance(info, dict):
            return
        pid = info.get("pid")
        start = info.get("start_time")
        if not isinstance(pid, int):
            return
        if proc is None and not pid_alive(pid, start):
            return
        if proc is not None:
            try:
                if proc.poll() is not None:
                    # 父进程已退出时仍尝试清理同组遗留；仅对刚验证过的记录执行
                    pass
            except Exception:
                pass

        if os.name == "posix":
            pgid = info.get("pgid") or pid
            try:
                os.killpg(int(pgid), signal.SIGINT)
            except OSError:
                pass
            deadline = time.time() + max(0.0, grace)
            while time.time() < deadline:
                if proc is not None:
                    if proc.poll() is not None:
                        break
                elif not pid_alive(pid, start):
                    break
                time.sleep(0.05)
            try:
                os.killpg(int(pgid), signal.SIGKILL)
            except OSError:
                pass
            if proc is not None:
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
        else:
            if proc is not None:
                try:
                    proc.terminate()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=max(0.1, grace))
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            else:
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=15,
                    )
                except Exception:
                    pass

    def _spawn_child(self, kind: str, prompt: str, resume_sid):
        cmd = self._claude_command(prompt, resume_sid)
        out_path = self.store.turns_dir / "current.out"
        err_path = self.store.turns_dir / "current.err"
        kwargs = {
            "cwd": str(self.root),
            "env": self.child_env,
            "stdin": subprocess.DEVNULL,
        }
        if os.name == "posix":
            kwargs["start_new_session"] = True
        else:
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        with open(out_path, "wb") as out_fh, open(err_path, "wb") as err_fh:
            kwargs["stdout"] = out_fh
            kwargs["stderr"] = err_fh
            proc = subprocess.Popen(cmd, **kwargs)
        info = {
            "pid": int(proc.pid),
            "pgid": int(os.getpgid(proc.pid)) if os.name == "posix" else None,
            "start_time": proc_start_time(proc.pid),
            "started_at": now_epoch(),
            "leg": self.state.get("leg"),
            "kind": kind,
        }
        self.child_proc = proc
        self.child_info = info
        self.state["child"] = info
        self._save("child_start", {"pid": info["pid"], "kind": kind, "leg": info["leg"]})
        return proc, info, out_path, err_path

    # ---------- prompts ----------
    def _prompt_path(self, kind: str) -> Path:
        prompt_dir = os.environ.get("PROMPT_DIR") or "prompts"
        base = Path(prompt_dir)
        if not base.is_absolute():
            base = self.root / base
        prompt_set = (os.environ.get("VMR_PROMPT_SET") or "").strip()
        if prompt_set == "smoke":
            mapping = {"boot": "smoke-boot.md", "continue": "smoke-continue.md", "settle": "smoke-settle.md"}
            name = mapping.get(kind, f"smoke-{kind}.md")
            candidate = base / name
            if kind == "settle" and not candidate.exists():
                candidate = base / "settle.md"
            return candidate
        mapping = {"boot": "boot.md", "continue": "continue.md", "settle": "settle.md"}
        return base / mapping.get(kind, f"{kind}.md")

    def _brief(self) -> str:
        now = time.time()
        remaining = max(0, int(self.state.get("deadline_at", now) - now))
        lines = [
            "",
            "[supervisor 状态]",
            f"status={self.state.get('status')} leg={self.state.get('leg')} "
            f"session={self.state.get('session_id') or '-'} "
            f"remaining={remaining // 60}min "
            f"deadline={now_iso(self.state.get('deadline_at'))}",
        ]
        leg_started = self.state.get("leg_started_at")
        if leg_started:
            leg_elapsed = max(0, int(now - float(leg_started)))
            leg_max = float(self.state.get("leg_max_seconds") or 0)
            max_label = f"{int(leg_max // 60)}min" if leg_max > 0 else "off"
            lines.append(
                f"leg_elapsed={leg_elapsed // 60}min leg_max={max_label} "
                f"leg_settle={'yes' if self.state.get('leg_settle_started') else 'no'}"
            )
            if leg_max > 0 and leg_elapsed >= leg_max:
                lines.append(
                    "本程已达 leg_max：请立即用 ./wb checkpoint set ... 写全结构化 checkpoint，"
                    "再 ./wb handoff render --force 生成本程 HANDOFF；supervisor 将结束本程并开新会话。"
                )
        cp = read_checkpoint(self.root)
        if cp["ok"]:
            cp_leg = (cp["data"] or {}).get("leg")
            lines.append(
                f"structured checkpoint: valid leg={cp_leg if cp_leg is not None else '-'} "
                f"updated_at={cp.get('updated_at') or '-'}"
            )
        elif cp["exists"]:
            lines.append(
                "structured checkpoint INCOMPLETE/INVALID (state/checkpoint.json): "
                + "; ".join(cp["problems"][:3])
                + "；本程结束前用 ./wb checkpoint set ... 补全"
            )
        else:
            lines.append(
                "structured checkpoint 缺失（state/checkpoint.json）；本程结束前用 "
                "./wb checkpoint set ... 写入字段，再 ./wb handoff render 生成 HANDOFF（自动视图）"
            )
        if self.state.get("checkpoint_missing"):
            lines.append("上一程结束时 structured checkpoint 缺失或不完整；请先重读外部状态恢复现场。")
        if self.state.get("last_handoff"):
            if self.state.get("handoff_missing"):
                lines.append(
                    f"上一程 HANDOFF 缺失/过短（最近文件: {self.state.get('last_handoff')}）；"
                    "请先重读 GAPS.md、CHAIN.md、ledger.jsonl 尾部恢复现场。"
                )
            else:
                auto_note = "（由 checkpoint 自动渲染）" if self.state.get("handoff_auto") else ""
                lines.append(f"最近 HANDOFF: {self.state.get('last_handoff')}{auto_note}")
        elif self.state.get("handoff_missing"):
            lines.append("上一程 HANDOFF 缺失；请先重读 GAPS.md、CHAIN.md、ledger.jsonl 尾部恢复现场。")
        if self.state.get("status") == "RUNNING" and self.state.get("leg_started_at") is None:
            lines.append("这是新一程：新会话，不继承旧对话；长期状态只来自外部文件。")
        lines.append("")
        return "\n".join(lines)

    def _build_prompt(self, kind: str) -> str:
        path = self._prompt_path(kind)
        try:
            body = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SupervisorError(f"FATAL: prompt 文件不存在: {path}: {exc}")
        brief = self._brief()
        if kind == "boot":
            brief += "这是新一程：新会话，不继承旧对话；长期状态只来自外部文件。\n"
        return body.rstrip() + "\n" + brief

    # ---------- controls ----------
    def _write_request(self, command: str, **fields):
        payload = {"command": command, "ts": now_iso(), "pid": os.getpid()}
        payload.update(fields)
        name = f"{int(time.time() * 1000):013d}-{os.getpid()}-{command}.req"
        target = self.store.requests_dir / name
        tmp = self.store.requests_dir / f".{name}.tmp"
        atomic_write_json(tmp, payload)
        os.replace(tmp, target)

    def _apply_request(self, req: dict, source: str) -> None:
        command = str(req.get("command") or "").strip()
        reason = req.get("reason")
        status = self.state.get("status")

        if command == "pause":
            if status in ("RUNNING", "WAITING_API"):
                self._set_status(
                    "PAUSED",
                    event="request",
                    paused_reason=str(reason or "operator_pause"),
                    waiting_since=None,
                    request=command,
                    source=source,
                )
                self._log(f"PAUSED: {reason or 'operator_pause'}")
            else:
                self._save("request_ignored", {"command": command, "status": status, "source": source})

        elif command == "resume":
            if status in ("PAUSED", "WAITING_API"):
                self._set_status(
                    "RUNNING",
                    event="request",
                    paused_reason=None,
                    waiting_reason=None,
                    waiting_until=None,
                    waiting_since=None,
                    request=command,
                    source=source,
                )
                self._log("RESUMED")
            else:
                self._save("request_ignored", {"command": command, "status": status, "source": source})

        elif command == "retry":
            if status == "WAITING_API":
                self._set_status(
                    "RUNNING",
                    event="request",
                    waiting_reason=None,
                    waiting_until=None,
                    waiting_since=None,
                    request=command,
                    source=source,
                )
                self._log("API RETRY requested")
            else:
                self._save("request_ignored", {"command": command, "status": status, "source": source})

        elif command == "stop":
            if status in ACTIVE_STATUSES:
                self._set_status(
                    "STOPPING",
                    event="request",
                    stop_reason=str(reason or "operator_stop"),
                    request=command,
                    source=source,
                )
                self._log(f"STOP requested: {reason or 'operator_stop'}")
            else:
                self._save("request_ignored", {"command": command, "status": status, "source": source})

        elif command == "submit":
            if status in ACTIVE_STATUSES:
                self._set_status(
                    "SUBMITTED",
                    event="request",
                    submitted_at=now_iso(),
                    submitted_reason=str(reason or "operator_submit"),
                    request=command,
                    source=source,
                )
                self._log("SUBMITTED for independent acceptance")
            else:
                self._save("request_ignored", {"command": command, "status": status, "source": source})

        elif command == "extend":
            try:
                hours = float(req.get("hours"))
            except Exception:
                raise ValueError("extend requires numeric hours")
            if hours <= 0 or hours > 24 * 365:
                raise ValueError("extend hours out of range")
            if status in ACTIVE_STATUSES:
                now = now_epoch()
                base = max(float(self.state.get("deadline_at") or now), now)
                self.state["deadline_at"] = base + hours * 3600.0
                self._state_event(
                    "deadline_extended",
                    {"hours": hours, "deadline_at": self.state["deadline_at"], "source": source},
                )
                self._log(f"DEADLINE extended +{hours}h -> {now_iso(self.state['deadline_at'])}")
            else:
                self._save("request_ignored", {"command": command, "status": status, "source": source})

        else:
            raise ValueError(f"unknown request command: {command}")

    def _state_event(self, event: str, data: dict):
        self.store.save(self.state, event=event, data=data)

    def _drain_requests(self) -> None:
        if not self.store.requests_dir.exists():
            return
        for path in sorted(self.store.requests_dir.iterdir()):
            if not path.is_file() or not path.name.endswith(".req"):
                continue
            try:
                req = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(req, dict):
                    raise ValueError("request is not an object")
                self._apply_request(req, source=path.name)
                status = "processed"
            except Exception as exc:
                self._log(f"bad request {path.name}: {exc}")
                self._state_event("request_bad", {"file": path.name, "error": str(exc)})
                status = "bad"
            dest = self.store.processed_dir / f"{path.name}.{status}"
            try:
                os.replace(path, dest)
            except OSError:
                try:
                    path.unlink()
                except OSError:
                    pass

    def _consume_stop_marker(self) -> None:
        marker = self.root / ".stop"
        if not marker.exists():
            return
        status = self.state.get("status")
        if status not in ACTIVE_STATUSES:
            return
        archived = self._archive_marker(marker, "stop")
        if archived is None:
            return
        self.state["pending_leg_end"] = True
        if not self.state.get("leg_end_reason"):
            self.state["leg_end_reason"] = ".stop"
        self._save("leg_end_requested", {"source": ".stop", "archived": str(archived.relative_to(self.root))})
        self._log("LEG END requested via .stop (handoff will be checked, not used as a stop gate)")

    def _poll_controls(self) -> None:
        self._drain_requests()
        status = self.state.get("status")

        if (self.root / ".halt").exists():
            if status not in ("STOPPED", "SUBMITTED") and not (
                status == "STOPPING" and self.state.get("stop_reason") == "human_halt"
            ):
                self._set_status(
                    "STOPPING",
                    event="stop_requested",
                    stop_reason="human_halt",
                    source=".halt",
                )
                self._log("STOP requested via .halt")

        status = self.state.get("status")
        if status in ACTIVE_STATUSES and (self.root / ".alldone").exists():
            self._set_status(
                "SUBMITTED",
                event="submitted",
                submitted_at=now_iso(),
                submitted_reason=".alldone",
                source=".alldone",
            )
            self._log("SUBMITTED via .alldone (independent acceptance still required)")

        self._consume_stop_marker()
        status = self.state.get("status")

        if self.signal_received is not None and status in ACTIVE_STATUSES:
            self._set_status(
                "STOPPING",
                event="stop_requested",
                stop_reason=f"signal_{self.signal_received}",
                source="signal",
            )
            self._log(f"STOP requested by signal {self.signal_received}")

        status = self.state.get("status")
        now = time.time()
        if status in ACTIVE_STATUSES and now >= float(self.state.get("deadline_at") or 0):
            self._set_status(
                "STOPPING",
                event="stop_requested",
                stop_reason="budget_exhausted",
                source="deadline",
            )
            self._log("STOP: total budget exhausted")

        status = self.state.get("status")
        if status in ACTIVE_STATUSES and now >= self._next_disk_check:
            interval = self._env_float("VMR_DISK_CHECK_INTERVAL", 5.0)
            self._next_disk_check = now + interval
            try:
                free = shutil.disk_usage(str(self.root)).free
            except OSError:
                free = None
            min_kb = self._env_float("VMR_DISK_MIN_KB", 10000000.0)
            if free is not None and free < min_kb * 1024:
                self._set_status(
                    "STOPPING",
                    event="stop_requested",
                    stop_reason="disk_guard",
                    source="disk",
                    free_kb=int(free / 1024),
                )
                self._log(f"STOP: disk guard (free={int(free / 1024)}KB < {int(min_kb)}KB)")

    def _sleep_interruptible(self, seconds: float) -> None:
        end = time.time() + max(0.0, float(seconds))
        while time.time() < end:
            self._poll_controls()
            if self.state.get("status") != "RUNNING":
                return
            time.sleep(min(0.2, max(0.01, end - time.time())))

    # ---------- turns ----------
    def _start_leg(self) -> None:
        self.state["leg"] = int(self.state.get("leg") or 0) + 1
        self.state["leg_started_at"] = now_epoch()
        self.state["session_id"] = None
        self.state["settle_done"] = False
        self.state["leg_settle_started"] = False
        self.state["leg_settle_done"] = False
        self.state["leg_end_reason"] = None
        self.state["pending_leg_end"] = False
        leg_max = self._env_float("VMR_LEG_MAX_SECONDS", 28800.0)
        self.state["leg_max_seconds"] = leg_max if leg_max > 0 else 0.0
        self.state["leg_ledger_before"] = count_ledger(self.root)
        self.state["leg_gaps_mtime"] = file_mtime(self.root / "GAPS.md")
        self._save("leg_start", {"leg": self.state["leg"], "leg_max_seconds": self.state["leg_max_seconds"]})
        self._log(f"--- LEG {self.state['leg']} 开始（新会话）---")

    def _latest_handoff(self):
        files = list(self.root.glob("HANDOFF-*.md"))
        if not files:
            return None, 0.0, 0
        latest = max(files, key=lambda p: file_mtime(p))
        try:
            size = latest.stat().st_size
        except OSError:
            size = 0
        return latest, file_mtime(latest), size

    def _auto_handoff_from_checkpoint(self, leg):
        """在 checkpoint 有效但 HANDOFF 缺失时，用 wb handoff render 生成兜底视图。"""
        tools_wb = self.root / "tools" / "wb.py"
        root_wb = self.root / "wb"
        if tools_wb.is_file():
            cmd = [sys.executable, str(tools_wb)]
        elif root_wb.is_file():
            cmd = [str(root_wb)]
        else:
            return None
        date = time.strftime("%Y-%m-%d", time.localtime())
        rel = f"HANDOFF-{date}-leg{leg}-auto.md"
        try:
            proc = subprocess.run(
                cmd + ["handoff", "render", "--out", rel, "--force"],
                cwd=str(self.root),
                capture_output=True,
                text=True,
                timeout=30,
            )
        except Exception as exc:
            self._log(f"auto HANDOFF render failed: {exc}")
            return None
        out = self.root / rel
        if proc.returncode != 0 or not out.is_file():
            err = (proc.stderr or proc.stdout or "").strip().replace("\n", " ")[:300]
            self._log(f"auto HANDOFF render failed rc={proc.returncode}: {err}")
            return None
        try:
            if out.stat().st_size < 200:
                return None
        except OSError:
            return None
        self._log(f"auto HANDOFF rendered from checkpoint: {rel}")
        return out

    def _handle_leg_end(self) -> None:
        if self.state.get("leg_started_at") is None:
            self.state["pending_leg_end"] = False
            self._state_event("leg_end_ignored", {"reason": "no active leg"})
            return
        now = now_epoch()
        leg_started = float(self.state.get("leg_started_at") or now)
        duration = now - leg_started
        reason = self.state.get("leg_end_reason") or "unknown"

        cp = read_checkpoint(self.root)
        cp_exists = bool(cp.get("exists"))
        cp_ok = bool(cp.get("ok"))
        cp_fresh = cp_exists and float(cp.get("mtime") or 0.0) >= leg_started - 2.0
        if cp_exists:
            try:
                self.state["last_checkpoint"] = cp["path"].relative_to(self.root).as_posix()
            except Exception:
                self.state["last_checkpoint"] = "state/checkpoint.json"
            self.state["last_checkpoint_at"] = cp.get("updated_at") or now_iso(cp.get("mtime"))
        self.state["checkpoint_missing"] = not cp_ok
        self.state["checkpoint_problems"] = list(cp.get("problems") or [])
        if cp_ok:
            self._log(f"checkpoint ok ({self.state.get('last_checkpoint')})")
        else:
            self._log(
                "WARN: structured checkpoint missing/incomplete: "
                + "; ".join(self.state["checkpoint_problems"][:4])
            )

        handoff, handoff_mtime, handoff_size = self._latest_handoff()
        handoff_ok = bool(handoff) and handoff_size >= 200 and handoff_mtime >= leg_started - 2.0
        auto_handoff = False
        if not handoff_ok and cp_ok and cp_fresh:
            generated = self._auto_handoff_from_checkpoint(self.state.get("leg"))
            if generated is not None:
                auto_handoff = True
                handoff, handoff_mtime, handoff_size = self._latest_handoff()
                handoff_ok = bool(handoff) and handoff_size >= 200 and handoff_mtime >= leg_started - 2.0
        self.state["handoff_auto"] = auto_handoff
        if handoff_ok:
            self.state["last_handoff"] = str(handoff.relative_to(self.root))
            self.state["last_handoff_at"] = now_iso(handoff_mtime)
            self.state["handoff_missing"] = False
            suffix = " (auto-rendered from checkpoint)" if auto_handoff else ""
            self._log(f"HANDOFF ok: {self.state['last_handoff']} ({handoff_size} bytes){suffix}")
        else:
            self.state["handoff_missing"] = True
            if handoff:
                self.state["last_handoff"] = str(handoff.relative_to(self.root))
                self.state["last_handoff_at"] = now_iso(handoff_mtime)
            self._log("WARN: HANDOFF missing, stale, or <200 bytes; leg end allowed (will be noted for next leg)")

        ledger_after = count_ledger(self.root)
        gaps_after = file_mtime(self.root / "GAPS.md")
        ledger_changed = ledger_after != self.state.get("leg_ledger_before")
        gaps_changed = gaps_after != self.state.get("leg_gaps_mtime")
        empty_window = self._env_float("VMR_EMPTY_LEG_SECONDS", 300.0)
        empty_limit = int(self._env_float("VMR_EMPTY_LEG_LIMIT", 3.0))
        empty_leg = (not ledger_changed) and (not gaps_changed) and duration < empty_window

        stop_now = False
        if empty_leg:
            self.state["empty_legs"] = int(self.state.get("empty_legs") or 0) + 1
            self._log(f"WARN: empty leg {self.state['empty_legs']}/{empty_limit}")
            if self.state["empty_legs"] >= empty_limit:
                self.state["status"] = "STOPPING"
                self.state["stop_reason"] = "empty_legs"
                stop_now = True
        else:
            self.state["empty_legs"] = 0

        data = {
            "leg": self.state.get("leg"),
            "reason": reason,
            "duration_s": round(duration, 1),
            "handoff": self.state.get("last_handoff"),
            "handoff_ok": handoff_ok,
            "handoff_missing": self.state.get("handoff_missing"),
            "handoff_auto": auto_handoff,
            "checkpoint_ok": cp_ok,
            "checkpoint_fresh": cp_fresh,
            "checkpoint_problems": self.state.get("checkpoint_problems"),
            "empty_leg": empty_leg,
            "empty_legs": self.state.get("empty_legs"),
            "stop": stop_now,
        }
        self.state["pending_leg_end"] = False
        self.state["leg_started_at"] = None
        self.state["leg_max_seconds"] = None
        self.state["leg_settle_started"] = False
        self.state["leg_settle_done"] = False
        self.state["leg_end_reason"] = None
        self.state["session_id"] = None
        self.state["settle_done"] = False
        self.state["waiting_since"] = None
        self._save("leg_end", data)
        if stop_now:
            self._log("STOP: too many consecutive empty legs")

    def _enter_waiting_api(self, kind: str, text: str) -> None:
        failures = int(self.state.get("api_failures") or 0) + 1
        base = self._env_float("VMR_API_BACKOFF_BASE", 60.0)
        max_backoff = self._env_float("VMR_API_MAX_BACKOFF", 900.0)
        delay = min(max_backoff, base * (2 ** min(failures - 1, 8)))
        reset_ts = parse_reset_epoch(text)
        if reset_ts is not None:
            delay = max(delay, min(24 * 3600, reset_ts - time.time() + 300.0))
        until = time.time() + delay
        message = self._redact(text[-2000:].strip())
        self.state["status"] = "WAITING_API"
        self.state["api_failures"] = failures
        self.state["waiting_reason"] = kind
        self.state["waiting_until"] = until
        if not self.state.get("waiting_since"):
            self.state["waiting_since"] = time.time()
        self.state["last_error"] = message
        self._save(
            "waiting_api",
            {
                "reason": kind,
                "failures": failures,
                "retry_at": now_iso(until),
                "delay_s": round(delay, 1),
                "waiting_since": now_iso(self.state["waiting_since"]),
                "error": message[:1000],
            },
        )
        self._log(f"WAITING_API reason={kind} failures={failures} retry_at={now_iso(until)}")

    def _run_turn(self, kind: str) -> None:
        if self.state.get("status") != "RUNNING":
            return
        if self._check_trust_periodically(force=True):
            return
        if self.state.get("status") != "RUNNING":
            return

        prompt = self._build_prompt(kind)
        resume_sid = self.state.get("session_id") if kind != "boot" else None
        turn_timeout = self._env_float("TURN_TIMEOUT", 5400.0)
        if kind == "settle":
            remaining = float(self.state.get("deadline_at") or now_epoch()) - time.time()
            turn_timeout = max(5.0, min(turn_timeout, remaining))
            if self.state.get("leg_settle_started"):
                leg_settle_timeout = self._env_float("VMR_LEG_SETTLE_TIMEOUT", 600.0)
                turn_timeout = max(5.0, min(turn_timeout, leg_settle_timeout))

        try:
            proc, info, out_path, err_path = self._spawn_child(kind, prompt, resume_sid)
        except Exception as exc:
            self._log(f"spawn failed: {exc}")
            self.state["consecutive_failures"] = int(self.state.get("consecutive_failures") or 0) + 1
            self.state["last_error"] = self._redact(str(exc))
            self._save("spawn_failed", {"kind": kind, "error": self.state["last_error"]})
            if self.state["consecutive_failures"] >= int(self._env_float("VMR_MAX_CONSECUTIVE_FAILURES", 20.0)):
                self._set_status("STOPPING", event="stop_requested", stop_reason="repeated_failures")
            return

        start = time.time()
        terminated = False
        timed_out = False
        grace = self._env_float("VMR_TERMINATE_GRACE", 20.0)
        poll_interval = self._env_float("VMR_POLL_INTERVAL", 0.5)

        while True:
            rc = proc.poll()
            if rc is not None:
                break
            self._poll_controls()
            self._check_trust_periodically()
            status = self.state.get("status")
            if status in ("PAUSED", "STOPPING", "STOPPED"):
                self._log(f"terminating child pid={info['pid']} for status={status}")
                self._terminate_child(proc, info, grace)
                terminated = True
                rc = proc.poll()
                break
            elapsed = time.time() - start
            if elapsed >= turn_timeout:
                self._log(f"TURN TIMEOUT after {round(elapsed, 1)}s; terminating pid={info['pid']}")
                self._terminate_child(proc, info, grace)
                timed_out = True
                rc = proc.poll()
                break
            time.sleep(max(0.01, poll_interval))

        elapsed = time.time() - start
        if proc.poll() is None:
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
        rc = proc.returncode if proc.returncode is not None else rc

        try:
            out_text = out_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            out_text = ""
        try:
            err_text = err_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            err_text = ""

        parsed = parse_json_output(out_text)
        if not terminated and not timed_out and isinstance(parsed.get("session_id"), str):
            if parsed["session_id"]:
                self.state["session_id"] = parsed["session_id"]

        self.child_proc = None
        self.child_info = None
        self.state["child"] = None
        self.state["active_run_seconds"] = round(
            float(self.state.get("active_run_seconds") or 0.0) + elapsed, 3
        )
        self._save(
            "child_exit",
            {
                "pid": info.get("pid"),
                "rc": rc,
                "kind": kind,
                "elapsed_s": round(elapsed, 3),
                "terminated": terminated,
                "timed_out": timed_out,
                "session_id": self.state.get("session_id"),
            },
        )

        status = self.state.get("status")
        if terminated or status in ("PAUSED", "STOPPING", "STOPPED", "SUBMITTED"):
            self._log(f"turn ended (status={status}, rc={rc}, elapsed={round(elapsed, 1)}s)")
            return

        if timed_out:
            if kind == "settle" and self.state.get("leg_settle_started"):
                self.state["leg_settle_done"] = True
                self._save("leg_settle_timeout", {"leg": self.state.get("leg")})
            self._log("turn timeout recorded; will resume same session" if self.state.get("session_id") else "turn timeout recorded; boot will retry")
            return

        is_error = rc != 0 or bool(parsed.get("is_error"))
        if is_error:
            api_kind = classify_api_error(rc, parsed, err_text)
            if api_kind:
                text = str(parsed.get("result") or "") + "\n" + str(parsed.get("error") or "") + "\n" + err_text
                self._enter_waiting_api(api_kind, text)
                return
            text = str(parsed.get("result") or "") + "\n" + err_text
            failures = int(self.state.get("consecutive_failures") or 0) + 1
            self.state["consecutive_failures"] = failures
            self.state["last_error"] = self._redact(text[-2000:].strip())
            self._save("turn_failed", {"rc": rc, "kind": kind, "failures": failures})
            self._log(f"turn failed rc={rc} failures={failures}")
            if failures >= int(self._env_float("VMR_MAX_CONSECUTIVE_FAILURES", 20.0)):
                self._set_status("STOPPING", event="stop_requested", stop_reason="repeated_failures")
                return
            backoff = min(120.0, 15.0 * failures)
            self._sleep_interruptible(backoff)
            return

        self.state["consecutive_failures"] = 0
        self.state["waiting_since"] = None
        if kind == "settle":
            self.state["settle_done"] = True
            if self.state.get("leg_settle_started"):
                self.state["leg_settle_done"] = True
        result_text = parsed.get("result")
        if isinstance(result_text, str) and result_text:
            self._log("result: " + result_text[-1500:])
        self._save("turn_end", {"rc": rc, "kind": kind, "session_id": self.state.get("session_id")})

    def _finalize_stop(self) -> None:
        reason = self.state.get("stop_reason") or "unknown"
        self.state["status"] = "STOPPED"
        self.state["stop_reason"] = reason
        self.state["child"] = None
        self._save("stopped", {"reason": reason})
        self._log(f"=== STOPPED ({reason}) ===")

    # ---------- main ----------
    def _install_signals(self) -> None:
        def handler(signum, _frame):
            self.signal_received = signum

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, handler)
            except Exception:
                pass

    def _main_loop(self) -> None:
        while True:
            self._poll_controls()
            self._check_trust_periodically()
            status = self.state.get("status")

            if status in TERMINAL_STATUSES:
                break
            if status == "STOPPING":
                self._finalize_stop()
                break
            if status == "PAUSED":
                time.sleep(0.2)
                continue
            if status == "WAITING_API":
                until = float(self.state.get("waiting_until") or 0)
                now = time.time()
                if now >= until:
                    waiting_since = float(self.state.get("waiting_since") or now)
                    waited = max(0.0, now - waiting_since)
                    leg_started = self.state.get("leg_started_at")
                    leg_elapsed = max(0.0, now - float(leg_started)) if leg_started else 0.0
                    leg_max = float(self.state.get("leg_max_seconds") or 0)
                    wait_new_leg = self._env_float("VMR_API_WAIT_NEW_LEG_SECONDS", 1800.0)
                    wait_trigger = wait_new_leg > 0 and waited >= wait_new_leg
                    leg_trigger = leg_max > 0 and leg_started is not None and leg_elapsed >= leg_max
                    if leg_started is not None and (wait_trigger or leg_trigger):
                        reason = "api_wait_leg_max" if leg_trigger else "api_wait"
                        self.state["leg_end_reason"] = reason
                        self.state["pending_leg_end"] = True
                        self._set_status(
                            "RUNNING",
                            event="api_wait_new_leg",
                            waiting_reason=None,
                            waiting_until=None,
                            waiting_since=None,
                            source=reason,
                            waited_s=round(waited, 1),
                        )
                        self._log(
                            f"API wait {round(waited, 1)}s ({reason}); ending leg and starting fresh session"
                        )
                    else:
                        self._set_status(
                            "RUNNING",
                            event="api_wait_done",
                            waiting_reason=None,
                            waiting_until=None,
                        )
                        self._log("API wait complete; resuming")
                else:
                    time.sleep(min(0.2, max(0.01, until - now)))
                continue
            if status != "RUNNING":
                self._log(f"unexpected status={status}; waiting")
                time.sleep(0.2)
                continue

            if self.state.get("pending_leg_end"):
                self._handle_leg_end()
                continue

            if self.state.get("leg_started_at") is None:
                self._start_leg()
                continue

            leg_started = float(self.state.get("leg_started_at"))
            leg_max = float(self.state.get("leg_max_seconds") or 0)
            leg_elapsed = time.time() - leg_started
            if leg_max > 0 and leg_elapsed >= leg_max:
                if self.state.get("leg_settle_done"):
                    self.state["leg_end_reason"] = "leg_max"
                    self.state["pending_leg_end"] = True
                    self._save(
                        "leg_end_due",
                        {
                            "leg": self.state.get("leg"),
                            "reason": "leg_max",
                            "elapsed_s": round(leg_elapsed, 1),
                            "leg_max_seconds": leg_max,
                        },
                    )
                    continue
                if not self.state.get("leg_settle_started"):
                    self.state["leg_settle_started"] = True
                    self._save(
                        "leg_settle_start",
                        {
                            "leg": self.state.get("leg"),
                            "elapsed_s": round(leg_elapsed, 1),
                            "leg_max_seconds": leg_max,
                        },
                    )
                    self._log(
                        f"LEG MAX reached ({round(leg_elapsed, 1)}s >= {leg_max}s); running settle turn"
                    )
                self._run_turn("settle")
                continue

            if self.state.get("session_id") is None:
                kind = "boot"
            else:
                remaining = float(self.state.get("deadline_at") or 0) - time.time()
                settle_seconds = self._env_float("VMR_SETTLE_SECONDS", 300.0)
                if remaining <= settle_seconds and not self.state.get("settle_done"):
                    kind = "settle"
                else:
                    kind = "continue"
            self._run_turn(kind)

    def run(self) -> int:
        self.lock.acquire()
        exit_code = 0
        try:
            self._log(f"=== supervisor start pid={os.getpid()} budget={self.budget_hours}h ===")
            self.state = self._prepare_state()
            self.state["log_file"] = str(self.log_path.relative_to(self.root))
            self.state["supervisor_pid"] = os.getpid()
            self._save("supervisor_start", {"pid": os.getpid(), "status": self.state.get("status")})
            self._log(f"state status={self.state.get('status')} leg={self.state.get('leg')} session={self.state.get('session_id')}")

            if self.state.get("status") in TERMINAL_STATUSES:
                self._log(f"terminal state {self.state.get('status')} ({self.state.get('stop_reason') or self.state.get('submitted_reason') or '-'}); exiting")
                return exit_code

            self._install_signals()
            self._main_loop()
            return exit_code
        except SupervisorError as exc:
            self._log(f"FATAL: {exc}")
            return 2
        except Exception as exc:
            self._log(f"FATAL unexpected: {type(exc).__name__}: {exc}")
            if self.child_proc is not None and self.child_info is not None:
                try:
                    self._terminate_child(self.child_proc, self.child_info, 5.0)
                except Exception:
                    pass
            return 3
        finally:
            try:
                if self.state is not None:
                    self.state["supervisor_pid"] = None
                    self._save("supervisor_exit", {"pid": os.getpid()})
            except Exception:
                pass
            self.lock.release()


# ---------- ctl ----------
def ctl_status(root: Path, as_json: bool = False) -> int:
    store = Store(root)
    state = store.load_state()
    if state is None:
        if as_json:
            print(json.dumps({"status": None, "supervisor_alive": False}, ensure_ascii=False))
        else:
            print("status: 尚未初始化（runs/supervisor/state.json 不存在）")
        return 0
    pid = state.get("supervisor_pid")
    alive = pid_alive(int(pid)) if isinstance(pid, int) else False
    if as_json:
        out = dict(state)
        out["supervisor_alive"] = alive
        print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    remaining = max(0, int(float(state.get("deadline_at") or 0) - time.time()))
    child = state.get("child") or {}
    print(f"status: {state.get('status')}")
    print(f"supervisor: pid={pid if pid else '-'} alive={alive}")
    print(f"stop_reason: {state.get('stop_reason') or '-'}")
    print(f"paused_reason: {state.get('paused_reason') or '-'}")
    print(f"waiting_reason: {state.get('waiting_reason') or '-'} until={now_iso(state.get('waiting_until')) if state.get('waiting_until') else '-'}")
    print(f"budget_hours: {state.get('budget_hours')} deadline={now_iso(state.get('deadline_at'))} remaining={remaining // 60}min")
    print(f"leg: {state.get('leg')} session={state.get('session_id') or '-'}")
    print(f"child: pid={child.get('pid') or '-'} kind={child.get('kind') or '-'} leg={child.get('leg') or '-'}")
    print(f"last_handoff: {state.get('last_handoff') or '-'} handoff_missing={state.get('handoff_missing')}")
    print(f"active_run_seconds: {state.get('active_run_seconds')}")
    print(f"trust_initialized: {state.get('trust_initialized')} files={len(state.get('trust_files') or [])}")
    if state.get("submitted_at"):
        print(f"submitted_at: {state.get('submitted_at')} reason={state.get('submitted_reason') or '-'}")
    if state.get("last_error"):
        print(f"last_error: {str(state.get('last_error')).splitlines()[0][:200]}")
    return 0


def ctl_request(root: Path, command: str, **fields) -> int:
    store = Store(root)
    store.ensure_dirs()
    payload = {"command": command, "ts": now_iso(), "pid": os.getpid()}
    payload.update(fields)
    name = f"{int(time.time() * 1000):013d}-{os.getpid()}-{command}.req"
    target = store.requests_dir / name
    tmp = store.requests_dir / f".{name}.tmp"
    atomic_write_json(tmp, payload)
    os.replace(tmp, target)
    state = store.load_state()
    st = state.get("status") if state else "uninitialized"
    print(f"queued {command} request ({name}); current status={st}")
    return 0


def ctl_trust_reset(root: Path) -> int:
    store = Store(root)
    store.ensure_dirs()
    lock = SupervisorLock(store.lock_path)
    try:
        lock.acquire()
    except LockError as exc:
        print(f"REFUSED: supervisor 正在运行；先停止再重置信任根（{exc}）", file=sys.stderr)
        return 1
    try:
        hashes = compute_trust(root)
        atomic_write_json(
            store.trust_path,
            {
                "created_at": now_iso(),
                "updated_at": now_iso(),
                "files": hashes,
                "reset_by": "operator",
            },
        )
        state = store.load_state()
        if state is not None:
            state["trust_initialized"] = True
            state["trust_files"] = sorted(hashes.keys())
            if state.get("stop_reason") == "trust_violation":
                state["status"] = "STOPPED"
                state["stop_reason"] = "trust_reset"
                state["trust_changed"] = []
                state["last_error"] = None
            store.save(state, event="trust_reset", data={"files": sorted(hashes.keys())})
        print(f"trust manifest reset: {len(hashes)} files -> {store.trust_path}")
        for rel, digest in sorted(hashes.items()):
            print(f"  {rel}: {'missing' if digest is None else digest[:12]}")
        return 0
    finally:
        lock.release()


def ctl_journal(root: Path, count: int = 20) -> int:
    path = Store(root).journal_path
    if not path.exists():
        print("no journal")
        return 0
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in lines[-count:]:
        try:
            rec = json.loads(line)
            data = json.dumps(rec.get("data") or {}, ensure_ascii=False)
            print(f"{rec.get('ts')} #{rec.get('seq')} {rec.get('event')} {data[:300]}")
        except Exception:
            print(line[:300])
    return 0


def ctl_command(root: Path, args) -> int:
    if not args or args[0] in ("-h", "--help", "help"):
        print(
            "用法: scripts/ctl.sh status|pause|resume|retry|stop|submit|extend <hours>|trust-reset|journal [N]\n"
            "  status [--json]       读取持久状态（不修改）\n"
            "  pause [reason]        请求暂停（持久化后终止当前回合）\n"
            "  resume                从 PAUSED/WAITING_API 恢复\n"
            "  retry                 立即重试 WAITING_API\n"
            "  stop [reason]         请求停止（持久状态 STOPPING -> STOPPED）\n"
            "  submit [reason]       提交待独立验收（SUBMITTED）\n"
            "  extend <hours>        延长总预算（由 supervisor 原子更新 deadline）\n"
            "  trust-reset           人工重置受保护文件哈希（仅 supervisor 未运行时）\n"
            "  journal [N]           查看最近 N 条 supervisor 事件"
        )
        return 0
    cmd = args[0]
    if cmd == "status":
        return ctl_status(root, as_json="--json" in args[1:])
    if cmd == "pause":
        reason = " ".join(args[1:]).strip() or "operator_pause"
        return ctl_request(root, "pause", reason=reason)
    if cmd == "resume":
        return ctl_request(root, "resume")
    if cmd == "retry":
        return ctl_request(root, "retry")
    if cmd == "stop":
        reason = " ".join(args[1:]).strip() or "operator_stop"
        return ctl_request(root, "stop", reason=reason)
    if cmd == "submit":
        reason = " ".join(args[1:]).strip() or "operator_submit"
        return ctl_request(root, "submit", reason=reason)
    if cmd == "extend":
        if len(args) < 2:
            print("用法: scripts/ctl.sh extend <hours>", file=sys.stderr)
            return 2
        try:
            hours = float(args[1])
        except ValueError:
            print("hours 必须是数字", file=sys.stderr)
            return 2
        if hours <= 0:
            print("hours 必须 > 0", file=sys.stderr)
            return 2
        return ctl_request(root, "extend", hours=hours)
    if cmd == "trust-reset":
        return ctl_trust_reset(root)
    if cmd == "journal":
        try:
            n = int(args[1]) if len(args) > 1 else 20
        except ValueError:
            n = 20
        return ctl_journal(root, max(1, n))
    print(f"unknown ctl command: {cmd}", file=sys.stderr)
    return 2


def run_command(root: Path, args) -> int:
    if args and args[0] in ("-h", "--help"):
        print("用法: ./run.sh [总预算小时数，默认 12] [额外传给 claude 的参数...]")
        return 0
    budget = 12.0
    extra = []
    if args:
        try:
            budget = float(args[0])
            extra = list(args[1:])
        except ValueError:
            extra = list(args)
    if budget <= 0 or budget > 24 * 365:
        print("FATAL: 预算小时数必须在 (0, 8760] 内", file=sys.stderr)
        return 2
    try:
        supervisor = Supervisor(root, budget, extra)
    except SupervisorError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return supervisor.run()


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(__file__).resolve().parent.parent
    if not argv or argv[0] in ("-h", "--help"):
        print(
            "supervisor.py — V2 单写者长跑控制面\n"
            "  run [hours] [extra...]    启动 supervisor\n"
            "  ctl <cmd>                 发送控制请求/查看状态"
        )
        return 0
    mode = argv[0]
    if mode == "run":
        return run_command(root, argv[1:])
    if mode == "ctl":
        return ctl_command(root, argv[1:])
    print(f"unknown mode: {mode}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
