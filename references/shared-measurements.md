# 新卡初始化与跨任务测量

当任务选择共享测量策略时，在同一预测节点的本地数据库中运行 scripts/measurement_planner.py。coordinator 按轮冻结一个 project/epoch 的输入；各 scheduler 提交已满足依赖的操作、精确设备身份、运行时长和可能的观测。在线优化与论文留出评估使用隔离的数据库。默认的单任务调优沿用原流程。

## 首次初始化 predict

predict 首次接管精确卡型、拓扑、运行时与预测协议版本的组合时，按实际候选涉及的算子/通信路径建立 profile.json。fields 按形状、精度、单位和实际消费测量数据的模型字段区分；consumer 缺失时结果是 missing_model_path。用厂商平台信息补静态规格，用独立微测试补性能数据。指定当前平台已有的适配器 argv，标准输出为含 hardware、unit、value 的 JSON。下面的 collect-launch 为输入接口示意，实际命令由 design 提供：

```json
{"identity":{"hardware":"exact-sku","runtime":"engine-sdk-revision","topology":"one-card","revision":"forecast-protocol-version"},
 "fields":{"launch_us":{"consumer":"launch timing model","unit":"us","timeout_s":60,"argv":["./collect-launch"]}}}
```

```sh
python3 scripts/measurement_planner.py --db DB profile profile.json
python3 scripts/measurement_planner.py --db DB profile profile.json --collect launch_us
```

第一条命令检查缺项；有资源和预算的 execute 在有设备访问权限的位置执行第二条。需要跨主机时，argv 使用项目已有的远端执行入口，使账本留在同一节点。采集失败记录实际启动、等待与释放设备的时间并结算。缓存按身份、字段和探针定义寻址，探针封装或所依赖二进制变更时在 recipe 加入 revision 或源文件摘要。predict 引用实测证据与适用的形状、单位、版本，解释它对候选关键路径的影响，使用后续独立负载观测检验预测。

## 预留和结算

```json
{"project":"transfer-study","epoch":"r1","budget_card_hours":5,
 "actions":{"link-shape-a":{"kind":"probe","resources":["alloc/card0","alloc/card1"],"seconds":60,"cards":2,
 "tasks":{"deployment-a":{"weight":1,"scenarios":[
 {"p":0.5,"signal":"fast","utility":{"tp1":1,"tp2":1.2}},
 {"p":0.5,"signal":"slow","utility":{"tp1":1,"tp2":0.6}}]}}}}}
```

```sh
python3 scripts/measurement_planner.py --db DB reserve decision.json
python3 scripts/measurement_planner.py --db DB settle completion.json
```

completion.json 填 project、epoch、actual_card_hours 和 evidence 文件路径，包括失败或取消的实际占用。相同 epoch 和输入可重放；已派发任务由 scheduler 核对作业身份接续。用唯一 action ID 标识同一候选版本/形状和测量尝试。已结算的失败若需重试，使用新尝试 ID。resources 在同一 project 内互斥；同一批共享资源用同一 project 并在执行端照常核对设备现场。

predict 用候选在不同参数或负载情形下的AI 性能估计构造 scenarios。utility 是可比且方向一致的非负收益，如相对已测基线的合格吞吐比；相同 signal 表示该测量无法区分这些情形，噪声可用联合情形及其概率表示。仅提交有依据的情形并保存输入来源；没有建模路径的微测只作诊断。算法比较观测前最佳期望收益与按 signal 更新后最佳期望收益，按任务权重求和，再除预计卡时。未改变决策的观测价值为零。每次只预留一个就绪动作，按结果更新下一 epoch 的输入。算法使用提供的概率，不能自行从设备规格推导准确的信号分布。

kind 可取 probe、benchmark、replicate。方向试验提供 direction 与 conditions 指纹。同方向的并行复验只允许 replicate，另需写明 contrast（区分哪两个解释及对应可观测差异），使用不同条件与设备，所有卡时都计入同一 cap。启用此调度的任务统一走 reserve，替代该批任务原有的全局 direction 独占派工；细粒度假设与结论仍使用原 claim 工具。

## 经验迁移与尾延迟

预测计划可加入以下字段，三个候选 ID 在观测前冻结：

```json
{"experience_sources":["source-study"],
 "transfer_predictions":{"source-study":{"better":"A","worse":"B","without_memory":"B"}}}
```

analyze 在提案前执行 `predict_serving.py --db DB --study STUDY transfer-trust`。返回按来源、目标硬件/后端和机制分组的正确数、可解对数及平滑权重 (1+正确数)/(2+可解数)。建议排序时同时看样本量；零标签先验为 0.5。标签使用同一完整条件、同一版本的已封存可比实测，排除验证失败及已知质量/SLO 失败；缺测或并列保留未决。保留冻结的 without_memory 用于比较旧经验是否改变选择。查询是截至查询时的快照；留出审计结果不可回流。

在 selection 内设置 `explore_rounds:[2]`、`latency_margin:0.1` 可把预定轮次的唯一实测名额优先用于超出预测平均延迟上限 10% 以内的候选；其余轮用原筛选，预算按轮预先冻结。设计时固定整个任务的探索轮号与幅度。独立设置 `max_measured_latency_ms:{"p95_ttft_ms":200,"p95_tpot_ms":40}` 后，observe 需要归一化压测中对应的真实指标；finish 接受决策和留出审计均验收各重复运行的该指标中位数。若底层压测没有提供所需指标，记录缺口，不用均值替代。各阈值仅为配置示例。

## 时间口径

阶段 ETA 与原有 task-contract 一致，记录执行前耗时范围及实耗。计算测量成本时按预计设备占用秒数 × 卡数 / 3600；排队和纯 CPU 分析只进入墙钟时间，占用尚未释放的设备时计费。并行任务的墙钟时间以实际起止或依赖关键路径计算，不能把多项 ETA 直接求和。

启用 selection 的新冻结结果含 selection.benchmark_signals[候选ID]。评估该候选的一次端到端实测时，可直接把这一对象放入对应 action.tasks[本任务]，交给 reserve，与其他测量竞争预算。两种等概率情形表示该候选的有噪声实测值落在预测中位数的哪一侧；根据候选间的联合后验协方差，分别计算各可行候选的条件期望收益。吞吐按越大越好、延迟按越小越好处理，尺度取已给的 incumbent，否则取可行池最大预测均值。普通派发仍只执行当前轮的冻结冠军；这些信息价值用于估计做这项测量是否值得，不授权额外上卡。

这是对单任务主指标、固定可行集合和一次二值观测的模型估计。它不提供未经建模的硬件微测到多个任务的相关性；不能把不同任务各自的高低情形当成同一个共享信号。只有同一物理观测及其各任务响应有建模依据时才相加。候选都不满足预估的延迟门槛时不生成这项收益估计。
