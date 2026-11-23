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
  <a href="#框架与硬件">框架与硬件</a> · <a href="#示例与产物">示例与产物</a>
</p>

BenchToTune 把硬件、模型、框架和部署方式相同的一组测量放在一个实验目录。多种卡型可以同时开工：每种卡型由一组 agent 负责设计、执行和分析，协调者汇总结果。你可以走完整流程，也可以只部署服务、只跑压测，或直接分析已有 trace。

## 快速开始

```bash
git clone https://github.com/HaoyangPing0324/BenchToTune.git
cd BenchToTune
```

用 Codex 或 Claude Code 打开仓库，给出**卡型、模型、框架、部署方式**和想测的问题。其他 coding agent 可直接读取 [SKILL.md](SKILL.md)。

> 在 H20 上用 SGLang 单服务部署 Qwen3-30B-A3B。先验证一次真实问答，再用输入 1024、输出 512 tokens，分别测并发 1、4、8。哪一档的逐 token 延迟开始明显上升？

Agent 会生成 `environment.toml`。填好 SSH 目标、远端工作目录和模型路径，再告诉它“配置已就绪”。真实部署需要兼容的容器镜像和可用设备；跨卡型并行还需要客户端支持相应数量的子 agent。多台候选机器可复用一份[主机清单](servers.toml)。

<details>
<summary>没有 GPU？先在本地创建一份实验配置</summary>

在仓库根目录用 Python 3.11+ 执行：

```bash
python3 scripts/create_inference_project.py --init --workspace workspace \
  --hardware gpu --hardware-type "Example GPU" --model qwen3-8b \
  --framework sglang --deployment single
```

生成文件位于 `workspace/gpu/qwen3-8b/sglang/single/environment.toml`。这一步无需连接服务器。

</details>

## 实验流程

| 阶段 | Agent 做什么 | 你能看到什么 |
|---|---|---|
| 部署 | 匹配模型和框架版本，检查资源，启动单服务或 Prefill–Decode 分离服务 | 实际启动命令、健康检查和一次真实生成结果 |
| 压测 | 固定输入/输出长度，按并发分档测量；首轮关闭 prefix cache | 每档请求成功数、token 吞吐、首 token 延迟和逐 token 延迟 |
| 采集 | 在持续负载中采集 PyTorch trace；支持的 NVIDIA 环境可采 Nsight Systems | 按 rank 验收的时间线；PD 部署分别保留 prefill、decode 两个角色的结果 |
| 分析 | 检查热点 kernel、计算与通信重叠、融合机会，再沿时间线核对谁在等待 | 可定位到具体窗口的瓶颈证据，以及值得验证的候选 |
| 优化 | 按目标和预算调整配置、框架或算子，先验正确性，再关闭 profiler 用原负载复测 | 基线与候选逐档对照，说明收益、代价和适用条件 |

[压测协议](benchmark/SKILL.md) · [采集协议](profiling/SKILL.md) · [离线 trace 分析](profiling/torch-triage/README.md) · [联合调优](references/autotuning.md) · [多 Agent 分工](multi-agent/README.md)

## 框架与硬件

服务框架以 **SGLang、vLLM** 为主。平台入口按设备和软件栈整理；具体模型、精度和拓扑支持取决于目标版本。下表表示资料覆盖范围，实测配置见实验报告。

| 平台 | 部署资料 |
|---|---|
| GPU / NPU | [NVIDIA CUDA](platforms/nvidia/sources.md) · [Ascend NPU](platforms/ascend/sources.md) · [AMD ROCm](platforms/amd/sources.md) · [Moore Threads MUSA](platforms/moore/sources.md) · [Intel XPU](platforms/intel/sources.md) |
| 其他后端 | [Google TPU](platforms/tpu/sources.md) · [Apple Metal](platforms/apple/sources.md) · [CPU](platforms/cpu/sources.md) |

## 示例与产物

| 示例 | 建议从这里看起 |
|---|---|
| **H20 · GLM · SGLang 单服务** | [完整实验报告](example/h20/glm-v53-flash/sglang/single/h20_glm-v53-flash_sglang_single.md)：从服务启动到请求验证、压测和采集。 |
| **H20 · DeepSeek · SGLang PD 分离** | [部署与采集报告](example/h20/deepseek-v4-flash/sglang/pd-aggregation/h20_deepseek-v4-flash_sglang_pd-aggregation.md) · [联合优化对照](example/h20/deepseek-v4-flash/sglang/pd-aggregation/tuning/20261021-joint-c1-c8-c32/AUTOTUNING_REPORT.md)：查看 P/D 两侧的配置和逐档性能变化。 |

每个实验保存在 `<workspace>/<hardware>/<model>/<framework>/<deployment>/`。环境配置写入 `environment.toml`，实验参数写入 `experiment.toml`，复现命令和结果汇总至 `<title>.md`。采集与调优产物分别在 `profiling_results/`、`tuning/`。示例中的主机和挂载路径按自己的环境填写，标有 placeholder 的文件仅展示布局。

## 开发与验证

在仓库根目录运行离线测试：

```bash
python3 -m unittest discover -s scripts/tests
```

[工程模板](scripts/templates/) · [工程校验器](scripts/validate_inference_project.py) · [交付规范](references/project-contract.md) · [压测目录职责](benchmark/SCOPE.md) · [采集目录职责](profiling/SCOPE.md)

## 参考资料

**直接采用**

- [SGLang · LLM Torch Profiler Analysis](https://github.com/sgl-project/sglang/tree/27997a872f3d49f724b519157d4c0b8e48346b5a/.agents/skills/llm-torch-profiler-analysis) — 复用 kernel 归因、重叠和融合分析代码，适配为本项目的离线三表分析器。[第三方声明](THIRD_PARTY_NOTICES.txt)
- [NVIDIA · Nsight Systems 分析 skill](profiling/nsight-systems/SKILL.md) — 随项目内置，用于核验和分析 `.nsys-rep` 报告。

**方法参考**

- [PyTorch Profiler Recipe](https://docs.pytorch.org/tutorials/recipes/recipes/profiler_recipe.html) · [Profiler API](https://docs.pytorch.org/docs/2.15/profiler.html) — 算子耗时、输入形状和调用栈采集。
- [Temporal Breakdown](https://hta.readthedocs.io/en/latest/source/features/temporal_breakdown.html) — 按设备分析计算、通信和内存活动的时间分布。
- [vLLM · Kernel Microbenchmark](https://github.com/vllm-project/vllm/tree/0c1fcdb649bb84ea178379c7badf2953fe1c4fcf/.agents/skills/kernel-microbenchmark) · [Profiling Guide](https://docs.vllm.ai/en/stable/contributing/profiling/) — 用实际 shape 和可比基线复测热点 kernel。
- [NVIDIA Nsight Systems User Guide](https://docs.nvidia.com/nsight-systems/UserGuide/index.html) — 从系统时间线定位 CPU 发射、同步和通信等待。
- [NVIDIA Nsight Compute Profiling Guide](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html) — 用硬件计数器判断单个 CUDA kernel 的计算或带宽瓶颈。

<p align="center"><a href="#快速开始"><img src="assets/icon.png" width="30" alt="返回快速开始"></a></p>
