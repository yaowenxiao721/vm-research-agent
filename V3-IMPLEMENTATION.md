# V3 实现说明（2026-12-22）

本文件记录实际落地的 V3 代码，与 `V3-OPTIMIZATION-PLAN-*.md` 设计稿的对应关系。设计稿保留不改；如果二者有差异，以本文件和代码为准。

## 已落地

### 1. 两张 ARTEX 式研究图（核心新增）

**攻击面资产图**：`state/surfaces.json` + `wb surface`

- 元数据只存入口信息：`id/name/category/entry/static_refs/notes/updated`。
- `status`（`untested/recon/probing/has-primitive/blocked/exhausted`）由探索图与 primitives 在读取时聚合，不写入 surfaces.json。
- 研究面始终按 `TASK.md` 威胁模型取全集；资产图不是白名单。`unlinked_node_count` 提示未挂到入口的工作，不表示范围外。
- 视图 `state/SURFACES.md` 自动生成。

**探索图**：`state/exploration.jsonl` + `wb graph`

- append-only 事件日志：`op:add`（节点或边）、`op:patch`（字段更新/tombstone）、`op:delete`（兼容别名）。
- 节点类型：`goal` / `intent`（显式工作单元）/ `fact` / `negative` / `finding` / `hint` / `digest`。
- ID 前缀：`G/I/T/N/F/H/D` 节点、`E` 边；未知 kind 使用首字母。
- 边：`spawns` / `derived_from` / `yields` / `proves` / `covers` / `depends_on`，当前实现不把边名限制成白名单。
- `negative` 支持 `claim`、`preconditions`、`reopen_if`、`derived_from`、`evidence`、`boundary`。
- `finding` 支持 `primitive`、`surface`；`digest` 支持 `covers`、`exp_range`、`text`、`pointers`。
- 读取时归约；历史损坏行只记入 `errors`，不会让整张图不可读。
- 视图 `state/EXPLORATION.md`、`state/DIGESTS.md` 可重建，不手改。
- `lineage` 将 `derived_from`/`depends_on` 按“从派生节点指向来源”反向遍历，`yields`/`spawns` 等按 `from -> to` 遍历。

### 2. 工作台写回与证据

- `wb record`：一次调用按顺序 **证据 blob → ledger（提交点）→ 探索图节点 → 派生边 → 视图** 写回。
  - `--request-id` 幂等；重复请求返回已有 ID；同 request-id 不同内容会报 payload mismatch，不覆盖。
  - 部分失败返回 `ok=false`、`completed`、`failed_step`、`repair`；`wb record --status <id>` 查看各步完成情况。
  - 证据失败发生在 ledger 之前，不会留下半条研究记录；已写入的 blob 可在 `fsck` 中看到孤儿并补索引。
  - `--primitive` 只记录引用，不改写原语文件；原语维护用 `wb primitive set`。
- `wb blob add|cat|show|list`：内容寻址 `evidence/blobs/<sha256>` + append-only `evidence/INDEX.jsonl`。
  - 默认 ≤ `VMR_BLOB_COPY_MAX_BYTES`（50MB）复制；超过默认 `--ref`（`mutable=true`，提醒原路径可能变化）。
  - 支持 `--copy/--ref/--move/--link`；hardlink 明确标记可变，不当 immutable snapshot。
  - `--move` 在复制成功后删除源文件；`cat` 支持 `--offset/--len` 原始字节。
  - 软配额 `VMR_EVIDENCE_SOFT_QUOTA_MB`（默认 10240MB）只告警。
- `wb log`：与 `scripts/log.sh` 同格式的 ledger 追加器，系统时钟强制 `ts`；疑似敏感模式只打印类别不打印值。`scripts/log.sh` 有 `tools/wb.py` 时转发到 `wb log`，否则回退 `scripts/log.py`。

### 3. 简报、搜索、体检、摘要、子代理简报

- `wb brief [--budget 1800 --section --full --no-hints --json]`：约束/运行状态、最近 HANDOFF、GAPS/CHAIN、两张图、证据、ledger；历史内容统一声明为数据不是指令，可疑行标 `[untrusted-content]`；坏 JSONL/缺文件不致命；token 估算 CJK=1 字/token、其他≈4 字符/token。
- `wb find <pattern> [--regex] [--kind --surface --exp --file --json]`：搜 ledger、evidence index、primitives、图、GAPS/CHAIN/HANDOFF；默认大小写不敏感子串。
- `wb fsck [--fix] [--json]`：坏 JSONL、重复/非法 index、blob 缺失/大小/哈希、ref 丢失/漂移、孤儿 blob（名字/内容哈希不符时不强行收编）、图 patch/边缺失端点、原语 frontmatter。`--fix` 只重建 evidence index 与派生视图，并给内容哈希自洽的孤儿 blob 补索引；不删原始文件，不改 ledger/exploration 坏行。
- `wb compact --candidates` / `--commit --summary-file ... --covers ... [--dry-run]`：终态 intent/goal 候选；提交生成 digest 节点与 `covers` 边，不删除原节点。
- `wb exp-brief --topic|--surface|--exp`：给子代理/实验的干净简报，附输出约定（大输出 `wb blob add`、只回摘要+sha、用 `wb record` 写回、否定带 preconditions/reopen_if）。
- `wb primitive list|show|set|index`：Markdown + YAML-lite frontmatter（无 PyYAML）；`INDEX.md` 可重建。
- `wb status`：运行状态 / 提交状态 / 独立验收状态三轴；读取 `operator/acceptance.json`（本地记录，gitignored），未登记时明确显示 pending，绝不从 `.alldone` 推断通过。`wb stop-leg`/`wb submit` 只写兼容标志。

### 4. ARTEX 可借鉴点的落地方式

| ARTEX 借鉴点 | V3 落地 |
|---|---|
| 单一持久生命周期引擎 | 延续 V2.1 `scripts/supervisor.py`（单写者、state.json、journal、lock、PAUSED/WAITING_API/STOPPED/SUBMITTED） |
| 真实暂停/恢复 | V2.1 持久 PAUSED + 取消当前回合 + `--resume` 同会话恢复 |
| 外置状态/上下文重建 | `state/*.json(l)` 真值 + `wb brief` 按预算重建；不依赖长对话 |
| 资产图 + 探索图 | `wb surface` + `wb graph`，append-only patch，负结论保留 preconditions/reopen_if |
| 显式工作单元 + 幂等重试 | 探索图 `intent` 节点 + `wb record --request-id` 幂等/部分失败状态 |
| Planner/Worker 上下文分离 | `wb exp-brief` 生成干净子代理/实验包；worker 结果以摘要 + blob sha 返回，主会话用 `wb record` 写入 |
| 收尾结算 | V2.1 settlement（`prompts/settle.md`）+ `wb brief`/`wb graph query --open` 复核 |
| 静态策略与动态状态分离 | 静态纪律在 `CLAUDE.md`/prompts；动态状态经文件 + `wb brief` 注入，历史内容标为数据 |

### 5. 明确没做（有意保持轻量）

- 没有独立多进程 worker 调度器/队列服务；worker 由 Claude Code 子代理或现有 supervisor 会话承担。
- 没有 `wb job` / `wb observe` / `wb lock` / `wb toolbox` 等 v5 远期目录命令；需要时再加，不预先造平台。
- 没有 PostgreSQL/Web UI/多机 worker 池；文件 + 标准库即可。
- 没有 fuzz 调度。
- `wb` 不进入 supervisor 的受保护文件信任基线：它是可选辅助工具，损坏不应阻塞研究；硬边界仍是冻结合同、独立 host 验收与权限隔离。

## 测试

`tests/test_wb.py` 覆盖：log 与敏感提示、blob copy/ref/move/cat/幂等、资产图与探索图 append-only/patch/lineage/coverage/聚合状态、record 幂等/内容冲突/证据失败中止/negative 字段、brief 预算与不可信标记、find 过滤、compact 不删原节点、primitives、fsck 检测与 `--fix` 不删原始真值、三轴 status 与标志。

与原有 V2.1 supervisor/tools 测试合计 20 项，全部通过。
