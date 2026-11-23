<p align="center"><img src="assets/wordmark.png" width="510" alt="BenchToTune"></p>

# <img src="assets/icon.png" width="36" height="36" alt=""> 从压测到优化

**中文** · 面向 AI Agent 的大模型推理实验工具包：部署服务、测量基线、定位瓶颈，并在相同负载下验证优化收益。

**English** · An agent toolkit for reproducible LLM serving experiments. Deploy a service, measure a baseline, trace bottlenecks, and verify improvements under the same workload.

[快速开始](#快速开始) · [看一个完整实验](#看一个完整实验) · [平台与工具](#平台与工具) · [English quickstart](#english-quickstart)

## 这个项目解决什么问题

同一个模型，换一档并发、开启前缀缓存，或者把 prefill 和 decode 分到两台机器，吞吐和延迟都可能改变。这个项目把**硬件、检查点、框架、部署拓扑**固定为一次实验的身份，让 agent 保存实际配置、测量负载和命令。看到“改快了”时，可以追问三个问题：哪档并发变快了？慢请求是否也受益？下一次能否复现？

| 想回答的问题 | 工具会留下什么 |
|---|---|
| 这个模型在我的设备上能否提供服务？ | 与当前版本匹配的部署配置、启动命令、健康检查和一次真实生成结果 |
| 服务在什么负载下开始变慢？ | 按并发分档的基线，保留请求数、token 数、吞吐、延迟和失败情况；首轮关闭 prefix cache |
| 时间花在计算、通信还是等待？ | 单服务混合时间线，或 PD 两种角色各自的 trace；可从单 rank 的热点追到 CPU 调用和设备 stream |
| 改参数、框架或算子后有收益吗？ | 同检查点、同资源和同负载的对照，附正确性验证、实际改动和可独立阅读的实验报告 |

## 快速开始

克隆并进入仓库：

```bash
git clone https://github.com/HaoyangPing0324/BenchToTune.git
cd BenchToTune
```

**用 agent 运行。** 用能读取工作区文件的 coding agent 打开仓库根目录。Codex 和 Claude Code 的入口均指向 [SKILL.md](SKILL.md)；其他客户端可显式要求读取该文件。实际部署需要已配置的 SSH 目标、模型、兼容镜像及可用设备。按精确卡型并行调度需要客户端支持对应的子 agent 容量。只查看示例或初始化配置无需 GPU。

给 agent 一个可以验收的请求：

> 读取 SKILL.md。在我的 NVIDIA H20 上，用 SGLang 单服务部署 Qwen3-30B-A3B。先验证一次真实问答，再用输入 1024、输出 512、并发 1/4/8 建立基线。告诉我从哪一档开始逐 token 延迟明显上升。

**先离线试一次。** 在仓库根目录，用 Python 3.11+ 执行下列命令。它只创建实验配置，不连接远端。

```bash
python3 scripts/create_inference_project.py --init --workspace workspace --hardware gpu --hardware-type "Example GPU" --model qwen3-8b --framework sglang --deployment single
```

打开生成的 `workspace/gpu/qwen3-8b/sglang/single/environment.toml`。填入自己的 SSH 别名、远端工程目录、宿主机模型目录及容器内模型路径，然后告诉 agent 配置已就绪。需要复用多台主机时，把[示例清单](servers.toml)复制到实验工作区，换成自己的 SSH 别名，在初始化时选择对应的 hardware alias。已有实验保留自己的主机快照。

## 看一个完整实验

- **单服务部署**：[H20 / GLM / SGLang 实验报告](example/h20/glm-v53-flash/sglang/single/h20_glm-v53-flash_sglang_single.md)。从一份报告顺着启动命令、请求和采集步骤阅读。适合第一次了解工程布局。
- **Prefill–Decode 分离**：[H20 / DeepSeek / SGLang 实验报告](example/h20/deepseek-v4-flash/sglang/pd-aggregation/h20_deepseek-v4-flash_sglang_pd-aggregation.md)。查看两个角色的资源和采集边界，再读[一次联合优化对照](example/h20/deepseek-v4-flash/sglang/pd-aggregation/tuning/20261021-joint-c1-c8-c32/AUTOTUNING_REPORT.md)。

示例展示特定配置的历史记录，标为 placeholder 的文件仅演示布局。示例里的主机名、宿主机挂载和端口都要换成本次实验的实际值。

## 平台与工具

| 层次 | 从哪里开始 |
|---|---|
| 部署 | [八类平台资料](platforms/README.md)覆盖 NVIDIA、Ascend、AMD、Moore Threads、Intel XPU、TPU、Apple Metal 和 CPU。每个组合分别核对精确型号、框架版本、模型与后端。 |
| 压测 | [Benchmark](benchmark/SKILL.md) 定义输入/输出长度、并发、预热、成功条件及可比性。 |
| 采集 | [Profiling](profiling/SKILL.md) 规定持续负载下的采集窗口和各 rank 验收条件。NVIDIA 环境可结合 [Nsight Systems](profiling/nsight-systems/SKILL.md)。 |
| 离线分析 | [PyTorch trace 三表分析器](profiling/torch-triage/README.md)输出热点、重叠机会与融合候选；[分析规则](references/analysis-report.md)说明如何核对关键路径。 |
| 优化 | [联合调优](references/autotuning.md)把配置、框架和算子候选绑定到基线与验证预算。 |

## 实验文件

| 文件 | 用途 |
|---|---|
| `environment.toml` | 每个实验的主机、目录与模型入口 |
| `experiment.toml` | 用户可查看、编辑并要求应用的设计参数 |
| `<title>.md` | 按实际完成的阶段汇集源码、命令和结果的正式报告 |
| `profiling_results/`、`tuning/` | 实际开展采集或优化后产生的 trace、分析和候选对照 |

实验目录为 `<workspace>/<hardware>/<model>/<framework>/<deployment>/`。阶段可独立请求：只部署、只压测或只分析已有 trace。资源归属、分工与交付边界见[任务契约](references/task-contract.md)、[角色分工](multi-agent/README.md)及[工程契约](references/project-contract.md)。

## English quickstart

Open the checkout with a coding agent and point it at [SKILL.md](SKILL.md). For an offline first run, execute the Python command above and open the generated TOML file. For a live deployment, provide your own SSH target, model directory and compatible container image.

Try asking: *“Deploy Qwen3-30B-A3B on my H20 using SGLang. Verify one generation, benchmark concurrency 1, 4 and 8 under the same workload, and report where inter-token latency starts to rise.”* The agent records the commands and results for each requested stage. Start with the [single-service example](example/h20/glm-v53-flash/sglang/single/) or the [disaggregated serving example](example/h20/deepseek-v4-flash/sglang/pd-aggregation/).

## 开发与验证

在仓库根目录运行离线测试。修改共享协议时，同步检查[单服务与 PD 模板](scripts/templates/)和对应示例；涉及长期运行或真实加速器的验证另行记录。

```bash
python3 -m unittest discover -s scripts/tests
```

[生成器](scripts/create_inference_project.py) · [工程校验器](scripts/validate_inference_project.py) · [Benchmark 目录职责](benchmark/SCOPE.md) · [Profiling 目录职责](profiling/SCOPE.md) · [Agent 配置](agents/openai.yaml)

## 参考与致谢

离线分析采用 [SGLang trace 分析实现](https://github.com/sgl-project/sglang/tree/27997a872f3d49f724b519157d4c0b8e48346b5a/.agents/skills/llm-torch-profiler-analysis)，见[第三方声明](THIRD_PARTY_NOTICES.txt)。分析与测量方法参考 [PyTorch Profiler](https://docs.pytorch.org/tutorials/recipes/recipes/profiler_recipe.html)、[Temporal Breakdown](https://hta.readthedocs.io/en/latest/source/features/temporal_breakdown.html)、[vLLM 微测](https://github.com/vllm-project/vllm/tree/0c1fcdb649bb84ea178379c7badf2953fe1c4fcf/.agents/skills/kernel-microbenchmark)、[Nsight Systems](https://docs.nvidia.com/nsight-systems/UserGuide/index.html) 和 [Nsight Compute](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html)。
