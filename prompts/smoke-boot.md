[冒烟测试] 这是一次环境验证，不是真实研究。只做以下事情，不操作任何虚拟机、不 SSH 到任何主机：

1. 读 `CLAUDE.md` 的"第一纪律：写穿"一节
2. 读 `primitives/INDEX.md` 第一屏
3. 读 `GAPS.md` 的"目标链"一节
4. 如果 `runs/smoke/summary.md` 不存在：把三者要点各写一行到该文件，然后正常结束本回合（不要 touch `.stop` / `.alldone`）——supervisor 会用 `--resume` 在同一会话续跑。
5. 如果 `runs/smoke/summary.md` 已经存在（说明已经换到新 leg）：追加一行"新会话/新 leg 验证 OK：<当前时间>"，写一份至少 200 字节的 `HANDOFF-smoke.md`，然后 `touch .alldone` 提交并结束。

目的是验证：文件读写、同会话续跑、`.stop` 换新会话、HANDOFF 与 `.alldone` 提交。
