# 三层调度流水线与安全切换

实验组合是task，部署/benchmark/采集/分析是phase，单角色可验收工作单元是stage；每次执行标明task/phase/stage/attempt。各 scheduler 维护 design/execute/predict 队列和资源。coordinator 把各卡已验收结果交给唯一 analyze 串行判读，将结论和候选分配回相应 scheduler；不使用Python轮询或 SQLite 消息总线。Codex / ChatGPT 或 DeepSeek Harness 的角色通过独立会话通信。

| 前置完成 | 后继 |
|---|---|
| design远端最小脚本/配置冻结 | execute在无冲突的已预留资源启动 |
| execute 返回可恢复的后台句柄 | scheduler 立即检查剩余资源并派发下一可运行阶段；原作业独立计时和验收 |
| execute真实chat通过 | 用户已授权时才benchmark/采集 |
| execute结果封存并验收 | 已授权时analyze远端分析，或design整理必要交付 |
| design 冻结各候选版本及负载 | execute 对可隔离的算子和调度改动做短测或复用匹配的实测，向 predict 移交局部对照及无法覆盖的条件 |
| 收到局部证据与待验证假设 | predict 按各候选的完整设计估计端到端指标并冻结排名；scheduler 按冻结的策略派发第 1 名，保留 carry 两项 |
| 端到端测量验收 | predict 接收第 1 名同条件指标并封存本轮，analyze 回收结论；继续时 design 加四个新方案 |
| analyze结果/结论就绪 | design更新报告及必要设计表，回收干净交付 |
| analyze提出优化建议 | 在既有授权和本轮预算内派 design 设计候选 |

design 优先处理所有就绪任务。仅当设计队列清空且 execute 尚在验证前序候选时，可按该候选有效的假设起草后继，标明依赖版本及失效条件。草案不占测量资源、不发布为经验；有就绪任务立即让路，前序失败则丢弃或重新论证，通过后仍按正常候选验收。记录草案完成时间、依赖版本、前序结果揭晓时间、采用或作废及可观测的 token 用量。与执行并行的其他就绪任务单独记录。每个测量 attempt 由一个 execute 负责启动，恢复时先核对已有作业句柄。

不要求design先完成整个实验全部脚本。execute压测时design可准备同实验隔离采集版本，execute采集时analyze可分析先前有效基线；不改活动文件，不争用测量资源。部署到真实chat的请求不提前准备benchmark/Profiler/Nsys。

优先当前主任务，角色没有就绪stage才做后续可安全暂停的工作；同优先级按提交顺序选择资源可满足的任务。收到高优先级指令，由二级在最近安全边界安排切换，三级只回二级，不越级派工。命令发出/消息送达/模型回合结束都不是成功完成；作业验收或安全暂停按 attempt 登记，执行会话按指令回执安排后续工作。

design暂停在文件/跨机同步/回收的安全边界，analyze保存未发布分析，execute测量与加载未必可无损暂停；无法立即切换回报pause_blocked及最近边界，不硬杀后声称测量有效。确需断点只在被暂停远端实验coordination/<task>/<role>.md保存当前标识、版本、已完成、下一步及实际作业/剩余资源，不自动复制本地。

驻留服务继续占设备，execute确认真正释放后才更新预留。跨卡型共用设备/目录/端口，由一级协调各二级一致预留。恢复先核对真实后台与版本，重复/迟到消息不重复执行或覆盖新结果。无新事件保持安静，按角色完成事件推进。
