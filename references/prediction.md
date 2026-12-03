# 压测前预测和压测后反馈

使用 [predict_serving.py](../scripts/predict_serving.py) 调用 [Uni³Sim](https://github.com/thu-nics/uni3sim) 官方 v9 CPU serving runner。复用现有的只含 CPU 建模依赖的环境，按目标执行路径提供额外的框架 SDK。远端路径由本次配置提供。预测日志、数据库和大型仿真报告留在远端。上游生成目录须在其 checkout 的 experiment_logs/ 下，每次新运行使用新的目录。一个卡型的不同任务指定同一份持久数据库，保存到固定预测节点上的本地文件系统。

design 从所用上游版本的 configs/evaluation/experiments/ 选匹配的 v9 清单，按冻结的候选与真实测试负载建立各 cell。predict 核对清单及引用输入，使用原生 loaded_hardware_ids 和 performance_timing_status 判读。未建模的后端、替换源码和不支持的目标只回报覆盖缺口。当前支持输出吞吐、平均 TTFT 和平均 TPOT；逐档分别预测，延迟单位为 ms，吞吐为输出 token/s。其他验收项由实测判断。

每个优化任务固定一个持久 task ID、一个用于排序的并发档与主指标。排序档位先于测量确定，其他档位用于端到端约束验收。每轮使用新的 study ID；同批六个候选共享一份 plan.json。conditions 从该档 benchmark 对照条件原样复制。versions 填冻结配置与源码内容清单的 SHA-256（下例为占位符）。ID、摘要、manifest cell 和实际部署的版本须一一对应。

首轮六项均为新方案。续轮沿用相同 task 和排序条件，将 iteration 加一，原样保留上一轮 carry 中的两个 ID、摘要、机制，加入四个历轮未出现的新版本。六项全部重新运行 Uni³Sim。按校正后的指标排序，吞吐降序、延迟升序，同值按候选 ID 字典序。无法建模的方案列出覆盖缺口，修正映射或更换新方案后再提交；未凑齐六个有效预测时不派发真机任务。

```json
{
  "task": "task-a",
  "iteration": 1,
  "hardware_id": "hardware-id-from-upstream",
  "framework": "engine-version-and-backend",
  "topology": "deployment-and-links",
  "conditions": {"model":"checkpoint-revision","resource_budget":"device-allocation","workload":"load-fingerprint","measurement":"protocol-and-concurrency"},
  "metric": "output_token_throughput_per_s",
  "mechanisms": {"a":"chunking","b":"batching","c":"queue","d":"overlap","e":"fusion","f":"prefetch"},
  "versions": {"a":"<sha-a>","b":"<sha-b>","c":"<sha-c>","d":"<sha-d>","e":"<sha-e>","f":"<sha-f>"}
}
```

先激活预测环境，确保其 Git LFS 等辅助程序在 PATH 中。在远端已有的预测环境执行，study 标识全局唯一，含任务、冻结版本组、并发档和指标。DB 的父目录须已存在。模拟器启动前先确认各 manifest 引用指向不可变的已冻结输入。

```bash
"$SIM_PYTHON" "$TOOLS/predict_serving.py" --db "$PREDICTION_DB" --study "$STUDY" predict --tuning-round \
  --repo "$UNI3SIM_ROOT" --manifest "$MANIFEST" --run-dir "$UNI3SIM_ROOT/experiment_logs/$ATTEMPT" --plan "$PLAN" > "$FROZEN_FORECAST"
```

predict 输出 benchmark（唯一实测 ID）、top3 与 carry（下一轮继承的两个未实测版本）。scheduler 向 execute 发送冻结预测文件和唯一冠军 ID。execute 从实际部署的配置、源码重新生成与 design 同格式的内容清单，用下列入口先核对任务、候选和清单摘要，再启动端到端测试。已有工程可同步该入口和共享检查脚本，保留自己的运行配置。

```bash
bash benchmark_test.sh tuning-round "$FROZEN_FORECAST" "$STUDY" "$WINNER" "$DEPLOYED_VERSION_MANIFEST"
```

将已验收的同档结果送回预测节点。

```bash
"$SIM_PYTHON" "$TOOLS/predict_serving.py" --db "$PREDICTION_DB" --study "$STUDY" observe \
  --candidate "$WINNER" --benchmark "$NORMALIZED_BENCHMARK"
"$SIM_PYTHON" "$TOOLS/predict_serving.py" --db "$PREDICTION_DB" --study "$STUDY" finish \
  --candidate "$WINNER" --verdict "$VERDICT" --evidence "$VALIDATION_REPORT"
```

每档按原计划比较正确性、吞吐、延迟等约束。排序档结果先交 observe，再用 finish 封存整套验证报告。符合采用条件记 accepted，已获有效观测但未通过综合目标记 rejected，验证失败或无法形成可比观测记 validation_failed 并保存失败证据。只有已封存的轮次能作为下一轮来源。保存最佳已验证版本；下一轮独立重排储备方案。重连先用 audit 查看已反馈数量和 outcome，核实在途作业，避免重复启动压测。用相同 study 与冻结输入可重放 predict，已完成的 observe/finish 可以原样重放。仅做独立预测或校正历史测量时可以沿用不含 task、iteration 的普通计划。

脚本复用 [benchmark 校验器](../scripts/compare_tuning_benchmarks.py) 检查无 profiler、请求全部成功、固定条件和版本匹配。相同反馈可重放，冲突反馈拒绝覆盖。每组按卡型、拓扑、模型与负载条件、框架版本、模拟器版本、指标和机制保留历史。以先前实测/原始预测的对数残差中位数作乘法修正。至少三条同组反馈才给出历史残差范围；该范围不保证统计覆盖率。每轮只有第 1 名有端到端观测，未实测方案的真实次序仍未知。目标达成始终以实际端到端观测为准。

RSI 运行同一入口的 `--db "$PREDICTION_DB" --study "$STUDY" audit` 检查已反馈子集的成对排序一致数、并列最佳及是否进入冻结的候选集合；样本不齐时保留选择偏差说明。

Linux 用户级安装可按 `~/.local/share/serve-rsi/uni3sim/<revision>/` 定位。predict 优先用实验已有配置；未给路径时在选定 CPU 节点检查此目录。当前任务固定 revision 时选匹配安装，只有一个兼容安装时直接采用。安装根下的 uni/、venv/bin/python 和 tools/ 分别提供 checkout、模拟器解释器和适配工具；执行前核对实际 git commit。多个兼容版本优先选择已验证且有同版本反馈的安装，并记录选择。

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

- policy 支持 raw（原始模拟）、median（旧校正）、random、posterior_mean 和 thompson。seed 与 study ID 决定抽样。policy、seed、经验来源及选项都随 plan 冻结。仅在研究任务显式使用新策略；对照臂各用独立数据库或相同历史快照的独立副本，禁止把其他臂或未来观测混入历史。
- 模型按相同指标和模拟器 revision 从数据库读取真实观测。对数实测/模拟比取加性高斯模型，含总体、机制、硬件与框架、后端与机制、负载与拓扑及机制、完整条件与机制六类效应。使用固定先验标准差和观测噪声，保存训练观测 ID、模型版本、后验均值/标准差及一次联合抽样。标准差描述潜在校正量，不能当作实测误差的保证。单卡型 DB 只迁移该库已有的历史；跨硬件研究须让获准共享的实验使用同一预测节点同一 DB。
- 可选 max_mean_latency_ms 以 mean_ttft_ms 或 mean_tpot_ms 为键，先按原始模拟均值检查上限；仍须用真机验收质量及约定的尾延迟。可选 card_hours 给出六个候选的正数卡时估计，并以 incumbent 给出同条件已测基线指标。按正向改善/预计卡时排序；无正向改善时优先退化最少者。random 在满足相同筛选条件的候选中等概率选择。未提供成本时按目标指标排序。各策略共用相同的预测前正确性预检、候选和限制。
- analyze 可执行 `predict_serving.py --db DB --study STUDY experience --mechanism MECHANISM` 读取已封存记录（此查询跨 study）。design 在预测前将影响提案的来源 study ID 写入 experience_sources。新策略轮次 finish 另传 `--experience detail.json`，如 `{"baseline":"baseline-version","reason":"no_gain","used_studies":[]}`。accepted 对应 improvement；rejected 对应 no_gain、slo_violation 或 quality_failure；validation_failed 对应 deployment_failure、quality_failure 或 measurement_failure。参照版本、适用范围、原始/实测指标和证据摘要可按机制导出；失败不自动禁用该方向。

### 六候选留出审计

使用独立 audit task ID、iteration=1 和 selection.audit_pool=true 冻结一池六项；相同历史的策略均在结果揭晓前完成选择。execute 对每项分别运行 `benchmark_test.sh audit-round FORECAST STUDY CANDIDATE VERSION_MANIFEST`。普通 tuning-round 继续只允许派发冻结冠军。持久保存这份预测及六份完整结果。

`predict_serving.py --db DB --study STUDY audit-pool results.json` 在本地离线比较。results.json 含 study 和以全部六个 ID 为键的 candidates 对象。每项格式为 `{"manifest":"a/version.json","status":"measured","card_hours":0.5,"evidence":"a/benchmark.json"}`，路径相对 results.json。measured 表示正确性已验收，evidence 为原有归一化 benchmark；失败项填 deployment_failure、quality_failure 或 measurement_failure，附失败证据与实耗。审计单列卡时、各策略选中的候选、是否满足实测平均延迟约束及距最佳已验证可行候选的绝对指标差。测量失败项的真实性能未知。审计结果仅用于离线评估，不能通过 observe/finish 写入在线历史。

### 上游接口与覆盖依据

对照 [Uni³Sim ec4c797](https://github.com/thu-nics/uni3sim/tree/ec4c797f3009f918b21df66555118e39430b8e46)。官方 serving runner 在 Linux checkout 根目录执行；v9 的 cells 包含 id 与 simulation。目录中的 schema_version 套件索引应先解析为具体 v9 清单。官方 conformance 示例检验执行和报告链路，不能充当目标硬件验证。predict 在启动新轮次前检查 cell ID、拒绝 conformance 后端和仅改 ID/报告开关的重复候选；参数存在差异仍须人工核对实际生效路径、模型配置、负载和版本。更改真实 kernel、调度器或并行策略时须说明改动如何进入模拟器。

当前上游 configs/model 有 DeepSeek-V4-Flash、GLM-5.2、Kimi-K2.6；configs/hardware 中无 H20、Ascend 910C、MTT S5000、950DT 的准确 profile。H200、910B、MetaX C500 等 profile 仅适用于相应卡型。新增平台需补齐硬件/后端和相应建模输入，并用同条件实测验证误差及排序。在此之前把该格记为未覆盖，仍可独立开展纯真机基线。模拟器输出为投影；平均 TTFT/TPOT 的请求集合与单输出 token 的 TPOT 定义也须与真实 benchmark 一致。

需要新卡初始化、共享测量预算、跨平台复验、迁移可信度或尾延迟验收时使用[共享测量协议](shared-measurements.md)。

后验模型 v2 从同一次 observe 的重复压测记录计算 log 指标的中位绝对偏差（MAD）。至少三个重复值时，取现有噪声下限与 1.4826 × MAD 的较大值作为该观测的噪声标准差；一次部署只产生一个标签。历史库无离散度记录及不足三个重复的结果使用原下限。数值描述单次部署内的波动，不代表跨运行时版本或跨硬件的系统误差。冻结的旧 study 继续按原记录重放。

后验模型 v3 使用同一目标卡型、后端、指标、模拟器 revision 和优化机制的历史，比较每次测量前冻结的原始校正量 x 与后来实测的对数残差 y。以带先验的最小二乘估计收缩权重 w = clip((λ + Σxy)/(λ + Σx²), 0, 1)，λ = 4 × NOISE_SD²，每条样本按 max(1, |x|, |y|) 同时缩放 x 和 y 以约束极端值影响。当前校正中心乘 w，联合协方差保留。无可比标签时 w 为 1，零校正的历史不计入；已选候选的反馈存在选择偏差。row 中记录 unshrunk_log_mean、transfer_weight、transfer_labels。这是对整个后验校正相对原始模拟的保护，不能区分偏差来自哪一个共享效应。

普通轮次仍仅测 benchmark。后验策略枚举未测候选两两组合，优先保留符合模拟约束的项数最多的组合，再按联合对数正态分布比较两项中最佳吞吐的期望或最低延迟的期望；不另花卡时。此处优化下一轮备选的主指标，当前轮实测仍遵循冻结的成本和约束排序。top3 记录当前排名前三；carry 是续轮继承的唯一依据。传统策略继续按名次保留。

### 逐轮检验预测纠偏

普通研究轮的 `observe` 对同一候选的冻结预测和实测中位数配对计分。主指标使用冻结的 posterior_mean（启用 selection）或历史中位数纠偏（旧路径）。可用的辅助指标按同硬件、框架、拓扑、工作负载、模拟器版本和机制的历史对数残差中位数纠偏，冷启动使用原始值。辅助指标只用于预测评估。仅当每次重复都有该项正实测值时计入；缺失值不填零。旧快照可在回放同一证据时为已有主指标计分，无法追溯的辅助预测留空。

`predict_serving.py --db DB --study STUDY scorecard` 汇总该数据库中与 STUDY 同模型、同硬件的已计分候选，按指标和纠偏方法返回样本数、原始及纠偏的平均绝对误差、改善和平局数。TTFT、TPOT 单位为毫秒，输出吞吐单位为 token/s。重复提交相同证据不会增加样本数。该汇总反映实际选中并取得测量的候选。
