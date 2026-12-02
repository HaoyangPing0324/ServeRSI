# 查找可复用的推理优化

CUDA 算子候选可参考 [NVIDIA Kernel Design Agents](https://github.com/NVlabs/kda) 的任务定义、正确性对照、微测及晋级流程；结合真实 shape 和 dispatch 复测。

进入调优且已有可比基线后做首次查询；后续轮次从上次查到的版本增量更新。仅加载目标平台，并同时走以下两条路径。

1. **盘点运行栈。** 记录镜像 digest、模型架构/精度、卡型与拓扑、框架及插件版本。从启动日志、包元数据、后端选择器和已有 trace 识别 prefill/decode 的 attention、GEMM/MoE、集合通信及 PD connector。给出已加载或已执行的证据；仅安装、推测或未能映射到源码版本的项单列。
2. **枚举上游差异。** 查各组件的活跃仓库、releases、维护分支及默认分支，冻结现场版本和查询时的目标 tag/SHA。用 Git 或托管平台的 compare/commits 接口逐页查版本区间。两端有源码时先看 `git log --oneline BASE..HEAD_REF`、`git diff --name-status BASE HEAD_REF`，再读相关 diff；将 BASE 和 HEAD_REF 换为已核实的引用。检查后端注册、调度、通信路径、默认参数、构建脚本、依赖锁及子模块指针。依赖升级继续比较其新旧版本，检查基线是否已回移同一补丁。分叉版本核对共同祖先和双方补丁；闭源组件用发行说明、兼容矩阵和实际构建号。
3. **独立查替代实现。** 即使上游已有候选，也从下表的平台官方库、框架新注册的 backend、社区库和模型 recipe 各查相关路径。按原语、shape/dtype、专家数、消息量、互联和目标延迟/吞吐匹配邻近模型的实现。用 GitHub、GitCode 和全网检索补充仓外方案，追到源码、版本及测试条件。厂商或社区的微测成绩用于排序。
4. **留下可续查的结果。** 在已有工程报告记查询日期、组件与仓库、已查区间终点、社区来源，以及候选或排除理由。分页截断、仓库迁移、离线和版本未知时标明覆盖缺口；完整覆盖后才推进该组件的查询位置。基线、硬件或后端变更时重查受影响部分。

| 目标 | 优先查找 | 查什么 |
| --- | --- | --- |
| Ascend + vLLM | [模型与配置](https://docs.vllm.ai/projects/ascend/en/latest/) · [vLLM-Ascend 已合并 PR](https://github.com/vllm-project/vllm-ascend/pulls?q=is%3Apr+is%3Amerged) · [CANN ops-transformer](https://gitcode.com/cann/ops-transformer) · [HCCL](https://gitcode.com/cann/hccl) · [插件依赖矩阵](https://docs.vllm.ai/projects/ascend/en/latest/getting_started/installation.html) · [CATLASS](https://gitcode.com/cann/catlass) · [TileLang Ascend](https://github.com/tile-ai/tilelang-ascend) | 按模型、SoC 和 CANN 版本找 attention、MoE 或通信融合实现；在插件查注册、触发条件和回退分支。 |
| NVIDIA | [FlashInfer](https://github.com/flashinfer-ai/flashinfer) · [DeepGEMM](https://github.com/deepseek-ai/DeepGEMM) · [DeepEP](https://github.com/deepseek-ai/DeepEP) · [NCCL](https://github.com/NVIDIA/nccl) · [TensorRT-LLM](https://github.com/NVIDIA/TensorRT-LLM) · [CUTLASS](https://github.com/NVIDIA/cutlass) · [FlashAttention](https://github.com/Dao-AILab/flash-attention) | attention、低精度矩阵乘、专家 dispatch/combine、通用集合通信分别查；匹配 GPU 架构、数据布局、消息大小与互联。 |
| AMD | [AITER](https://github.com/ROCm/aiter) · [ROCm DeepEP](https://github.com/ROCm/DeepEP) · [RCCL](https://github.com/ROCm/rccl) · [hipBLASLt](https://github.com/ROCm/rocm-libraries/tree/develop/projects/hipblaslt) · [Composable Kernel](https://github.com/ROCm/rocm-libraries/tree/develop/projects/composablekernel) · [FlashAttention ROCm 后端](https://github.com/Dao-AILab/flash-attention#amd-rocm-support) | 查目标 gfx 架构和 ROCm 版本对应的 attention/MoE 后端、专家通信与集体通信。 |
| Intel XPU / CPU | [XPU 算子](https://github.com/intel/torch-xpu-ops) · [oneDNN](https://github.com/uxlfoundation/oneDNN) · [oneCCL](https://github.com/uxlfoundation/oneCCL) | 根据运行时实际调用的算子库或集合通信库查实现；CPU 同时核对 ISA、线程绑定与 NUMA。 |
| Moore Threads | [torch_musa](https://github.com/MooreThreads/torch_musa) · [MUSA 框架与模型 recipe](../platforms/moore/sources.md) | 从插件确认原生算子和 MCCL 路径，再查适配当前卡型的并行配置。 |
| TPU / Apple | [TPU Inference](https://github.com/vllm-project/tpu-inference) · [MLX](https://github.com/ml-explore/mlx) · [MLX LM](https://github.com/ml-explore/mlx-lm) | TPU 查对应代际的 kernel、分片与并行策略；Metal 查当前 MLX 后端的量化、批处理及内存约束。 |
| 框架与配置 | [vLLM Recipes](https://docs.vllm.ai/projects/recipes/en/latest/) · [vLLM 已合并 PR](https://github.com/vllm-project/vllm/pulls?q=is%3Apr+is%3Amerged) · [SGLang 已合并 PR](https://github.com/sgl-project/sglang/pulls?q=is%3Apr+is%3Amerged) · [SGLang 调参指南](https://docs.sglang.io/docs/advanced_features/hyperparameter_tuning) | 查模型 runner 的调度、图捕获、KV cache、并行策略与负载配置。PD 的 KV 传输另查当前 connector，如 [Mooncake](https://github.com/kvcache-ai/Mooncake)。 |

先选兼容的已发布实现，再看已合并但未发布的补丁；未合并 PR 标作实验候选。记录可复现的最小接入方式（已有开关、升级单个依赖、移植补丁或自研适配），将入选项交给[调优验证](autotuning.md)。

**例：Ascend 上的 vLLM GLM-5.3。** 从[精确模型 recipe](https://docs.vllm.ai/projects/ascend/en/v0.27.1rc/tutorials/models/GLM5.3.html)开始。该页标为实验性，命令基于 v0.23.0 镜像、多机混部。若 decode 时间线显示专家通信阻塞，先查当前插件中 `enable_fused_mc2` 的取值、实际分支和权重/拓扑条件；基线已命中同一实现时跳过重复开启。若耗时主要来自请求排队，则转查调度和批处理配置。PD 分离场景需另找对应证据。
