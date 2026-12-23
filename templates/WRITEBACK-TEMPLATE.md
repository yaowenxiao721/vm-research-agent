# 写回卡（事实 / 发现 / 负结论）

> 目标：让 `wb find`、`wb graph query`、`wb exp-brief --topic` 能检索到；让子代理能查重；让主 Agent 能直接复用。

## 必填检索要素

- `surface`：入口 ID，如 `S-001`（未知写 `surface=unknown` 并说明）
- `symbol / interface`：函数名、ioctl 号、字段名、协议字段、结构名
- `static_refs`：文件:行号、反汇编地址、结构偏移
- `exp_id`：实验编号，如 `EXP-12`（实验相关记录必填）
- `boundary`：`strict` / `lab-assisted` / `unverified`
- `target_state`：`fresh-boot` / `primed` / `restored` / `unknown`（strict 结论必须 fresh-boot 或可复现 priming）
- `evidence`：`sha256:...`
- `claim`：一句话结论，含可搜关键词

禁止把 `test` / `debug` / 临时探针写入 ledger；实验记录用 `./wb record` 并带 `--request-id`，发现/负结论用 `--derived-from` 连到相关节点；本地沙箱/valgrind 结论只能 `lab-assisted`/候选，需目标复验后才可晋升 strict。

## fact / result 示例

```bash
./wb record --kind result \
  --surface S-001 --exp EXP-12 \
  --text "handle_ioctl 字段 len 缺少上界检查: static_refs=src/dev.c:412, objdump=0xffffffff81234567; claim=len 未检查上界可触发 0x20 字节 OOB write; boundary=strict; target_state=fresh-boot" \
  --evidence sha256:<sha> \
  --derived-from I-001 \
  --request-id exp12-result
```

## finding 示例

```bash
./wb record --kind finding \
  --surface S-001 --exp EXP-12 --primitive P-003 \
  --text "P-003: handle_ioctl len 越界写; static_refs=src/dev.c:412; boundary=strict; target_state=fresh-boot" \
  --evidence sha256:<sha> \
  --derived-from I-001 \
  --request-id exp12-finding
```

## negative 示例

```bash
./wb record --kind negative \
  --surface S-001 --exp EXP-12 \
  --text "路径 A 需要 admin 权限，当前不可达; target_state=primed" \
  --preconditions '{"need":"admin","port":443}' \
  --reopen-if "拿到 admin 凭据或开启调试口" \
  --evidence sha256:<sha> \
  --derived-from I-001 \
  --request-id exp12-negative
```

## 原语

```bash
./wb primitive set P-003 status=partial summary="handle_ioctl len 越界写" boundary=strict evidence=sha256:<sha>
./wb primitive index
```

原语正文按 `templates/PRIMITIVE-TEMPLATE.md` 填写能力表；`--primitive` 只引用，不自动改 Markdown。
