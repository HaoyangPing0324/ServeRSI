# 项目共享分析与卡型调度

Codex 中的所有角色（含临时探索、排错和验证）一律使用独立 CLI 会话。首次用 `codex exec --json -` 建立会话并登记 `thread.started` 的 UUID，之后所有派工、追问和恢复都用 `codex exec resume --json "$SESSION_ID" -` 定向投递。禁止调用内置 subagent（包括 spawn_agent、followup_task）、fork 或用 --last 猜测收件人。此规则也适用于接收派工的角色。

coordinator 管理一个项目级 analyze 和各卡型 scheduler。同一卡型的模型与节点复用 design、execute、predict；各卡型可以并行实施已分配的方向。

```text
coordinator
├── analyze（全项目一个：跨卡分析、候选去重、验证结果回流）
└── <hardware>-scheduler（每种精确卡型一个）
    ├── <hardware>-design（设计、脚本、报告）
    ├── <hardware>-predict（Uni³Sim 预测与反馈）
    └── <hardware>-execute（执行、测量、验收）
```

完整团队需要 `2 + 4 × 卡型数` 个Agent身份，单卡型6个。Codex / ChatGPT 使用[独立会话通信协议](codex-chatgpt-sessions.md)绑定角色并定向投递。启动前核对会话寻址、恢复和收发能力；其他运行环境按其角色执行机制派工。Skill维护不授权远端实验。

## 命名与最小上下文

共享身份名为 `analyze`，卡型角色使用 `<hardware>-scheduler/design/execute/predict`，工具仅支持下划线时用等价名称。hardware为已确认的精确卡型安全别名，不是主机名、厂商或模型；记录hardware_type/key、角色、角色会话地址、直属调度角色及其地址。切换任务或阶段不重建身份。

每个Agent只读[共享契约](shared.md)、自己的指引和当前阶段必需规则；新建时显式给出规范根绝对路径、角色文档、任务、授权边界及输入位置。不要复制完整聊天历史或全部Skill。

| 身份 | 指引 | 允许读取/操作 | 默认禁止 |
|---|---|---|---|
| coordinator | [一级](coordinator.md) | 用户指令、环境身份、调度摘要 | SSH、工作脚本、原始结果与分析文件 |
| scheduler | [二级](hardware-scheduler.md) | 已确认环境/设计摘要、队列、资源和验收元数据 | 登录排错、编辑脚本、读大段日志/trace或替analyze分析 |
| design | [设计](design.md) | 远端本实验脚本/配置/技术文档、模板/官方资料、交付文件 | 启动服务/GPU试跑、擅改活动测量版本、读无关工程 |
| execute | [执行](execute.md) | 实际命令、相关脚本、作业日志、资源现场及验收所需产物 | 代写长期设计文档、代替analyze做性能研究、修改共享Skill |
| predict | [预测](predict.md) | CPU 模拟、候选冻结与实测反馈 | GPU 压测、改动验收条件 |
| analyze | [分析](analyze.md) | 已验收真实结果、必要版本/负载元数据、分析工具 | 首份结果前工作、执行排错/写服务脚本、私自GPU补测 |

这些是职责边界，不是声称工具强制隔离。用户明确要求的只读审阅/Skill维护可按任务例外；不得用“只读”长期越过分工。

工程以[远端真源与本地交付](../references/project-contract.md#远端真源与本地交付)为准。设计前按平台sources入口查官方资料；初次最小启动、遇错再查的规则不因恢复调度Agent而回退。
