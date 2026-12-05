<p align="center"><img src="assets/wordmark.png" width="360" alt="ServeRSI"></p>

<h1 align="center">多智能体协作调优大模型推理服务</h1>

<p align="center">多个智能体并行探索推理服务的优化方向，由独立 predict 会话估计候选性能，再用真机验证。<br>每轮实测都用于改进调优经验和性能预测。</p>

<p align="center">
  <a href="https://github.com/HaoyangPing0324/ServeRSI/releases"><img src="assets/badge-release.svg" alt="GitHub Releases" height="22"></a>
  &nbsp;<a href="platforms/README.md"><img src="assets/badge-engines.svg" alt="SGLang and vLLM" height="22"></a>
</p>

<p align="center"><a href="README.md">English</a> &nbsp;·&nbsp; <strong>简体中文</strong></p>
<p align="center"><a href="#快速开始">快速开始</a> &nbsp;·&nbsp; <a href="#实验流程">实验流程</a> &nbsp;·&nbsp; <a href="#角色与会话">角色与会话</a> &nbsp;·&nbsp; <a href="#结果与交付">结果与交付</a> &nbsp;·&nbsp; <a href="#项目导航">项目导航</a></p>

## 快速开始

**首次安装**，把下面这句话发给 Codex：

```text
$skill-installer 请把 https://github.com/HaoyangPing0324/ServeRSI 仓库根目录的 skill 安装为用户级 skill，名称为 serve-rsi。
```

**启动实验**，在实验工作区告诉 Codex：

```text
$serve-rsi 启动这个实验，优化 3 轮。
```

首次运行时，AI 先读取已有配置，再集中询问缺项：卡型与卡数、模型与精度、框架与部署方式、测试负载和停止条件。**模型并行和请求并发分别填写**：例如 TP=4 表示一次张量并行使用 4 张卡，C=8 表示压测最多保持 8 个请求在途。已有实验复用配置；新实验从工作区的 `servers.toml` 预填实验目录下的 `environment.toml`。信息齐备后，协调会话创建实验 goal，跟进到交付。[配置说明](references/configuration.md)

| 你给的停止条件 | 何时收尾 |
|---|---|
| 优化 3 轮 | 封存第 3 轮后，交付最佳合格版本。 |
| 同负载输出吞吐提高 10% | 端到端实测达标，且正确性、延迟等约束均通过。 |
| 最多 3 轮，达标可提前停 | 达标或满 3 轮，任一成立。 |
| 至少 3 轮，并且吞吐提高 10% | 两项均成立。已有资源硬上限先到时，保留最佳版本并说明未满足项。 |

基线、断线恢复和同一次试验的重试都不占新轮次。也可以单独要求“只部署并验证一次对话”“只跑压测”或“分析已有 trace”，完成所选阶段即交付。[停止条件与计轮](references/auto-rsi.md) · [单阶段口令](references/task-contract.md)

## 实验流程

| 阶段 | 做什么 | 如何判断结果 |
|---|---|---|
| 部署与基线 | 按目标平台和框架版本启动服务，发起真实生成请求。首次基线关闭 prefix cache，默认测请求并发 1、2、4、8、16、32。 | 记录输入、输出、成功请求数、实际 token 数、吞吐和延迟。 |
| Profiling | NVIDIA 直接采 **Nsight Systems**；其他平台走 **torch.profiler 及对应设备后端**。P/D 分离部署分别采集 prefill 和 decode。 | 逐角色、逐 rank 验收窗口，分析计算、通信与主机等待在请求关键路径上暴露了多久。 |
| 设计与小测 | 每个调优候选针对瓶颈联合改变配置、框架执行路径和算子实现或分派，实测版本逐层核验。算子使用真实 shape、dtype 和分派路径对照；框架可回放调度或迭代；耦合参数使用能触发差异的最小服务片段。 | 先通过正确性检查，再确认局部收益超过测量波动。 |
| 预测与端到端复测 | 冻结 predict 会话给出的候选性能估计及假设。按冻结的选择策略排名，只将首选送测，按用户约定的并发档位复测，与基线同档比较。 | 固定输入、计时和计数口径，核对成功数和 token 量，观察吞吐、首 token 延迟（TTFT）、逐 token 耗时（TPOT）及尾延迟。 |
| 经验回流（RSI） | 每轮登记成功、失败和证据不足的结论，通知可迁移的任务。可复核经验经回归后更新对应 skill 规则。 | 按启动时的 goal 决定是否续轮；保留证据、适用条件和最终采用的版本。 |

### 每轮怎样从 6 个方案选出 1 个真机验证？

并行任务先认领不同的探索方向，例如一组研究专家通信，另一组研究调度空泡。每个任务独立排名，首轮提出同一方向下的 6 个不同方案，由 predict 按预先选定的负载与主指标逐项估计性能。只对预测第 1 名执行同负载端到端验证。保留两个未测候选的冻结版本。默认取第 2、3 名；后验策略按候选之间的联合不确定性选取。下一轮用这 2 个未实测方案和 4 个新方案重新估计、排名。只有实测满足正确性与性能约束，才采用新版本。达到启动时约定的停止条件即可收尾。[轮次命令与恢复](references/prediction.md)

每个新方案都可以独立选择 TP/PP/DP/EP、设备分工与路由、推测解码、KV 策略、框架调度和算子。各项在任务约定的物理卡预算和评测条件下，与各自父版本比较三层的实质变化。联合预测前先对可隔离路径做或复用代表性算子短测与混合批调度回放，封存版本、条件、数值与摘要。跨机布局缺少可代表的小测时，说明缺失的证据及可能使排名反转的条件。[预测输入](references/prediction.md) · [估算方法](references/forecast-reasoning.md)

### 压测前怎样验证准确率？

同一任务用官方配置建立一次 EvalScope 准确率基线，后续各轮复用。每轮先在相同数据集上评测选中的候选，通过后再发起性能压测。默认允许下降 2 个百分点，例如基线为 84% 时，候选至少应达到 82%。如需调整容差，在建立基线时设置 `ACCURACY_MAX_DROP`。[压测流程](benchmark/SKILL.md)

有效压测结束后，`observe` 用同一次实测检验预先冻结的原始预测与纠偏预测。运行 `python scripts/predict_serving.py --db DB --study STUDY scorecard`，可按该任务的模型和硬件查看吞吐、TTFT、TPOT 各自的配对样本数、平均绝对误差、平均绝对对数误差与有方向的对数偏差。[预测与反馈](references/prediction.md) · [共享硬件测量规划](references/shared-measurements.md)

审计记录实际派工策略，注明排序输入是点预测、后验抽样还是随机键。留出审计在同一组六个已测版本上比较各策略。使用既有经验时，在测前写出原本拟选项、结合经验后的偏好和反转条件；经验审计关联实际派工，在两边均有可比实测后判定这条经验是否正确。[预测审计](references/prediction.md)

### 多项改动一起上线，怎样判断效果？

比较基线和联合候选的同负载 profiling 窗口，逐项检查预期变化。例如算子优化看相同 shape 下的 kernel 耗时，框架优化看调度空泡，通信优化看请求关键路径上的未重叠等待。报告分别记录局部改善、退化或证据不足。

每轮预测第 1 名只跑一套关闭采集的端到端压测，按档位报告实际吞吐和延迟变化。多项改动作用于同一段等待时，关联到同一份证据；默认不为拆分贡献追加实机消融。[联合效果验收](references/autotuning.md#联合方案的效果验收)

**预测如何纠正？** 压测前保存原始预测；压测后以同卡型、框架、拓扑和负载下的实测反馈校正后续估计。正常压测即可积累反馈。predict 从可用基线出发，分析排队、预填充、解码和通信，估计约定的吞吐、TTFT、TPOT 及尾延迟。遇到新硬件时写出假设和置信度。会话可按证据选用关键路径估算、带宽界或请求级尾分布，并说明哪项假设会改变排名。预测流程使用当前 Harness 和 Python 标准库。[性能估算方法与来源](references/forecast-reasoning.md)[预测命令与反馈口径](references/prediction.md)

## 角色与会话

全项目共用一个 `analyze`，负责跨任务查重、归因和迁移；每种精确卡型各有一组设计、执行和预测角色，可并行开展不同方向的试验。下图中的卡型组按实际卡型重复。

```mermaid
flowchart TD
    C["coordinator · 用户交互、goal、跨卡分派"]
    A["analyze · 共享分析、候选查重与结果回流"]
    S["scheduler · 每卡型一个，安排资源与任务"]
    C <-->|证据摘要与候选建议| A
    C <-->|派工与验收结果| S
    S --- D["design · 配置、源码、报告"]
    S --- E["execute · 小测、服务压测与验收"]
    S --- P["predict · AI 性能预测与误差校正"]
```

Codex CLI 和 DeepSeek Harness（DSH）均为各角色建立独立会话。调度者记录 ID，后续按 ID 恢复并交付下一阶段输入。ChatGPT 端需要能定向投递并取回结果的会话工具或获授权桥接端。同卡型也可以同时压测：例如四台 H20 中，A 使用两台，B 可在另两台上启动。scheduler 按具体主机、卡、拓扑和测量隔离要求预留资源，同一个 execute 会话分别启动、跟踪和验收后台作业。压测 A 时，design 优先处理已就绪的 B；只有设计队列清空才投机起草依赖 A 的后继。[角色权限](multi-agent/README.md) · [独立会话通信](multi-agent/codex-chatgpt-sessions.md) · [调度与恢复](multi-agent/task-pipeline.md)

## 结果与交付

每个实验使用 `<hardware>/<model>/<framework>/<deployment>/` 标识。本地查看以下结果：

```text
<title>.md               最终报告，含实际命令、结果、对比和结论
experiment.toml          最终采用的设计参数
source/framework/        实际替换的框架文件，按需交付
source/operators/        实际新增或替换的算子，按需交付
```

启动用的 `environment.toml` 属于工作配置。运行脚本、内部 `experiment.env`、trace、逐请求数据、候选版本和构建产物默认留在远端；需要复算或查看原始时间线时可指定导出。[匿名报告示例](example/demo-card/demo-model/demo-framework/demo-mode/demo-card_demo-model_demo-framework_demo-mode.md) · [正式报告模板与写作规则](references/delivery-report.md) · [交付边界](references/project-contract.md)

## 项目结构

```text
ServeRSI/
├── SKILL.md                   # 主入口：按任务加载部署、压测、分析或调优规则
├── AGENTS.md / CLAUDE.md      # Codex、Claude Code 等客户端的工作区入口
├── servers.toml               # 工作区主机清单模板
├── environment.toml           # 单次实验的环境配置模板
├── agents/                    # Codex skill 的显示名称、默认提示词等元数据
├── multi-agent/               # 角色分工、独立会话通信、任务调度与恢复
├── platforms/                 # 按硬件平台组织官方资料入口和实测经验
├── benchmark/                 # 压测负载、并发档位、指标口径与验收规则
├── profiling/                 # 按平台采集时间线并分析已有结果
│   ├── references/            # P/D 分离采集与历史步数窗口协议
│   ├── nsight-systems/        # NVIDIA Nsight Systems 报告分析工具包
│   └── torch-triage/          # PyTorch trace 离线热点分析工具
├── references/                # 跨阶段规范：配置、联合调优、预测、RSI 与报告交付
│   └── operations/            # 远端资源、镜像、容器和模型等操作规则
├── scripts/                   # 生成与校验实验工程、比较结果、预测校正和候选认领
│   ├── templates/             # 生成远端执行工程时使用的模板
│   │   ├── inference-project/     # 单服务部署
│   │   ├── inference-project-pd/  # Prefill/Decode 分离部署
│   │   └── shared/                # 两种部署共用的实现
│   └── tests/                 # 本地可运行的离线测试
├── example/                   # 一份匿名本地交付示例：最终报告、采用的配置与替换源码
├── assets/                    # README 使用的项目标识和图标
└── THIRD_PARTY_NOTICES.txt    # 第三方组件声明
```

## 项目导航

| 你要做什么 | 从哪里开始 |
|---|---|
| 运行或续接一个实验 | [主 skill](SKILL.md) · [配置](references/configuration.md) · [执行流程](references/workflow.md) |
| 查硬件与框架资料 | [平台索引](platforms/README.md)，覆盖 NVIDIA、Ascend、AMD、Moore Threads、Intel XPU、TPU、Apple Metal 和 CPU；按目标版本核实能力 |
| 运行 benchmark 或采集时间线 | [压测](benchmark/SKILL.md) · [profiling](profiling/SKILL.md) |
| 分析已有数据 | [瓶颈判读](references/analysis-report.md) · [PyTorch 离线分析](profiling/torch-triage/README.md) · [Nsys 报告分析](profiling/nsight-systems/SKILL.md) |
| 维护模板或工具 | [远端执行模板](scripts/templates/) · [生成与校验脚本](scripts/) · [离线测试](scripts/tests/) |

## 开源项目与技术文档

- predict 会话借鉴请求级性能建模思路，分析预填充、解码与通信。Uni³Sim 仅作为方法参考。[Uni³Sim](https://github.com/thu-nics/uni3sim) · [AI 预测协议](references/prediction.md)
- CUDA 算子的任务定义、正确性对照、微测与晋级方法。[Kernel Design Agents](https://github.com/NVlabs/kda)
- 推理优化和知识改进的双循环，以及可复核的成功与失败记录。[InferRSI](https://github.com/InferMatrixLab/InferRSI)

### 项目采用的方法

- 布局与延迟预测结合资源放置和流量分配（Li et al., 2023）、分阶段队列与 KV 交接（Zhong et al., 2024；Qin et al., 2025），并借鉴 Uni³Sim 的计算与互联建模（Yang et al., 2026；Zhu et al., 2026）。Vidur 和 AIConfigurator 为选择匹配的实测锚点提供依据。[预测方法](references/forecast-reasoning.md)
- 短测将具体实现与实际负载形状、正确性及耗时绑定（Ouyang et al., 2025；Xing et al., 2026）。逐迭代调度、前缀共享和推测解码验证决定回放时记录哪些等待和已提交 token（Yu et al., 2022；Zheng et al., 2024；Leviathan et al., 2023）。[联合验证](references/autotuning.md)
- 候选选择采用联合高斯条件化（Wilson et al., 2021）及可选 Thompson 抽样（Thompson, 1933）。共享测量规划比较信息价值（Frazier et al., 2009）。独立留出池用于检验选择偏差（Smith & Winkler, 2006），后续提案吸收执行轨迹反馈（Agrawal et al., 2026）。[选择器](scripts/serving_selection.py) · [共享测量](references/shared-measurements.md) · [经验与审计](references/prediction.md)

<details>
<summary>更多框架、硬件、性能工具与上游实现</summary>

### 平台与框架 Skills

- [SGLang · LLM Torch Profiler Analysis](https://github.com/sgl-project/sglang/tree/27997a872f3d49f724b519157d4c0b8e48346b5a/.agents/skills/llm-torch-profiler-analysis) — 复用 kernel 归因、重叠和融合分析代码，适配为本项目的离线三表分析器。[第三方声明](THIRD_PARTY_NOTICES.txt)
- [NVIDIA · Nsight Systems 分析 skill](profiling/nsight-systems/SKILL.md) — 完整保留上游脚本、索引与文档清单，仅在 NVIDIA 报告验收及分析阶段加载，用于核验和分析 `.nsys-rep` 报告。
- [昇腾 MindStudio-Agent](https://gitcode.com/Ascend/msagent/blob/master/docs/en/user_guide/integration-guide.md) — 采用先定位慢 rank、再区分通信等待与计算耗时的流程。
- [AMD Magpie](https://github.com/amd/skills/blob/6c17cc32376b5ea75eb867e8e92901d3a18aeef8/skills/magpie-kernel-evaluator/SKILL.md) — 从推理 trace 定位热点，验证候选算子，再回到服务复测。
- [Intel Skills](https://github.com/intel/skills) — 按框架选择 XPU 采集与压测工具，按核数对比 Linux CPU 热点。
- [vLLM · Kernel Microbenchmark](https://github.com/vllm-project/vllm/tree/0c1fcdb649bb84ea178379c7badf2953fe1c4fcf/.agents/skills/kernel-microbenchmark) · [Profiling Guide](https://docs.vllm.ai/en/stable/contributing/profiling/) — 用实际 shape 和可比基线复测热点 kernel。

### 性能建模与实验验收

- 部署性能估算与缓存感知调度。 [AIConfigurator](https://github.com/ai-dynamo/aiconfigurator) · [SGLang 缓存与调度实现](https://github.com/sgl-project/sglang/blob/main/python/sglang/srt/managers/schedule_policy.py)
- 集合通信带宽、慢 rank 与请求级指标。 [NCCL Tests 带宽定义](https://github.com/NVIDIA/nccl-tests/blob/master/doc/PERFORMANCE.md) · [Ascend msprof-analyze 集群分析指南](https://github.com/Ascend/msprof-analyze/blob/master/docs/en/user_guide/cluster_analyse_instruct.md) · [vLLM 官方指标定义](https://docs.vllm.ai/en/latest/usage/metrics/)
- [Super Reasoning Engine](https://github.com/HappyFox001/Super-Reasoning-Engine/tree/a864c213000fc776a99d0d916019ae3d18d376a6) — 借鉴瓶颈收益估算、基线波动判断和固定评测输入检查，适配多平台联合候选。

### 性能采集与分析

- [PyTorch Profiler Recipe](https://docs.pytorch.org/tutorials/recipes/recipes/profiler_recipe.html) · [Profiler API](https://docs.pytorch.org/docs/2.15/profiler.html) — 算子耗时、输入形状和调用栈采集。
- [Temporal Breakdown](https://hta.readthedocs.io/en/latest/source/features/temporal_breakdown.html) — 按设备分析计算、通信和内存活动的时间分布。
- [NVIDIA Nsight Systems User Guide](https://docs.nvidia.com/nsight-systems/UserGuide/index.html) — 从系统时间线定位 CPU 发射、同步和通信等待。
- [NVIDIA Nsight Compute Profiling Guide](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html) — 用硬件计数器判断单个 CUDA kernel 的计算或带宽瓶颈。
- [Moore Perf System](https://www.mthreads.com/product/MoorePerfSystem) · [Moore Perf Compute](https://docs.mthreads.com/mooreperf/mooreperf-doc-online/moore_perf_compute/introduction/) · [OpenXLA XProf](https://openxla.org/xprof/hlo_op_profile) · [Apple Metal GPU 计数器](https://developer.apple.com/documentation/xcode/analyzing-apple-gpu-performance-using-counter-statistics) — 平台时间线、算子与硬件计数器分析。

### 算子实现与加速库

- Attention、MoE 与矩阵乘 · [CANN ops-transformer](https://gitcode.com/cann/ops-transformer) · [FlashInfer](https://github.com/flashinfer-ai/flashinfer) · [DeepGEMM](https://github.com/deepseek-ai/DeepGEMM) · [AITER](https://github.com/ROCm/aiter)
- 昇腾矩阵乘与社区内核 · [CATLASS](https://gitcode.com/cann/catlass) · [TileLang Ascend](https://github.com/tile-ai/tilelang-ascend)
- NVIDIA 矩阵乘与注意力 · [CUTLASS](https://github.com/NVIDIA/cutlass) · [FlashAttention](https://github.com/Dao-AILab/flash-attention)
- AMD 矩阵乘与注意力 · [hipBLASLt](https://github.com/ROCm/rocm-libraries/tree/develop/projects/hipblaslt) · [Composable Kernel](https://github.com/ROCm/rocm-libraries/tree/develop/projects/composablekernel) · [FlashAttention ROCm 后端](https://github.com/Dao-AILab/flash-attention#amd-rocm-support)
- 通用算子与设备后端 · [XPU 算子](https://github.com/intel/torch-xpu-ops) · [oneDNN](https://github.com/uxlfoundation/oneDNN) · [torch_musa](https://github.com/MooreThreads/torch_musa) · [MLX](https://github.com/ml-explore/mlx)

### 通信与数据传输

- 集合通信 · [HCCL](https://gitcode.com/cann/hccl) · [NCCL](https://github.com/NVIDIA/nccl) · [RCCL](https://github.com/ROCm/rccl) · [oneCCL](https://github.com/uxlfoundation/oneCCL)
- 专家并行通信 · [DeepEP](https://github.com/deepseek-ai/DeepEP) · [ROCm DeepEP](https://github.com/ROCm/DeepEP)
- Prefill / Decode 间的 KV 传输 · [Mooncake](https://github.com/kvcache-ai/Mooncake)

### 推理框架与部署配置

- Ascend · [模型与配置](https://docs.vllm.ai/projects/ascend/en/latest/) · [GLM-5.3 配置](https://docs.vllm.ai/projects/ascend/en/v0.27.1rc/tutorials/models/GLM5.3.html) · [vLLM-Ascend 已合并 PR](https://github.com/vllm-project/vllm-ascend/pulls?q=is%3Apr+is%3Amerged)
- vLLM 与 SGLang · [vLLM Recipes](https://docs.vllm.ai/projects/recipes/en/latest/) · [vLLM 已合并 PR](https://github.com/vllm-project/vllm/pulls?q=is%3Apr+is%3Amerged) · [SGLang 调参指南](https://docs.sglang.io/docs/advanced_features/hyperparameter_tuning) · [SGLang 已合并 PR](https://github.com/sgl-project/sglang/pulls?q=is%3Apr+is%3Amerged)
- 平台框架 · [插件依赖矩阵](https://docs.vllm.ai/projects/ascend/en/latest/getting_started/installation.html) · [TensorRT-LLM](https://github.com/NVIDIA/TensorRT-LLM)
- 平台适配 · [MUSA 框架与模型 recipe](platforms/moore/sources.md) · [TPU Inference](https://github.com/vllm-project/tpu-inference) · [MLX LM](https://github.com/ml-explore/mlx-lm)
- ServeRSI 调优流程 · [选择与验证方法](references/optimization-sources.md)

</details>

## 参考文献

- Agrawal, A., Kedia, N., Mohan, J., Panwar, A., Kwatra, N., Gulavani, B., Ramjee, R., and Tumanov, A. Vidur: A Large-Scale Simulation Framework For LLM Inference. *MLSys*, 2024. [Source](https://www.microsoft.com/en-us/research/publication/vidur-a-large-scale-simulation-framework-for-llm-inference/)

- Agrawal, A., Kedia, N., Panwar, A., Mohan, J., Kwatra, N., Gulavani, B., Tumanov, A., and Ramjee, R. Taming Throughput-Latency Tradeoff in LLM Inference with Sarathi-Serve. *OSDI*, pp. 117–134, 2024. [Source](https://www.usenix.org/conference/osdi24/presentation/agrawal)

- Agrawal, L. A., Tan, S., Soylu, D., Ziems, N., Khare, R., Opsahl-Ong, K., Singhvi, A., Shandilya, H., Ryan, M. J., Jiang, M., Potts, C., Sen, K., Dimakis, A., Stoica, I., Klein, D., Zaharia, M., and Khattab, O. GEPA: Reflective Prompt Evolution Can Outperform Reinforcement Learning. *ICLR*, pp. 8479–8565, 2026. [Source](https://proceedings.iclr.cc/paper_files/paper/2026/hash/0e9e708b6f48e14fd0ac29e167413f76-Abstract-Conference.html)

- Amdahl, G. M. Validity of the single processor approach to achieving large scale computing capabilities. *AFIPS Spring Joint Computer Conference*, pp. 483–485, 1967. [Source](https://doi.org/10.1145/1465482.1465560)

- Dao, T., Fu, D. Y., Ermon, S., Rudra, A., and Ré, C. FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness. *NeurIPS*, 2022. [Source](https://proceedings.neurips.cc/paper/2022/hash/67d57c32e20fd0a7a302cb81d36e40d5-Abstract-Conference.html)

- Dean, J., and Barroso, L. A. The Tail at Scale. *Communications of the ACM, 56(2)*, pp. 74–80, 2013. [Source](https://doi.org/10.1145/2408776.2408794)

- Ding, L., Wang, S., Huang, Y., Wan, F., Zhang, Y., Han, Q., Xu, Y., Zhang, F., Chu, X., You, G., Zhang, W., Jiang, D., and Zhang, Y. Φ-Bench: Can Large Language Models Engineer the Infrastructure That Powers Them? *arXiv:2609.10226*, 2026. [Source](https://arxiv.org/abs/2609.10226)

- Frazier, P., Powell, W., and Dayanik, S. The Knowledge-Gradient Policy for Correlated Normal Beliefs. *INFORMS Journal on Computing, 21(4)*, pp. 599–613, 2009. [Source](https://doi.org/10.1287/ijoc.1080.0314)

- HappyFox001. Super Reasoning Engine. *Software, GitHub*, revision a864c21, accessed December 6, 2026. [Source](https://github.com/HappyFox001/Super-Reasoning-Engine/tree/a864c213000fc776a99d0d916019ae3d18d376a6)

- InferMatrixLab. InferRSI. *Software, GitHub*, revision 51282aa, accessed December 6, 2026. [Source](https://github.com/InferMatrixLab/InferRSI/tree/51282aa876c203cd842f7b0ccbdf85a6d02716b2)

- Kwon, W., Li, Z., Zhuang, S., Sheng, Y., Zheng, L., Yu, C. H., Gonzalez, J., Zhang, H., and Stoica, I. Efficient Memory Management for Large Language Model Serving with PagedAttention. *SOSP*, pp. 611–626, 2023. [Source](https://doi.org/10.1145/3600006.3613165)

- Leviathan, Y., Kalman, M., and Matias, Y. Fast Inference from Transformers via Speculative Decoding. *ICML*, pp. 19274–19286, 2023. [Source](https://proceedings.mlr.press/v202/leviathan23a.html)

- Li, Z., Zheng, L., Zhong, Y., Liu, V., Sheng, Y., Jin, X., Huang, Y., Chen, Z., Zhang, H., Gonzalez, J. E., and Stoica, I. AlpaServe: Statistical Multiplexing with Model Parallelism for Deep Learning Serving. *OSDI*, pp. 663–679, 2023. [Source](https://www.usenix.org/conference/osdi23/presentation/li-zhouhan)

- Little, J. D. C. A Proof for the Queuing Formula: L = λ W. *Operations Research, 9(3)*, pp. 383–387, 1961. [Source](https://doi.org/10.1287/opre.9.3.383)

- ModelScope Team. EvalScope: Evaluation Framework for Large Models. *Software, GitHub*, 2024. [Source](https://github.com/modelscope/evalscope)

- NVlabs. Kernel Design Agents. *Software, GitHub*, revision acdd793, accessed December 6, 2026. [Source](https://github.com/NVlabs/kda/tree/acdd79343c5e9d0c7cb96289f26fd3f1051ce785)

- Ouyang, A., Guo, S., Arora, S., Zhang, A. L., Hu, W., Re, C., and Mirhoseini, A. KernelBench: Can LLMs Write Efficient GPU Kernels? *ICML, PMLR 267*, pp. 47356–47415, 2025. [Source](https://proceedings.mlr.press/v267/ouyang25a.html)

- Qin, R., Li, Z., He, W., Cui, J., Ren, F., Zhang, M., Wu, Y., Zheng, W., and Xu, X. Mooncake: Trading More Storage for Less Computation — A KVCache-centric Architecture for Serving LLM Chatbot. *FAST*, pp. 155–170, 2025. [Source](https://www.usenix.org/conference/fast25/presentation/qin)

- Smith, J. E., and Winkler, R. L. The Optimizer’s Curse: Skepticism and Postdecision Surprise in Decision Analysis. *Management Science, 52(3)*, pp. 311–322, 2006. [Source](https://doi.org/10.1287/mnsc.1050.0451)

- Thompson, W. R. On the Likelihood That One Unknown Probability Exceeds Another in View of the Evidence of Two Samples. *Biometrika, 25(3/4)*, pp. 285–294, 1933. [Source](https://doi.org/10.1093/biomet/25.3-4.285)

- Williams, S., Waterman, A., and Patterson, D. Roofline: An Insightful Visual Performance Model for Multicore Architectures. *Communications of the ACM, 52(4)*, pp. 65–76, 2009. [Source](https://doi.org/10.1145/1498765.1498785)

- Wilson, J. T., Borovitskiy, V., Terenin, A., Mostowsky, P., and Deisenroth, M. P. Pathwise Conditioning of Gaussian Processes. *Journal of Machine Learning Research, 22(105)*, pp. 1–47, 2021. [Source](https://www.jmlr.org/papers/v22/20-1260.html)

- Wu, P., and Xie, S. V*: Guided Visual Search as a Core Mechanism in Multimodal LLMs. *CVPR*, 2024. [Source](https://openaccess.thecvf.com/content/CVPR2024/html/Wu_V_Guided_Visual_Search_as_a_Core_Mechanism_in_Multimodal_CVPR_2024_paper.html)

- Xing, S., Zhai, Y., Jiang, A., Dong, Y., Wu, Y., Ye, Z., Ruan, C. F., Huang, Y., Zhang, Y., Yin, L., Bayyapu, A., Ceze, L., and Chen, T. FlashInfer-Bench: Building the Virtuous Cycle for AI-driven LLM Systems. *MLSys*, pp. 2016–2064, 2026. [Source](https://proceedings.mlsys.org/paper_files/paper/2026/hash/37e44c4b5321605735be9761f9b758fc-Abstract-Conference.html)

- Xu, T., Liu, Y., Lu, X., Zhao, Y., Zhou, X., Feng, A., Chen, Y., Shen, Y., Zhou, Q., Chen, X., Sherstyuk, I., Li, H., Thakkar, R., Hamm, B., Li, Y., Huang, X., Wu, W., Shanbhag, A., Kim, H., Chen, C., and Lai, J. AIConfigurator: Lightning-Fast Configuration Optimization for Multi-Framework LLM Serving. *arXiv:2601.06288*, 2026. [Source](https://arxiv.org/abs/2601.06288)

- Xu, X., Cheng, K., Wang, H., Huang, Y., Xiao, Y., Chen, Z., Zhong, Z., Liu, X., Li, Y., Li, Q., Lv, H., Zhang, J., Jiang, J., and Lin, Z. Drafting Agents, Not Just Tokens: Speculative Recursive Self-Improvement for Agentic Systems. *arXiv:2610.16491v2*, 2026. [Source](https://arxiv.org/abs/2610.16491v2)

- Yang, X., Zhu, Y., Xue, Y., Li, Z., Li, X., Wu, B., Li, W., Mao, Q., Li, B., Chen, X., Dai, G., Zhu, Z., Yang, H., Xie, Y., Zhu, Z., and Wang, Y. When Kernel Meets System: Chip-to-System Modeling across AI Hardware for LLM Serving. *IEEE Computer Architecture Letters*, pp. 1–4, 2026. [Source](https://doi.org/10.1109/LCA.2026.3752142)

- Ye, Z., Chen, L., Lai, R., Lin, W., Zhang, Y., Wang, S., Chen, T., Kasikci, B., Grover, V., Krishnamurthy, A., and Ceze, L. FlashInfer: Efficient and Customizable Attention Engine for LLM Inference Serving. *MLSys*, 2025. [Source](https://proceedings.mlsys.org/paper_files/paper/2025/hash/dbf02b21d77409a2db30e56866a8ab3a-Abstract-Conference.html)

- Yu, G.-I., Jeong, J. S., Kim, G.-W., Kim, S., and Chun, B.-G. Orca: A Distributed Serving System for Transformer-Based Generative Models. *OSDI*, pp. 521–538, 2022. [Source](https://www.usenix.org/conference/osdi22/presentation/yu)

- Zhao, C., Xu, Z., Zhao, L., Li, J., Xu, C., Xu, A., Liu, S., Zhou, K., and Yu, K. DeepGEMM: Clean and Efficient BLAS Kernel Library on GPU. *Software, GitHub*, 2025. [Source](https://github.com/deepseek-ai/DeepGEMM)

- Zhao, C., Zhou, S., Zhang, L., Deng, C., Xu, Z., Liu, Y., Yu, K., Li, J., and Zhao, L. DeepEP: An Efficient Expert-Parallel Communication Library. *Software, GitHub*, 2025. [Source](https://github.com/deepseek-ai/DeepEP)

- Zheng, L., Yin, L., Xie, Z., Sun, C., Huang, J., Yu, C. H., Cao, S., Kozyrakis, C., Stoica, I., Gonzalez, J. E., Barrett, C., and Sheng, Y. SGLang: Efficient Execution of Structured Language Model Programs. *NeurIPS*, 2024. [Source](https://proceedings.neurips.cc/paper_files/paper/2024/hash/724be4472168f31ba1c9ac630f15dec8-Abstract-Conference.html)

- Zhong, Y., Liu, S., Chen, J., Hu, J., Zhu, Y., Liu, X., Jin, X., and Zhang, H. DistServe: Disaggregating Prefill and Decoding for Goodput-optimized Large Language Model Serving. *OSDI*, pp. 193–210, 2024. [Source](https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin)

- Zhu, Y., Yang, X., Li, Z., Wu, B., Li, B., Li, W., Dai, G., Jia, H., Deng, S., Yang, H., Xie, Y., Zhu, Z., and Wang, Y. Making Protocol Effects Explicit: LLM-to-Packet Simulation for Superpod Interconnect Exploration. *arXiv:2611.30191*, 2026. [Source](https://arxiv.org/abs/2611.30191)
