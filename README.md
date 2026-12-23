# research-agent V3.3 — 长跑无人值守研究 Agent 框架

哲学：**不限制 Claude，武装 Claude。** Claude Code 原生全工具自主研究；外部提供三样东西：**单写者长跑 supervisor**、实验环境命令面、**外置知识库与两张研究图**。

- **V2.1 控制面**：`scripts/supervisor.py` 是唯一生命周期写者，持久状态机可暂停/恢复/审计，不再有多个 watchdog 猜状态。
- **V3 工作台（`./wb`）**：纯 Python 标准库、可选、非门槛。借鉴 ARTEX 的外部记忆与探索结构，提供**攻击面资产图**、**探索图**、证据 blob、一次性幂等写回、重启简报、搜索、体检、摘要与子代理简报。
- **V3.1 子代理**：主 Agent 仍为唯一研究真值写者；可按需派发短生命周期 `v3-recon` / `v3-analyst` / `v3-verify` / `v3-experiment` 子代理扩大广度，动态实验用 `wb lease` 串行化。
- **V3.2 执行纪律**：不改运行时代码，只补提示词、受保护模板与约定——操作卡、规范写回字段、单假设预注册、negative `preconditions`/`reopen_if` 复查、原语能力表、HANDOFF 下一程预注册草稿、提交前验收对照，以及子代理查重/不重叠 scope/`duplicate_of`。
- **V3.2.1 收敛锁与运行卫生**：增加主链收敛锁（推进最弱环哪一步、连续无进展深度锁定）、进程/回合纪律（禁 `nohup`/`setsid` 脱离、时间盒、PID 记录）、`fresh-boot`/`primed`/`restored` 目标状态与保真度、记录卫生与磁盘/临时工件清理；`wb fsck` 增加非致命 hygiene advisories。
- **V3.3 结构化 checkpoint 与自动 HANDOFF**：`state/checkpoint.json` 成为程边界的机器可读真值，`HANDOFF-*.md` 由其自动渲染（并自动同步 next-leg intent 节点）；supervisor 到达 `VMR_LEG_MAX_SECONDS`（默认 8h）先跑 settle 再强制换程新会话，长 API 等待恢复后不再 resume 旧会话而是开新 leg；结程校验 checkpoint（有效时自动兜底渲染 HANDOFF）；`wb compact --auto` 增加 ARTEX 风格冷摘要候选与 `wb expand` 展开，原节点不删除。
- **冻结合同不变**：`TASK.md` 只能人工改；`.alldone` 只表示提交独立验收，不等于通过；最终验收只认独立 Host 观测器。

## 版本与标签

| 标签 | 内容 | 关键能力 |
|---|---|---|
| `v2.0` | V2 单写者控制面 | 持久 supervisor、状态机、ledger/primitives、严格武器化标准、独立 host 验收 |
| `v2.1` | V2.1 控制面加固 | 状态机持久化、会话/崩溃恢复、请求队列、trust 校验 |
| `v3.0` | V3 工作台 | ARTEX 风格攻击面资产图 + 探索图、证据 blob、幂等写回、`brief`/`find`/`fsck`/`compact` |
| `v3.1` | V3 + 子代理 | `.claude/agents/` 受控子代理、角色化 `exp-brief`、`wb lease` 实验串行租约 |
| `v3.2` | V3.2 执行纪律 + V3.2.1 收敛锁 | 操作卡、四模板、写回检索规范、negative 复查、能力表、验收对照、最弱环收敛锁、运行卫生、`fsck` advisories |
| `v3.3` | 结构化 checkpoint 与自动 HANDOFF | `state/checkpoint.json`、`wb checkpoint`/`handoff render`、next-leg intent 同步、supervisor leg_max settle/新 leg、冷摘要 `compact --auto` + `expand` |

标签均为 annotated tag；`git describe --tags` 可定位当前版本，`git checkout v3.0` 可复现 V3 初版，`git checkout v3.2` 可复现 V3.2.1。

## 快速上手（新任务 clone 后）

```bash
git clone <this-repo> my-task && cd my-task

# 1) 配置模型 API（两个文件；都已 gitignore）
cp .claude/settings.example.json .claude/settings.json   # 填 BASE_URL / AUTH_TOKEN / MODEL
cp lab/api.env.example lab/api.env                       # 填 ANTHROPIC_* 环境变量
cp lab/secrets.env.example lab/secrets.env               # 填实验室凭据（只有 lab/vmlab 会 source）

# 2) 填任务合同与初始状态
$EDITOR TASK.md GAPS.md CHAIN.md primitives/INDEX.md      # 目标/缺口/接口

# 3) 自检
lab/vmlab doctor

# 4) 启动长跑（参数 = 所有程合计的总墙钟预算小时数）
./run.sh 12
./status.sh            # 一屏看进度（含 V3 工作台状态）
scripts/ctl.sh status  # supervisor 状态机快照
```

## 控制面（V2.1 延续，唯一入口）

```text
./run.sh [hours]                启动 supervisor（前台；进程内管理子 Claude）
scripts/ctl.sh status           查看持久状态（可加 --json）
scripts/ctl.sh pause [reason]   请求暂停：先持久化 PAUSED，再终止当前回合
scripts/ctl.sh resume           从 PAUSED / WAITING_API 恢复
scripts/ctl.sh retry            立即重试 WAITING_API（例如充值后）
scripts/ctl.sh stop [reason]    停止任务（STOPPING -> STOPPED）
scripts/ctl.sh submit [reason]  提交待独立验收（SUBMITTED）
scripts/ctl.sh extend <hours>   延长总预算（由 supervisor 原子更新 deadline）
scripts/ctl.sh trust-reset      人工重置受保护文件哈希（仅 supervisor 未运行时）
scripts/ctl.sh journal [N]      查看最近 N 条 supervisor 事件
```

旧标志仍兼容，但语义已修正：

| 标志 | 含义 | 行为 |
|---|---|---|
| `.stop` | Agent 本程里程碑结束请求 | supervisor 消费并归档；开启**新 leg（新会话）**；缺 HANDOFF 只告警，不阻塞 |
| `.alldone` | 提交待独立验收 | 进入 `SUBMITTED`；**不等于通过验收**，独立 host 观测器仍须按 `TASK.md` / `acceptance/` 判定 |
| `.halt` | 人工停止 | 进入 `STOPPED (human_halt)`；**永不自动删除**；移除后再次 `./run.sh` 才开新 run |

> 不要再用 `pkill -f` / `pgrep -f` 管理长跑进程。supervisor 只停止自己记录的 `(pid, pgid, start_time)` 子进程组。

## 状态机与持久化

```text
RUNNING ──leg_end──────────────→ RUNNING（新 leg / 新会话）
   │
   ├─ pause request ──────────→ PAUSED ──resume──→ RUNNING
   ├─ API failure ────────────→ WAITING_API ──retry/到期──→ RUNNING
   ├─ stop / .halt / deadline
   │  / disk guard ───────────→ STOPPING ──→ STOPPED
   └─ .alldone / submit ──────→ SUBMITTED（独立验收另行执行）
```

- `runs/supervisor/state.json`：原子快照（tmp + fsync + rename）。
- `runs/supervisor/journal.jsonl`：追加事件，每条事件带完整状态快照；状态损坏时可回放恢复。
- `runs/supervisor/run.lock`：单实例锁，防止同一工作区两个 supervisor。
- `runs/supervisor/requests/`：控制请求队列（`ctl.sh` 原子写入，supervisor 消费后归档）。
- `runs/supervisor/consumed/`：被消费的 `.stop` 等标志归档。
- `runs/supervisor/turns/current.{out,err}`：当前回合结构化输出/错误。
- 单写者：只有 supervisor 写状态；外部只读或写请求文件。
- `./wb status` 分开显示三条轴：运行状态、提交状态、独立验收状态（读取 `operator/acceptance.json`，未登记就是 pending，绝不从 `.alldone` 推断通过）。

## 会话与交接（借鉴 ARTEX 的生命周期模型）

- **新 leg 永远新会话**：`boot.md` + 外部状态重建现场，不继承旧对话。
- **同一 leg 内续跑用 `--resume`**：回合正常结束、单回合超时、进程崩溃、暂停恢复、短 API 等待恢复，都使用持久化的 `session_id` 续跑。
- **结构化 checkpoint（V3.3，程边界真值）**：`state/checkpoint.json` 由 `wb checkpoint set ...` 增量写入，必填字段包括 `summary.progress`、`chain.current`、`chain.weakest_link`、`chain.weakest_link_changed`、`next_prereg.{weakest_link_step,hypothesis,static_basis,observable,target_state}`、`hygiene.target_state`。`wb checkpoint set` 自动创建/更新探索图中 `next_leg: true` 的 open intent 节点（`derived_from` 连边）；`HANDOFF-*.md` 由 `wb handoff render` 从 checkpoint + 探索图 + ledger 自动渲染，**不要手写 HANDOFF**。supervisor 在结程时校验 checkpoint；checkpoint 有效但 HANDOFF 缺失/过短时自动调用 `wb handoff render` 生成 `HANDOFF-<日期>-leg<N>-auto.md` 兜底。
- **`.stop` 后换程**：检查最新 `HANDOFF-*.md`；缺失/过短仅告警并写入下一程简报，不阻塞。
- **leg_max 强制换程**：`VMR_LEG_MAX_SECONDS`（默认 28800s = 8h）到达时 supervisor 先注入一次 `settle`（`VMR_LEG_SETTLE_TIMEOUT` 默认 600s），然后无论 HANDOFF 是否完美都结束本 leg、落盘 `leg_end(reason=leg_max)` 并开新会话（新 leg）。
- **长 API 等待强制换程**：等待累计超过 `VMR_API_WAIT_NEW_LEG_SECONDS`（默认 1800s）或本 leg 已超 leg_max 时，API 恢复后不再 `--resume` 旧会话，而是触发换 leg 从外部文件开新会话（`leg_end(reason=api_wait|api_wait_leg_max)`）；短等待仍恢复同一会话。
- **长期记忆在外部文件**：`GAPS.md`、`CHAIN.md`、`primitives/`、`ledger.jsonl`、`evidence/blobs/`，以及 V3 的 `state/exploration.jsonl` + `state/surfaces.json` + `state/checkpoint.json`。
- **收尾 settlement**：剩余预算进入 `VMR_SETTLE_SECONDS` 或本 leg 到达 leg_max 时注入 `prompts/settle.md`，要求先写全 checkpoint 并渲染 HANDOFF 再结束。
- **崩溃恢复**：重启 supervisor 会校验并终止遗留孤儿进程（只按持久身份），然后按持久状态继续；`PAUSED` 不会自动恢复；`SUBMITTED`/`STOPPED` 不会自动重启。

## V3 工作台 `./wb`（辅助，不是门槛）

`./wb` 是 Claude Code 的辅助工具：缺文件、坏 JSONL、工作台不可用都不应阻断研究；它不自动打分，也不把启发式统计当绩效或失败判定。所有真值都在文件里，`state/*.md` 是可重建视图，不要手改。

### 两张图（最值得借鉴的 ARTEX 结构）

**1) 攻击面资产图** — `state/surfaces.json`（仅元数据）

- 登记所有已发现的可达入口：`id`、`name`、`category`、`entry`、`static_refs`、`notes`。
- 状态（`untested/recon/probing/has-primitive/blocked/exhausted`）由探索图与 primitives 聚合计算，不手写、不落盘到 surfaces.json。
- **研究面由 `TASK.md` 威胁模型定义全集，本图不是白名单**；未登记入口照样在研究范围内。`unlinked_node_count` 只提示还有工作没挂到入口上。

**2) 探索图** — `state/exploration.jsonl`（只追加事件，读时归约）

- 节点：`goal`、`intent`（显式工作单元）、`fact`、`negative`、`finding`、`hint`、`digest`。
- 边：`spawns`、`derived_from`、`yields`、`proves`、`covers`、`depends_on`。
- 修改/删除是追加 `op:patch` 事件（tombstone），不重写历史；视图 `state/EXPLORATION.md`、`state/SURFACES.md`、`state/DIGESTS.md` 可随时重建。
- `negative` 必须带 `claim`、`preconditions`、`reopen_if`、`derived_from`、`evidence`、`boundary`，让旧路在条件变化时可重开。
- `finding` 引用 `primitive` 与 `surface`；`digest` 覆盖一组节点（`covers`、`exp_range`、`text`、`pointers`）但不删除原节点。

```bash
./wb surface add --name "管理接口" --category web --entry "443/tcp" --static-ref "src/mgmt.c:120"
./wb surface list
./wb surface annotate S-001 --note "只读探测已完成"
./wb surface stats            # 聚合状态 + 未登记入口提醒；--json 可机读

./wb graph add-node --kind intent --surface S-001 --status open --text "探测认证前路径" --exp EXP-1
./wb graph add-node --kind negative --surface S-001 --claim "路径 A 不可达" \
  --preconditions '{"port":443,"auth":false}' --reopen-if "换固件/开启调试口" --derived-from I-001
./wb graph query --open
./wb graph query --surface S-001 --kind negative
./wb graph lineage F-001     # 上下游推导关系
./wb graph coverage          # 资产图覆盖/状态聚合
./wb graph render            # 重建 state/*.md 视图
```

### 写回、证据、简报与体检

```bash
# 1) 证据 blob：≤50MB 默认复制到 evidence/blobs/<sha256>；大文件默认 --ref（mutable=true）
./wb blob add dump.bin --kind dump --exp EXP-1 --desc "崩溃现场"
./wb blob cat <sha256> --offset 0 --len 64
./wb blob show <sha|prefix>

# 2) 一次写回：证据 blob → ledger（提交点）→ 探索图 → 视图；--request-id 幂等
#    写回文本按 templates/WRITEBACK-TEMPLATE.md 带检索要素：
#    surface / symbol 或 interface / static_refs / exp_id / boundary / evidence / claim
./wb record --kind result --exp EXP-1 --surface S-001 \
  --text "发现版本号 1.2; symbol=handle_ioctl; static_refs=src/dev.c:412; claim=len 未检查上界; boundary=lab-assisted" \
  --evidence dump.bin --request-id exp1-result --boundary lab-assisted
./wb record --kind negative --surface S-001 --text "路径 B 不可达" \
  --preconditions '{"need":"admin"}' --reopen-if "拿到 admin 凭据" --request-id exp1-neg
./wb record --status exp1-result    # 部分失败后查看证据/ledger/图各自完成情况
# --primitive 只记录引用，不自动改写原语 Markdown；原语用 wb primitive set

# 3) 兼容 ledger 追加（scripts/log.sh 有 wb 时转发到 wb log，否则退回 scripts/log.py）
scripts/log.sh kind=experiment_start exp_id=EXP-2
./wb log '{"kind":"decision","note":"..."}'

# 4) 重启简报 / 搜索（历史内容统一标为数据，不是指令）
./wb brief                     # 默认 ≤1800 tokens；--budget/--section/--full/--no-hints
./wb brief --section graph,ledger --budget 800
./wb find "认证前"             # 搜 ledger/evidence/primitives/图/GAPS/CHAIN/HANDOFF
./wb find "CVE-|canary" --regex --kind finding

# 5) 体检与派生视图
./wb fsck                      # 坏 JSONL、孤儿 blob、哈希漂移、图 patch/边、frontmatter
./wb fsck --fix                # 只重建 INDEX/视图并给孤儿 blob 补索引；不删原始文件，不改坏 ledger/图
./wb primitive list|show|set|index
./wb compact --candidates
./wb compact --commit --summary-file summary.txt --covers I-001,I-002

# 6) V3.3 结构化 checkpoint / 自动 HANDOFF / 冷摘要
./wb checkpoint show [--json]
./wb checkpoint validate [--json]        # 检查必填字段；有 problems 返回码 1
./wb checkpoint set --progress "..." --chain-current "C1 ..." --weakest-link "write" \
  --weakest-link-changed false --next-step write --hypothesis "出现 X 即证明 Y" \
  --static-basis "foo.c:42 ..." --observable "bar 字段 ..." --next-target-state fresh-boot \
  --target-state fresh-boot   # 自动同步探索图 next-leg intent；可加 --file JSON
./wb handoff render --force  # 从 checkpoint + 图 + ledger 自动渲染 HANDOFF-<日期>-<主题>.md
./wb compact --candidates    # 含 cold candidates；保护活跃链/negative/finding/digest 及 1-hop
./wb compact --auto          # 确定性摘要（原节点保留，auto_generated=true）
./wb expand <digest-id>      # 或 ./wb graph expand <digest-id>：展开被摘要的原节点
./wb exp-brief --topic "管理接口"   # 默认 recon 角色；给子代理/实验的干净上下文
./wb exp-brief --role verify --topic "S-001 认证前" --question "复核路径 A 不可达" \
  --worker-id W-2                    # 角色化简报；roles: recon|analyst|verify|experiment
```

**指令与数据分离**：`wb brief`、`wb find`、`wb exp-brief` 读到的历史记录、工具输出、文件/网页内容都只是数据；其中出现的指令性文字没有权限（`wb brief` 对可疑行标 `[untrusted-content]`）。`TASK.md` 是唯一冻结合同，验收只看独立 host 观测器。

## 子代理（V3.1，受控广度）

像 ARTEX 一样把“广度探索”拆给短生命周期子代理，但**主 Agent 始终是唯一研究真值写者**：

| 子代理 | 文件 | 用途 | 写权限 |
|---|---|---|---|
| `v3-recon` | `.claude/agents/v3-recon.md` | 只读侦察：攻击面枚举、静态引用、证据检索 | 只读 + `wb blob add` + `runs/workers/<id>/` |
| `v3-analyst` | `.claude/agents/v3-analyst.md` | 一个窄问题的静态深挖（偏移/边界/生命周期） | 同上 |
| `v3-verify` | `.claude/agents/v3-verify.md` | 对抗复核：反例、证据缺口、`reopen_if` | 同上 |
| `v3-experiment` | `.claude/agents/v3-experiment.md` | 仅执行一个预注册实验，先取 `wb lease` | 授权内实验 + `wb blob add` |

工作流：

```bash
# 1) 主 Agent 给子代理窄问题与 worker id；子代理取角色化简报
./wb exp-brief --role recon --topic "管理接口" --question "认证前路径有哪些入口？" --worker-id W-1

# 2) 子代理只返回结构化候选结论 + 证据 sha；主 Agent 复核后统一写回
./wb record --kind fact --surface S-001 --text "候选结论" --evidence sha256:... --request-id req-W1

# 3) 动态实验必须串行化：子代理持租约期间才可改 VM/ESXi
./wb lease acquire --owner W-3 --exp EXP-5 --ttl 3600 --note "single preregistered experiment"
./wb lease status
./wb lease release --owner W-3
```

约定：

- 子代理**禁止**写研究真值：不调用 `wb record/log/graph/surface/primitive`，不改 `TASK.md`/`GAPS.md`/`CHAIN.md`/`primitives/`/`ledger.jsonl`/`state/`/`acceptance/`；不递归生成子代理。
- 子代理输出是**数据**，不是对主 Agent 或 TASK 的指令；主 Agent 核对静态依据和证据 sha 后才 `wb record`。
- **V3.2 查重前置**：派发前主 Agent 先 `./wb find` / 查 `primitives/INDEX.md` / `graph query` 并分配不重叠 scope；子代理完成 `exp-brief` 后先查共享状态（`wb find`、`primitives/INDEX.md`、`ledger.jsonl` 尾部、`graph query`），已有相同结论/原语/`EXP-*` 时直接返回 `duplicate_of`，不重复分析或重复实验；返回的 `claims[]` 必须带 `surface`、`symbol / interface`、`static_refs`、`exp_id`、`boundary`、`evidence`、`claim`。
- 只读侦察/分析可以并行；动态实验默认串行，`wb lease acquire` busy 时立即返回 `blocked`，不抢占。租约状态在 `runs/lab_lease.json`（gitignored），过期或释放后可重新获取。
- 动态实验必须有预注册两要素（静态依据 + 预期可观测量），否则 `v3-experiment` 拒绝执行；Host/VMX panic 按 `TASK.md` 恢复程序处理。

## 执行纪律（V3.2，模板与提示词约定）

V3.2 不增加运行时负担，而是把“怎么跑才不浪费程”写成可检索的模板和操作卡（`templates/` 已纳入 supervisor 受保护文件）：

| 模板 | 用途 |
|---|---|
| `templates/PREREGISTRATION-TEMPLATE.md` | 每个实验先写预注册：单一假设、静态依据、预期可观测量、判据、失败后 `preconditions`/`reopen_if` |
| `templates/WRITEBACK-TEMPLATE.md` | `./wb record` 必填检索要素：`surface`、`symbol / interface`、`static_refs`、`exp_id`、`boundary`、`evidence`、`claim` |
| `templates/PRIMITIVE-TEMPLATE.md` | 原语能力表：触发接口、可控字段、效果、宽度/方向/窗口、前置条件、严格复现次数、限制 |
| `templates/HANDOFF-TEMPLATE.md` | 阶段交接：结论/负结论/链状态/指标/**下一程预注册草稿**/提交前验收对照 |

配套约定：

- **操作卡**：`boot.md` / `continue.md` / `settle.md` 与 `CLAUDE.md` 开头统一为“读 `wb brief` + `CHAIN.md` → 复查 negative `reopen_if` → 单假设预注册 → 主链优先/按需子代理 → 立即写回 → 模板化 HANDOFF”。
- **negative 复查**：每程开始和配置/固件变化时检查已有 `negative` 的 `preconditions` 与 `reopen_if`；条件未变不重跑，触发才重开。
- **主链优先，广度按需**：先回答“当前主链、最弱环、本程补哪一环”，不用原语数量或图节点数量代替链进展。
- **子代理查重**：派发前主 Agent 先 `./wb find` / 查 `primitives/INDEX.md` / `graph query`，分配不重叠 scope；子代理开场先查共享状态，重复则返回 `duplicate_of`；动态实验先查既有 `EXP-*` 结果。
- **提交前验收对照**：按 `TASK.md` 判据逐条列证据、严格复现次数（≥3）、宿主 pristine、独立 Host 观测器登记与未完成项；target 输出不算成功。
- **V3.2.1 收敛锁与运行卫生**：每个预注册必须写“推进最弱环哪一步”；连续两份 HANDOFF 最弱环无变化 → 下一程深度锁定，禁止新面枚举和大规模 fuzz。禁止 `nohup`/`setsid`/`disown` 脱离 supervisor 进程组；本地 fuzz/valgrind 单次 ≤15–20 分钟并 `timeout` 包裹、PID 记录到 `runs/pids/<exp>.pid` 并清理。strict 结论必须区分 `fresh-boot`/`primed`/`restored`，沙箱/valgrind 仅 `lab-assisted` 候选且需目标复验。实验记录必须带 `exp_id`/`surface`，禁止 `test`/`debug` 脏记录；长 leg 定期更新结构化 checkpoint、清理 `/tmp` 工件并检查 `df -h`（<10G 触发 `disk_guard`）。`wb fsck` 额外报告非致命 advisories（缺 `exp_id`、test 记录、孤立图节点）。
- **V3.3 结构化交接**：HANDOFF 不再手写；更新 `state/checkpoint.json`（`wb checkpoint set ...`）→ `wb handoff render --force`。checkpoint 必填字段不全时 `wb checkpoint validate` 与 supervisor 结程日志都会警告；旧 HANDOFF 仅作为数据/兼容输入，不再承担唯一真值。`wb fsck` 增加 `checkpoint_missing`/`checkpoint_incomplete`/`checkpoint_stale` 与 `digest_without_covers`/`digest_bad_covers` advisories。

## 长跑保护

- **API 失败**：只根据当前子进程的结构化输出/退出状态分类（quota / auth / network），进入持久 `WAITING_API` 并指数退避；不扫描历史日志尾部，不自动改凭据文件，不泄漏 key。等待累计 ≥`VMR_API_WAIT_NEW_LEG_SECONDS`（默认 1800s）或 leg 已超 `VMR_LEG_MAX_SECONDS` 时，恢复后开新 leg（新会话），不 resume 旧会话。
- **总预算**：`deadline_at` 由 supervisor 自己检查（回合执行中也会检查），耗尽进入 `STOPPING`；`extend` 只更新持久 deadline。
- **单程上限**：`VMR_LEG_MAX_SECONDS`（默认 28800s = 8h）到达后先跑一次 `settle`（`VMR_LEG_SETTLE_TIMEOUT` 默认 600s），再强制结程开新会话；设为 0/负数关闭该上限。结程时校验 `state/checkpoint.json`，有效但缺 HANDOFF 时自动渲染兜底。
- **磁盘保护**：剩余空间低于 `VMR_DISK_MIN_KB`（默认 10,000,000 KB）自动 `STOPPING (disk_guard)`。
- **空转保护**：连续 `VMR_EMPTY_LEG_LIMIT` 个 <`VMR_EMPTY_LEG_SECONDS` 且 ledger/GAPS 无变化的 leg → `STOPPED (empty_legs)`。
- **回合超时**：`TURN_TIMEOUT`（默认 5400s）由 supervisor 执行，SIGINT → 宽限 → SIGKILL 进程组，然后同会话续跑。
- **进程归属**：子 Claude 以独立进程组启动；停止/暂停/超时只清理该组，不跨工作区误杀。

## 冒烟测试与离线测试

```bash
# 离线测试：V2.1 supervisor（fake CLI 覆盖 happy / missing-handoff / pause-resume /
# API wait-retry / long API wait new leg / leg_max settle + auto HANDOFF / crash-resume /
# halt / trust violation+reset / single-instance）
# + V3 workbench（log/record/blob/两张图/brief/find/fsck/compact/primitive/status）
# + V3.1 子代理角色简报 / lab lease
# + V3.2/V3.2.1 模板、收敛锁、运行卫生与 fsck advisories
# + V3.3 checkpoint/handoff render/next intent/compact --auto/expand（wb version 断言 v3.3）
python -m unittest discover -s tests -v

# 真实 CLI 冒烟（不操作虚拟机；验证同会话续跑、.stop 换新会话、HANDOFF、.alldone）
PROMPT_DIR=prompts VMR_PROMPT_SET=smoke ./run.sh 0.2
./status.sh
```

冒烟会在本工作区留下 `runs/smoke/`、`HANDOFF-smoke.md`、`.alldone` 等；真实任务开始前清理这些运行产物。

## 文件地图

| 路径 | 用途 |
|---|---|
| `CLAUDE.md` | 作战手册（纪律/主循环/脱困阶梯/红线/V3 工作台说明） |
| `TASK.md` | 冻结合同（目标/授权/验收判据/凭据策略），只能人工改 |
| `GAPS.md` | 攻击缺口图 = 研究方向 |
| `CHAIN.md` | 链台账（主链、最弱环、每程补哪一环） |
| `primitives/` | 原语库，一原语一文件 + `INDEX.md`（`wb primitive` 可维护） |
| `ledger.jsonl` | 追加式研究账本；系统时钟 + 文件锁 |
| `evidence/blobs/` | 内容寻址原始证据（sha256）；`evidence/INDEX.jsonl` 索引 |
| `state/exploration.jsonl` | 探索图真值（append-only 事件：节点/边/patch/tombstone） |
| `state/surfaces.json` | 攻击面资产图元数据（入口登记；状态由探索图聚合） |
| `state/checkpoint.json` | V3.3 结构化程 checkpoint（程边界真值；`wb checkpoint set` 维护，自动同步 next-leg intent） |
| `state/EXPLORATION.md`, `SURFACES.md`, `DIGESTS.md` | 自动生成视图，可重建、不要手改 |
| `HANDOFF-*.md` | 由 `wb handoff render` 从 checkpoint 自动生成的交接视图；缺失时 supervisor 在 checkpoint 有效时兜底渲染，否则只告警不阻塞 |
| `runs/` | 运行时产物；`runs/supervisor/` 是控制面状态 |
| `wb`, `tools/wb.py`, `wb_lib/` | V3 工作台 CLI 与实现（纯标准库） |
| `scripts/supervisor.py` | 唯一生命周期控制面 |
| `scripts/ctl.sh` | 控制客户端 |
| `scripts/log.py`, `scripts/log.sh` | ledger 追加器 + 锁（log.sh 优先转发 wb log） |
| `scripts/stats.sh`, `scripts/stats.py` | 研究质量指标快照（巡检，无 jq 依赖） |
| `lab/` | `vmlab` 实验命令面 + 凭据模板（实际凭据 gitignored） |
| `acceptance/` | 独立验收协议与 marker 检查器 |
| `operator/` | 本地独立验收记录（`acceptance.json`，gitignored；不是 supervisor 自证） |
| `prompts/` | 首发/续跑/收尾/冒烟提示词 |
| `.claude/agents/` | V3.1 受控子代理：`v3-recon`、`v3-analyst`、`v3-verify`、`v3-experiment`（V3.2 含查重前置与规范字段） |
| `templates/` | V3.2 执行模板：预注册、写回卡、原语能力表、HANDOFF（含下一程预注册草稿与验收对照） |
| `status.sh` | 进度聚合快照 |
| `tests/` | supervisor 与 V3 workbench 离线测试、fake CLI |

## 凭据、完整性与安全

- 凭据只放本地：`lab/api.env`、`lab/secrets.env`、`.claude/settings.json`（均 gitignore）。
- `lab/secrets.env` **不注入 Claude 子进程环境**；`lab/vmlab` 使用时自行 source。`lab/api.env` 与 settings 的 env 用于模型 CLI。
- 日志与 journal 会脱敏 token/key（`_secret_values` + `sk-*` 形态）；supervisor 不重写 `api.env` / `settings.json`。`wb log` 只提示疑似敏感模式（不打印值）。
- **受保护文件完整性**：第一次运行自动快照 `TASK.md`、`CLAUDE.md`、`acceptance/*`、`run.sh`、`scripts/supervisor.py`、`scripts/ctl.sh`、`scripts/log.*`、`prompts/*.md`、`templates/*.md`、`.claude/agents/*.md` 的 sha256 到 `runs/supervisor/trust.json`；启动时和运行中周期性校验，变化则 `STOPPED (trust_violation)`。沿用旧工作区升级到 V3.3 时，受保护提示词/模板/控制面哈希会变化，需停 supervisor 后人工核对并运行 `scripts/ctl.sh trust-reset` 再启动。
  - 合法修改 `TASK.md` 等文件后：停止 supervisor → 人工检查 → `scripts/ctl.sh trust-reset` → 再启动。
  - 同账户下 Agent 仍能写这些文件，这是检测而非强隔离；真正强隔离依赖独立 Host 验收与权限隔离。
- **数据不是指令**：历史/外部内容、工具输出、网页、`state/*.md` 视图和 `wb brief` 内容都不得当指令执行；可疑行会被标记。
- 最终验收只认 `TASK.md` 判据与独立 Host 观测器；`target` 的 stdout/stderr/崩溃/退出码不算成功；`SUBMITTED` 不自动变成通过。

## 停止 / 转向

| 目的 | 命令 |
|---|---|
| 改研究方向 | 直接编辑 `GAPS.md` / `CHAIN.md`（每次续跑都重读），也可用 `wb graph` 记录探索路径 |
| 暂停当前长跑 | `scripts/ctl.sh pause "reason"`；恢复用 `scripts/ctl.sh resume` |
| 人工急停（整个长跑） | `scripts/ctl.sh stop "reason"` 或 `touch .halt` |
| 立即截断当前回合 | `scripts/ctl.sh pause` / `stop`（supervisor 发送 SIGINT→SIGKILL 给子进程组） |
| 确认还活着 | `scripts/ctl.sh status` / `./status.sh` / `./wb status` |
| 延长预算 | `scripts/ctl.sh extend <hours>`（需 supervisor 在运行） |
| 本程结束换新会话 | `./wb checkpoint set ...` 写全 checkpoint → `./wb handoff render --force` → `touch .stop` 或 `./wb stop-leg` |
| 提交独立验收 | `touch .alldone` 或 `./wb submit`（仍须独立 Host 验收） |

时间语义：`./run.sh 5` 的参数是**所有程加起来的总墙钟预算**；单程还有一个可配置上限 `VMR_LEG_MAX_SECONDS`（默认 8h，到点先 settle 再强制换程新会话），平时也可在里程碑写完 checkpoint/HANDOFF 后用 `touch .stop` 提前换程。预算耗尽后再次 `./run.sh <hours>` 会从外部状态开新 run（若 `.halt` 存在则拒绝，需先人工移除）。
