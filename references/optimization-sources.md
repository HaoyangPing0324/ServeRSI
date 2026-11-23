# 查找可复用的推理优化

从本次关键路径选一行。先查模型 recipe 和线上实际加载的框架、插件版本，再按热点追到算子或通信后端。

| 目标 | 优先查找 | 查什么 |
| --- | --- | --- |
| Ascend + vLLM | [模型与配置](https://docs.vllm.ai/projects/ascend/en/latest/) · [vLLM-Ascend 已合并 PR](https://github.com/vllm-project/vllm-ascend/pulls?q=is%3Apr+is%3Amerged) · [CANN ops-transformer](https://gitcode.com/cann/ops-transformer) · [HCCL](https://gitcode.com/cann/hccl) | 按模型、SoC 和 CANN 版本找 attention、MoE 或通信融合实现；在插件查注册、触发条件和回退分支。 |
| NVIDIA | [FlashInfer](https://github.com/flashinfer-ai/flashinfer) · [DeepGEMM](https://github.com/deepseek-ai/DeepGEMM) · [DeepEP](https://github.com/deepseek-ai/DeepEP) · [NCCL](https://github.com/NVIDIA/nccl) | attention、低精度矩阵乘、专家 dispatch/combine、通用集合通信分别查；匹配 GPU 架构、数据布局、消息大小与互联。 |
| AMD | [AITER](https://github.com/ROCm/aiter) · [ROCm DeepEP](https://github.com/ROCm/DeepEP) · [RCCL](https://github.com/ROCm/rccl) | 查目标 gfx 架构和 ROCm 版本对应的 attention/MoE 后端、专家通信与集体通信。 |
| Intel XPU / CPU | [XPU 算子](https://github.com/intel/torch-xpu-ops) · [oneDNN](https://github.com/uxlfoundation/oneDNN) · [oneCCL](https://github.com/uxlfoundation/oneCCL) | 根据运行时实际调用的算子库或集合通信库查实现；CPU 同时核对 ISA、线程绑定与 NUMA。 |
| Moore Threads | [torch_musa](https://github.com/MooreThreads/torch_musa) · [MUSA 框架与模型 recipe](../platforms/moore/sources.md) | 从插件确认原生算子和 MCCL 路径，再查适配当前卡型的并行配置。 |
| TPU / Apple | [TPU Inference](https://github.com/vllm-project/tpu-inference) · [MLX](https://github.com/ml-explore/mlx) · [MLX LM](https://github.com/ml-explore/mlx-lm) | TPU 查对应代际的 kernel、分片与并行策略；Metal 查当前 MLX 后端的量化、批处理及内存约束。 |
| 框架与配置 | [vLLM Recipes](https://docs.vllm.ai/projects/recipes/en/latest/) · [vLLM 已合并 PR](https://github.com/vllm-project/vllm/pulls?q=is%3Apr+is%3Amerged) · [SGLang 已合并 PR](https://github.com/sgl-project/sglang/pulls?q=is%3Apr+is%3Amerged) · [SGLang 调参指南](https://docs.sglang.io/docs/advanced_features/hyperparameter_tuning) | 查模型 runner 的调度、图捕获、KV cache、并行策略与负载配置。PD 的 KV 传输另查当前 connector，如 [Mooncake](https://github.com/kvcache-ai/Mooncake)。 |

入口没有命中时，用“模型架构或算子符号 + 框架插件 + 卡型 + 性能现象”查 GitHub、GitCode 与全网。模型名找不到时按实际 backend、collective 或调用函数搜索。讨论、未合并 PR 和厂商性能文章可提供线索；继续追到实现、测试、适用版本和测量条件。

**例：Ascend 上的 vLLM GLM-5.3。** 从[精确模型 recipe](https://docs.vllm.ai/projects/ascend/en/v0.27.1rc/tutorials/models/GLM5.3.html)开始。该页标为实验性，命令基于 v0.23.0 镜像、多机混部。若 decode 时间线显示专家通信阻塞，先查当前插件中 `enable_fused_mc2` 的取值、实际分支和权重/拓扑条件；基线已命中同一实现时跳过重复开启。若耗时主要来自请求排队，则转查调度和批处理配置。PD 分离场景需另找对应证据。
