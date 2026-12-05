# 测前 AI 预测与实测校正

predict 是当前 Harness 中负责估计性能的独立会话。只使用测前可见的基线、候选变更、硬件与负载信息。由会话按关键路径推理并写出数值，脚本负责校验、排序、封存和校正。[角色指引](../multi-agent/predict.md) 中的性能分解参考了 [Uni³Sim](https://github.com/thu-nics/uni3sim)。本流程只需 Python 标准库及本仓库脚本。

predict 的[性能估算方法](forecast-reasoning.md)列出各类候选的近似公式、适用条件、可核对的中间量及原始文献。

## 冻结输入

design 提交 plan.json。task 是持续调优的任务 ID，iteration 从 1 开始。hardware_id、framework 和 topology 描述任务共同的物理设备、参考运行时和可用互联。各候选实际的框架执行路径、布局、路由与实现写入各自的冻结版本和 designs。conditions 从压测归一化记录复制，含 model、resource_budget、workload、measurement。metric 是排序主指标，required_metrics 列出每个候选都需预测的其他指标。mechanisms 与 versions 按同一组六个 ID 记录改动机制和部署内容清单的 SHA-256。

可用指标有 output_token_throughput_per_s，以及 TTFT、TPOT 的 mean、p50、p95、p99，如 p99_ttft_ms 和 mean_tpot_ms。TTFT 单位为 ms，TPOT 单位为 ms/token。若任务约定综合得分，可将同一固定公式及其参考值、单调正值变换登记在 conditions.objective_definition 中，用同一评分程序根据原始预测指标与实测指标分别计算 objective_index（越大越好）。将全部组成指标列入 required_metrics，保留各指标的预测误差。

新调优计划使用 designs，以六个候选 ID 为键。每项的 parent、layout、configuration、framework、operator 均为描述实际设计的非空文本。layout 展开适用的 TP/PP/DP/EP、设备分工和路由，其余字段描述相对父版本的实质变化。额外设计维度可按需记录。续轮沿用项保持原设计与版本；历史格式的计划和数据库仍可读取。

execute 使用真实分派入口或小规模调度回放，在联合预测前向 predict 提交通过正确性检查的局部结果。将局部记录放在 forecast.json 所在目录中，每个使用该结果的候选在 forecast.json 中填写 local_probes，例如：

```json
{"local_probes":[{"file":"probes/attention.json","sha256":"<该文件原始字节的 SHA-256>"}]}
```

attention.json 由执行方从实际测量生成，形式如下（示例数值仅展示单位与字段）。

```json
{"version":"<候选部署清单 SHA-256>","source":"measurement","kind":"kernel","conditions":"backend/version, device, dtype, shape, active batch, warmup and synchronization","metric":"median_kernel_time","unit":"us","baseline":48,"candidate":39,"correctness_passed":true}
```

记录中可同时保存实际调用路径、原始输出位置、重复样本及离散度。已有短测可在条件完全匹配时复用，注明原始来源和版本对应关系。冻结时校验记录摘要、候选版本和正确性状态。调度回放可记录等待或步长；零等待是有效值。正确性失败先修复或替换候选。计时模型驱动的局部仿真可作证据，设 source 为 simulation，并在 timing_model 中记录模型版本、延迟来源与假设；直接测得的耗时使用 measurement。缺少适用的局部证据时，在该候选的 probe_limit 写明具体缺口，例如目标拓扑缺跨节点通信轨迹；--joint-design 要求每项有 local_probes 或明确的 probe_limit。模拟回放和分析估计写入 rationale，注明输入、限制以及未验证的条件。端到端基准标签仅来自后续的 observe 或预先冻结的留出审计。

predict 写 forecast.json。plan_sha256 绑定计划文件的原始字节，predictor.model 记录实际模型与推理设置，protocol 标识预测方法版本，session_id 记录本次角色会话。candidates 必须覆盖计划中的全部 ID。下例只展示一项的字段，实际提交完整候选池。rationale 记录基线依据、关键变化和不确定性，confidence 可取 low、medium 或 high，属于会话判断。

```json
{
  "plan_sha256": "<plan.json 的 SHA-256>",
  "predictor": {"model":"<model and settings>", "protocol":"<revision>", "session_id":"<session ID>"},
  "candidates": {
    "a": {
      "version":"<candidate manifest SHA-256>",
      "metrics":{"p99_ttft_ms":380,"mean_tpot_ms":14},
      "ranges":{"p99_ttft_ms":[300,540]},
      "confidence":"low",
      "rationale":"按基线请求记录估计缩短首发排队；新路由的负载分布未知，首发尾部可能估低。"
    }
  }
}
```

ranges 是可选的情形估计。每个区间包含本候选同单位的原始点估计，rationale 写出两端假设。observe 在实测返回时记录是否落入该区间。这些区间没有预设的统计覆盖率。

每个 task 固定排序条件。续轮保留上一轮 carry 的两个版本，再加四个新版本，对六项重新预测。保留项也须按本轮可见证据重估。以不同 study ID 记录各轮。为每个授权可共享历史的范围使用单独数据库。

```bash
python3 scripts/predict_serving.py --db "$DB" --study "$STUDY" predict --tuning-round --joint-design \
  --plan "$PLAN" --forecast "$AGENT_FORECAST" > "$FROZEN_FORECAST"
```

收到成功退出后，scheduler 按冻结文件中的 benchmark 给 execute 派工，保留 carry 中的两个未测版本。用同一个 study 和相同输入可重放；原始输入、冻结输出分别保存。数据库使用事务串行冻结排名、历史校正和输入哈希。独立评估多个候选时可使用不含 task 和 iteration 的计划。

```bash
bash benchmark_test.sh tuning-round "$FROZEN_FORECAST" "$STUDY" "$WINNER" "$DEPLOYED_VERSION_MANIFEST"
python3 scripts/predict_serving.py --db "$DB" --study "$STUDY" observe --candidate "$WINNER" --benchmark "$NORMALIZED_BENCHMARK"
python3 scripts/predict_serving.py --db "$DB" --study "$STUDY" finish --candidate "$WINNER" --verdict "$VERDICT" --evidence "$VALIDATION_REPORT"
```

可比的实测先 observe。符合采用标准记 accepted，有效实测但未达到采用标准记 rejected，部署、质量或测量失败记 validation_failed，保留失败证据。使用 selection 的轮次须按下文附 --experience。重新接管任务时用 audit 核查封存状态。在已有数据库上仍可查询及结算旧记录。新 AI 预测使用独立的校正范围，切换预测方法时另起 task。

默认按同设备、框架、拓扑、负载、指标、预测模型与协议及机制的历史 log(实测/原始预测) 中位数校正，无同类观测时沿用原始估计。至少三条历史记录才展示其经验误差范围。吞吐、目标指数按降序，延迟按升序，同值按 ID 排序。实际采用以质量和端到端实测为准。

## 稀疏真机反馈与候选选择

新建研究轮次时在 plan 增加下列字段。旧计划仍使用精确条件内的中位数校正。一次冻结会为同一组六项保存所有策略的完整排序，实际派发以 benchmark 字段为准。预测节点上将 scripts/serving_selection.py 与 predict_serving.py 放在同一目录。

```json
{
  "experience_sources": [],
  "selection": {
    "policy": "thompson",
    "seed": 42,
    "audit_pool": false
  }
}
```

- policy 支持 raw（AI 原始预测）、median（旧校正）、random、posterior_mean 和 thompson。seed 与 study ID 决定抽样。policy、seed、经验来源及选项都随 plan 冻结。仅在研究任务显式使用新策略；对照臂各用独立数据库或相同历史快照的独立副本，禁止把其他臂或未来观测混入历史。
- 模型按相同指标和预测模型和协议版本 从数据库读取真实观测。对数实测/原始预测比取加性高斯模型，含总体、机制、硬件与框架、后端与机制、负载与拓扑及机制、完整条件与机制六类效应。使用固定先验标准差和观测噪声，保存训练观测 ID、模型版本、后验均值/标准差及一次联合抽样。标准差描述潜在校正量，不能当作实测误差的保证。单卡型 DB 只迁移该库已有的历史；跨硬件研究须让获准共享的实验使用同一预测节点同一 DB。
- 可选 max_mean_latency_ms 以 mean_ttft_ms 或 mean_tpot_ms 为键，先按AI 预测的均值检查上限；仍须用真机验收质量及约定的尾延迟。可选 card_hours 给出六个候选的正数卡时估计，并以 incumbent 给出同条件已测基线指标。按正向改善/预计卡时排序；无正向改善时优先退化最少者。random 在满足相同筛选条件的候选中等概率选择。未提供成本时按目标指标排序。各策略共用相同的预测前正确性预检、候选和限制。
- analyze 可执行 `predict_serving.py --db DB --study STUDY experience --mechanism MECHANISM` 读取已封存记录（此查询跨 study）。design 在预测前将影响提案的来源 study ID 写入 experience_sources。新策略轮次 finish 另传 `--experience detail.json`，如 `{"baseline":"baseline-version","reason":"no_gain","used_studies":[]}`。accepted 对应 improvement；rejected 对应 no_gain、slo_violation 或 quality_failure；validation_failed 对应 deployment_failure、quality_failure 或 measurement_failure。参照版本、适用范围、原始/实测指标和证据摘要可按机制导出；失败不自动禁用该方向。

thompson 策略采用后验抽样选择候选，其理论来源见 [Thompson (1933)](https://doi.org/10.1093/biomet/25.3-4.285)。

### 六候选留出审计

使用独立 audit task ID、iteration=1 和 selection.audit_pool=true 冻结一池六项；相同历史的策略均在结果揭晓前完成选择。execute 对每项分别运行 `benchmark_test.sh audit-round FORECAST STUDY CANDIDATE VERSION_MANIFEST`。普通 tuning-round 继续只允许派发冻结冠军。持久保存这份预测及六份完整结果。

`predict_serving.py --db DB --study STUDY audit-pool results.json` 在本地离线比较。results.json 含 study 和以全部六个 ID 为键的 candidates 对象。每项格式为 `{"manifest":"a/version.json","status":"measured","card_hours":0.5,"evidence":"a/benchmark.json"}`，路径相对 results.json。measured 表示正确性已验收，evidence 为原有归一化 benchmark；失败项填 deployment_failure、quality_failure 或 measurement_failure，附失败证据与实耗。审计单列卡时、各策略选中的候选、是否满足实测平均延迟约束及距最佳已验证可行候选的绝对指标差。测量失败项的真实性能未知。审计结果仅用于离线评估，不能通过 observe/finish 写入在线历史。

需要新卡初始化、共享测量预算、跨平台复验、迁移可信度或尾延迟验收时使用[共享测量协议](shared-measurements.md)。

后验模型 v2 从同一次 observe 的重复压测记录计算 log 指标的中位绝对偏差（MAD）。至少三个重复值时，取现有噪声下限与 1.4826 × MAD 的较大值作为该观测的噪声标准差；一次部署只产生一个标签。历史库无离散度记录及不足三个重复的结果使用原下限。数值描述单次部署内的波动，不代表跨运行时版本或跨硬件的系统误差。冻结的旧 study 继续按原记录重放。

后验模型 v3 使用同一目标卡型、后端、指标、预测模型和协议版本 和优化机制的历史，比较每次测量前冻结的原始校正量 x 与后来实测的对数残差 y。以带先验的最小二乘估计收缩权重 w = clip((λ + Σxy)/(λ + Σx²), 0, 1)，λ = 4 × NOISE_SD²，每条样本按 max(1, |x|, |y|) 同时缩放 x 和 y 以约束极端值影响。当前校正中心乘 w，联合协方差保留。无可比标签时 w 为 1，零校正的历史不计入；已选候选的反馈存在选择偏差。row 中记录 unshrunk_log_mean、transfer_weight、transfer_labels。这是对整个后验校正相对AI 原始预测的保护，不能区分偏差来自哪一个共享效应。

普通轮次仍仅测 benchmark。后验策略枚举未测候选两两组合，优先保留符合预测约束的项数最多的组合，再按联合对数正态分布比较两项中最佳吞吐的期望或最低延迟的期望；不另花卡时。此处优化下一轮备选的主指标，当前轮实测仍遵循冻结的成本和约束排序。top3 记录当前排名前三；carry 是续轮继承的唯一依据。传统策略继续按名次保留。

### 逐轮检验预测纠偏

普通研究轮的 `observe` 对同一候选的冻结预测和实测中位数配对计分。主指标使用冻结的 posterior_mean（启用 selection）或历史中位数纠偏（旧路径）。可用的辅助指标按同硬件、框架、拓扑、工作负载、预测模型与协议版本和机制的历史对数残差中位数纠偏，冷启动使用原始值。辅助指标只用于预测评估。每次重复都须提供 required_metrics 中的正实测值，其他辅助指标有可配对数据时计分。旧快照可在回放同一证据时为已有主指标计分，无法追溯的辅助预测留空。

`predict_serving.py --db DB --study STUDY scorecard` 汇总该数据库中与 STUDY 同模型、同硬件的已计分候选，按指标和纠偏方法返回样本数、原始及纠偏的平均绝对误差、改善和平局数。TTFT、TPOT 单位为毫秒，输出吞吐单位为 token/s。重复提交相同证据不会增加样本数。该汇总反映实际选中并取得测量的候选。scorecard 同时给出平均绝对对数误差和有符号对数误差的中位数，定义为 log(预测/实测)。正值表示预测高于实测。observe、audit 和 audit-pool 的 dispatch 标明实际派工策略、首选与排序输入类型。随机键与 Thompson 抽样用于选型，点预测的误差仍按指定校正器配对计算。普通 audit 的成对一致数标为 scope_median。留出审计对实际测到的候选逐项返回原始/校正点预测误差，并按每种策略报告首选、可行性、卡时及距最佳可行项的差距。只测过赢家的样本受选择偏差影响。[Smith & Winkler, 2006](https://doi.org/10.1287/mnsc.1050.0451)

### 经验是否改变了派工

在计划中把一次有影响的经验绑定到已结算的来源 study，例如：

```json
{"experience_sources":["prior-study"],"transfer_predictions":{"prior-study":{"without_memory":"a","better":"b","worse":"a","rationale":"上一轮慢 rank 的通信落在关键路径上，本轮采用分层路由","reversal_condition":"若新布局下通信已被计算隐藏，优先级将反转"}}}
```

在看本轮真值前冻结上述判断，保留支持它的 trace 或局部记录引用。transfer-trust 输出原本拟选、经验偏好的候选、实际派工、反转条件及配对裁决。两份同条件、同版本真值齐备才判断优劣；单边有结果或并列保留未决。实际选项和反事实不同只说明决策有差异，须结合其他约束、抽样和配对裁决判断经验作用。这个做法借鉴 GEPA 的轨迹反馈。[Agrawal et al., 2026](https://proceedings.iclr.cc/paper_files/paper/2026/hash/0e9e708b6f48e14fd0ac29e167413f76-Abstract-Conference.html)
