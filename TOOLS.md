# TOOLS.md — 已安装的分析工具与用法

> 全部在 Agent 的 PATH（`~/.local/bin`、`/usr/bin`）内，supervisor 启动的净化环境会话也能用。
> 原则：静态定位优先（gdb/r2/capstone/Ghidra），动态验证其次；工具输出只作证据，最终判据仍以 `TASK.md` 为准。

## 系统工具

| 工具 | 版本 | 用途 |
|---|---|---|
| `gdb` / `gdb-multiarch` | 15.1 | 二进制/核心调试；`gdb-gef` 带 GEF 增强 |
| `radare2` (`r2`) | 5.5.0 | 反汇编、xref、函数图、脚本化分析 |
| `objdump` / `readelf` / `eu-readelf` | binutils / elfutils | 段/符号/重定位/反汇编 |
| `patchelf`, `strace`, `ltrace`, `file`, `xxd` | — | 通用 |
| `java` (Temurin) + Ghidra `analyzeHeadless` | 12.2 | 全量反汇编/CFG/反编译器（headless） |

## Python（系统 `python3` 直接 import）

`capstone`、`keystone`、`unicorn`、`pwntools`、`pyelftools`、`lief`、`ROPgadget`、`ropper`、`checksec`、`binwalk`。

## 常用命令模板

```bash
# r2 反汇编某地址范围
r2 -q -c 's 0x<ADDR>; pd <N>; q' <binary>

# r2 找 xref
r2 -q -c 'aaa; axt @ 0x<ADDR>; q' <binary>

# objdump / readelf
objdump -d --start-address=0x<START> --stop-address=0x<END> <binary>
readelf -r <binary> | head

# capstone 片段解码
python3 - <<'PY'
from capstone import *
code = open('<blob>','rb').read()
for i in Cs(CS_ARCH_X86, CS_MODE_64).disasm(code, 0):
    print(hex(i.address), i.mnemonic, i.op_str)
PY

# gdb 看 core
gdb -q -ex 'info registers' -ex 'x/16gx $rsp' <binary> <core.elf>

# ROP gadget / 保护检查
ROPgadget --binary <binary> --only 'pop|ret' | head
checksec --file=<binary>

# Ghidra headless（项目放 /tmp 或 ~/tools/ghidra-projects）
ghidra-analyzeHeadless ~/tools/ghidra-projects proj -import "$PWD/<binary>" \
  -postScript /path/to/script.py -deleteProject
PY
```

## 注意事项

- Ghidra 项目/反编译输出体积大，不要放进 `evidence/`；放 `/tmp` 或 `~/tools/ghidra-projects/`。
- 大体积派生工件（core/dump 解包）放 `runs/` 并定期清理；原始证据记 sha256 引用。
- 所有静态结论必须能被动态证据或第二种静态方法复核；注意区分不同二进制/模块的同址代码。
- 工具仅用于授权实验室分析；严格判据以 `TASK.md` 为准。
