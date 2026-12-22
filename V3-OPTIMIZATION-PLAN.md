# V3 优化方案：面向深度漏洞利用研究的长跑 Agent

> 版本：V3 设计方案（基于 V2 @ `794c69b`）
> 日期：2026-12-22
> 适用任务：VMware/虚拟化逃逸、pre-auth RCE 等"深度优先、实验昂贵、需要严格武器化验收"的研究任务

---

## 0. 摘要

V2 已经解决"**跑得住**"：无人值守多程接力、三层防线、文件即事实、严格验收判据、冻结研究合同。
V3 要解决"**研得深**"——深度漏洞挖掘 + 利用研究特有的三个结构性瓶颈：

| # | 瓶颈 | V2 现状 | V3 对策 |
|---|---|---|---|
| 1 | 研究状态不可机检 | GAPS/CHAIN/primitives 是自由文本；`stop-guard` 只校验 `.stop` + 最新 HANDOFF ≥200 字节；`stats.sh` 靠关键词正则估算指标 | 结构化状态层：`SURFACES` + primitive frontmatter + `CHAIN` DAG + ledger schema v3，全部由脚本校验/生成 |
| 2 | 纪律靠模型自觉 | 预注册、静态依据、证据绑定、strict 边界、≥3 次复现都写在 CLAUDE.md 里，没有门禁 | 实验协议 + 写回门禁：`prereg.sh → result.sh → primitive.sh`，不合格写不进账本 |
| 3 | 上下文与过程知识不可管理 | 每程重读 `GAPS.md`/`CHAIN.md`/`INDEX.md` + `ledger.jsonl` 尾部全量；反汇编/日志灌满会话；昂贵实验没有索引、容易重跑 | `brief.sh` 情境简报 + 冷条目折叠 + `evidence/INDEX.jsonl` + `find.sh` 轨迹检索 |
| 4 | 长链漂移与污染 | 单会话内做所有事；无失败循环检测；超时前无强制落盘 | 主会话当 planner、单实验开干净子上下文；wrap-up 提示 + fail-loop 检测 |
| 5 | 研究面覆盖无感知 | 只有"当前打哪条链"，没有"哪些接口还没碰"（研究面本身按威胁模型取全集，非白名单） | 攻击面覆盖表（对应 ARTEX 资产图 + coverage），仅作静态盘点，动态实验仍串行 |

**总体原则不变**：深度优先、文件即事实、纪律工具化、反自证、最小 harness。借鉴 ARTEX 的"研究状态工程"，不借它的广度扫描并发模型与平台化技术栈。

---

## 1. V2 现状评估

### 1.1 保留的核心资产

- `TASK.md` 冻结合同：目标、威胁模型与授权边界（研究面按威胁模型取全集，不由 TASK 举例收窄）、验收判据（独立 Host 观测器 + `RUN_ID:NONCE:BUNDLE_DIGEST` + ≥3 次严格复现）——V3 不动。
- `CLAUDE.md` 作战手册；`prompts/boot.md` / `continue.md`。
- 多程接力 + 三层防线：`run.sh`（`--permission-prompts none`、`timeout -s INT` 截断、`--resume` 同会话续跑、`.stop` 里程碑开新会话）、`.claude/hooks/stop-guard.sh`（Stop 钩子打回，CAP=6）、`--resume` 续跑提示。
- 状态文件：`GAPS.md`、`CHAIN.md`、`primitives/`、`ledger.jsonl`、`evidence/blobs/`、`HANDOFF-*.md`。
- 工具脚本：`scripts/log.sh`（真实时钟）、`stats.sh`、`quota-watch.sh`、`extend-watch.sh`、`status.sh`。
- 实验室命令面：`lab/vmlab`；验收：`acceptance/check.sh` + `ACCEPTANCE.md`。

### 1.2 需要解决的痛点（逐项对应 ARTEX 的启发）

| 痛点 | 具体表现 | ARTEX 对应机制 | V3 落地 |
|---|---|---|---|
| P1 状态不可机检 | 指标统计靠 grep 关键词；HANDOFF 内容靠人工看 | 探索图节点/边/状态机（`db/schema.sql`） | §4.1 结构化状态 + 脚本生成视图 |
| P2 纪律无门禁 | 预注册"先写后跑"全靠自觉；结果与证据不强制绑定 | `record_fact` / `report_finding` 工具化写回 + 反推断规则 | §4.2 实验协议脚本 |
| P3 上下文膨胀 | 每程全量重读；长历史淹没重点；压缩会丢细节 | `compaction.go` 冷节点摘要压缩 + prompt cache 优化 | §4.3 `brief.sh` + 折叠摘要 |
| P4 昂贵实验重复 | 只查 ledger 尾部，旧实验难以按接口/函数/崩溃特征检索 | `search_all_worker_traces` / `get_worker_trace` | §4.3 证据索引 + `find.sh` |
| P5 单会话污染/漂移 | 一个实验的输出污染主上下文；无循环检测；超时前无收尾 | worker 单 intent 隔离 + 全新会话 + wrap-up settlement + failloop | §4.2/§4.4 子上下文隔离、wrap-up、leg-audit |
| P6 覆盖面盲区 | 只有攻击链视角，没有接口覆盖台账 | 资产图 + `list_untested_assets` + 覆盖品 | §4.1 `SURFACES` 覆盖表 |
| P7 严格复现流程散落 | ≥3 次严格试验、pristine、零宿主动作靠人工执行 | retester / 证据绑定 / 生命周期 | §4.6 `strict-run.sh` + 晋升门禁 |

---

## 2. 设计原则（不可妥协）

1. **深度优先**：一次只推进一条可证伪的链；广度只用于静态盘点（surface inventory、静态审计）。动态实验在单套昂贵环境上**串行**。
   - 注：**研究面 = 威胁模型下可触达接口的全集，不是 TASK 的举例清单，也不是白名单**。TASK 只界定威胁模型与授权边界（主机/网络）及显式排除项（默认无）；接口全集由任务类型推导（如逃逸 = guest 能操作的一切；pre-auth RCE = 一切未认证可达接口），研究中新发现的可触达接口默认在范围内，必须追加进台账。
2. **文件即事实**：所有状态为纯文本/JSONL，可 `git diff`、可 `grep`、可被新会话恢复；不引入数据库、常驻服务、前端。
3. **纪律工具化**：能被脚本校验的规则不写进 prompt 祈祷；门禁只设在**写回、晋升、交接**三个可信度关键点，不阻碍探索。
4. **上下文只是缓存**：简报加载、冷条目折叠、原文永不删、按需回溯。
5. **反自证**：晋升只认独立 Host 观测器 + nonce + pristine；agent 自述、目标崩溃/退出码一律不算成功。
6. **最小 harness**：不增加拖慢研究的新审批流；一切脚本幂等、无守护进程、无外部依赖（bash + jq 即可）。

---

## 3. V3 架构总览

```
TASK.md（冻结合同，人工）
   │ 人工/脚本编译
   ▼
state/CONSTRAINTS.md          state/surfaces.json ──► SURFACES.md（渲染视图）
        │                              │
        ▼                              ▼
prompts/boot|continue（+ 运行器注入的 code-owned 尾巴）
        │
   run.sh ──► 主会话（planner/主控）
        │        │  ├─ scripts/brief.sh（每程情境简报）
        │        │  ├─ scripts/prereg.sh（预注册 → E-xxxx）
        │        │  └─ Task 子上下文（worker：只做一条实验，干净上下文）
        │        │            └─ scripts/result.sh（结果写回 + 证据 sha）
        │        ▼
        │    ledger.jsonl（schema v3）──► evidence/blobs/<sha256> + evidence/INDEX.jsonl
        │        │
        │        ├─ scripts/primitive.sh（原语生命周期/晋升门禁）
        │        ├─ scripts/surface.sh  （攻击面状态迁移）
        │        ├─ scripts/chain.sh    （链 DAG / 最弱环计算）
        │        └─ scripts/compact.sh  （冷条目 → state/DIGESTS.md）
        ▼
   stop-guard ──► scripts/check-handoff.sh（结构化校验）
   acceptance/strict-run.sh ──► acceptance/check.sh（Host 观测器/nonce）
```

一句话：**沿用 V2 的流水线与文件，但在"写之前/写的时候/交接的时候"加结构化校验，在"执行的时候"做实验级上下文隔离，在"每程开始"做简报压缩。**

---

## 4. 核心设计

### 4.1 结构化研究状态层

#### 4.1.1 `SURFACES` — 攻击面覆盖表（新增）

**口径（关键）**：研究面不是"TASK 里列出的接口"，而是**按威胁模型取全集**——由任务类型定义，默认不是白名单：

| 任务类型 | 研究面全集（按威胁模型定义，而非 TASK 举例） |
|---|---|
| 虚拟化逃逸（guest→host） | **guest 能操作/访问的一切**：设备模型（PCI BAR/MMIO/PIO、DMA/PRP/ring、队列与门铃、中断/MSI）、SVGA/图形、CPU/特权指令与定时器、PCI 配置空间、ACPI/SMBIOS/固件表、backdoor/RPC、串口、guest 文件系统/initramfs/启动镜像、网络设备，以及研究中发现的任何新可达入口 |
| Pre-auth RCE | **所有未认证可访问的接口**：所有网络监听端口、协议解析/握手/证书/会话、管理面与暴露服务；新发现的未认证入口自动入列 |
| 其他任务类型 | 按 TASK 的威胁模型定义推导全集 |

- TASK.md 的作用是界定**威胁模型与授权边界**（允许操作的实验室主机/网络）、验收判据与显式排除项（默认"无"）；其中列出的接口只是示例，**不得**被当作研究面定义或用来收窄盘点范围。
- 台账应从威胁模型推导出的**完整类别清单**起步（下表中的 `category` 是完整性检查清单，不是白名单），逐类展开到具体接口并覆盖；发现新类别/新接口时追加条目。
- **这是盘点表，不是白名单**：研究中发现的新入口默认在范围内，必须追加；不允许删条目（只能标 `exhausted` 并写原因）。是否越界看授权边界（主机/网络），不看接口是否在台账里。

真值文件：`state/surfaces.json`（JSONL 或 JSON 数组）；视图：`SURFACES.md`（脚本生成，人/模型可读）。

条目字段：

```json
{
  "id": "S-001",
  "name": "device-x BAR0 MMIO queue",
  "category": "device-mmio",
  "entry": "0x7f... @ fn_handle_queue",
  "static_refs": ["bin@0x1234 disasm: ...", "src/device.c:120"],
  "state": "untested",
  "primitives": [],
  "exp_ids": ["E-0007"],
  "negatives": ["index bounds-checked in caller (E-0003)"],
  "next_hypothesis": "ring size 0 → wraparound",
  "updated": "2026-12-22T15:00:00+08:00"
}
```

- 状态机：`untested → recon → probing → has-primitive | blocked | exhausted`；迁移由 `scripts/surface.sh` 完成并写 ledger。
- 覆盖度：`非 untested 条目 / 全部条目`；`stats.sh` 输出，并列出"最高价值未测接口"（按 category 或人工优先级）。
- `category` 预设（**完整性检查清单**，按威胁模型推导，用于保证不漏类别，不是允许列表）：VM 逃逸 `device-mmio / dma-ring / pio / svga / cpu-instr / pci-config / acpi-smbios / backdoor-rpc / serial / guest-fs / net-device / msix-interrupt / ...`；pre-auth RCE `tcp-port / udp-port / protocol-parser / tls-handshake / management-api / ...`。
- `state/surfaces.json` 顶部附元数据：`threat_model`（如 guest→host）、`authorization_boundary`（来自 TASK 的主机/网络范围）、`explicit_exclusions`（来自 TASK，默认空）、`derived_categories`（由威胁模型推导的类别全集）；预留 `discovered_via` 字段记录新入口的发现来源。
- `scripts/surface.sh init --threat-model ...` 按任务类型生成上述类别骨架 + 明确标注"非白名单、缺失类别视为未覆盖"，由人工/Agent 逐类补齐具体接口。

#### 4.1.2 `PRIMITIVES` — 原语 frontmatter（升级）

`primitives/P-*.md` 统一以 YAML frontmatter 开头，正文照旧写细节；`primitives/INDEX.md` **由脚本生成**，不再手改。

```yaml
---
id: P-007
status: candidate          # hypothesis | candidate | strict | weaponized | dead
boundary: strict-candidate # strict | strict-candidate | lab-assisted
class: oob-write           # oob-write / oob-read / uaf / type-confusion / info-leak / arb-free / ...
surface: S-001
trigger: "guest writes queue index via MMIO doorbell"
params:
  width: 4
  direction: write            # read | write | exec
  control: partial            # partial | full
  offset: "field+0x18"
static_basis: ["bin@0x1234: mov [rax+rcx*8], rdx", "src/device.c:210"]
evidence: ["sha256:<...>"]
repro:
  strict_runs: 0
  observer_nonces: []
source_exp: E-0102
---
```

规则（脚本强制）：

- `candidate`：任何已观察但未严格复现的能力；**仅凭静态反汇编/版本匹配/相似 CVE 推断的结论最高只能是 candidate（或 hypothesis），绝不能成为 strict**（对应 ARTEX "不得用版本推断替代实际触发来 report_finding"）。
- `strict`：必须有 ≥3 条 `strict_run` PASS 记录（见 §4.6），每条带独立观测器 nonce 与 pristine 校验记录。
- `weaponized`：`strict` + 在 `CHAIN.md` 中绑定了至少一个链步骤。
- `boundary=strict` 只能在 `status >= strict` 时设置。
- `dead`：实验证伪/环境不可用，保留文件与证据链，折叠进 digest。

#### 4.1.3 `CHAIN.md` — 依赖 DAG

把主链从散文改成"步骤表 + 理由区"；脚本 `chain.sh` 计算最弱环。

```markdown
## C1 — host escape via device-x queue
status: probing
weakest: step2

| step | 状态 | 前置 | 目标命题 | 产物 | 实验 |
|---|---|---|---|---|---|
| 1 | done | — | S-001 queue index OOB write | P-007 (strict) | E-0102 |
| 2 | active | step1 | 可控写入地址落在 host 堆对象 | — | E-0110 |
| 3 | blocked | step2 | 泄露/vend 目标指针 | — | — |
| 4 | open | step3 | 写 host marker（验收链） | — | — |

### 理由与负结论
...
```

- 步骤状态：`open / active / done / blocked / dead`；`blocked` 必须带原因。
- `weakest` = 第一条"前置已满足但未 done/active 验证"的步骤，由 `scripts/chain.sh weakest C1` 输出。
- 每份 HANDOFF 的"链状态"节直接引用脚本输出，避免口径漂移。

#### 4.1.4 `ledger.jsonl` — schema v3（升级，向后兼容）

继续只通过 `scripts/log.sh` 追加（系统真实时钟 `ts` 不可手写）。`log.sh` 增加事件类型与必填字段校验：

| kind | 必填字段 | 说明 |
|---|---|---|
| `prereg` | `exp_id, hypothesis, surface_id, chain_step, static_basis[], observable, success_criteria, fail_criteria` | 由 `prereg.sh` 写入；`exp_id` 单调递增 `E-0001` |
| `experiment_start` | `exp_id, boundary, artifact_dir` | 动态实验前写 |
| `result` | `exp_id, verdict(confirmed/refuted/inconclusive/blocked/error), evidence_sha256[], observed, boundary`；崩溃必带 `attribution{err,cr2,retaddr,...}` | 由 `result.sh` 写入 |
| `negative` | `exp_id, line, reason, next_candidate` | 关闭一条假设/缺口 |
| `decision` | `what, why` | 转线/改优先级等决策 |
| `primitive_update` | `primitive_id, from, to, evidence` | 由 `primitive.sh` 写入 |
| `surface_update` | `surface_id, from, to, reason` | 由 `surface.sh` 写入 |
| `strict_run` | `primitive_id, run_id, nonce, digest, pass, pristine_ok` | 由 `strict-run.sh` 写入 |
| `handoff` | `file, metrics{}` | 本程交接摘要 |
| `note` | （无） | 兼容 V2 遗留自由条目 |

规则：`prereg.sh` 在创建前自动跑 `find.sh` 提示相关历史实验（防重复）；`result.sh` 找不到匹配 `prereg` 直接拒绝；所有 `evidence` 必须先 `blob.sh add` 拿到 sha256。

#### 4.1.5 证据索引

- `scripts/blob.sh add <file> --exp E-xxxx --kind log|dump|crash|serial|pcap|screenshot --desc "..."`：复制到 `evidence/blobs/<sha256>`，追加 `evidence/INDEX.jsonl`（`{sha256,size,exp_id,kind,desc,path,ts}`）。
- `scripts/blob.sh cat <sha> [offset] [len]`：分段取回，避免把大 dump 灌进上下文。
- `scripts/find.sh <keyword>`：跨 `ledger.jsonl`、`evidence/INDEX.jsonl`、`primitives/*.md`、`state/surfaces.json` 检索；输出命中的 exp-id/接口/函数/地址，用于"这件事是不是试过"。

---

### 4.2 实验协议（V3 核心闭环）

```
观察/假设
  → scripts/prereg.sh            # 预注册：静态依据 + 预期可观测量 + 成败判据 → E-id
  → 执行（主会话内联 或 子上下文隔离，见 4.2.2）
  → scripts/result.sh            # 结果：verdict + evidence sha + attribution + boundary
  → 写回：primitive.sh / surface.sh / chain.sh / GAPS
  → scripts/brief.sh 刷新简报
```

#### 4.2.1 脚本接口与门禁

```bash
# 预注册（缺静态依据或可观测量直接失败退出）
scripts/prereg.sh \
  --surface S-001 --chain C1:step2 \
  --hypothesis "queue index unchecked → OOB write in fn_x" \
  --static "bin@0x1234 mov [rax+rcx*8],rdx; src/device.c:210 no bounds check" \
  --observable "crash err=..., CR2=0x41414141, serial: ..." \
  --success "CR2 controllable with guest-controlled value" \
  --fail "no crash / bounds enforced"
# → 输出 E-0102；并打印 find.sh 命中的历史相关实验
```

```bash
# 结果写回（必须引用已存在的 prereg；证据先 blob add）
scripts/result.sh E-0102 \
  --verdict confirmed \
  --evidence runs/E-0102/serial.log --evidence-kind serial \
  --observed "CR2=0x41414141, err=... at ret 0xffffffff81..." \
  --attribution "err=0x... cr2=0x41414141 retaddr=0xffffffff81abc123" \
  --boundary lab-assisted \
  --note "..."
```

- 归因优先：`result.sh` 对 `confirmed/error` 的崩溃类结果要求 `--attribution`（err/CR2/retaddr 至少两项），与 CLAUDE.md "归因优先于堆 payload" 一致。
- `verdict=refuted` 时必须 `--reason`，并自动写入 `negative` 事件（带 exp-id）。
- 原语操作：

```bash
scripts/primitive.sh new P-007 --surface S-001 --exp E-0102 --class oob-write ...
scripts/primitive.sh update P-007 --params ...
scripts/primitive.sh promote P-007 strict      # 校验 ≥3 条 strict_run PASS + observer nonce，否则拒绝
scripts/primitive.sh promote P-007 weaponized  # 需 strict + CHAIN 绑定
scripts/primitive.sh adopt primitives/P-003.md # V2 旧文件迁移补齐 frontmatter
```

#### 4.2.2 实验隔离：主会话 = planner，子上下文 = worker

借鉴 ARTEX "planner 只规划、worker 只做一条 intent、每次唤醒全新会话"，但用 Claude Code 原生 Task/子 Agent 轻量实现：

- **主会话（planner）**：维护 SURFACES/CHAIN/GAPS、做假设、写预注册、汇总结果、决定转线。上下文只保留摘要与指针。
- **子上下文（worker）**：通过 `scripts/exp-brief.sh E-xxxx` 生成固定简报（预注册全文 + 相关原语 + surface 条目 + 相关静态引用 + 路径 + 约束 + 返回格式），一次性交给子 Agent；子 Agent 在干净上下文里执行实验、把原始产物写入 `runs/E-xxxx/`、返回结构化结论（verdict、observed、evidence 路径、归因）。
- **何时必须隔离**：将触碰实验室 VM/宿主电源、预计 >5 分钟、或输出可能 >50 行（反汇编、gdb、串口、dump、fuzz 日志）。
- **何时可内联**：单条只读命令、瞬时确认；但仍必须走 `prereg.sh` / `result.sh`。
- **并发纪律**：静态分析类子 Agent 可并行（不同接口/模块）；**动态实验串行**——`lab/vmlab` 的电源/宿主动作及实验启动脚本通过 `runs/.lab.lock`（`flock`，带 pid/时间，陈旧锁在 boot 时清理）互斥。
- **子 Agent 返回契约**：禁止把 >200 行原始输出贴回主会话；一律 `blob.sh add` 后只回 sha + 摘要。这与 ARTEX 的 `@blob sha256:` 分片与 worker trace 检索同构，但更简单。

---

### 4.3 上下文管理

#### 4.3.1 每程情境简报 `scripts/brief.sh`

`prompts/boot.md` / `continue.md` 改为：**先跑 `scripts/brief.sh`**，按需再展开文件，而不是每次全量重读。

简报内容（目标 ≤1.5–2k tokens）：

```
[V3 BRIEF] leg=... time=...
契约: TASK.md（未变/哈希）
主链: C1 status=probing weakest=step2 (chain.sh weakest 输出)
Top 缺口: G1..., G2..., G3...
Surfaces: 12 total / 3 probing / 1 has-primitive / 8 untested (高价值未测: S-004, S-009)
活跃原语: P-007 candidate oob-write (S-001); P-003 strict ...
最近事件: 最近 10 条 ledger（ts/kind/exp/verdict/一句话）
约束: state/CONSTRAINTS.md 摘要（授权主机、禁止动作、strict 规则）
提醒: state/HINTS.md（fail-loop/wrap-up/预算）
上次 HANDOFF: HANDOFF-... (路径)
```

#### 4.3.2 冷条目折叠 `scripts/compact.sh`

- 触发：手动或 leg 结束时由 run.sh 调用（幂等、纯确定性，不额外调 LLM）。
- 折叠对象：已 `exhausted/dead` 的缺口线、已 `refuted` 且超过 N 程的假设、`dead` 原语、超过 N 程的已完成实验事件——写入 `state/DIGESTS.md`（每条摘要 + `E-xxxx..E-yyyy` 范围 + 原文指针）。
- **原文永不删**：`ledger.jsonl`、`evidence/blobs/`、`primitives/P-*.md` 保留完整；digest 只是视图/索引。对应 ARTEX 的 digest 节点 + `covers` 边 + `expand_digest`。
- 活跃链、活跃原语、未关闭缺口永不折叠。

#### 4.3.3 大输出落盘与回读

- 所有工具大输出落 `runs/E-xxxx/`（派生工件）或 `evidence/blobs/`（原始证据，带 sha256）。
- `blob.sh cat` 分片读取；会话只保留头部/尾部关键行。
- `runs/` 仍由 `lab/vmlab gc` 清理（7 天），`evidence/blobs` 与 `ledger.jsonl` 永不清。

#### 4.3.4 过程检索 `scripts/find.sh`

- 预注册前自动查询相似历史（同 surface / 同函数地址 / 同关键词）。
- 支持按 `exp_id / surface / addr / function / 关键词 / verdict` 过滤；输出关联 blob 与结论一句话。
- 目标：昂贵实验（整机重启、长 fuzz、差分）**同一条不跑第二遍**。

---

### 4.4 运行器与 Harness 升级

保留 V2 三层防线与多程接力语义（`.stop` / `.alldone` / `.halt`），增强：

1. **HANDOFF 结构化校验**：`scripts/check-handoff.sh <file>` 检查：必含"进展 / 结论 / 下一步 / 链状态 / 本程指标"节；指标含预注册数、实验数、负结论数、链状态变化；引用的 evidence sha 存在；拒绝未替换的模板占位符。`stop-guard.sh` 在 `.stop`/`.alldone` 时调用它（不卡关键词表述，卡字段与引用）。
2. **wrap-up 提醒**：落地在 `run.sh` 的回合循环里（`continue`/`boot` 提示词拼接处）：每次启动回合前由 `scripts/wrapup-check.sh` 判定（检查剩余预算 `DEADLINE` 或 `.wrapup` 标记，命中阈值如剩余 ≤15% / ≤30 分钟即输出提醒文案），`run.sh` 将其拼在提示词前："先落盘当前结论 + 更新 GAPS/CHAIN + 写 HANDOFF，再决定是否继续"。注意 `extend-watch.sh` 只在 runner 退出后接力重启、`quota-watch.sh` 只处理 API 额度/runner 死亡，二者都不负责回合内提醒——因此调用点必须在 `run.sh` 内，不依赖外部看门狗。对应 ARTEX wrap-up settlement。
3. **fail-loop 检测**：leg 结束时 `scripts/leg-audit.sh` 统计：同一 hypothesis/surface 连续 refuted 次数、相同崩溃签名（err/CR2/retaddr）重复次数、连续原地不动的 ledger 事件数；超阈值写 `state/HINTS.md`，下一程提示词强制要求转线并在 GAPS 说明。对应 ARTEX failloop。
4. **空转程判定升级**：用 schema v3 的 `prereg/result/decision` 事件增量替代 `wc -l ledger` 行数，避免噪声。
5. **lab 锁**：`lab/vmlab` 的 `guest-on/off/restart/recovery` 以及实验运行脚本使用 `runs/.lab.lock`；boot 时清理陈旧锁。
6. **运行器注入 code-owned 尾巴**：`prompts/boot.md` / `continue.md` 的命令行提示由 `run.sh` 追加不可被仓库内文件编辑影响的安全/纪律尾巴（详见 §4.5）。

---

### 4.5 Prompt 治理与约束编译

- **constraints 编译**：从 `TASK.md` 生成 `state/CONSTRAINTS.md`（`scripts/compile-constraints.sh`，人工确认生成结果）：授权主机/网络、禁止动作、崩溃恢复程序、strict 模式零宿主动作规则、宿主 pristine 要求、`TASK.md` 不可修改。`brief.sh` 每次都带约束摘要——对应 ARTEX `task_constraints` 每轮注入。
- **code-owned 尾巴**：`run.sh` 在 `boot.md` / `continue.md` 文本后追加（或由脚本生成到 `.claude/state/` 传入）：① 先读 brief；② 预注册/结果/原语必须走脚本；③ 严格武器化标准与反自证；④ 动态实验串行与子上下文隔离规则；⑤ 不修改 TASK.md / 不动宿主私有信息。即使仓库内 prompt 被意外编辑，这条尾巴仍在。
- **CLAUDE.md 精简**：保留方法论/脱困阶梯/红线，把"怎么记"从散文改为"用哪些脚本"，避免两处规则漂移。

---

### 4.6 严格模式自动化与验收

新增 `acceptance/strict-run.sh`：

1. 读候选（原语 + 触发/payload 路径 + 预期 marker 位置）。
2. 每次试验随机生成 `RUN_ID / NONCE / BUNDLE_DIGEST`；比对 `acceptance/pristine.sha256` 确认宿主基线；按 TASK 正常启动目标。
3. 触发期间记录"零宿主动作窗口"（记录宿主侧操作日志起止；具体手段按任务 TASK 约定）。
4. 结束后调用 `acceptance/check.sh <marker> <RUN_ID> <NONCE> <DIGEST>`。
5. 重复 3 次；把每次 PASS/FAIL、nonce、pristine 校验结果作为 `strict_run` 事件写入 ledger，并落 `acceptance/results/E-xxxx-runN.json`。
6. `scripts/primitive.sh promote ... strict` 只校验 ledger 中 ≥3 条 PASS 的 `strict_run`；`weaponized` 还需 CHAIN 绑定。

`acceptance/check.sh` 与 `ACCEPTANCE.md` 原则不变：target 自身输出/崩溃/退出码永不算成功。

---

### 4.7 指标与观测（`scripts/stats.sh` v3）

全部从 schema v3 与结构化状态计算，不再靠关键词正则：

| 指标 | 计算 |
|---|---|
| 预注册覆盖率 | 有合法 `prereg` 的 result 数 / 全部 result 数（目标 100%） |
| 静态依据覆盖率 | prereg 中 `static_basis` 非空且形如地址/文件行号 的比例 |
| 负结论数 | `verdict=refuted` / `negative` 事件数（带 exp-id） |
| 攻击面覆盖率 | 非 `untested` 的 surface 比例 + 高价值未测列表 |
| 链进展 | 每链 done/total、最弱环、本程链状态变化 |
| 严格复现 | 每原语 `strict_run` PASS 数与 nonce 列表；candidate 不计入 |
| 本程质量 | 预注册数/实验数/负结论数/链变化（HANDOFF 与 ledger 交叉校验） |
| 告警 | `state/HINTS.md` 的 fail-loop / wrap-up / 预算信息 |

`status.sh` 读取 brief 同源数据，一屏展示运行状态、链与最弱环、覆盖度、最近事件、打回与告警。

---

## 5. 文件清单（新增 / 修改）

### 新增

```
state/surfaces.json          # 攻击面真值（脚本维护）
SURFACES.md                  # 由 surface.sh 渲染的视图
state/CONSTRAINTS.md         # 从 TASK.md 编译的运行期约束
state/DIGESTS.md             # 冷条目折叠摘要（compact.sh 生成）
state/HINTS.md               # fail-loop / wrap-up / 告警（run.sh 写入）
evidence/INDEX.jsonl         # 证据索引
acceptance/strict-run.sh
acceptance/pristine.sha256   # 宿主基线哈希清单（人工生成/确认）

scripts/prereg.sh            # 预注册门禁 → E-id
scripts/result.sh            # 结果写回 + 证据绑定 + 归因校验
scripts/primitive.sh         # 原语 frontmatter 维护 + 晋升门禁
scripts/surface.sh           # 攻击面状态迁移 + SURFACES.md 渲染
scripts/chain.sh             # CHAIN DAG 解析 + 最弱环计算
scripts/blob.sh              # evidence blob 添加/索引/分段读取
scripts/find.sh              # 跨状态检索历史实验/原语/证据
scripts/brief.sh             # 每程情境简报
scripts/compact.sh           # 冷条目折叠
scripts/exp-brief.sh         # 单实验子上下文简报
scripts/check-handoff.sh     # HANDOFF 结构化校验
scripts/compile-constraints.sh
scripts/lab-lock.sh          # 动态实验互斥锁（flock）
scripts/leg-audit.sh         # 程末 fail-loop 检测
scripts/wrapup-check.sh      # 预算/超时前落盘提醒判定（由 run.sh 调用）
```

### 修改

- `scripts/log.sh`：schema v3 校验 + 事件类型分派（向后兼容 `note`）。
- `scripts/stats.sh` / `status.sh`：改读结构化状态。
- `run.sh`：注入 brief/提醒与 code-owned 尾巴；空转判定用结构化事件；leg 结束调用 `leg-audit.sh` + `compact.sh`；锁清理。
- `.claude/hooks/stop-guard.sh`：调用 `check-handoff.sh`。
- `prompts/boot.md` / `continue.md`：先 brief、脚本化写回、子上下文规则。
- `CLAUDE.md`：规则指向脚本；保留方法论/脱困阶梯/红线。
- `GAPS.md` / `CHAIN.md` / `primitives/INDEX.md`：新模板；INDEX 由脚本生成。
- `lab/vmlab`：动态子命令加锁。
- `README.md`：快速上手与文件地图更新。

### 不变

`TASK.md`（冻结，仅人工改）、`acceptance/check.sh`、`acceptance/ACCEPTANCE.md` 原则、`lab/secrets.env` 等凭据策略。

---

## 6. 数据结构示例

### 6.1 预注册事件（ledger.jsonl）

```json
{"ts":"2026-12-22T15:10:00+08:00","kind":"prereg","exp_id":"E-0102","surface_id":"S-001","chain_step":"C1:step2","hypothesis":"queue index unchecked -> OOB write in fn_x","static_basis":["bin@0x1234: mov [rax+rcx*8], rdx","src/device.c:210"],"observable":"crash err=...; CR2=0x41414141; serial line '...'","success_criteria":"CR2 controllable value","fail_criteria":"no crash / bounds checked","boundary_expected":"lab-assisted"}
```

### 6.2 结果事件

```json
{"ts":"2026-12-22T15:40:12+08:00","kind":"result","exp_id":"E-0102","verdict":"confirmed","evidence_sha256":["<sha>"],"observed":"CR2=0x41414141 at retaddr 0xffffffff81abc123","attribution":{"err":"0x...","cr2":"0x41414141","retaddr":"0xffffffff81abc123"},"boundary":"lab-assisted","note":"..."}
```

### 6.3 HANDOFF 模板（结构化节）

```markdown
# HANDOFF-2026-12-22-queue-probe

## 进展
## 结论
## 下一步
## 链状态
- 主链: C1 status=probing; weakest=step2
- 本程变化: C1 step1 done (P-007 candidate)
## 本程指标
- 预注册: 3 / 实验: 3 / 负结论: 1 / 静态依据覆盖: 3/3
- 原语变化: P-007 new (candidate, lab-assisted)
- 告警: 无
## 证据引用
- E-0102: sha256:...
```

---

## 7. 实施路线图

| 阶段 | 内容 | 产出 | 验收标准 |
|---|---|---|---|
| **P0 基础门禁** | schema v3 定义；`log.sh` 校验；`prereg.sh` / `result.sh` / `primitive.sh` / `blob.sh` / `find.sh`；模板更新 | 可运行脚本 + 模板 | 缺静态依据的预注册被拒；无 prereg 的结果被拒；`stats.sh` 正确统计 |
| **P1 上下文与交接** | `brief.sh`、`check-handoff.sh`、stop-guard 接入、run.sh 注入尾巴、`compile-constraints.sh` | 简报/校验器 | 内容不完整的 `.stop` HANDOFF 被打回；brief ≤2k tokens |
| **P2 覆盖面与链** | `surfaces.json` + `surface.sh` + `chain.sh` + 覆盖度统计；`vmlab` 锁 | 覆盖表 + DAG 视图 | 覆盖度/最弱环由脚本输出；两个动态实验不能并发 |
| **P3 隔离与压缩** | 子上下文协议 + `exp-brief.sh`；`compact.sh` + `DIGESTS.md`；`leg-audit.sh` + `HINTS.md`；`wrapup-check.sh` | 隔离/折叠/告警 | 长实验在干净子上下文完成且主会话只收摘要；折叠后原文可检索 |
| **P4 严格验收** | `strict-run.sh` + pristine 清单 + `strict_run` 账本事件 + 晋升门禁 | 严格复现自动化 | 自述不产生 strict；3 次 PASS 且 nonce 匹配才能 promote |

冒烟验证：每阶段用 `PROMPT_DIR=prompts ./run.sh 0.2` + 临时 TASK 跑小循环，确认不破坏 V2 的 resume/stop-guard/empty-leg 行为。

---

## 8. 非目标与反模式（明确不学 ARTEX 的部分）

1. **不做 DB/Web 平台/多服务架构**：状态保持纯文件；脚本无守护进程、无新依赖（bash + jq + 系统工具）。
2. **不做 N worker 并发跑动态实验**：单套 ESXi/guest 环境昂贵且崩溃影响全局；并发仅限静态分析子 Agent。
3. **不放松授权范围与验收**：不学其软约束（RoE 机制被移除）；保留冻结合同、strict 零宿主动作、独立观测器 nonce。
4. **不接受 agent 自证 finding**：所有晋升走脚本 + acceptance 记录。
5. **不把门禁加在探索期**：只在 prereg/result/promotion/handoff 四个写回点校验；探索本身保持自由。
6. **不让结构化工件变成第二份需要维护的真相**：`SURFACES.md` / `INDEX.md` 由 JSON/frontmatter 生成；优先单一真值源。

---

## 9. 成功判据（V3 相对 V2 的可测改进）

1. **100%** 的 result 都有合法 prereg、静态依据、证据 sha256（`stats.sh` 可验证）。
2. 任何 `strict` 原语都能追溯到 ≥3 条带观测器 nonce 的 `strict_run` PASS；`candidate` 不进入链的"已验证环节"。
3. 每程开始上下文 ≤2k tokens 简报即可恢复全部关键状态（原文按需展开）。
4. 同类昂贵实验重复率显著下降（`find.sh` 在 prereg 前命中历史记录）。
5. 攻击面覆盖率、最弱环、本程链变化在每份 HANDOFF 与 `status.sh` 中自动计算，无人工口径。
6. 连续失败/原地打转能在程末被检测并在下一程强制转线。

---

## 10. 与 V2 的兼容与迁移

- `ledger.jsonl` 旧条目保留；`log.sh` 接受旧 `note` 事件；新脚本只要求新事件字段。
- 旧 `primitives/*.md` 用 `scripts/primitive.sh adopt` 补 frontmatter，状态默认 `candidate`（除非已有严格复现证据）。
- 旧 `CHAIN.md` / `GAPS.md` 可先保留散文，逐步迁移到 DAG/结构化；`brief.sh` 对缺失字段做降级展示。
- 建议从 P0+P1 开始落地，先让写回门禁与简报跑起来，再启用覆盖表与严格自动化。

---

## 附录 A：核实记录（2026-12-22，对照 V2 @ 794c69b）

### A.1 核实对象

- 基准仓库：`C:\Users\Kevin\Desktop\thesis\V2\vm-research-agent`，main HEAD `794c69b`；本方案在同仓库 worktree `v3-plan` 中撰写并核对。
- 同目录 `vm-research-agent - 副本` 与主仓库差异仅为 `README.md` 与新增 `privacy-review/`，不影响本方案任何结论。
- ARTEX 对比依据 `C:\Users\Kevin\Desktop\thesis\V2\artex-analysis\src\` 的静态阅读（`artex-ruoji6` v0.3.42 @`0225719`、`artex-failsafe` v0.3.32 @`d97ca27`），未构建、未运行。

### A.2 逐条核实结果

| 方案中的前提 | 核实结果 | 代码依据 |
|---|---|---|
| 三层防线 + 多程接力 | 相符：bypassPermissions + `--permission-prompts none`（仅当 claude ≥2.1.259）；Stop 钩子打回；崩溃/超时 `--resume` 同会话续跑；`.stop` 开新会话 | `run.sh:1-13, 58-67, 86-140`；`stop-guard.sh:1-66` |
| stop-guard 放行条件 | 相符：`.stop` + 最新 `HANDOFF-*.md` ≥200 字节放行，否则 block；`.alldone` 同样要求 HANDOFF；`VMR_ALLOW_STOP=1` 显式放行；脚本内 `CAP=6` 硬编码，日志 `.claude/state/stop-guard.log` | `stop-guard.sh:15-65` |
| 提示词注入点 | 相符：每程首发 `-p "$(cat "$PROMPTS/boot.md")"`，程内续跑 `--resume "$sid" -p "$(cat "$PROMPTS/continue.md")"` | `run.sh:96, 108-112` |
| 单回合硬超时 | 相符：`TURN_TIMEOUT` 默认 5400s，`timeout -k 60 -s INT` | `run.sh:55-56` |
| 空转程检测 | 相符：程内 ledger 行数、GAPS mtime 均无变化且 `<5min` 计空转，连续 3 次 `.halt` | `run.sh:89-90, 130-139` |
| `stats.sh` 指标来源 | 相符：基于最近 HANDOFF 之后的 ledger 段落做关键词正则（prereg/result/neg/static）；链状态/指标行从最新 HANDOFF grep；主链从 `CHAIN.md` 的 `^### C[0-9]` grep | `scripts/stats.sh` |
| ledger 时间戳 | 相符：`log.sh` 用 `jq` 把 `ts` 覆盖为系统 `date -Is`；支持单 JSON 参数或 k=v | `scripts/log.sh` |
| 现有脚本与新增脚本命名 | 无冲突：`scripts/` 仅有 `extend-watch.sh`、`log.sh`、`quota-watch.sh`、`stats.sh`，本方案新增脚本均不重名 | `scripts/` |
| `extend-watch.sh` / `quota-watch.sh` 行为 | 相符：前者只在 runner 退出后按剩余预算接力重启；后者只检测 API 额度/429 等并切换 token、重启 runner；**两者都不修改/注入提示词**，所以 wrap-up 提醒必须做在 `run.sh` 内 | `scripts/extend-watch.sh`、`scripts/quota-watch.sh` |
| 钩子配置 | 相符：`.claude/settings.example.json` 只配置了 Stop 一个钩子；权限 `defaultMode: bypassPermissions`；`CLAUDE_CODE_STOP_HOOK_BLOCK_CAP=10` 是 Claude Code 侧上限，与 `stop-guard.sh` 内部 `CAP=6` 是两套独立计数 | `.claude/settings.example.json` |
| `.gitignore` 与状态入库 | `runs/`、`evidence/blobs/`、`.claude/state/`、`.claude/settings.json`、`lab/api.env`、`lab/secrets.env` 等已忽略；**`state/` 与 `evidence/INDEX.jsonl` 未被忽略**（会被 git 跟踪，符合"结构化状态入库"意图）。`runs/.lab.lock` 落在已忽略的 `runs/` 内。注意 `run.sh` 目前只 `mkdir -p runs .claude/state`，新脚本需自行建 `state/`、`evidence/` | `.gitignore`、`run.sh:49` |
| 验收判据 | 相符：`acceptance/check.sh` 用 `grep -Fqx "$RUN_ID:$NONCE:$DIGEST"` 精确整行匹配；`ACCEPTANCE.md` 明确独立 Host 观测器、≥3 次、自包含、pristine、target stdout/stderr/崩溃/退出码不算成功 | `acceptance/check.sh`、`acceptance/ACCEPTANCE.md` |
| `run.sh` 环境清洁 | 相符：首次启动用 `exec env -i` 仅保留 HOME/USER/TERM/LANG/LC/PATH 后重入；新脚本不能依赖调用者环境变量，只能用 PATH 内 bash/jq/timeout 等 | `run.sh:20-28` |

### A.3 本次对方案文本的修改

1. **研究面定义（按用户纠正）**：全文统一为"威胁模型全集"——由任务类型推导（逃逸=所有 guest 可操作接口；pre-auth RCE=所有未认证可达接口），不以 `TASK.md` 举例为限、不做白名单收窄；新发现的可触达接口默认在范围内并补录 `SURFACES`。
2. **§0 瓶颈描述**：把 `stop-guard` 的检查口径改为准确的"只校验 `.stop` + 最新 HANDOFF ≥200 字节"；`stats.sh` 写明是"关键词正则估算"；"每程重读全部文档"改为实际的"重读 `GAPS.md`/`CHAIN.md`/`INDEX.md` + `ledger.jsonl` 尾部"。
3. **§1 资产**：三段防线描述补全为 `run.sh`（含 `--permission-prompts none`、超时截断、`--resume`、`.stop` 开新会话）+ `stop-guard.sh`（CAP=6）+ `--resume` 续跑提示。
4. **§4.4 wrap-up 提醒**：落点明确为 `run.sh` 回合循环拼接提示词处（依据 `DEADLINE`/剩余时间或 `.wrapup` 标记），并注明 `extend-watch.sh` 与 `quota-watch.sh` 都不注入提示词，不能依赖外部看门狗。
5. 追加本核实记录。

### A.4 实施假设与待实测项（落地时需先验证）

1. **子上下文可用性**：`claude -p` + bypassPermissions 下 Task/子 Agent 工具是否可用并继承权限，需在 P0 冒烟验证；若不可用，退化为"每实验一份 `exp-brief.sh` 产出的独立会话/文件交接"，隔离协议与门禁不变。
2. **`flock` 可用性**：动态实验互斥锁依赖 `flock`（util-linux）；若目标机缺失，退回 `mkdir` 原子锁。`jq` 已是现有脚本硬依赖。
3. **目录与忽略规则**：如希望 `state/` 与 `evidence/INDEX.jsonl` 不入 git，需补进 `.gitignore`；如希望入库则保持现状。`evidence/blobs/` 与 `runs/` 已忽略，满足"原始证据不进 git"的要求。
4. **stop-guard 计数**：接入 `check-handoff.sh` 后保留脚本内 `CAP=6`；`CLAUDE_CODE_STOP_HOOK_BLOCK_CAP=10` 不会替代它，二者叠加时以较先触发者为准。
5. **冻结合同**：所有门禁脚本只校验写入格式与证据引用，不修改 `TASK.md`、不改变最终验收判据；`strict` 晋升仍要求独立 Host 观测器 nonce 匹配与 ≥3 次 PASS。
6. **smoke 流程**：按 §7 用 `PROMPT_DIR=prompts/smoke-*.md`（仓库已有 `smoke-boot.md` / `smoke-continue.md`）与临时 TASK 验证不破坏 V2 的 resume / stop-guard / empty-leg 行为，再上真实任务。
