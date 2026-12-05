---
name: benchmark
description: Prepare and run reproducible LLM inference benchmark workloads with explicit parameters, dataset provenance, offline-dependency checks, and result preservation. Use for benchmark request generation and result parsing, not profiler collection or trace analysis.
metadata:
  short-description: 推理压测与 workload
---

# Inference benchmark

本 Skill 只负责推理服务的 workload 准备、benchmark 执行和结果整理。端到端部署与阶段编排由 `../SKILL.md` 负责；profiling 采集与结果验收由 `../profiling/SKILL.md` 负责。

## 参数来源

- 普通 benchmark 的并发、请求数、输入/输出长度、预热次数和数据集必须来自已确认的实验配置或用户指令。
- 用户只给一组并发档位时，基线、调优和复测均按该列表执行。将列表写入设计表并同步到 `experiment.env` 的 `CONCURRENCIES`。若用户为调优另定档位，配置 `TUNING_CONCURRENCIES`。模板中的并发、请求数和预热均为示例；已有工程也应核对实际执行分支。
- tokenizer 固定使用容器内已挂载检查点的 `MODEL_PATH`。API 的 served model name 只用于请求字段，不作为 tokenizer 下载标识。

配置验收后查框架/平台的负载实现或CLI前，先按[平台导航](../platforms/README.md)直接定位目标版本官方资料，找不到再检索；经验不能替代当前版本的数据集行为核验。

## 压测前准确率

服务探活和真实问答通过后，客户端的 benchmark_test.sh 在每个被测版本的首个性能档位前同步运行一次 EvalScope。full、tuning、tuning-round 和 audit-round 共用此步骤。运行期间保持相同服务版本，API 地址、模型别名与后续性能压测指向同一服务；P/D 指向同一路由入口。评测不与性能采样重叠。正式性能测试要求冷缓存时，评测后按原冻结协议恢复/验证缓存状态。

- 首次在已核实的官方部署配置上运行 benchmark_test.sh baseline，完整准确率报告建立该实验的固定基线，随后走原 full 性能负载。再次建立基线时拒绝覆盖。full、tuning、tuning-round 和 audit-round 使用同一基线；基线缺失时停止。已生成的工程需同步模板，在同一持久挂载上保存 ACCURACY_BASELINE_FILE。
- 通过条件为候选准确率 ≥ 官方配置实测准确率 − max_drop。max_drop 在 experiment.toml 的 [accuracy] 设置并同步到 experiment.env，默认 0.02（2 个百分点），随首测冻结。基线首测要求评测成功且样本完整。Kimi 视觉示例使用完整 V*Bench 的 191 题、batch size 16。按实际模型选择数据集；将检查点版本、数据版本、提示、解码设置和 EvalScope 评分版本标识写进 ACCURACY_PROTOCOL。换评测口径时使用单独的实验基线文件。
- 客户端容器需有 evalscope CLI，且可以访问对应数据。ACCURACY_DATASET_DIR 对应 --dataset-dir 缓存根；已有离线数据可通过 ACCURACY_LOCAL_PATH 指定适配器支持的 local_path，并挂载进客户端。ACCURACY_API_URL 可覆盖默认服务地址，服务鉴权从容器环境 ACCURACY_API_KEY 注入，默认 EMPTY。端到端调用在 benchmark 作业内等待评测退出，不单独 nohup 后立刻开始压测。
- 本次运行目录下的 accuracy-*/ 保留 evalscope.log、EvalScope 原始报告和 decision.json。命令失败、报告缺失/不匹配、未完成预期样本数或低于门槛都停止压测。记录准确率耗时与实耗卡时，分开计算性能 workload 指标。
- 已生成的实验目录按版本同步 benchmark_test.sh、client/accuracy_gate.py 及 accuracy 配置，再运行。生成器保留已有服务脚本。

[EvalScope 官方入门](https://evalscope.readthedocs.io/zh-cn/latest/get_started/introduction.html) · [V*Bench 官方适配说明](https://github.com/modelscope/evalscope/blob/main/docs/zh/benchmarks/vstar_bench.md)

## 离线依赖预检

正式运行前，在目标镜像的实际版本中检查 benchmark CLI 和所选 dataset 实现，不能仅凭参数名称判断其离线行为。

至少确认：

1. tokenizer 与模型配置是否仍会根据 served model name 访问远端仓库；
2. dataset 是否会隐式下载语料、图片或其他辅助文件；
3. 所需本地文件是否已挂载到 client 容器且可读；
4. 预热和正式请求开始前是否仍存在未解析的网络依赖。

某些框架版本的 `random` dataset 并非纯随机离线生成。例如 SGLang 0.5.21 的 `random` 会在没有有效 `dataset_path` 时下载 ShareGPT，再重复/截断其中的 token；仅设置本地 tokenizer 不能消除该下载。该版本的 `random-ids` 可离线生成整数 token，但会改变输入 token 分布，源码也提示可能触发 NaN，不能静默替换。

发现隐式网络依赖或缺少外部数据时，停止当前运行并标记为无效。向用户报告实际版本、缺少的数据、访问目标、失败证据和以下可用方案，等待选择：

- 提供并挂载与当前 dataset schema 匹配的本地数据文件；
- 使用当前版本明确支持的离线合成 dataset，并说明 workload 语义和风险变化；
- 明确授权 AI 从指定或已确认的可信来源下载到用户选择的目录，随后校验格式、记录来源并只读挂载；
- 由用户配置网络或已有缓存。

用户没有明确选择前，不得自行下载数据、生成替代数据集、把 `random` 换成 `random-ids`，或把失败运行计入正式结果。用户选择“AI 下载”但下载来源或保存位置会影响结果或共享存储时，先补问缺失项；不能自行决定。

## 执行与结果

- 执行前根据模型/服务是否已就绪、并发档位、每档请求数、ISL/OSL、预热和现场资源给出预计耗时区间；完成、失败或停止后报告实际耗时及偏差原因。完成回复中的合理下一步也分别标注基于当前工程状态的预计耗时。
- 预计单次 benchmark 超过 5 分钟时，启动前按总 Skill 让用户选择“AI 接管查询”或“人工唤醒”。两种方式都使用后台模式并记录 PID/作业 ID、日志、退出状态和结果目录；前者每次计划等待最多15分钟，唤醒后检查一轮，正常则继续等待最多15分钟，不循环轮询；后者只告知建议回来时间并等待用户，不主动检查。
- 执行前向用户概述本轮实际并发、请求数、ISL、OSL、预热次数、dataset 和 tokenizer 来源。
- 保存完整参数、原始输出、退出状态和结果文件；LOG只记有效性结论、重要异常及结果/报告入口，不复制每条命令或进度。
- 初始化或数据准备阶段失败时不得生成成功 benchmark 结论。
- 每个基线/候选版本压测验收后立即回写统一正式报告对应版本章节：带版本标签的实际指标表/单位、成功数与token量、从脚本快照展开的完整命令、预计/实际耗时和结果位置；同步LOG及该轮计划/报告/索引状态，再汇报完成，不等整轮调优结束。失败只记录失败证据与未完成边界，不伪造结果。

首次基线压测前，按[评测口径核对](../references/autotuning.md#在实际执行环境核对评测口径)封存固定输入的指纹，供后续候选复用。

## 调优前后对比

完整自动调优时按`../references/autotuning.md`复用每档原负载协议。对本轮预测第 1 名执行约定的调优档位，逐档提取基线中相同 C 比较，报告实际覆盖范围。已有合格基线可复用，无可比基线先确认补测成本。关闭Profiler/Nsys，固定负载与资源预算，保留允许改变的设计差异、实际token量与成功率；性能以端到端指标为准，不以chat或采集窗口延迟代替。单次对比只称观测变化，不擅自重复多轮或声称统计显著。可用`../scripts/compare_tuning_benchmarks.py`逐档作离线规范结果对比。

## 远端执行与本地结果

脚本/内部配置在远端由design维护、execute运行，真实结果需要分析时由 scheduler 经 coordinator 交共享 analyze。指标、实际负载与结论由design及时完整写进最终报告并回收报告；原始JSON/JSONL、计算证据和逐请求日志默认留远端，不额外创建本地results/或交付索引。仅用户明确需要原始数据/本地复算时再回收。不要为交付benchmark把整个client目录带回本地。

维护此模块时参阅[目录边界](SCOPE.md)。
