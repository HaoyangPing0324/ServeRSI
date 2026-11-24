<p align="center">
  <img src="assets/wordmark.png" width="430" alt="BenchToTune">
</p>
<h1 align="center">从推理压测到性能优化</h1>
<p align="center">
  <strong>面向 AI Agent 的大模型推理实验工具包：部署服务、测量基线、定位瓶颈，并在相同负载下验证优化收益。</strong>
</p>
<p align="center">
  An agent toolkit for reproducible LLM serving experiments.<br>
  Deploy a service, measure a baseline, trace bottlenecks, and verify improvements under the same workload.
</p>
<p align="center">
  <a href="#快速开始"><img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&amp;logoColor=white"></a>
  <a href="#框架与硬件"><img alt="SGLang and vLLM" src="https://img.shields.io/badge/Serving-SGLang%20%7C%20vLLM-543050"></a>
  <a href="platforms/README.md"><img alt="8 platform guides" src="https://img.shields.io/badge/Platform%20guides-8-D56347"></a>
</p>
<p align="center">
  <a href="#快速开始">快速开始</a> · <a href="#实验流程">实验流程</a> ·
  <a href="#多任务调度">多任务调度</a> · <a href="#项目结构">项目结构</a> · <a href="#框架与硬件">框架与硬件</a>
</p>

BenchToTune 把硬件、模型、框架和部署方式相同的一组测量放在一个实验目录。多种卡型可以同时开工。你可以走完整流程，也可以只部署服务、只跑压测，或直接分析已有 trace。

## 快速开始

**1. 安装一次。** 把下面这句话发给 Codex：

```text
$skill-installer 请把 https://github.com/HaoyangPing0324/BenchToTune 仓库根目录的 skill 安装为用户级 skill，名称为 bench-to-tune。
```

**2. 在自己的工作区使用。** 用 Codex 打开你要存放实验的工作区，发一条消息：

```text
$bench-to-tune 帮我部署 Qwen3-8B，再跑个压测。
```

Skill 会询问缺少的卡型、框架或部署方式，按需在当前工作区创建主机清单 `servers.toml`，并在实验子目录创建、预填 `environment.toml`。点开它给出的文件链接补全配置，回复「已填好」，即可继续部署和压测。

## 实验流程

| 阶段 | Agent 做什么 | 你能看到什么 |
|---|---|---|
| 部署 | 按目标版本的官方教程和配置启动服务 | 基线配置、启动命令和真实生成结果 |
| 压测 | 首轮统一关闭 prefix cache 后测基线，其余性能设置沿用官方值 | 每档请求成功数、token 吞吐、首 token 延迟和逐 token 延迟 |
| 采集 | 在持续负载中采集 PyTorch trace；支持的 NVIDIA 环境可采 Nsight Systems | 按 rank 验收的时间线；PD 部署分别保留 prefill、decode 两个角色的结果 |
| 分析 | 检查热点 kernel、计算与通信重叠、融合机会，再沿时间线核对谁在等待 | 可定位到具体窗口的瓶颈证据，以及值得验证的候选 |
| 优化 | 有可比基线后，检索官方和社区优化，验证候选正确性，再用原负载复测 | 基线与候选逐档对照，说明收益、代价和适用条件 |

[压测协议](benchmark/SKILL.md) · [采集协议](profiling/SKILL.md) · [离线 trace 分析](profiling/torch-triage/README.md) · [联合调优](references/autotuning.md)

### 一轮调优怎样做决定

假设 decode 变慢，agent 先从请求时间线定位等待发生在哪个 rank、哪个并发档。若耗时集中在专家通信，就按实际消息大小、互联和权重格式查找平台通信库、框架补丁与融合算子。估算收益时只计关键路径上暴露的等待时间。

一次服务压测或采集可能耗时数十分钟。BenchToTune 允许将调度参数、通信后端、框架补丁和算子组成**一个联合候选**。默认从完整基线提取并发 1、8、32 三档，用同一套候选压测同时观察吞吐、首 token 延迟、逐 token 延迟和尾延迟。每项改动可追溯，收益按整个候选报告。

| 实验问题 | 到哪里看 |
|---|---|
| 服务实际按什么配置运行？ | 实验目录的 `experiment.toml` 保存设计参数，`experiment.env` 与服务启动记录还原实际命令。 |
| 哪些改动允许尝试，什么结果算通过？ | 本轮 `AUTOTUNING_PLAN.md` 写明主目标、质量与延迟约束、允许改动及预算。 |
| 如何知道提速来自同一套评测？ | 压测前比对固定输入、计时和计数代码的指纹；压测后逐档核对成功率和实际 token 量。有重复基线时，同时报告波动范围。 |

[联合调优协议](references/autotuning.md) · [上游实现索引](references/optimization-sources.md)

## 多任务调度

主协调者（coordinator）按精确卡型分派实验，再汇总各组结果。图中 A、B、C 是任务，α、β 是卡型。A 和 B 共用 α 的 scheduler，即使模型不同或分布在多台同型号机器上。每个 scheduler 管理设计（design）、执行（execute）、分析（analyze）三个角色及各自的队列。

![任务 A 和 B 汇入卡型 α，C 汇入卡型 β；下方时间线展示设计、压测和结果分析如何交错执行](assets/multi-agent-scheduling.png)

沿时间线看：T2 时，execute 压测 A，design 同时为 B 准备隔离配置。到 T3，A 的结果已验收，analyze 可以按授权分析 A；若 B 的配置就绪且资源已预留，execute 就可以开始压测 B。各阶段可按任务需要单独执行。[角色分工](multi-agent/README.md) · [调度规则](multi-agent/task-pipeline.md)

## 项目结构

```text
BenchToTune/
├── SKILL.md             # 按任务选择部署、压测或调优流程
├── AGENTS.md            # Codex 等 agent 的工作区入口
├── CLAUDE.md            # Claude Code 的工作区入口
├── agents/              # Codex skill 元数据
├── servers.toml         # 工作区主机清单模板
├── environment.toml     # 单个实验的环境配置模板
├── platforms/           # 各硬件平台的官方资料与实测经验
├── benchmark/           # 压测负载、指标与执行规则
├── profiling/           # 性能采集与 trace 分析
├── references/          # 部署、调优、上游实现检索与报告规范
├── multi-agent/         # 多环境并行实验的角色与分工
├── scripts/             # 实验工程生成、校验和结果比较
│   ├── templates/       # 单服务与 PD 分离实验模板
│   └── tests/           # 离线测试
├── example/             # 实验示例与报告
└── assets/              # 项目 Logo 和图标
```

## 框架与硬件

主要推理框架为 **SGLang、vLLM**。[平台指南](platforms/README.md)收录了 NVIDIA、Ascend、AMD、Moore Threads、Intel XPU、Google TPU、Apple Metal 和 CPU 的部署资料。

## 参考资料

### 平台与框架 Skills

- [SGLang · LLM Torch Profiler Analysis](https://github.com/sgl-project/sglang/tree/27997a872f3d49f724b519157d4c0b8e48346b5a/.agents/skills/llm-torch-profiler-analysis) — 复用 kernel 归因、重叠和融合分析代码，适配为本项目的离线三表分析器。[第三方声明](THIRD_PARTY_NOTICES.txt)
- [NVIDIA · Nsight Systems 分析 skill](profiling/nsight-systems/SKILL.md) — 随项目内置，用于核验和分析 `.nsys-rep` 报告。
- [昇腾 MindStudio-Agent](https://gitcode.com/Ascend/msagent/blob/master/docs/en/user_guide/integration-guide.md) — 采用先定位慢 rank、再区分通信等待与计算耗时的流程。
- [AMD Magpie](https://github.com/amd/skills/blob/6c17cc32376b5ea75eb867e8e92901d3a18aeef8/skills/magpie-kernel-evaluator/SKILL.md) — 从推理 trace 定位热点，验证候选算子，再回到服务复测。
- [Intel Skills](https://github.com/intel/skills) — 按框架选择 XPU 采集与压测工具，按核数对比 Linux CPU 热点。
- [vLLM · Kernel Microbenchmark](https://github.com/vllm-project/vllm/tree/0c1fcdb649bb84ea178379c7badf2953fe1c4fcf/.agents/skills/kernel-microbenchmark) · [Profiling Guide](https://docs.vllm.ai/en/stable/contributing/profiling/) — 用实际 shape 和可比基线复测热点 kernel。

### 性能建模与实验验收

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
- BenchToTune 调优流程 · [选择与验证方法](references/optimization-sources.md)

<p align="center"><a href="#快速开始"><img src="assets/icon.png" width="30" alt="返回快速开始"></a></p>
