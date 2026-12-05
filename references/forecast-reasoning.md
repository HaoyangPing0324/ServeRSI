# ServeRSI 的性能预测方法

predict 会话根据目标机器、候选实际执行路径和本轮负载作出判断。下面的模型供选择。一个估计可以只用一条匹配的实测，也可以组合多种方法。每次写清是哪条证据决定了首选，哪个尚未观测的条件最可能让两项交换名次。文献和社区实现提供机制与观测方法，其中报告的加速倍数只适用于原工作负载。

## 从实测锚点估计改动量

优先找同模型权重、框架与后端、设备互联、并发、输入输出长度、缓存状态和计时边界的冻结观测。最接近的候选可能比初始基线更有参考价值。对可匹配的批大小、上下文与精度，先用邻近形状的实测时间插值。跨内核分派、图捕获档位、显存容量或互联边界时，分别估计切换前后的路径。Vidur 将算子 profiling 与预测模型结合。AIConfigurator 的实现区分实测算子数据与基于硬件能力的估计，这一区别也适用于 agent 的证据说明。[Vidur，MLSys](https://www.microsoft.com/en-us/research/publication/vidur-a-large-scale-simulation-framework-for-llm-inference/) · [AIConfigurator](https://github.com/ai-dynamo/aiconfigurator) · [Uni³Sim](https://github.com/thu-nics/uni3sim)

对同一计时窗口，将锚点耗时按**互不重叠的关键路径**拆分。若窗口长为 $T_0$，受影响段占比为 $f$，该段局部加速比为 $s$，可先估 $T_1=T_0(1-f+f/s)+\Delta T_{\mathrm{new}}$。最后一项只放尚未计入的新等待或调度代价。若通信与计算重叠，取决于哪个依赖最后结束。能复原事件依赖时，沿最长路径合成。没有匹配锚点时，可用设备与工作量的上下界、相近观测的差异和主导假设作低置信估计。 [Amdahl 的局部加速模型](https://doi.org/10.1145/1465482.1465560)

例如，假设一个 100 ms 的步长里有 30 ms 位于可替换算子的关键路径。该段快一倍，调度新增 4 ms，步长估为 89 ms。如果这 30 ms 原先完全隐藏在并行通信后面，就应重算依赖关系。这个例子只演示计算方法。步长估计还需经过下述请求与队列分析，才能得到服务指标。

## 根据候选改变的机制选模型

| 候选改变什么 | 可以怎样估计 | 哪项证据会推翻判断 |
|---|---|---|
| 算子、量化、融合、attention 后端 | Roofline 的理想耗时下界为 $\max(F/P_{\rm peak},D/B_{\rm peak})$。$F$ 是运算量，$D$ 是穿过所考察存储层的字节数。在匹配形状的实测可用时，用有效算力和带宽近似该段耗时，再考虑未计入的启动、解包与格式转换。融合或分块可减少访存，即使运算量近似不变。 | 实际选中另一内核、额外反量化、工作集跨过缓存边界，都会改变估计。单批 decode、较大批 decode、长 prefill 分别判断瓶颈。[Roofline](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2008/Archive/EECS-2008-134.pdf) · [FlashAttention](https://arxiv.org/abs/2205.14135) |
| TP、EP 或跨节点通信 | 优先查匹配消息大小、rank 数和链路的 collective 用时。对带宽主导的 ring all-reduce，近似 $t=2(p-1)\alpha+[2(p-1)/p]S/B$。$S$ 是每 rank 的归约输入字节，$B$ 是有效链路带宽，$\alpha$ 是每步启动成本。若已有同尺寸算法带宽，直接用 $S/B_{\rm alg}$，避免重复乘通信系数。MoE 的 dispatch、最忙 rank 的专家计算及 combine 分别估算，依据并发依赖合成。 | 小消息、跨层互联、算法切换、专家负载偏斜及未隐藏的同步都会改变瓶颈。检查 rank 间最大 token 数和时间线。[NCCL Tests 带宽定义](https://github.com/NVIDIA/nccl-tests/blob/master/doc/PERFORMANCE.md) · [DeepEP 的 dispatch 与 combine](https://github.com/deepseek-ai/DeepEP) |
| 批预算、连续批处理、chunked prefill | 分开估 prefill-only、decode-only 和混合步。对一个请求累计它实际参与或等待的步长。较大的 prefill chunk 可能缩短新请求首发，同时让正在解码的请求经历更长的混合步。按首发与补发分别核对。 | 混合步比例、每步实际 prefill token、活跃 decode 数或执行顺序变化时，原基线的步长均值可能失效。[Sarathi-Serve，OSDI](https://www.usenix.org/conference/osdi24/presentation/agrawal) |
| KV 容量、前缀复用、显存阈值 | 对常规 K/V 分离的 attention，全模型每 token 的 KV 量近似 $2L H_{kv}d_h b$，依次为层数、KV 头数、头维及元素字节数。按本 rank 的实际分片或复制、页粒度、共享前缀与分配器预留换算容量。前缀命中减少本次需新算的 token，剩余 token 仍会读取已缓存上下文。 | MLA、混合 attention 和滑窗层需要按实际状态布局计算。超容量导致排队或抢占时，几个百分点的内存变化就可能反转尾延迟排序。[PagedAttention](https://arxiv.org/abs/2309.06180) · [SGLang 缓存与调度实现](https://github.com/sgl-project/sglang/blob/main/python/sglang/srt/managers/schedule_policy.py) |
| 副本数、路由、prefill/decode 分离 | 分开估每个副本的流量、可用批大小、排队与缓存命中。P/D 分离需要考虑两个阶段各自的队列以及未被隐藏的 KV 交接。粗估交接为启动开销加实际传输字节除以有效带宽；按首 token 实际从哪端发送决定它计入 TTFT 还是后续间隔。 | 热点路由、跨机链路、较小 TP 带来的单副本内存压力，以及两个阶段容量不匹配，都可能抵消增加副本的收益。[DistServe，OSDI](https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin) |

对陌生设备，先从本平台现有 trace 检查慢 rank、计算/通信/空闲时长及重叠，再判断哪个参数可从其他平台迁移。相同的并行度并不保证相同的链路、collective 算法或算子实现。可以把另一平台的瓶颈当作待检假设，具体效率系数以目标平台证据或明示的情形范围为依据。[Ascend msprof-analyze 集群分析指南](https://github.com/Ascend/msprof-analyze/blob/master/docs/en/user_guide/cluster_analyse_instruct.md)

## 先测能隔离的部分，再估联合方案

从候选的父版本和实际布局出发，沿请求路径列出变化。TP、PP、DP、EP、P/D、解码器、KV 路径、调度与算子实现都可以逐候选选择。在相同物理卡预算下，用副本实际流量估每个副本的 batch，用层间通信、慢 rank、显存与 KV 容量估布局代价。可用匹配消息大小的通信微测约束其中一段；跨节点排队、负载偏斜与重叠仍须估计。借鉴 AlpaServe 的布局与复用分析，以及 Uni³Sim 从算子、通信到系统时序的分解。[Li et al., 2023](https://www.usenix.org/conference/osdi23/presentation/li-zhouhan) · [Yang et al., 2026](https://doi.org/10.1109/LCA.2026.3752142) · [Zhu et al., 2026](https://arxiv.org/abs/2611.30191)

| 候选实际改变的路径 | 联合预测前可取得的局部证据 | 推到请求级时考虑什么 |
|---|---|---|
| 算子分派、attention、融合或 KV 读写 | 在实际 backend 和 dtype 下重放代表性及慢路径 shape，校验输出、同步并保存原版/候选的重复耗时。将算子定义、负载、实现版本和结果放在同一记录中。 | 按新布局的调用频率与 shape 分布加权，按依赖图只累计暴露时间。KV 容量改变还会影响排队及前缀命中。[Ouyang et al., 2025](https://proceedings.mlr.press/v267/ouyang25a.html) · [Xing et al., 2026](https://proceedings.mlsys.org/paper_files/paper/2026/hash/37e44c4b5321605735be9761f9b758fc-Abstract-Conference.html) · [Ye et al., 2025](https://arxiv.org/abs/2501.01005) |
| 框架调度、缓存路由、混合批次 | 重放相同请求到达、长度与初始缓存状态，覆盖 prefill、decode 或混合迭代。检查调度决定是否合法，记录步长、活跃序列数和等待。模拟回放说明使用的时间模型。 | 按各请求经历的排队与迭代合成 TTFT/TPOT；路由、缓存命中比例和 KV 搬运字节随候选重估。[Yu et al., 2022](https://www.usenix.org/conference/osdi22/presentation/yu) · [Zheng et al., 2024](https://arxiv.org/abs/2312.07104) · [Qin et al., 2025](https://www.usenix.org/conference/fast25/presentation/qin) |
| 开启或更换 speculative decoding | 在匹配的采样、上下文和目标模型下，取短解码窗口，记录每次 draft/verify 周期的耗时及实际提交给用户的 token 数，含回退和奖励 token（若适用）。检查采样语义和正确性。 | 局部 decode 时间/token 估为所有周期的关键路径耗时之和除以实际提交 token 总数。按候选的 batch、接受长度和 KV 开销重估；排队、首 token 与跨请求分布仍需单独合成。[Leviathan et al., 2023](https://proceedings.mlr.press/v202/leviathan23a.html) |

使用已匹配的测量可节省卡时；给出其适用条件。若跨卡布局无法用小规模试验代表，说明预算、缺失的中间量及会导致名次反转的范围。每项预测把局部实测值、基于实测的外推和仅有假设的部分写入 rationale；局部对照记录格式见[冻结输入](prediction.md#冻结输入)。

## 从请求得到 TTFT、TPOT、吞吐与 P99

同一请求 $i$ 的有效首末 token 时间分别记为 $t_{1,i}$、$t_{N,i}$，客户端实际发送时刻为 $a_i$。按任务的流事件定义，$\mathrm{TTFT}_i=t_{1,i}-a_i$，$\mathrm{TPOT}_i=(t_{N,i}-t_{1,i})/(N_i-1)$，后式需要 $N_i>1$。把排队、调度、执行、传输的有效时间映射回这两个边界。逐请求 TPOT 的 P99 与所有 token 间隔的 P99 有不同的权重。服务端排队时间、prefill 时间、实际上新算的 KV token 数、抢占数可以解释偏差，客户端记录决定用户看到的延迟。[vLLM 官方指标定义](https://docs.vllm.ai/en/latest/usage/metrics/)

有请求级基线时，优先对同一条请求施加候选的变化，再对新分布取分位数。只有分组数据时，可按请求流量混合首发/补发、命中/未命中或各副本的条件分布，$F(t)=\sum_g w_g F_g(t)$，用混合分布求 $Q_{.99}$。各组 P99 的加权平均、各阶段 P99 的和，都不足以确定服务 P99。路由或缓存策略变化也会改变 $w_g$。可按批次比较波动，给尾部稀少或依赖假设的候选标低置信；单凭均值无法确定 P99。[The Tail at Scale](https://research.google/pubs/the-tail-at-scale/)

将吞吐与延迟作量纲检查。正式窗口的输出吞吐为总输出 token 数除以约定墙钟时长。稳态下 Little 定律给出请求率 $X\approx\bar L/\bar W$，$\bar L$ 为实际平均在途数，$\bar W$ 为同边界平均请求停留时间。乘以平均输出长度可估输出 token/s。固定并发的初始填充和末尾排空会改变 $\bar L$，开放到达负载饱和时还需考虑积压。此式只检查均值。[Little，Operations Research](https://doi.org/10.1287/opre.9.3.383)

## 从估计得到本轮决策

- 对差距接近的首选与次选，改变一个有依据的不确定量，例如路由偏斜、通信重叠率或缓存命中率。记录在哪个取值附近排名互换，哪项已有观测支持当前首选。可在 forecast 中附低、高情形下的数值范围，注明假设。定性置信度和情形范围均由 agent 判断。
- 真机结果揭晓后，逐项比较冻结的原始值、校正值与实测值。先核对版本和计时定义，再回查最可能解释偏差的中间量，例如队列变长而 kernel 时间持平。若调整了下一轮判断，注明具体改变了哪个候选或估计。正负误差都保留。已被校正算法吸收的同一系统偏差避免再次手工叠加。
- 普通轮只有入选方案有真值。估计误差可按指标报告，整池选优能力需使用预先登记的留出候选。区分局部时间估准、尾延迟估准和排序选对三种结果。冻结、回放与观察的字段及命令见[预测协议](prediction.md)。
