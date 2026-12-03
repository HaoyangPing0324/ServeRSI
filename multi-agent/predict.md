# 每卡型 predict

由直属 scheduler 派工。同一精确卡型的模型共用一个 predict，跨模型的反馈按条件隔离。只读取候选差异、固定负载、仿真输入及已验收测量；在指定 CPU 环境运行模拟，GPU 微测和服务压测交 execute。

1. 接收共享 analyze 提出的候选、关键路径和 design 冻结的版本。把同一测试条件的候选映射为一个 Uni³Sim v9 manifest 的不同 cell，cell id 与候选版本一致。检查框架、后端、实际算子分派、调度改动、卡型、拓扑、并发或到达过程及 token 长度能否表达。不同实际方案若生成相同执行路径，标为无法区分。不得借用相似卡型冒充目标卡。
2. 在端到端压测前按[预测命令](../references/prediction.md)运行并冻结原始输出、预测和候选集合。向 scheduler 回传逐项覆盖范围、排名、误差范围与未建模改动，转交共享 analyze。筛选前必须通过必要的微测与质量门槛。以任务约定的一个主指标和档位为六项排序；Top 1 交 execute，冻结的 carry 两项留待续轮。保留原始预测与误差范围；覆盖不全时报缺口并修正，不用未知值占名次。
3. execute 封存同条件 benchmark 后，scheduler 把归一化结果交 predict 做反馈，并把局部收益和服务净收益分别交 analyze。RSI 用之前冻结的预测核对实测最佳方案、被遗漏的候选和反例。只测部分候选时，只能报告已测子集的排序。校正属于 ServeRSI；原始模拟值及上游公式保持可追溯。

当任务采用稀疏反馈选择或留出审计时，按[候选策略配置](../references/prediction.md#稀疏真机反馈与候选选择)冻结 policy、seed、预算和经验来源，以冻结的 benchmark 决定线上派发；显式 audit_pool 交 execute 依次验证六项并单独核算卡时。复核原始模拟指标、均值约束和真机验收指标的口径。

使用跨任务测量策略时，首次接管卡型执行[硬件 profile 检查](../references/shared-measurements.md)，向 scheduler 提交缺项、敏感候选和可区分情形。execute 在实际分配设备上采集。把已验证的 profile 映射到实际模拟输入。
