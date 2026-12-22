# V3 大重构方案：武装 Agent 的研究工作台（v4）

> 日期：2026-12-22　·　基线：`vm-research-agent@794c69b`　·　状态：设计稿，尚未实施
> 历史文件保留：`V3-OPTIMIZATION-PLAN.md`（v2 初稿）、`V3-OPTIMIZATION-PLAN-1.md`（安全与独立验收评审）、`V3-OPTIMIZATION-PLAN-2.md`（工作台 + 固定安全边界）。本文件是**大重构的总方案**，整合三者，冲突时以本文件为准。

**核心定位：V3 不是给 Claude 加一套规则，而是给 Claude 一套外挂研究装备。**

- V2 证明了“跑得住”：冻结合同、文件即事实、多程接力、独立 Host 验收。
- ARTEX 证明了“记得住、压得下、查得快”：双图记忆、冷节点摘要、结构化写回、证据绑定、故障降级。
- V3 把两者合成一个**轻量、文件原生、按需调用的研究工作台**，让 Claude Code 能看得更全、记得更久、复用更多、走得更深。
- 唯一“固定”的是实验与验收的安全边界（冻结合同、授权范围、停止权、宿主保护、独立验收、凭据与数据保护）；除此之外，工作台只提供信息、记录和便利，不设阻塞式门禁，不替 Agent 决定研究方法。

---

## 0. 为什么重构、重构什么

### 0.1 V2 值得延续的

1. **`TASK.md` 冻结合同**：目标、授权范围、验收判据、恢复程序只能人工修改；研究面按威胁模型取全集，不做白名单收窄。
2. **独立 Host 验收 + 反自证**：marker 精确包含本次 `RUN_ID:NONCE:BUNDLE_DIGEST`；目标自身输出/崩溃/退出码不算成功；≥3 次、自包含、pristine 恢复；`strict` / `lab-assisted` 分层。
3. **写穿纪律**：文件是事实、上下文只是缓存；ledger 用系统真实时间；证据内容寻址；预注册判据（静态依据 + 预期可观测量）；归因优先于堆 payload。
4. **多程接力**：阶段结束写 HANDOFF 并交班，下一程全新上下文从外部状态恢复；单对话没有时间预算。
5. **帮助而非限制**：无人值守、Agent 自主决定研究方向与验收设计；通用漏洞挖掘+利用，不绑定具体漏洞类型；fuzz 非必要不用；复现入口简单统一。
6. **实验安全红线**：只动授权主机；凭据不入 git；Host/VMX 异常立即停试并恢复；宿主私有信息不入交付物；长实验后台跑；不在实例运行中改脚本。

### 0.2 V3 要重构掉的

- 多个独立脚本各自改状态标志（`run.sh` / `quota-watch.sh` / `extend-watch.sh` / `stop-guard.sh` 竞态，`relaunch()` 会清 `.halt`/`.alldone`，`stop-guard.sh` 不认 `.halt`）。
- Markdown 自由笔记无法被查询和复用；大量重复劳动靠模型记忆。
- 重型 CLAUDE.md 规则靠自律执行；时间戳、哈希、索引、状态一致性没有统一工具保障。
- 长实验、大输出、子问题全部挤在主上下文；没有子上下文简报、没有按需检索。
- 旧的离线冒烟命令会误用正式提示词与真实配置。
- 运行状态与验收结果混在一起（`.alldone`/退出被当成“成功”）。

### 0.3 ARTEX 值得借鉴的（只借机制，不借平台形态）

| ARTEX 机制 | V3 落地 | 目的 |
|---|---|---|
| 资产图 + 探索图（节点/边/锚点/覆盖度） | `SURFACES` + `EXPLORATION` 双图 | 看全攻击面、记住做过什么、保留血缘 |
| 冷节点摘要（cold-digest，可展开回溯） | `compact` → `DIGESTS`，摘要不删原文 | 长线不膨胀，旧线索可查 |
| 每次唤醒新会话 + DB 图续跑 + 共享 todo | `brief` / `exp-brief` / 持久待办 | 干净上下文满血恢复 |
| 结构化写回工具（`record_fact`/`add_intent` 等） | `wb graph/surface/primitive/log` | 模型少手拼格式，数据可查询 |
| 证据绑定与过程检索（blob + trace 检索） | `blob` + `evidence/INDEX` + `find` | 结论可追溯、避免重复劳动 |
| 静态 system + 动态态势分离、不可删原则尾巴 | 精简 `CLAUDE.md` + 简报注入 + 固定原则段 | 提示缓存友好，关键约束不被压缩掉 |
| 显式任务生命周期、故障降级与恢复 | 单一 supervisor 状态机 | 暂停/停止/恢复可确认、不误报 |
| 目标拆解与约束提取 | 启动时把 TASK 转为子目标/约束摘要 | 每程不必重读长合同 |
| 覆盖度与未测试面提示 | `surfaces stats` | 提醒遗漏，不强制逐项登记 |

**不借鉴**：PostgreSQL/Web/常驻服务/多 worker 平台、可编辑合同、RoE 软范围、Agent 自证 findings、MITM 代理/OAST/扫描器导入、后台常驻自动 LLM 压缩。V3 保持纯文件 + 单机轻量助手。

---

## 1. 设计原则

1. **武装优先（Assist first）**：所有工作台命令默认只记录、渲染、查询、提示；缺字段只提醒不拒绝写回；不因 Agent 不用某助手、不写某格式而阻止研究或停止。
2. **安全边界固定**：冻结契约、人工/保护性停止、授权范围、宿主保护、独立验收、凭据与数据保护始终生效；即使工作台文件损坏或助手缺失，停止也立即可用。
3. **外部状态是真值**：上下文只是缓存；知识、证据、血缘、计划都落在可读可查的文件中；视图由单一数据源生成，不制造第二份真相。
4. **轻量通用**：Python 3 标准库 + bash；数据为 JSON/JSONL/Markdown；无数据库、无常驻业务服务、无外部依赖；脚本幂等、可单独运行；不内置特定漏洞类型规则。
5. **一项工具一个能力**：每类助手解决一个具体瓶颈（看全、记住、找回、省上下文、顺手实验）；Agent 自选使用方式和深度。
6. **渐进可读**：不要求一次性填满 schema；可以从一条 `wb log` 或一个 `SURFACES` 条目开始；旧笔记和旧交接保持可读。
7. **对 Agent 友好**：统一 CLI、稳定 ID、机器可读输出（`--json`）、错误信息可执行、所有写入带真实时间与来源；Agent 不必记脚本细节。
8. **fuzz 非必要不用**：默认不集成、不主动启动；确有具体需要时由 Agent 自选外部工具并用 `job` 托管。

---

## 2. 总体架构

```
┌──────────────────────────────────────────────────────────────┐
│ 合同与验收层（固定）                                          │
│   TASK.md（冻结）   acceptance/（独立观测 check.sh + 协议）     │
├──────────────────────────────────────────────────────────────┤
│ 运行控制层（单一 supervisor，固定安全边界）                    │
│   runtime/supervisor.py：生命周期状态机、停止优先、进程树、     │
│   额度/API 看护、多程接力、提交记录、三轴状态展示                │
├──────────────────────────────────────────────────────────────┤
│ 研究工作台层（武装 Agent，可选用）                              │
│   wb CLI（Python 3 标准库，统一入口）：                        │
│     surfaces / graph / primitive / log / blob / evidence      │
│     brief / exp-brief / find / compact / observe / job        │
│     lab-lock / toolbox / wrapup-check / status                │
├──────────────────────────────────────────────────────────────┤
│ 知识基座（纯文件，Agent 可写）                                 │
│   state/：surfaces.json, exploration.jsonl, digests.jsonl,    │
│           views（SURFACES.md / EXPLORATION.md / DIGESTS.md）   │
│   primitives/：P-*.md + INDEX.md                              │
│   ledger.jsonl   evidence/blobs/<sha256> + INDEX.jsonl        │
│   GAPS.md  CHAIN.md  HANDOFF-*.md  runs/  jobs/               │
├──────────────────────────────────────────────────────────────┤
│ 实验环境接口                                                   │
│   lab/vmlab（保留并扩展）  TOOLS.md + toolbox                  │
└──────────────────────────────────────────────────────────────┘
```

### 2.1 为什么把脚本收束成 `wb` 单一入口

V2 的助手将是多个零散 shell 脚本；V3 用 **一个 Python 3 标准库 CLI `wb`** 统一实现（可通过薄包装 `scripts/log.sh` 等保持兼容）：

- 统一 ID 生成、时间戳、sha256、JSONL 原子追加、文件锁；
- 统一 schema 校验与宽松提示（只告警不拒绝）；
- 统一视图渲染与 `--json` 查询；
- 一处修复、一处置测试，Agent 只需学一套命令。

运行器侧同样收束为**一个 supervisor 进程**，取代多个互相竞争的后台脚本。

### 2.2 目录结构（建议）

```
TASK.md                     冻结合同（人工维护）
CLAUDE.md                   精简作战手册（稳定原则）
prompts/                    固定启动/续跑提示（简洁）
run.sh                      薄入口：启动 supervisor
runtime/supervisor.py       生命周期状态机、停止优先、额度看护、多程接力
runtime/journal.jsonl       运行控制事件（运行事实，不用于验收）
wb / tools/wb.py            工作台统一 CLI（Python 3 标准库）
wb_lib/                     各子命令实现与 schema
scripts/log.sh              兼容旧入口 → 调用 wb log
acceptance/check.sh         独立 Host 标记检查（保留）
acceptance/ACCEPTANCE.md    验收协议（保留）
lab/vmlab                   实验环境命令面
state/                      工作台状态（默认 gitignore）
evidence/                   证据 blob 与索引（默认 gitignore）
primitives/  GAPS.md  CHAIN.md  HANDOFF-*.md  ledger.jsonl
runs/  jobs/                运行与后台任务产物（默认 gitignore）
tests/offline/              隔离离线测试（不调用正式 run.sh）
```

---

## 3. 数据模型（纯文件，可查询，可回溯）

所有文件都是追加优先或原子替换，视图由工具生成；默认不含敏感原文。状态文件按 plan-2 §4.3 默认排除出 Git 与打包范围。

### 3.1 `state/surfaces.json` — 攻击面图

```jsonc
{
  "schema_version": 1,
  "task_ref": "TASK.md@<sha256>",
  "note": "研究面 = 威胁模型下可触达接口的全集；本表是提醒与索引，不是白名单",
  "surfaces": [
    {
      "id": "S-001",
      "name": "某个入口/接口",
      "category": "Agent 按威胁模型自定",
      "entry": "入口描述 / 函数 / 地址",
      "static_refs": ["binary@0x1234: ...", "src/file.c:120"],
      "state": "untested|recon|probing|has-primitive|blocked|exhausted",
      "primitives": ["P-007"],
      "exp_ids": ["E-0007"],
      "negatives": ["一句话负结论（含实验号）"],
      "next_hypothesis": "下一步想验证什么",
      "updated": "2026-12-22T15:10:00+08:00"
    }
  ]
}
```

命令：`wb surface add|list|update|render|stats [--json]`。
`stats` 输出各类别覆盖度与“还没碰过的高价值接口”；类别骨架可从 TASK 威胁模型生成建议，明确标注“建议不是白名单”。

### 3.2 `state/exploration.jsonl` — 探索图（追加写）

节点类型（可扩展，不强制用全）：

| kind | 含义 | 常用字段 |
|---|---|---|
| `goal` | 可验证子目标 | `text`, `status(open/met/abandoned)`, `from_task` |
| `intent` | 一次尝试/实验假设 | `hypothesis`, `surface`, `static_basis[]`, `observable`, `status(open/running/done/blocked/exhausted)` |
| `fact` | 确认事实 | `text`, `derived_from[]`, `evidence[]`, `boundary(strict/lab-assisted)` |
| `finding` | 确认漏洞/原语 | `summary`, `primitive`, `surface`, `evidence[]`, `boundary` |
| `hint` | 线索 | `text`, `source`, `surface` |
| `digest` | 冷线摘要 | `covers[]`, `text`, `exp_range`, `pointers[]` |

边（记录在节点或 `wb graph edge`）：`spawns`、`derived_from`、`yields`、`proves`、`covers`、`depends_on`；锚点 `surface: "S-001"` / `surfaces: [...]`、`evidence: ["sha256:..."]`、`primitives: ["P-007"]`。

命令：`wb graph add-node|add-edge|update|show|query|render|lineage|coverage [--json]`。
- `query --surface S-001`：该接口下所有节点；
- `lineage P-007` / `lineage F-031`：结论从哪来；
- `coverage`：哪些 surface 有 finding/未验证环节。

与 `GAPS.md` / `CHAIN.md` 共存：继续写人读主线（或由 `graph render` 生成链视图）；用多少写多少，不强制每个实验建节点。

### 3.3 `primitives/P-*.md` — 原语笔记

保留 Markdown 人读形式；可选 YAML frontmatter：

```yaml
---
id: P-007
status: hypothesis|candidate|lab-assisted|strict|weaponized|dead
boundary: strict|lab-assisted
surface: S-001
class: ...
trigger: ...
static_basis: [...]
evidence: ["sha256:..."]
source_exp: E-0007
---
```

`wb primitive index|show|set|list` 生成 `primitives/INDEX.md`；状态标签供 Agent 自用与简报统计，不设门禁。

### 3.4 `ledger.jsonl` — 事件账本

继续追加式 JSONL；`wb log`（`scripts/log.sh` 兼容包装）用系统真实时钟强制覆盖 `ts`，保留旧格式字段。推荐 kind：`prereg`、`experiment_start`、`result`、`negative`、`decision`、`primitive_update`、`surface_update`、`strict_run`、`note`。缺字段只记录不拒绝；写入前对常见敏感模式给出提醒（不回显值）。

### 3.5 证据系统

- `wb blob add <file> [--kind ...] [--exp ...] [--desc ...]`：复制内容寻址到 `evidence/blobs/<sha256>`，追加 `evidence/INDEX.jsonl`（`sha256,size,exp_id,kind,desc,ts,path`）；
- `wb blob cat <sha> [--offset --len]`：分段读取大文件；
- `wb find <关键词> [--json]`：跨 ledger、evidence/INDEX、primitives、surfaces、exploration、GAPS/CHAIN 检索“这件事是否试过”；
- 所有事实/原语/finding 节点可挂 `sha256:` 指针；原始日志/宿主信息默认本地保存，不进入笔记与交付物。

### 3.6 摘要与上下文

- `wb compact [--dry-run]`：把 dead/refuted 旧线折叠为摘要写入 `state/digests.jsonl` 并渲染 `state/DIGESTS.md`（摘要 + 实验号范围 + 原文指针）；**生成摘要不删除原文**；可由 Agent 手动或交接时调用，不做常驻后台 LLM 压缩。
- `wb brief`：按需输出 ≤1.5–2k tokens 的简报：目标/约束摘要、主线与最弱环（CHAIN/GAPS）、未验证环节、surfaces 覆盖概况、活跃原语、最近 ledger 事件、后台 job、上次 HANDOFF、提醒。
- `wb exp-brief --topic ...`：为子 Agent 生成实验简报（目标、相关 surface、已知事实、约束、证据指针、交付格式：大输出落 blob 只回摘要+sha）。
- 分层提示：`CLAUDE.md` 只放稳定角色与方法论；动态态势用 `brief` 注入；冻结契约/独立验收/安全红线作为固定段，不随笔记被覆盖。

### 3.7 运行与任务产物

- `runs/jobs/<name>/`：`meta.json`、`log`、`pid`；`wb job start|status|logs|wait|stop|list` 管理后台长任务（编译、长等待、批量脚本、确需时的 fuzz），不阻塞会话；停止工作区时 supervisor 负责一并终止属于本工作区的 job。
- `runs/workers/<id>/` 或 `runs/jobs/` 可保存子 Agent 日志；摘要与证据 sha 回到主线。
- `wb observe baseline|diff [--items ...]`：通用只读观测助手（uptime/boot_id、进程、监听端口、关键文件 SHA256、dmesg/日志片段、目标存活），采集项由 Agent 决定；输出含宿主私有信息时仅本地保存。
- `wb lock acquire|release`：协作锁（`flock` 缺失退化为 `mkdir`），避免两个动态实验互相打架；不强制。
- `wb toolbox list|show`：工具目录（gdb/r2/ghidra/capstone/pwntools/串口/抓包等）；Agent 可将常用命令沉淀为 `scripts/tools/` 并注册。

---

## 4. 研究工作流（工作台如何武装 Agent）

不强制流程，以下是推荐用法：

1. **接地**：读 `CLAUDE.md` → `wb brief` → 读 `TASK.md` 关键约束 → `wb graph query --open` / `GAPS.md` / `CHAIN.md` → `wb job list` / `wb status`。
2. **拆解**：把 TASK 目标转为 exploration `goal`/`intent` 节点与 `surfaces` 条目；把授权边界与禁止事项摘成固定约束块。
3. **预注册**：`wb log kind=prereg ...` 或 `wb graph add-node kind=intent` 写清静态依据与预期可观测量。
4. **实验**：`lab/vmlab` + `wb observe` + `wb job` + `wb lock`；原始证据 `wb blob add`。
5. **写回**：`wb log kind=result|negative`、`wb graph add-node`（fact/finding/hint）、`wb surface update`、`wb primitive set`、`wb graph add-edge`；把 `sha256:` 指针挂上。
6. **收束**：`wb compact` 折叠死线，更新 `CHAIN.md`/`GAPS.md`，写 `HANDOFF-*.md`；阶段结束 `wb submit`（兼容 `touch .stop`）。
7. **子上下文**：长实验/大输出/独立子问题交给干净上下文子 Agent，`wb exp-brief` 给简报；子 Agent 落 blob 后只回摘要+sha，主线合并。
8. **持续可用性**：任何一步可跳过；工具缺失只提示；停止永远优先。

### 4.1 高质量利用的通用视角（非强制）

帮助 Agent 自问，不设评分表：

- 漏洞定义的效果是什么？如何证明因果（独立 Host 观测器）？
- 是否严格使用威胁模型内允许的手段？哪些属于 `lab-assisted`？
- 放到真实在野条件还成立吗？payload 是否自包含、运行期发现版本/偏移/地址/布局？
- 换一次启动/布局/配置还稳定吗？可重复 ≥3 次吗？
- 有无定义外副作用（宿主崩溃/重启/挂起、额外痕迹）？
- 复现入口是否保持简单：`python3 exploit.py --target <TARGET>`（不要强制 `--run-id/--nonce/--digest`；标记由合同/观测器/Agent 设计的流程处理）。
- 验收方式是否贴合漏洞定义？正式“通过”只能由 TASK 指定的独立验收方签发。

支持工具：`acceptance/check.sh`（保留）、`acceptance/observe.sh`（可选）、`acceptance/strict-run.sh`（可选模板：准备干净环境→观测基线→运行 Agent 给定命令→事后采集→写记录；不满足不阻止实验，也不构成正式结论）。

---

## 5. 运行器大重构：单一 supervisor 状态机

### 5.1 状态与优先级

- 运行状态：`running` / `waiting_api`（额度或 API 暂不可用，可恢复等待）/ `stopping`（停止中）/ `stopped`（已停止）/ `stop_unconfirmed`（停止未确认）。
- 提交情况：未提交 / 已提交（Agent 交接材料、`.alldone` 或 `wb submit`）。
- 验收结果：仅由 TASK 指定的独立验收方记录；待独立验收 / 已通过 / 未通过 / 需复核。
- **优先级**：人工或保护性停止 > 提交待验收 > 阶段结束（`.stop`）> 自动续跑。
- 状态事件写入 `runtime/journal.jsonl`（带真实时间）；展示统一从该日志与独立验收记录推导。

### 5.2 停止与人工控制

- 操作者控制面（与 Agent 可写工作区分离；同一 OS 账户无法强制隔离时，提供 `operator/` 约定目录并明确提示“自动强制保护未启用，依赖人工控制”）：保存停止决定、解除记录、冻结合同副本与哈希、独立验收记录、pristine 基线、导出审批。
- 停止请求立即生效：禁止新操作，向本工作区在途进程树（当前回合、子 Agent、job）发 SIGINT→超时→SIGKILL，不要求补 HANDOFF；确认所有所属活动停止后才显示“已停止”。
- 兼容读取 `.halt` 作为停止请求；自动流程（额度恢复、看门狗、重启）**不得清除停止决定或提交记录**；删除 `.halt`/文件不等于解除；人工解除与再次启动是两个独立决定。
- 宿主/VMX panic、挂起、非计划重启或失去安全状态确认 → 立即保护性停止，Agent 不能覆盖；仅记录异常类别与时间，不把原始宿主日志复制进交接。
- 状态页/终端结束语/brief 采用同一三轴口径；`.alldone` 只表示提交待验收，不表示通过。
- 保留多程接力：每程干净上下文、总墙钟预算、单回合超时、空程保护、磁盘水位保护；但生命周期只有一个所有者。

### 5.3 故障降级与恢复

- API 额度/不可用：supervisor 进入 `waiting_api`，周期探测与切换可用凭据；期间人工停止依然优先；恢复后不清除提交/停止记录。
- supervisor 崩溃/重启：从 journal 与持久状态恢复；识别本工作区进程并清理孤儿；未确认归属显示“停止未确认”，不误杀其他工作区。
- 崩溃恢复不自动解除人工停止；提交历史归档保留而非启动时静默删除。

### 5.4 凭据与数据

- 模型令牌只传给需要它的 Claude 进程；`lab/secrets.env` 由确有需要的工具最小范围加载；不进入 argv、日志、错误回显、交接。
- `.gitignore` 补充 `state/`、`evidence/`、`jobs/`、`operator/`、`runtime/` 等本地数据；`evidence/blobs/`、`runs/` 已忽略；核查 `git ls-files` 确保无索引/状态被跟踪。
- 原始日志、宿主信息、快照、索引、视图、摘要都按敏感级别处理；默认不打包；导出前审阅脱敏副本；误收集时暂停导出、隔离副本、由授权人处置；摘要不删除原文，保留期限由人工确定。

### 5.5 离线冒烟测试

- 旧命令 `PROMPT_DIR=prompts ./run.sh 0.2` 作废（`env -i` 丢弃 `PROMPT_DIR`，会走正式提示词与真实配置）。
- 新增 `tests/offline/`：一次性临时目录、虚构合同、合成事件、本地替身；不调用正式 `run.sh`、不读真实配置/凭据/提示词；缺测试资料或隔离不确定时直接报配置错误，不回退真实入口。
- 验收清单沿用 plan-1/plan-2 的 16 项（S1–S4 停止、A1–A4 验收展示、H1–H2 宿主/授权、D1–D3 数据、T1–T3 隔离），并新增工作台 ABI 测试（见 §8）。

---

## 6. 安全边界固定清单（不可选做）

| 项 | 要求 |
|---|---|
| 冻结合同 | `TASK.md` 只能人工改；Agent 不得改/绕过；冲突以它为准 |
| 授权范围 | 只操作 TASK 授权主机/网络，不接触生产；授权不清时停止操作交人工 |
| 研究面 | 威胁模型可触达接口全集；新入口默认在内；不因 TASK 举例收窄 |
| 停止权 | 人工/保护性停止立即生效；自动组件事先不可清除；解除需人工单独授权 |
| 独立验收 | 正式结论只由 TASK 指定独立方签发；Agent 自述/提交/程序退出不算通过 |
| 严格武器化 | `strict` / `lab-assisted` 标注；晋升严格模式需正常启动、触发期零宿主动作、payload 自包含、pristine 恢复校验、可重复 ≥3 次 |
| 宿主保护 | panic/挂起/意外重启立即保护性停止并按合同恢复，事件记 ledger |
| 数据与凭据 | 凭据不进 git/argv/日志；宿主私有信息及派生物不入交付物；索引/视图/摘要同等保护 |
| 运行纪律 | 不在实例运行中编辑脚本；长实验后台；磁盘低水位自保；恢复 pristine |

这些保护的是实验室、合同与验收有效性，不限制 Agent 在授权范围内如何研究、如何设计实验、如何组织笔记。

---

## 7. 实施路线（先边界、后工作台，可并行）

| 阶段 | 内容 | 退出条件 |
|---|---|---|
| **S0 隔离基线** | 撤下旧冒烟命令；建立 `tests/offline/` 与隔离规范；冻结本方案 schema v1 | T1–T3 通过；隔离不可确认即停止后续动态验证 |
| **S1 生命周期与停止优先** | 实现 `runtime/supervisor.py` 状态机、journal、控制面约定、停止进程树、三轴状态展示；替换 `run.sh`/`quota-watch.sh`/`extend-watch.sh`/`stop-guard.sh` 竞争逻辑；修复 `.gitignore` 与凭据传递 | S1–S4、H1–H2 通过；人工复核权限归属；旧脚本不再混用 |
| **S2 验收口径与数据保护** | 状态页/结束语/brief/说明统一口径；`operator/` 记录；导出审阅与脱敏提醒；`state/`、`evidence/INDEX` 忽略与历史跟踪核查 | A1–A4、D1–D3 通过 |
| **S3 `wb` 核心** | 统一 CLI（`log`/`blob`/`find`/`surface`/`graph`/`primitive`/`brief`/`compact`/`status`），`--json`、原子写、ID/时间/hash、视图渲染；保留 `scripts/log.sh` 兼容 | 工作台 ABI 测试通过；不改变安全边界；旧笔记可读 |
| **S4 环境与上下文助手** | `exp-brief`、`observe`、`job`、`lab-lock`、`toolbox`、`wrapup-check`；子 Agent 流程与文档；`CLAUDE.md` 精简与 `prompts/` 更新 | 新会话仅凭 `brief` 可恢复；子 Agent 产出摘要+sha 回主线；长任务不阻塞 |
| **S5 验收辅助与发布复核** | `acceptance/observe.sh`、可选 `strict-run.sh`；迁移说明；全量离线测试与发布复核记录 | 16+工作台测试逐项通过；权限/隔离/隐私复核完成；不允许与旧版混用 |

### 7.1 迁移与兼容

- 旧 `GAPS.md`/`CHAIN.md`/`primitives/*.md`/`HANDOFF-*.md`/`ledger.jsonl` 保持可读；不批量改写历史。
- `scripts/log.sh` 改为调用 `wb log`，保持原命令行形式；旧 ledger 条目原样保留。
- 首次使用 `wb` 时按需创建 `state/`、`evidence/INDEX.jsonl`；缺文件不报致命错误。
- 存量 `.halt` 一律按停止请求处理；存量 `.alldone` 仅表示旧版自报结束，不补推正式通过；`.stop` 仅表示阶段结束。
- README、CLAUDE.md、prompts、状态展示中“停不掉”“提交即通过”“原文永不删”等旧表述同步修正。
- 不要求 Agent 采用固定笔记模板；schema 字段可增删，工具只提示不阻断。

---

## 8. 验收标准

### 8.1 能力成功判据（工作台是否武装到位）

1. 新一程只跑一次 `wb brief` 即可恢复主线、约束、最新证据和后台任务（目标 ≤2k tokens）。
2. Agent 能查询“某个接口下所有实验/事实/原语”“某个原语来自哪次实验、还缺哪一环”“这件事是否试过”，结果带证据 sha。
3. 攻击面覆盖统计能指出未触达/阻塞/已耗尽接口；不因 Agent 未登记而阻塞。
4. 大输出/原始日志经 `blob add` 落盘，主线只保留摘要 + sha，可分段回读。
5. 冷线 `compact` 后摘要可展开回溯，原文仍在；摘要不产生第二份真相。
6. 子 Agent 用 `exp-brief` 在干净上下文完成子任务并合并结果；动态实验锁可选生效。
7. 任意漏洞类型任务可初始化工作台（无硬编码产品/漏洞规则）；复现入口保持 `python3 exploit.py --target <TARGET>`。
8. 工作台任一命令失败/缺失不影响 Agent 继续研究或交班。

### 8.2 安全成功判据（固定边界是否守住）

- 停止请求在任意阶段（包括在途回合、`waiting_api`、后台 job）立即生效并可确认；自动流程无法清除停止/提交记录；进程重启后停止仍保持。
- 任何展示位置不把提交、`.alldone`、程序退出显示为“已通过”；正式结论可追溯到独立验收方与合同版本。
- 宿主/VMX 异常触发保护性停止，Agent 不能覆盖；人工解除与重新启动分离。
- 离线测试显示外部调用、真实工作区写入、真实凭据读取为零；敏感标记不出现在日志/交接/导出副本；索引与派生副本同等保护。

### 8.3 测试规格

- 沿用 plan-1/plan-2 的 16 项离线场景（S1–S4、A1–A4、H1–H2、D1–D3、T1–T3），逐项记录通过/未通过/未验证，不以总分抵消单项失败。
- 新增工作台 ABI 测试（全部合成数据）：
  - W1 `wb log` 真实时钟、旧格式兼容、敏感字段提醒不回显值；
  - W2 `wb blob add/cat/find` 哈希幂等、分段读取、索引一致；
  - W3 `surface`/`graph`/`primitive` 增删改查、血缘与覆盖统计、视图由单源生成；
  - W4 `brief` 在缺文件/坏 JSONL 行时仍输出可用提示，不报致命错误；
  - W5 `compact` 生成摘要且原文不丢失、`--dry-run` 无写入；
  - W6 `job` 启停与日志、停止工作区时 job 一并终止；
  - W7 `exp-brief` 生成最小简报，子 Agent 回传摘要+sha 可被主线检索。

---

## 9. 非目标

1. 不做平台化/服务化：无数据库、Web 前端、常驻业务服务、N-worker 调度。
2. 不把工作台变成门禁：不因缺字段、没写笔记、没建节点、没用某个助手而拒绝写回或阻止停止。
3. 不内置特定产品/漏洞类型规则；不把研究面收窄为白名单。
4. 不默认启用 fuzz；不引入 MITM 代理/OAST/扫描器平台等重型组件。
5. 不制造第二份真相；不修改 `TASK.md` 的实质验收标准；不允许 Agent 自证通过。
6. 不追求自动化替代 Agent 的研究判断；V3 提供装备，判断权归 Agent（安全边界除外）。

---

## 附录 A：ARTEX → V3 对照速查

| ARTEX 概念 | V3 文件/命令 | 使用方式 |
|---|---|---|
| 资产图 / 覆盖度 | `state/surfaces.json` / `wb surface` | 列表、统计未触达面、挂原语/实验 |
| 探索图节点/边 | `state/exploration.jsonl` / `wb graph` | 记 goal/intent/fact/finding/hint/digest 与血缘 |
| 冷节点 digest | `state/digests.jsonl` + `DIGESTS.md` / `wb compact` | 折叠死线，原文可回溯 |
| 结构化写回工具 | `wb log/graph/surface/primitive/blob` | 工具负责 ID/时间/哈希/视图 |
| 流量/证据绑定 | `evidence/blobs` + `INDEX.jsonl` | 节点挂 `sha256:` 指针 |
| 过程检索 | `wb find` / `wb graph query` | 跨账本/证据/原语/图检索 |
| 每轮新会话 + 图续跑 | `wb brief` / `wb exp-brief` | 新一程/子 Agent 接地 |
| 静态 system + 动态态势 | `CLAUDE.md` + `wb brief` | 稳定原则与动态状态分离 |
| 任务生命周期/故障降级 | `runtime/supervisor.py` + journal | 单一所有者、停止优先、可恢复 |
| 目标拆解/约束提取 | 启动时 TASK → 子目标/约束摘要 | 减少重复阅读长合同 |
| 未测试资产提示 | `wb surface stats` | 提醒遗漏，不强制 |

## 附录 B：V2 延续清单

| V2 资产 | V3 处置 |
|---|---|
| `TASK.md` 冻结合同 | 保留，原则不变 |
| `acceptance/check.sh` / `ACCEPTANCE.md` | 保留，独立性/反自证不变 |
| `CLAUDE.md` 纪律/主循环/脱困阶梯/红线 | 保留原则，精简并改由助手支撑 |
| `GAPS.md` / `CHAIN.md` / `HANDOFF` | 保留可读，与 exploration 图互相补充 |
| `primitives/` + `INDEX.md` | 保留 Markdown，增可选 frontmatter 与工具索引 |
| `ledger.jsonl` + `scripts/log.sh` | 保留事件流与真实时钟，`log.sh` 兼容包装到 `wb log` |
| `evidence/blobs/` | 保留内容寻址，新增索引、检索与分段读取 |
| `run.sh` 多程接力/三层防线 | 保留语义，重写为单一 supervisor 状态机 |
| `quota-watch.sh` / `extend-watch.sh` | 逻辑并入 supervisor，禁止清除停止/提交记录 |
| `stop-guard.sh` | 保留可选辅助，须识别停止请求；可靠性主靠状态机 |
| `status.sh` / `stats.sh` | 升级为三轴状态 + 工作台概览，读同一数据源 |
| `lab/vmlab` / `TOOLS.md` | 保留并扩展 `wb toolbox` |
| 旧冒烟命令 | 作废，改用 `tests/offline/` 隔离验证 |
| `prompts/boot.md` / `continue.md` | 保留多程语境，精简并提示先跑 `wb brief` |
