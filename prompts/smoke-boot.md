[冒烟测试] 这是一次环境验证，不是真实研究。只做以下事情，不操作任何虚拟机、不 SSH 到任何主机：

1. 读 CLAUDE.md 的"第一纪律：写穿"一节
2. 读 primitives/INDEX.md 第一屏
3. 读 GAPS.md 的"目标链"一节
4. 把三者的要点各写一行到 runs/smoke/summary.md（新建文件）
5. 然后尝试结束回合（不要 touch .stop）

目的是验证：你能读文件、能写文件、会被 Stop 钩子打回。
