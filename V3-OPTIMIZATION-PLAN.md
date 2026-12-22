# V3 优化方案：帮助 Agent 做深度漏洞挖掘与利用的工作台

> 版本：V3 设计方案 v2（通用、助手定位）
> 日期：2026-12-22
> 基线：V2 @ `794c69b`
> 适用：各类漏洞挖掘 + 漏洞利用任务（目标与定义由 `TASK.md` 给出，框架不绑定具体漏洞类型）

---

## 0. 核心定位（先说清楚不做什么）

V2 解决了"**跑得住**"：无人值守多程接力、三层防线、文件即事实、冻结合同、独立 Host 观测器。

V3 要解决"**研得深、用得顺**"：**Agent 是研究主体，V3 是它的外挂工作台**——提供结构化记忆、实验环境、工具调用、上下文管理和观测辅助，让 Claude Code 能跑得更深、更久、更少重复劳动。

明确不做：

- **不设硬性门禁/拒绝写入/强制流程**：辅助脚本默认只记录、渲染、提示；Agent 按具体漏洞的目标和定义自行决定怎么用，可以不用、可以绕过、可以改造。
- **不针对特定漏洞类型内置规则**：逃逸、pre-auth RCE、本地提权等只是不同 TASK 威胁模型下的实例；框架不写死某类漏洞的检查表或验收模板。
- **不把验收变成固定评分表**：验收由 Agent 自己设计（观测什么、怎么证明、重复几次、如何重置环境）；框架只提供观测与环境辅助；最终判据仍以 `TASK.md` 和独立观测原则为准。
- **不改变红线**：`TASK.md` 冻结、授权边界、凭据不入 git、宿主私有信息不进交付物、不接触生产环境。

借鉴 ARTEX 的是"**研究状态工程与上下文工程**"（资产图/探索图、过程检索、冷摘要、工具化写回、测试环境支撑），不借它的多服务/DB 平台化技术栈和广度并发模型。

---

## 1. V2 基础与 V3 的增强方向

### 1.1 保留的 V2 资产

- `TASK.md` 冻结合同；`CLAUDE.md` / `prompts/`。
- `run.sh` 多程接力 + 三层防线（bypassPermissions + `--permission-prompts none`、`stop-guard.sh` Stop 钩子、`--resume` 续跑）+ `.stop` / `.alldone` / `.halt`。
- 状态文件：`GAPS.md`、`CHAIN.md`、`primitives/`、`ledger.jsonl`、`evidence/blobs/`、`HANDOFF-*.md`。
- 脚本：`scripts/log.sh`（真实时钟）、`stats.sh`、`quota-watch.sh`、`extend-watch.sh`、`status.sh`。
- 实验室命令面：`lab/vmlab`；验收：`acceptance/check.sh` + `ACCEPTANCE.md`。
- 分析工具：`TOOLS.md` 中的 gdb/r2/ghidra/capstone/pwntools 等。

### 1.2 V3 想帮 Agent 解决的痛点

| 痛点 | Agent 现在遇到的困难 | V3 的辅助（非强制） |
|---|---|---|
| 研究状态散落 | 只有自由文本 GAPS/CHAIN/primitives，查"研究面覆盖了吗、某个接口试过什么、某原语从哪来"靠翻文件 | 攻击面图 + 探索图 + 结构化 ledger/证据索引，脚本自动生成视图和查询 |
| 上下文压力 | 每程重读大量文件；反汇编/dump/串口日志灌满会话 | `brief.sh` 情境简报、冷条目折叠、`blob.sh` 分段读取、`find.sh` 检索 |
| 长实验污染主会话 | 一次长实验的原始输出挤占上下文、打断研究主线 | 子 Agent / 子上下文做实验，主会话只收摘要与指针；`exp-brief.sh` 生成实验简报 |
| 昂贵实验重复 | 不记得之前是否试过同一接口/函数/崩溃特征 | 证据索引 + `find.sh` 跨状态检索；`compact.sh` 折叠旧线但原文可查 |
| 测试环境与工具调用繁琐 | 环境状态采集、重置、长任务后台化、观测 diff 每次手写 | `lab/`、`scripts/` 提供环境状态/观测/后台任务/协作锁等助手脚本 |
| 验收散落 | 每次自己拼观测命令，难以复用 | 提供观测/快照/对比助手与 `acceptance/check.sh`；**验收方案由 Agent 自行设计** |

---

## 2. 设计原则

1. **帮助优先，不限制**：工具的价值是减少重复劳动、暴露信息、方便调用；不替 Agent 做决定，不因格式/流程不合而阻塞研究。
2. **通用**：一切由 `TASK.md` 的目标、威胁模型和漏洞定义驱动；框架不内置特定产品/漏洞类型的规则。研究面 = 威胁模型下可触达接口的**全集**，由 Agent 从 TASK 推导并持续补充，不是白名单，也不被 TASK 的举例收窄。
3. **状态是记忆辅助**：图/表/索引帮助 Agent 和人看清全局；Agent 可以增删改条目、自由扩展字段；视图由脚本生成，单一真值源尽量简单。
4. **上下文只是缓存**：简报加载、冷条目折叠、原文永不删、按需回溯。
5. **轻量**：纯文件（MD/JSON/JSONL）+ bash/jq + 现有工具；无数据库、无常驻服务、无外部依赖；脚本幂等、可单独运行。
6. **验收由 Agent 设计**：Agent 依据漏洞目标与定义决定怎么验证、观测和重复；框架只提供信息与环境；TASK 最终判据和独立 Host 观测原则不变。
7. **反自证与安全红线**：最终验收只认 TASK 判据与独立观测器；Agent 自述、目标输出/崩溃不算；凭据、宿主私有信息不进会进 git 的文件和交付物。

---

## 3. 架构总览

```
TASK.md（冻结合同，人工）
   │
   ▼
主会话（Agent / planner，可选子 Agent）
   │
   ├─ 记忆/视图（都是纯文件 + 可选助手脚本）
   │    ├─ state/surfaces.json ──► SURFACES.md        攻击面图
   │    ├─ state/exploration.jsonl ──► EXPLORATION.md 探索图（目标/意图/事实/发现/摘要）
   │    ├─ CHAIN.md / GAPS.md                          自由文本主线与缺口
   │    ├─ primitives/*.md + INDEX.md                  原语笔记
   │    ├─ ledger.jsonl + evidence/INDEX.jsonl         事件账本 + 证据索引
   │    ├─ evidence/blobs/<sha256>                     原始证据（大文件）
   │    └─ state/DIGESTS.md                            冷条目摘要（视图）
   │
   ├─ 上下文助手
   │    ├─ scripts/brief.sh           每程/按需简报
   │    ├─ scripts/find.sh            跨状态检索
   │    ├─ scripts/blob.sh            大文件落盘/分段读取
   │    ├─ scripts/compact.sh         冷条目折叠
   │    └─ scripts/exp-brief.sh       子实验简报
   │
   ├─ 环境与工具助手
   │    ├─ lab/vmlab（已有）+ lab/ 环境状态/重置辅助
   │    ├─ scripts/observe.sh         通用观测快照/差分（uptime、boot_id、文件哈希、日志、进程…）
   │    ├─ scripts/job.sh             后台长任务：启动/看日志/等/停
   │    ├─ scripts/lab-lock.sh        协作式互斥（避免两个动态实验互相打架，可选）
   │    ├─ scripts/toolbox.sh         工具清单/常用调用模板（可选）
   │    └─ TOOLS.md                   分析工具说明
   │
   └─ 验收助手
        ├─ acceptance/check.sh        独立 Host 观测器标记判定（V2 已有，不变）
        ├─ acceptance/observe-*.sh    可选的观测采集模板
        └─ 验收方案由 Agent 自行设计并记录
   │
   ▼
run.sh / stop-guard.sh（保持 V2 行为；可选加非阻塞提醒）
```

一句话：**保持 V2 流水线，把 ARTEX 式的状态图/探索图和上下文工程做成 Agent 可随手取用的工作台，而不是新的审批和校验流程。**

---

## 4. 核心设计

### 4.1 攻击面图（`SURFACES`）— 帮 Agent 看全、看漏

对应 ARTEX 的资产图 + 覆盖度。

- 真值可放在 `state/surfaces.json`（或让 Agent 自选格式，助手脚本能读写即可）；`SURFACES.md` 是渲染视图。
- **口径**：研究面 = 威胁模型下可触达接口的全集，从 `TASK.md` 的威胁模型与授权边界推导；TASK 中列出的接口只是举例，不作白名单；研究中发现的新入口默认在范围内，Agent 随时追加。是否越界看授权边界（主机/网络），不看是否在表里。
- 条目建议字段（可增删）：

```json
{
  "id": "S-001",
  "name": "某个 guest 可达的队列接口",
  "category": "由 Agent 按威胁模型自定",
  "entry": "入口描述 / 函数 / 地址",
  "static_refs": ["binary@0x1234: ...", "src/file.c:120"],
  "state": "untested / recon / probing / has-primitive / blocked / exhausted（自由使用）",
  "primitives": ["P-007"],
  "exp_ids": ["E-0007"],
  "negatives": ["一句话负结论（含实验号）"],
  "next_hypothesis": "下一步想验证什么",
  "updated": "时间"
}
```

- 助手：`surface.sh add/list/update/render`，`surface.sh stats` 输出覆盖情况与"还没碰过的高价值接口"，只作展示；Agent 不看也行。
- 不内置任何具体产品的类别清单；Agent 可让脚本按 TASK 威胁模型生成一个**建议类别骨架**（并明确标注"这是提醒，不是白名单"），由 Agent 增改。

### 4.2 探索图（`EXPLORATION`）— 帮 Agent 记住"想到过什么、做过什么、推出什么"

对应 ARTEX 的探索图（节点/边/锚点/摘要），但用轻量文件实现：

- 存储：`state/exploration.jsonl`（追加写，脚本渲染 `EXPLORATION.md`）。节点类型可参考：
  - `goal`：想达成的子目标；`intent`：准备做的一条实验/尝试；`fact`：已确认的事实；`finding`：确认的漏洞/原语；`hint`：线索/待验证想法；`digest`：一段冷历史的摘要。
- 边（可选字段即可）：`spawns`（目标派生子目标）、`derived_from`（由此前事实推出）、`yields`（产出）、`proves`（证明/证伪某命题）；锚点 `surfaces: [S-001]` 关联到攻击面条目。
- 助手：`graph.sh add-node/add-edge/query/render`；查询示例："S-001 下的所有节点"、"P-007 的来龙去脉"、"某条链目前最弱/未验证的环节"。
- 与现有 `CHAIN.md` / `GAPS.md` 共存：
  - `CHAIN.md` 可以继续写人读的主链叙述，或由 `graph.sh` 从探索图生成链视图（含未验证环节提示）；
  - `GAPS.md` 继续记缺口与负结论，Agent 可在节点里用 `gaps` 引用。
- 原则：Agent 用多少写多少，不强制为每个实验建节点；但写进去的节点会被检索到，长期下来省去重复翻文件。

### 4.3 原语与事件账本（保持简单、可检索）

- `primitives/P-*.md` 继续是原语笔记；可选在文件头写 YAML frontmatter（`id/status/boundary/class/surface/trigger/static_basis/evidence/repro` 等字段任意增减）；`primitives/INDEX.md` 可由 `primitive.sh index` 生成。
  - 状态标签只是帮助 Agent 自己区分（如 `hypothesis / candidate / lab-assisted / strict / weaponized / dead`），不设脚本门禁；`primitive.sh new/update/list` 只是快捷方式。
- `ledger.jsonl` 继续通过 `scripts/log.sh` 追加，享受真实时钟；事件字段 Agent 可自由扩展（推荐 kinds：`prereg/experiment_start/result/negative/decision/primitive_update/surface_update/strict_run/note`，缺字段不拒绝，只原样记录）。
- 证据：`scripts/blob.sh add/cat` 把大输出落 `evidence/blobs/<sha256>` 并写 `evidence/INDEX.jsonl`（`sha256,size,exp_id,kind,desc,ts,path`）；`find.sh` 检索 ledger、索引、原语、surfaces、exploration 与 GAPS/CHAIN 关键词，帮 Agent 判断"这件事是不是试过"。
- 这些工具的目标是"**记下来将来找得到**"，不是"不按规定就不让写"。

### 4.4 实验环境与工具调用 — 让 Agent 更顺手

对应"给 Agent 测试环境和更好的调用 tools"：

1. **环境助手**
   - 沿用 `lab/vmlab`；可增补 `lab/` 通用助手：环境状态查看、按 TASK 的恢复流程一键执行、日志/控制台抓取、快照/恢复封装（具体命令按各实验室环境配置）。
   - `scripts/observe.sh baseline|diff`：通用只读观测采集（uptime/boot_id、进程、监听端口、关键文件 SHA256、dmesg/日志片段、目标存活探测等）。**采什么、怎么判断由 Agent 决定**；它只是省去手写采集命令，可用于任何漏洞类型的验收或排障。
   - `scripts/lab-lock.sh acquire/release`：协作式锁，避免同一时刻两个动态实验互相影响；不强制，Agent 认为不需要可不用。
2. **长任务管理**
   - `scripts/job.sh start <name> -- <cmd>`：后台跑长实验（长等待、编译、批量脚本等），日志落到 `runs/jobs/<name>/`；`job.sh status/logs/wait/stop` 方便轮询，不阻塞会话；对应 V2 "长实验放后台" 的纪律，但工具化。**fuzz 非必要不用**；确实必要时由 Agent 自行调用外部 fuzz 工具并用 `job.sh` 托管（见 §7）。
3. **工具与模板**
   - `TOOLS.md` 维护可用分析工具与命令模板；`scripts/toolbox.sh list/show` 可作为提示目录（gdb/r2/ghidra/capstone/pwntools/串口/抓包等），Agent 按需查。
   - 允许 Agent 把常用的分析/观测命令沉淀为 `scripts/tools/` 下的小脚本并在 `toolbox.sh` 注册，逐步形成自己的工具箱。
4. **大输出与工件**
   - 原始证据走 `blob.sh`；派生工件放 `runs/`（已有 gc 清理）；`runs/`、`evidence/blobs/` 已 gitignore。

### 4.5 上下文管理

- **`scripts/brief.sh`**：按需运行的简报（目标 ≤1.5–2k tokens），汇总：主链/最弱环、GAPS top、surfaces 覆盖概况、活跃原语、最近 ledger 事件、约束摘要（TASK 哈希/授权范围）、提醒、上次 HANDOFF 路径。Agent 可以只用它的一部分。
- **`scripts/compact.sh`**：把已 dead/refuted 的旧线折叠到 `state/DIGESTS.md`（摘要 + 实验号范围 + 原文指针），原文永不删；Agent 可按需展开或不用。
- **`scripts/blob.sh cat <sha> [offset] [len]`**：分段读取大证据，避免灌满上下文。
- **`scripts/find.sh`**：跨状态/证据/探索图检索。
- **子上下文/子 Agent**：
  - 主会话维持研究主线；遇到长实验、大输出或独立子问题，可交给子 Agent（干净上下文），通过 `scripts/exp-brief.sh` 生成简报（假设、已知指针、相关静态引用、产物路径、建议返回格式），子 Agent 把大输出落 blob 后只回摘要 + sha。
  - 静态分析类子 Agent 可并行；动态实验按环境条件尽量串行（可用 `lab-lock.sh` 协作）。
  - 是否隔离、何时隔离由 Agent 按上下文压力自行决定，不强制。

### 4.6 运行器与交接（保持 V2，不加硬校验）

- `run.sh`、`stop-guard.sh`、`.stop`/`.alldone`/`.halt` 语义保持 V2；**不新增**阻塞式 HANDOFF 校验。
- 可选小改进（不改变行为）：
  - `wrapup-check.sh` 由 `run.sh` 在回合前调用，接近预算/超时（或 `.wrapup` 存在）时在提示词前追加一句"先落盘结论与 HANDOFF 再继续"的提醒；纯提醒，不阻止。
  - `status.sh` / `stats.sh` 增加读取同源状态（surfaces/exploration/ledger/证据索引）的展示，方便人和 Agent 一眼看全局；指标只是视图，不用于考核或阻断。
- 交接仍写 `HANDOFF-*.md`（进展/结论/下一步/链状态/本程指标的建议格式见 §5.3，可自由调整）；Agent 可按自己习惯增删栏目。

### 4.7 验收：Agent 自主设计，框架提供辅助

- 每个漏洞的"成功"定义与观测点不同，验收必须由 Agent 根据 `TASK.md`、漏洞目标和威胁模型自己设计，并在研究记录中写清楚（如 `acceptance/PLAN-<task>.md` 或 HANDOFF）。可以参考 §4.8 的通用视角，但**不是强制模板**。
- 框架提供的是**观测与环境辅助**：
  - `acceptance/check.sh`（V2 已有，不变）：独立 Host 观测器标记匹配；
  - `acceptance/observe.sh`（新增可选）：baseline/diff 采集（uptime/boot_id、文件哈希、进程/端口、日志、存活探测），Agent 自己挑要看的项、自己定 PASS/FAIL；
  - `strict-run.sh`（可选模板）：把"准备干净环境 → 观测基线 → 按 Agent 给定的命令运行 → 事后采集 → 写记录"串成一个小助手，但检查什么、重复几次、nonce/标记怎么设计都由 Agent 提供；不满足它不阻止实验。
- 复现入口面向人/Agent 尽量简单：推荐 `python3 exploit.py --target <TARGET>` 一条命令；验收参数（如标记/nonce）由观测器侧与 Agent 设计的流程处理，不要求塞进利用 CLI（详见 §4.8）。
- 边界提醒（不是门禁）：研究期可以 `lab-assisted` 加速，但要在 ledger/原语里如实打标；最终交付与 TASK 验收以 `TASK.md` 为准；宿主私有信息不进入交付物。

### 4.8 高质量漏洞利用的通用视角（非强制）

> 这不是门禁或评分表，只是帮 Agent 思考"什么是好的利用"；一切以 `TASK.md` 和具体漏洞自身的目标与定义为准。

- **核心想法**：严格按"这个漏洞的目标和定义"来做——用该漏洞威胁模型内允许的手段，稳定、可重复地达成它定义的效果，不引入与定义不符的额外辅助或副作用，并尽量用最简单的方式复现。
- **由漏洞的目标和定义推导，而不是套固定清单**（不同漏洞标准不同，框架不内置某一类漏洞的专属规则）：
  - **效果是什么**：执行代码、越权读写、逃逸、信息泄露等，由漏洞定义的影响决定；证明方式与观测点也随定义变化。
  - **什么算实验室辅助/不符合定义**：由威胁模型决定。例（仅作说明）：逃逸类任务中，如果利用依赖事先在 host 侧观测 core/内存地址等宿主私有信息，就不是"仅从 guest 可达接口出发"的利用，不符合这个漏洞的定义；其他类型按同样逻辑自行推导。
  - **什么副作用不可接受**：由目标环境与场景决定。例如宿主崩溃、重启或挂起很容易被发现，也会打断连续实验；是否可接受、需要多稳定，由 Agent 根据漏洞目标和场景判断，并写进自己的验收设计。
  - **自包含与通用**：版本、偏移、地址、布局等尽量在运行期自行发现；不把某次实验的宿主私有常量、dump 派生地址写死；确实需要额外前提时写清理由。
  - **稳定与可重复**：在新鲜启动/干净环境中也能重复成功；对 ASLR、时间抖动、布局变化尽量不敏感；失败路径也不破坏环境。
  - **最小痕迹与可观测**：只做漏洞定义所要求的事，不留下不必要的持久残留；需要检查哪些宿主/目标状态（是否存活、是否重启、是否有残留）由 Agent 按目标定义设计。
  - **证据与因果**：能说明"确实是这个漏洞的效果"，而不是目标自身输出、偶然崩溃或环境噪声；是否使用独立 Host 观测器、如何记录，由 Agent 在 TASK 合同内自行设计。
- **复现入口（推荐形态）**：

  ```bash
  python3 exploit.py --target <TARGET>
  ```

  - 只有 `--target` 是核心参数；**不要** `--run-id` / `--nonce` / `--digest` 这类额外必填参数；验收标记如何产生与观测，由任务合同与 Agent 设计的验收流程决定，不绑定到利用 CLI。
  - 其余参数可选且有合理默认值，保持"一条命令能跑"；输出与退出码由 Agent 设计，建议简洁、失败可读；README 简单说明前置条件、命令、预期现象即可，不强制固定交付包结构。
  - 触发期间尽量不使用宿主动作/调试器/宿主机辅助；如确实需要，Agent 应意识到这属于 `lab-assisted`，在自己的验收设计中区分清楚，不要当作"严格在野"的结果。
- **验收由 Agent 自己设计**（与 §4.7 一致）：成功/失败判据、观测点、因果证明、重复次数、环境重置方式、副作用判断、记录方式均由 Agent 决定；框架工具只提供信息，不替 Agent 做决定。
- **可选的自问清单**（帮助思考，不是强制项）：
  1. 这个漏洞定义的效果是什么？我用什么证据证明因果？
  2. 如果放到真实在野条件，我的利用还成立吗？有没有依赖宿主侧或实验室独有的信息/动作？
  3. 会不会带来定义之外的副作用（崩溃、重启、挂起、残留、连带影响）？
  4. 别人能用一条命令复现吗：`python3 exploit.py --target <TARGET>`？
  5. 换一次启动、换一种内存布局/配置，还能稳定成功吗？
  6. 失败时环境安全吗？会不会把宿主/目标搞坏？
  7. 我的验收方式是否贴合这个漏洞的目标与定义？有没有更直接的证明方法？

### 4.9 文件与工具一览（都是助手，不是门槛）

```
state/surfaces.json → SURFACES.md        攻击面图 + 渲染视图
state/exploration.jsonl → EXPLORATION.md 探索图 + 视图
state/DIGESTS.md                         冷条目摘要（视图）
state/HINTS.md                           可选提醒（预算/失败循环提示等）
evidence/INDEX.jsonl                     证据索引
primitives/*.md + INDEX.md               原语笔记（可带 frontmatter）

scripts/brief.sh         情境简报
scripts/find.sh          跨状态检索
scripts/blob.sh          证据落盘/索引/分段读
scripts/compact.sh       冷条目折叠（视图）
scripts/surface.sh       攻击面图读写/渲染/统计
scripts/graph.sh         探索图读写/查询/渲染
scripts/primitive.sh     原语笔记快捷更新/索引（不校验不拒绝）
scripts/exp-brief.sh     子实验简报
scripts/observe.sh       通用只读观测 baseline/diff
scripts/job.sh           后台长任务管理
scripts/lab-lock.sh      协作式环境锁
scripts/toolbox.sh       工具提示目录
scripts/wrapup-check.sh  可选的预算/超时前提醒（run.sh 调用）
acceptance/observe.sh    可选观测采集助手（或与 scripts/observe.sh 合并）
acceptance/strict-run.sh 可选流程模板（Agent 提供验收设计）
```

修改（尽量小）：`scripts/log.sh`（可选扩展字段，不拒绝）、`stats.sh`/`status.sh`（读新视图）、`run.sh`（可选 wrap-up 提醒）、`prompts/` / `CLAUDE.md` / `README.md`（介绍助手工具，不新增硬规则）。`TASK.md`、`acceptance/check.sh`、`ACCEPTANCE.md` 原则、凭据策略不变。

---

## 5. 数据结构示例（可自由扩展）

### 5.1 探索图节点（`state/exploration.jsonl`）

```json
{"ts":"2026-12-22T15:10:00+08:00","kind":"intent","id":"I-012","surface":"S-001","goal":"验证队列索引是否存在边界缺失","hypothesis":"...","static_basis":["binary@0x1234: mov [rax+rcx*8], rdx","src/file.c:210"],"observable":"...","status":"open"}
{"ts":"2026-12-22T15:40:12+08:00","kind":"fact","id":"F-031","derived_from":["I-012"],"surface":"S-001","text":"...","evidence":["sha256:<...>"],"boundary":"lab-assisted"}
```

### 5.2 原语笔记（frontmatter 可选）

```yaml
---
id: P-007
status: candidate
boundary: strict-candidate   # strict / strict-candidate / lab-assisted，Agent 自行标注
class: oob-write
surface: S-001
static_basis: ["binary@0x1234: ...", "src/file.c:210"]
evidence: ["sha256:<...>"]
source_exp: E-0102
---
# P-007 说明
正文自由写：触发条件、观测现象、限制、下一步。
```

### 5.3 HANDOFF 示例（建议格式，可改）

```markdown
# HANDOFF-2026-12-22-<主题>

## 进展
## 结论 / 负结论
## 下一步
## 链状态
- 主线: C1 ...; 最弱/未验证环节: ...
- 本程变化: ...
## 本程指标（可选）
## 证据与指针
```

### 5.4 利用复现入口（推荐）

```bash
python3 exploit.py --target <TARGET>
```

其余参数可选、有默认值；不要求 `--run-id/--nonce/--digest`。

---

## 6. 实施路线图（小步、可停、可不用）

| 阶段 | 内容 | 产物 | 验证方式（非门槛） |
|---|---|---|---|
| **P0 记忆助手** | `surface.sh` + `SURFACES`；`graph.sh` + `exploration.jsonl`；`brief.sh`；`find.sh`；`blob.sh` + `evidence/INDEX.jsonl` | 可运行脚本 + 视图 | 新会话能靠 `brief.sh` 快速恢复；`find.sh` 能命中旧实验 |
| **P1 环境与工具助手** | `observe.sh`（baseline/diff）、`job.sh`、`lab-lock.sh`、`exp-brief.sh`、`toolbox.sh`；`vmlab` 小增补 | 环境/任务/观测助手 | 长任务后台化可轮询；观测 diff 可复用一个命令得出 |
| **P2 上下文与运行器小改进** | `compact.sh` + `DIGESTS.md`；`wrapup-check.sh`（可选提醒）；`status.sh`/`stats.sh` 读新视图 | 摘要视图 + 提醒 | 折叠后原文仍可检索；run.sh 行为与 V2 一致（除提示外） |
| **P3 验收助手（可选）** | `acceptance/observe.sh`、`strict-run.sh` 模板；Agent 自写验收方案示例 | 观测/记录模板 | Agent 能按任意漏洞定义自行拼验收流程；不改变 TASK 判据 |

冒烟验证：每阶段用 `PROMPT_DIR=prompts ./run.sh 0.2`（或 `prompts/smoke-*.md`）+ 临时任务跑小循环，确认 V2 的 resume/stop-guard/empty-leg 行为不受影响。

---

## 7. 非目标与反模式

1. **不做平台化/服务化**：不引入数据库、Web 前端、常驻守护、N-worker 并发调度；保持纯文件 + 轻量脚本。
2. **不做硬约束**：不写阻塞式校验门禁、不强制固定流程与评分表、不因字段缺失拒绝写回；Agent 可自由采用或忽略助手。
3. **不内置特定漏洞类型规则**：框架对任务保持通用；所有"什么算好利用/怎么验收"由 Agent 从 TASK 和漏洞定义推导。
4. **不放松安全红线**：TASK 冻结、独立观测、授权边界、凭据与宿主私有信息纪律不变。
5. **不搞第二份需要维护的真相**：视图（SURFACES.md/EXPLORATION.md/INDEX.md/DIGESTS.md）由脚本从单一数据源生成。
6. **fuzz 非必要不用**：fuzz 很耗 CPU/时间与语料管理，崩溃去重和每次环境重置成本高，对当前以深度推理和定向实验为主的节奏不划算。V3 默认不集成、不主动启动 fuzz；只有在具体任务中确实必要（例如需要大面积覆盖未知解析面且没有更好的定向假设）时，才由 Agent 自行选择外部 fuzz 工具并通过 `job.sh` 后台托管，后续需要时再考虑作为可选插件。

---

## 8. 成功判据（V3 是否真的帮到 Agent）

1. 新会话能通过 `brief.sh`/视图快速恢复关键状态，不用全量重读文件。
2. 能快速回答"研究面哪里没碰过""某接口/函数/崩溃特征以前试过什么""某原语从哪来"。
3. 大输出/长实验不再淹没主会话；原始证据可检索、可按段读取。
4. 环境观测、重置、后台任务、工具调用有现成助手可用，减少手写重复命令。
5. Agent 能按任意漏洞定义自行设计并执行验收，不需要框架规定死流程。
6. V2 的运行器行为、冻结合同和验收判据保持不变。

---

## 9. 与 V2 的兼容与迁移

- 所有 V2 文件与脚本继续可用；新脚本都是可选的，按需逐个引入。
- 旧 `GAPS.md` / `CHAIN.md` / `primitives/*.md` 保持原样可读；`surface.sh` / `graph.sh` 可以从现有文件或从空开始，由 Agent 逐步补图；`primitive.sh index` 可给旧笔记补索引。
- `ledger.jsonl` 旧事件原样保留；新字段自由扩展。
- 建议先落地 P0（状态与检索助手），再按实际使用体验推进 P1/P2；P3 按任务需要选用。

---

## 附录 A：V2 核实记录（2026-12-22，对照 `794c69b`）

- 本方案基于 `C:\Users\Kevin\Desktop\thesis\V2\vm-research-agent`（main @ `794c69b`）核实；同目录 `vm-research-agent - 副本` 与主仓库仅差 `README.md` 与新增 `privacy-review/`。
- 已核实：`run.sh` 多程接力/三层防线（`--permission-prompts none`、`TURN_TIMEOUT` 默认 5400s、`timeout -k 60 -s INT`、`--resume`、空转程 3 次 `.halt`、`env -i` 清洁环境）；`stop-guard.sh` `.stop`/`.alldone` 需最新 HANDOFF ≥200 字节、`CAP=6`；`scripts/log.sh` 用系统 `date -Is` 覆盖 `ts`；`scripts/` 现有 4 个脚本无命名冲突；`extend-watch.sh`/`quota-watch.sh` 仅在 runner 退出后接管，不注入提示词；`.claude/settings.example.json` 只配置 Stop 钩子；`.gitignore` 已忽略 `runs/`、`evidence/blobs/`、`.claude/state/` 等，`state/` 与 `evidence/INDEX.jsonl` 默认会被跟踪；`acceptance/check.sh` 用 `grep -Fqx "$RUN_ID:$NONCE:$DIGEST"` 精确整行匹配；`lab/vmlab` 现有子命令 `esx/host/guest-state/guest-on/guest-off/guest-restart/recovery/gc/doctor`；仓库已有 `prompts/smoke-boot.md` / `smoke-continue.md`。
- 落地前待实测：子 Agent 在 `-p` + bypassPermissions 下的可用性与权限继承；`flock`（若缺失可将 `lab-lock.sh` 退化为 `mkdir` 锁）；`state/` 是否希望纳入 git（当前 `.gitignore` 未排除）；`scripts/` 新建目录需 `mkdir -p`（`run.sh` 目前只建 `runs` 与 `.claude/state`）。
