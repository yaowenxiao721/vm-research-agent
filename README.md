# research-agent V2 — 长跑无人值守研究 Agent 框架

哲学：**不限制 Claude，武装 Claude。** 没有 V1 式控制器/门禁/强制交接；Claude Code 原生全工具自主研究，外部只提供三样东西：长跑运行器、实验环境命令面、外置知识库。

## 快速上手（新任务 clone 后）

```bash
git clone <this-repo> my-task && cd my-task

# 1) 配置模型 API（两个文件；都已 gitignore）
cp .claude/settings.example.json .claude/settings.json   # 填 BASE_URL / AUTH_TOKEN / MODEL
cp lab/api.env.example lab/api.env                       # 填 ANTHROPIC_* 环境变量
cp lab/secrets.env.example lab/secrets.env               # 填实验室凭据（用 lab/vmlab 时）

# 2) 填任务合同与初始状态
$EDITOR TASK.md GAPS.md CHAIN.md primitives/INDEX.md      # 写入本次任务目标/缺口/接口

# 3) 自检
lab/vmlab doctor

# 4) 启动长跑（参数 = 所有程合计的总墙钟预算小时数）
./run.sh 12
./status.sh            # 一屏看进度（里程碑/账本/缺口图/打回统计）
watch -c ./status.sh   # 持续监视
```

人工急停：`touch .halt`（当前程收尾后停）；立即截断当前回合：`pkill -INT -f "permission-prompts none"`。
停止语义：`.stop` = Agent 本程里程碑完成（**续开下一程**）；`.alldone` = `TASK.md` 目标全部达成并通过验收，整体收工；`.halt` = 人工急停。

## 查看进度的四个层次

| 想知道什么 | 看哪里 |
|---|---|
| 现在跑到哪了、最近结论 | `./status.sh`（聚合快照）或 `tail -f ledger.jsonl`（事件流） |
| 当前主攻哪条链、最弱环 | `CHAIN.md` |
| 当前缺口与优先级 | `GAPS.md`（方向盘，Agent 维护） |
| 阶段性总结 | `HANDOFF-*.md`（每完成一个阶段一份） |
| 运行器层（会话/续跑/是否被打回） | `runs/runner-*.log` + `.claude/state/stop-guard.log` |

## 三层防线（让 Agent 长跑不停不问）

| 层 | 机制 | 文件 |
|---|---|---|
| ① 问不出 | bypassPermissions + `--permission-prompts none`（AskUserQuestion 被移除） | `run.sh`、`.claude/settings.json` |
| ② 停不掉 | Stop 钩子检查 `.stop` 里程碑与 HANDOFF 内容，未完成打回同一回合（6 次防死循环上限） | `.claude/hooks/stop-guard.sh` |
| ③ 死了续 | 进程退出/崩溃/单回合超时 → `--resume` 同一会话 + 反放弃续跑提示 | `run.sh` |

会话切换只发生在里程碑（Agent 写 `HANDOFF-*.md` 后 `touch .stop`）。上下文、自动压缩、API 看门狗（`scripts/quota-watch.sh`）与预算延长（`scripts/extend-watch.sh`）保障长跑。

## 文件地图

| 路径 | 用途 |
|---|---|
| `CLAUDE.md` | 作战手册（纪律/主循环/脱困阶梯/红线），每会话自动加载 |
| `TASK.md` | 冻结合同（目标/授权/验收判据/凭据策略），只能人工改——**clone 后先填它** |
| `GAPS.md` | 攻击缺口图 = 研究方向（找原语→构链→打不通→记缺口→循环） |
| `CHAIN.md` | 链台账（主链、最弱环、每程补哪一环） |
| `primitives/` | 原语库，一原语一文件 + `INDEX.md` |
| `ledger.jsonl` | 追加式研究账本（事件流）；用 `scripts/log.sh` 追加 |
| `evidence/blobs/` | 内容寻址原始证据（sha256） |
| `HANDOFF-*.md` | 阶段里程碑交接（会话切换点） |
| `runs/` | 实验工作区（运行时产物） |
| `lab/` | `vmlab` 实验命令面 + 凭据模板（实际凭据 gitignored） |
| `acceptance/` | 独立验收协议与 marker 检查器 |
| `prompts/` | 运行器注入的首发/续跑/冒烟提示词 |
| `scripts/` | 运行器辅助：log / quota-watch / extend-watch / stats |
| `TOOLS.md` | 本机已装分析工具清单 |
| `status.sh` | 进度聚合快照 |

## 停止 / 转向

**时间语义**：`./run.sh 5` 的参数是**所有程加起来的总墙钟预算**；单对话无时间预算——只在写 `HANDOFF-*.md` + `touch .stop`（里程碑）后结束，运行器立即开下一程新会话接力。

| 目的 | 命令 |
|---|---|
| 改研究方向 | 直接编辑 `GAPS.md`/`CHAIN.md`（调整优先级/加注释）——每次续跑提示都强制重读它们 |
| 人工急停（整个长跑） | `touch .halt`；或 `pkill -INT -f "permission-prompts none"` 立即截断当前回合 |
| 确认还活着 | `pgrep -af "bash ./run.sh"` |
| 自动保护 | 磁盘 <10G 自停；连续 3 个零变化空转程自停（防死循环烧 token）；API 额度耗尽由 `scripts/quota-watch.sh` 处理 |

## 冒烟测试

```bash
PROMPT_DIR=prompts ./run.sh 0.2    # 用 smoke 提示词跑 ~12 分钟小循环
cat runs/runner-*.log              # 观察 BLOCK# 打回记录与续跑
cat .claude/state/stop-guard.log
```

## 凭据与安全

- 以下文件已 gitignore，**不要提交**：`lab/api.env`、`lab/secrets.env`、`.claude/settings.json`、`runs/`、`evidence/blobs/`、`.claude/state/`、`.stop/.alldone/.halt/.deadline`。
- 凭据只放本地文件；模板见 `lab/*.env.example` 与 `.claude/settings.example.json`。
