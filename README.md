<p align="center"><img src="assets/wordmark.png" width="360" alt="ServeRSI"></p>

<h1 align="center">Multi-agent tuning for LLM serving</h1>

<p align="center">Agents explore serving optimizations in parallel. A dedicated prediction agent estimates each candidate’s performance before hardware testing.<br>Hardware measurements refine both the tuning rules and the next round of predictions.</p>

<p align="center">
  <a href="https://github.com/HaoyangPing0324/ServeRSI/releases"><img src="assets/badge-release.svg" alt="GitHub Releases" height="22"></a>
  &nbsp;<a href="platforms/README.md"><img src="assets/badge-engines.svg" alt="SGLang and vLLM" height="22"></a>
</p>

<p align="center"><strong>English</strong> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a></p>
<p align="center"><a href="#quick-start">Quick start</a> &nbsp;·&nbsp; <a href="#workflow">Workflow</a> &nbsp;·&nbsp; <a href="#agent-roles">Agent roles</a> &nbsp;·&nbsp; <a href="#results">Results</a> &nbsp;·&nbsp; <a href="#project-guide">Project guide</a></p>

## Quick start

Ask Codex to install the skill once:

```text
$skill-installer Install the skill at the root of https://github.com/HaoyangPing0324/ServeRSI as a user skill named serve-rsi.
```

Open the workspace where you want to keep the experiment, then run:

```text
$serve-rsi Start this experiment and tune it for three rounds.
```

ServeRSI reads the existing configuration and asks for any missing details together: accelerator model and count, model and precision, serving framework and deployment, workload, and stopping condition. **Model parallelism and request concurrency are separate settings.** For example, TP=4 assigns four devices to tensor parallelism, while C=8 keeps up to eight requests in flight. A new experiment takes its initial settings from the workspace’s `servers.toml` and stores them in its own `environment.toml`. Once the settings are ready, the coordinator tracks the experiment through delivery. [Configuration guide](references/configuration.md)

| What you ask for | When the experiment stops |
|---|---|
| Tune for three rounds | After the third round, return the best version that passed validation. |
| Improve output throughput by 10% | When end-to-end measurements reach the target under the same workload and all correctness and latency checks pass. |
| Run up to three rounds and stop early if the target is met | When either condition holds. |
| Run at least three rounds and improve throughput by 10% | When both conditions hold. If a hard resource limit is reached first, return the best validated version and report the unmet condition. |

Measuring the baseline, reconnecting, and retrying an interrupted run do not count as new rounds. You can also request a single stage, such as deploying a service and checking one reply, running a benchmark, or analyzing an existing trace. [Stopping conditions](references/auto-rsi.md) · [Single-stage requests](references/task-contract.md)

## Workflow

| Stage | What the agents do | What they verify |
|---|---|---|
| Deploy and measure a baseline | Start the service for the target platform and framework version, then send a real generation request. Disable prefix caching for the first baseline and benchmark at concurrency 1, 2, 4, 8, 16, and 32 by default. | Inputs, outputs, successful requests, actual token counts, throughput, and latency. |
| Profile | Use Nsight Systems on NVIDIA, or `torch.profiler` with the corresponding device backend on other platforms. Capture prefill and decode separately for disaggregated deployments. | Inspect each role and rank to identify exposed compute, communication, and host waits on the request’s critical path. |
| Design and test candidates | Design each tuning candidate with substantive changes to configuration, framework execution, and operator implementation or dispatch. Verify all three on the measured version. Test operators at observed shapes, dtypes, and dispatch paths. Replay a scheduler step or use the smallest service workload that exercises coupled settings. | Check correctness first, then determine whether the local gain exceeds measurement variation. |
| Predict and benchmark | Freeze the prediction agent’s estimates and assumptions, rank six candidates, and benchmark the leader at the concurrency levels specified for the experiment. | Match each level to its baseline. Check request and token counts, throughput, time to first token (TTFT), time per output token (TPOT), and tail latency. |
| Reuse experience | Record successes, failures, and inconclusive results. Share applicable findings with other tasks and regression-test proposed changes to the skill’s tuning rules. | Preserve the evidence, its scope, and the selected version. Use the original stopping condition to decide whether to continue. |

### How does a round choose what to benchmark?

Parallel tasks claim different directions. One might investigate expert communication while another studies scheduler gaps. Each task ranks its own six candidates under a workload and primary metric chosen before the run. **Only the predicted winner receives an end-to-end hardware benchmark.** Two unmeasured candidates keep their frozen versions. The default retains ranks two and three; posterior policies select a pair using their joint uncertainty. In the next round they compete with four new proposals, and the prediction agent reassesses all six. The winner is adopted only if measurements satisfy the correctness and performance constraints. [Round commands and recovery](references/prediction.md)

### What happens before a performance benchmark?

Each task records one EvalScope accuracy baseline with the official configuration and reuses it across rounds. Before sending performance traffic, evaluate the selected candidate on the same dataset. The default permits a drop of 2 percentage points: a baseline of 84% requires at least 82%. Set `ACCURACY_MAX_DROP` when establishing the baseline to choose a different tolerance. [Benchmark workflow](benchmark/SKILL.md)

After a valid benchmark, `observe` compares the frozen raw and corrected predictions with the same measurement. Run `python scripts/predict_serving.py --db DB --study STUDY scorecard` to see paired sample counts and mean absolute errors for available throughput, TTFT and TPOT measurements on the study’s model and hardware. [Prediction and feedback](references/prediction.md) · [Planning shared hardware measurements](references/shared-measurements.md)

### How are combined changes evaluated?

The agents compare baseline and candidate profiling windows under the same load. For an operator change, they inspect kernel time at matching shapes. For a scheduler change, they look for smaller gaps. For a communication change, they measure how much waiting remains on the request’s critical path.

The winning configuration gets one end-to-end benchmark sweep with profiling off. The report gives the measured throughput and latency at each concurrency level. If several changes affect the same wait, the report associates them with the same evidence. It records local improvements, regressions, and inconclusive results separately. [Evaluating combined changes](references/autotuning.md#联合方案的效果验收)

**How does prediction improve?** ServeRSI saves the original forecast before benchmarking. Measurements from comparable hardware, framework, topology, and workload settings then calibrate later forecasts. The prediction agent estimates throughput, TTFT and TPOT at the requested statistics, including tail latency. It starts from the available baseline and reasons about queueing, prefill, decode and communication. On unfamiliar hardware it records its assumptions and confidence. The agent can use a critical-path estimate, a bandwidth bound or a request-level tail distribution and record what would change the ranking. The workflow uses the active harness and the Python standard library. [Forecasting methods and sources](references/forecast-reasoning.md) [Prediction and feedback](references/prediction.md)

## Agent roles

One project-wide analyst checks for duplicate work, interprets results, and identifies findings worth trying on another task. Each accelerator model has its own scheduler, designer, execution agent, and prediction agent.

```mermaid
flowchart TD
    C["coordinator · user goal and cross-platform assignments"]
    A["analyze · shared evidence and candidate deduplication"]
    S["scheduler · resources and tasks for one accelerator model"]
    C <-->|Evidence and proposals| A
    C <-->|Assignments and results| S
    S --- D["design · configuration, code, and reports"]
    S --- E["execute · local checks and service benchmarks"]
    S --- P["predict · AI performance forecasts and calibration"]
```

Codex CLI and DeepSeek Harness (DSH) give each role a separate session. The scheduler records its ID and resumes that session with the next stage inputs. ChatGPT requires a session tool or authorized bridge that can route messages and retrieve results.

Tasks can run concurrently on the same accelerator model. For example, on four H20 servers, task A can use two while task B uses the other two. The scheduler reserves hosts, devices, topology, and isolated measurement resources. One execution session can launch, track, and validate multiple background jobs. While A is running, the designer works on ready tasks such as B before drafting any follow-up that depends on A’s outcome. [Roles and permissions](multi-agent/README.md) · [Session communication](multi-agent/codex-chatgpt-sessions.md) · [Scheduling and recovery](multi-agent/task-pipeline.md)

## Results

Each experiment lives under `<hardware>/<model>/<framework>/<deployment>/`. Its local deliverables are:

```text
<title>.md               Final report with commands, measurements, comparisons, and conclusions
experiment.toml          Selected configuration
source/framework/        Framework files replaced by the experiment, when applicable
source/operators/        Operators added or replaced, when applicable
```

The initial `environment.toml` holds working settings. Execution scripts, the internal `experiment.env`, traces, per-request data, candidate versions, and build artifacts stay on the remote host by default. Request an export to recompute results or inspect the original timeline. [Example report](example/demo-card/demo-model/demo-framework/demo-mode/demo-card_demo-model_demo-framework_demo-mode.md) · [Report format](references/delivery-report.md) · [Deliverables](references/project-contract.md)

## Repository layout

```text
ServeRSI/
├── SKILL.md                   # Skill entry point and stage selection
├── AGENTS.md / CLAUDE.md      # Workspace instructions for agent clients
├── servers.toml               # Workspace host inventory template
├── environment.toml           # Per-experiment environment template
├── agents/                    # Codex skill metadata
├── multi-agent/               # Roles, communication, scheduling, and recovery
├── platforms/                 # Platform references and measured experience
├── benchmark/                 # Workloads, concurrency levels, metrics, and checks
├── profiling/                 # Capture and offline trace analysis
│   ├── references/            # P/D capture and historical step-window protocols
│   ├── nsight-systems/        # NVIDIA Nsight Systems analysis tools
│   └── torch-triage/          # Offline PyTorch trace analysis
├── references/                # Configuration, tuning, prediction, RSI, and reporting
│   └── operations/            # Remote devices, images, containers, and models
├── scripts/                   # Project setup, validation, comparisons, predictions, and claims
│   ├── templates/             # Remote execution project templates
│   │   ├── inference-project/     # Single service
│   │   ├── inference-project-pd/  # Disaggregated prefill and decode
│   │   └── shared/                # Common implementation
│   └── tests/                 # Offline tests
├── example/                   # Anonymized report, configuration, and source layout
├── assets/                    # Project artwork
└── THIRD_PARTY_NOTICES.txt    # Third-party notices
```

## Project guide

| Goal | Where to start |
|---|---|
| Start or resume an experiment | [Main skill](SKILL.md) · [Configuration](references/configuration.md) · [Workflow](references/workflow.md) |
| Find hardware and framework references | The [platform index](platforms/README.md) covers NVIDIA, Ascend, AMD, Moore Threads, Intel XPU, TPU, Apple Metal, and CPU. Check capabilities against the target version. |
| Benchmark or capture a timeline | [Benchmark protocol](benchmark/SKILL.md) · [Profiling protocol](profiling/SKILL.md) |
| Analyze existing measurements | [Bottleneck analysis](references/analysis-report.md) · [PyTorch traces](profiling/torch-triage/README.md) · [Nsight Systems reports](profiling/nsight-systems/SKILL.md) |
| Maintain templates or tools | [Execution templates](scripts/templates/) · [Project scripts](scripts/) · [Offline tests](scripts/tests/) |

## Software and documentation

- The prediction agent draws on request-level performance modeling to reason about prefill, decode and communication. Uni³Sim is a conceptual reference only. [Uni³Sim](https://github.com/thu-nics/uni3sim) · [Agent forecast protocol](references/prediction.md)
- Define CUDA operator tasks and test correctness and local performance before promoting a candidate. [Kernel Design Agents](https://github.com/NVlabs/kda)
- Maintain separate loops for inference optimization and knowledge improvement, with reviewable records of successes and failures. [InferRSI](https://github.com/InferMatrixLab/InferRSI)

<details>
<summary>Frameworks, hardware tools, and upstream implementations</summary>

### Platform and framework skills

- Kernel attribution, overlap, and fusion analysis adapted for ServeRSI’s offline trace analyzer. [SGLang profiler analysis](https://github.com/sgl-project/sglang/tree/27997a872f3d49f724b519157d4c0b8e48346b5a/.agents/skills/llm-torch-profiler-analysis) · [Third-party notices](THIRD_PARTY_NOTICES.txt)
- The bundled upstream tools and references for NVIDIA reports. [Nsight Systems analysis skill](profiling/nsight-systems/SKILL.md)
- Identify slow ranks and distinguish communication waits from compute time. [Ascend MindStudio-Agent](https://gitcode.com/Ascend/msagent/blob/master/docs/en/user_guide/integration-guide.md)
- Locate hot operators in traces, test candidate kernels, and remeasure the full service. [AMD Magpie](https://github.com/amd/skills/blob/6c17cc32376b5ea75eb867e8e92901d3a18aeef8/skills/magpie-kernel-evaluator/SKILL.md)
- Choose XPU profiling tools by framework and compare CPU hotspots across core counts. [Intel Skills](https://github.com/intel/skills)
- Benchmark hot kernels at observed shapes against a comparable baseline. [vLLM kernel microbenchmark](https://github.com/vllm-project/vllm/tree/0c1fcdb649bb84ea178379c7badf2953fe1c4fcf/.agents/skills/kernel-microbenchmark) · [Profiling guide](https://docs.vllm.ai/en/stable/contributing/profiling/)

### Performance modeling and validation

- Model sizing and cache-aware scheduling. [AIConfigurator](https://github.com/ai-dynamo/aiconfigurator) · [SGLang scheduling policy](https://github.com/sgl-project/sglang/blob/main/python/sglang/srt/managers/schedule_policy.py)
- Collective bandwidth, slow ranks and request metrics. [NCCL Tests bandwidth definitions](https://github.com/NVIDIA/nccl-tests/blob/master/doc/PERFORMANCE.md) · [Ascend cluster analysis](https://github.com/Ascend/msprof-analyze/blob/master/docs/en/user_guide/cluster_analyse_instruct.md) · [vLLM production metrics](https://docs.vllm.ai/en/latest/usage/metrics/)
- Estimate exposed bottlenecks, compare gains with baseline variation, and check fixed evaluation inputs. [Super Reasoning Engine](https://github.com/HappyFox001/Super-Reasoning-Engine/tree/a864c213000fc776a99d0d916019ae3d18d376a6)

### Profiling and analysis

- Capture operators, input shapes, and call stacks. [PyTorch Profiler recipe](https://docs.pytorch.org/tutorials/recipes/recipes/profiler_recipe.html) · [Profiler API](https://docs.pytorch.org/docs/2.15/profiler.html)
- Break down compute, communication, and memory activity by device. [Temporal Breakdown](https://hta.readthedocs.io/en/latest/source/features/temporal_breakdown.html)
- Locate host launches, synchronization, and device communication waits on a system timeline. [Nsight Systems user guide](https://docs.nvidia.com/nsight-systems/UserGuide/index.html)
- Use hardware counters to diagnose compute and bandwidth limits in a kernel. [Nsight Compute profiling guide](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html)
- Platform timelines, operator analysis, and counter tools. [Moore Perf System](https://www.mthreads.com/product/MoorePerfSystem) · [Moore Perf Compute](https://docs.mthreads.com/mooreperf/mooreperf-doc-online/moore_perf_compute/introduction/) · [OpenXLA XProf](https://openxla.org/xprof/hlo_op_profile) · [Apple Metal GPU counters](https://developer.apple.com/documentation/xcode/analyzing-apple-gpu-performance-using-counter-statistics)

### Operators and acceleration libraries

- Attention, MoE, and matrix multiplication. [CANN ops-transformer](https://gitcode.com/cann/ops-transformer) · [FlashInfer](https://github.com/flashinfer-ai/flashinfer) · [DeepGEMM](https://github.com/deepseek-ai/DeepGEMM) · [AITER](https://github.com/ROCm/aiter)
- Ascend matrix multiplication and community kernels. [CATLASS](https://gitcode.com/cann/catlass) · [TileLang Ascend](https://github.com/tile-ai/tilelang-ascend)
- NVIDIA matrix multiplication and attention. [CUTLASS](https://github.com/NVIDIA/cutlass) · [FlashAttention](https://github.com/Dao-AILab/flash-attention)
- AMD matrix multiplication and attention. [hipBLASLt](https://github.com/ROCm/rocm-libraries/tree/develop/projects/hipblaslt) · [Composable Kernel](https://github.com/ROCm/rocm-libraries/tree/develop/projects/composablekernel) · [FlashAttention ROCm backend](https://github.com/Dao-AILab/flash-attention#amd-rocm-support)
- Other device backends. [XPU operators](https://github.com/intel/torch-xpu-ops) · [oneDNN](https://github.com/uxlfoundation/oneDNN) · [torch_musa](https://github.com/MooreThreads/torch_musa) · [MLX](https://github.com/ml-explore/mlx)

### Communication and data movement

- Collectives. [HCCL](https://gitcode.com/cann/hccl) · [NCCL](https://github.com/NVIDIA/nccl) · [RCCL](https://github.com/ROCm/rccl) · [oneCCL](https://github.com/uxlfoundation/oneCCL)
- Expert parallelism. [DeepEP](https://github.com/deepseek-ai/DeepEP) · [ROCm DeepEP](https://github.com/ROCm/DeepEP)
- KV transfer between prefill and decode. [Mooncake](https://github.com/kvcache-ai/Mooncake)

### Serving frameworks and deployment

- Ascend deployment and configuration examples. [Model configurations](https://docs.vllm.ai/projects/ascend/en/latest/) · [GLM-5.3 configuration](https://docs.vllm.ai/projects/ascend/en/v0.27.1rc/tutorials/models/GLM5.3.html) · [Merged vLLM-Ascend PRs](https://github.com/vllm-project/vllm-ascend/pulls?q=is%3Apr+is%3Amerged)
- Framework recipes and tuning references. [vLLM Recipes](https://docs.vllm.ai/projects/recipes/en/latest/) · [Merged vLLM PRs](https://github.com/vllm-project/vllm/pulls?q=is%3Apr+is%3Amerged) · [SGLang tuning guide](https://docs.sglang.io/docs/advanced_features/hyperparameter_tuning) · [Merged SGLang PRs](https://github.com/sgl-project/sglang/pulls?q=is%3Apr+is%3Amerged)
- Platform and framework compatibility. [Ascend plugin matrix](https://docs.vllm.ai/projects/ascend/en/latest/getting_started/installation.html) · [TensorRT-LLM](https://github.com/NVIDIA/TensorRT-LLM)
- Platform-specific recipes. [MUSA framework and model recipes](platforms/moore/sources.md) · [TPU Inference](https://github.com/vllm-project/tpu-inference) · [MLX LM](https://github.com/ml-explore/mlx-lm)
- ServeRSI tuning workflow. [Finding and validating optimizations](references/optimization-sources.md)

</details>

## References

1. X. Xu et al., “Drafting Agents, Not Just Tokens: Speculative Recursive Self-Improvement for Agentic Systems,” *arXiv:2610.16491v2*, 2026. [arXiv](https://arxiv.org/abs/2610.16491v2)
2. L. Ding et al., “Φ-Bench: Can Large Language Models Engineer the Infrastructure That Powers Them?” *arXiv:2609.10226*, 2026. [arXiv](https://arxiv.org/abs/2609.10226)
3. A. Agrawal et al., “Vidur: A Large-Scale Simulation Framework for LLM Inference,” in *Proceedings of Machine Learning and Systems (MLSys)*, 2024. [Microsoft Research](https://www.microsoft.com/en-us/research/publication/vidur-a-large-scale-simulation-framework-for-llm-inference/)
4. G. M. Amdahl, “Validity of the Single Processor Approach to Achieving Large Scale Computing Capabilities,” in *AFIPS Spring Joint Computer Conference*, 1967, pp. 483–485. [DOI](https://doi.org/10.1145/1465482.1465560)
5. S. Williams, A. Waterman, and D. Patterson, “Roofline: An Insightful Visual Performance Model for Floating-Point Programs and Multicore Architectures,” University of California, Berkeley, Tech. Rep. UCB/EECS-2008-134, 2008. [Berkeley](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2008/Archive/EECS-2008-134.pdf)
6. T. Dao, D. Y. Fu, S. Ermon, A. Rudra, and C. Ré, “FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness,” in *Advances in Neural Information Processing Systems (NeurIPS)*, vol. 35, 2022. [arXiv](https://arxiv.org/abs/2205.14135)
7. A. Agrawal et al., “Taming Throughput-Latency Tradeoff in LLM Inference with Sarathi-Serve,” in *18th USENIX Symposium on Operating Systems Design and Implementation (OSDI)*, 2024, pp. 117–134. [USENIX](https://www.usenix.org/conference/osdi24/presentation/agrawal)
8. W. Kwon et al., “Efficient Memory Management for Large Language Model Serving with PagedAttention,” in *29th ACM Symposium on Operating Systems Principles (SOSP)*, 2023, pp. 611–626. [DOI](https://doi.org/10.1145/3600006.3613165) · [arXiv](https://arxiv.org/abs/2309.06180)
9. Y. Zhong et al., “DistServe: Disaggregating Prefill and Decoding for Goodput-Optimized Large Language Model Serving,” in *18th USENIX Symposium on Operating Systems Design and Implementation (OSDI)*, 2024, pp. 193–210. [USENIX](https://www.usenix.org/conference/osdi24/presentation/zhong-yinmin)
10. J. Dean and L. A. Barroso, “The Tail at Scale,” *Communications of the ACM*, vol. 56, no. 2, pp. 74–80, 2013. [DOI](https://doi.org/10.1145/2408776.2408794) · [Google Research](https://research.google/pubs/the-tail-at-scale/)
11. J. D. C. Little, “A Proof for the Queuing Formula: L = λ W,” *Operations Research*, vol. 9, no. 3, pp. 383–387, 1961. [DOI](https://doi.org/10.1287/opre.9.3.383)
12. W. R. Thompson, “On the Likelihood That One Unknown Probability Exceeds Another in View of the Evidence of Two Samples,” *Biometrika*, vol. 25, nos. 3–4, pp. 285–294, 1933. [DOI](https://doi.org/10.1093/biomet/25.3-4.285)
