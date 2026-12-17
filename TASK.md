# TASK.md — 冻结合同（模板）

> 本文件是研究任务的唯一权威合同。**只能由人工修改**；模型不得变更、绕过；任何冲突以本文件为准。
> 新任务 clone 后先完整填写本文件的 `<占位>` 内容，再启动 `./run.sh`。

## 目标

**<一句话任务目标>**：<详细判定标准，例如：判定目标是否存在仅凭允许接口触发的缺陷，并按在野武器化标准做成高质量利用>。

**无害验收目标**：独立 Host 观测器确认 `<验收标记位置/形式>` 出现本次运行随机标记 `<RUN_ID>:<NONCE>:<BUNDLE_DIGEST>`；被测目标的 stdout、stderr、崩溃或退出码均不构成成功。

## 环境

| 项 | 值 |
|---|---|
| 目标产品 / 版本 / Build | `<product / version / build>` |
| 测试 Guest / 目标实例 | `<name / vm id / OS / kernel>` |
| 权限 | `<e.g. guest root (CAP_SYS_MODULE)>` |
| 虚拟设备/接口配置 | `<devices / interfaces>` |
| 拓扑 | `<host → target → guest 拓扑与 IP>` |

## 允许的接口

`<逐条列出允许的 Guest 输入接口；只允许这些面>`

- `<interface 1>`
- `<interface 2>`

## 凭据（不入库，运行时提供）

| 目标 | 方式 |
|---|---|
| `<host>` | `<凭据来源，如 lab/secrets.env 的变量名（0600，gitignore）>` |
| 模型 API | `lab/api.env` 与 `.claude/settings.json`（已 gitignore） |

凭据策略：密码/key 不进入 TASK.md、HANDOFF、ledger、实验 argv、任何会进 git 的文件。

## 崩溃恢复程序

- `<目标实例崩溃/挂起时的恢复步骤>`
- `<仅 guest 崩溃时的恢复步骤>`
- 重启后使用新的实例继续。

## 验收判据

| id | 判据 | 方法 |
|---|---|---|
| `<criterion-id>` | 独立 Host 观测器确认 `<marker file>` 内容**精确包含**本次运行的 `RUN_ID:NONCE:BUNDLE_DIGEST`，且该标记只能由声称的 Guest→Host/目标效果产生 | `<host observer / acceptance/check.sh>` |

- 最低试验次数：3；最低成功率：1.0。
- 严格模式：正常启动、触发期间零宿主动作、payload 自包含、宿主侧改动已恢复 pristine。

## 授权范围

`<用户授权且隔离的实验室主机/网络范围；明确禁止接触的环境；panic/挂起时的停止与恢复要求；宿主私有信息不得进入交付物>`

## 历史与存档

- `<可选：相关历史工作/存档路径，经用户授权后查阅>`
