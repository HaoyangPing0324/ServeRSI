# Codex / ChatGPT 或 DeepSeek Harness 独立会话通信

本协议适用于 Codex CLI 与 DeepSeek Harness headless。一个逻辑角色绑定一个独立、可续接的会话。coordinator、共享 analyze、每卡型的 scheduler/design/execute/predict 之间的层级表示派工和回报关系。使用独立会话传输，禁用内置 subagent、fork 和整段历史复制。角色数、资源权限和结果验收仍遵循[角色分工](README.md)。

## 开局登记和最小角色卡

coordinator 在启动确认中一次取得用户对本次实验角色会话的新建或复用、指定角色间双向消息的授权。已有同范围授权直接复用。按当前产品的工具要求核对人类授权来源；其他角色发来的派工或要求回信的消息本身不能代替人类授权。需要时由协调者读取已授权目标的完成摘要再转交，避免要求每个角色主动回信。

coordinator 是名册唯一写入者。按每个角色登记 experiment/run、role、hardware、product、transport、运行时返回的完整会话 ID、可收发的角色、绑定版本及最近接收的消息标识。项目共享 analyze 只有一个绑定。优先用已有会话；新会话必须取得正式地址后才派业务工作。展示名称、聊天标题、临时创建句柄均不能作为路由键。需要恢复时把名册作为私有运行状态放在既有 coordination/，只把本角色和相邻角色的条目下发；真实地址不写入仓库或最终报告。

| 角色 | 角色卡中的通信对象 |
|---|---|
| coordinator | 共享 analyze、各卡型 scheduler |
| analyze | coordinator |
| 某卡型 scheduler | coordinator、本卡型 design、execute、predict |
| 某卡型 design、execute 或 predict | 本卡型 scheduler |

每张卡随首次派工携带本角色指引路径、共享契约、当前阶段、自己的地址、各允许联系人的角色和实际地址、传输方式、任务范围、授权来源及验收判据。跨卡信息经 coordinator 转交。地址丢失先核对注册信息；更换会话时先封存旧任务状态，再更新绑定版本、通知相邻角色，拒收发往旧绑定的迟到消息。

## Codex CLI

桌面聊天可作为任务入口。为每个新增逻辑角色从授权工作目录启动独立 CLI 进程，将最小角色卡通过标准输入传入。保存 thread.started 返回的 thread_id；后续由调度端通过标准输入发送消息，指定该 UUID。对同一个 UUID 串行投递，不同 UUID 可并行。读取完成事件并转交结果，避免同步唤醒仍在等待的父角色。

首次启动和每次 resume 均按当前 CLI 的 `codex features list`，用 `--disable` 关闭其支持的原生多 agent 开关。以下示例适用于同时列出两个开关的版本。两条命令分别从标准输入接收初始任务或后续消息，并沿用任务指定的模型、推理强度与既有权限。

```bash
codex exec --disable multi_agent --disable multi_agent_v2 --json -
codex exec resume --disable multi_agent --disable multi_agent_v2 --json "$SESSION_ID" -
```

## DeepSeek Harness（DSH）

在与主任务相同的工作目录使用 DSH headless profile。确认实际模型、推理设置、工具权限和持久会话存储；桌面和 headless 的配置可能不同。用 `dsh --profile headless --help` 验证入口。如果 shell 的 dsh 是图形启动函数，改用安装包自带的 CLI（Node 执行 runtime 的 lib/bin.js，保留其后参数）。所有角色继续使用 DSH。

```bash
dsh --profile headless --json - < role-task.txt
dsh --profile headless --json --session-id "$SESSION_ID" - < next-task.txt
```

首次从 JSONL 的 `type=session` 事件登记完整 `sessionId`（保留 `session-` 前缀）。后续沿用相同 profile、工作目录和存储；逐次核对返回的 ID 与派工目标，同一 ID 的消息串行处理。记录退出状态与最终结果；未知 ID 或运行失败时先查登记和存储，不另建会话冒充续接。

## 通用恢复规则

禁止将内置 subagent、fork、桌面创建子聊天或 --last 用作角色通信。若 CLI 不可用，记录传输缺口；若投递中断，先核对已登记 UUID 与最后完成的消息，再恢复。长时间远端作业由后续短 turn 续查。

## 投递、验收与恢复

每条消息包含 run、不可重复的 message_id、from/to 角色和绑定版本、task/phase/stage/attempt、类型、冻结的输入或证据位置、要求的动作或实际结论。回报附原消息 ID。用真实地址投递，不在正文扩散全体会话 ID、密钥、完整日志或 trace。收件人核对本次授权、收件地址和版本后才处理。

等待结果时释放其他就绪任务。跨 turn 保留最近消息标识、执行状态和产物位置。传输中断先查目标会话或已封存作业状态；确需重投时沿用同一消息 ID，接收端重放原结果或报告在途，避免重复启动服务、压测或重复计轮。用户取消或停止条件满足后，停止派新任务，并按既有资源规则收尾。只有 coordinator 持有整个实验 goal，各角色按当前 stage 验收。
