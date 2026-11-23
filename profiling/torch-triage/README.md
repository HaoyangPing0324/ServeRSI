# PyTorch trace 离线分析

在已授权分析阶段，从 manifest 选择同一角色、同一 rank 的已验收 Chrome trace（JSON 或 gzip）。适用于能识别 GPU kernel、stream 和 launch 事件的 PyTorch trace。Ascend 原始 PROF、Nsys report 走各自的原生分析流程。

在分析环境运行[分析器](analyze_llm_torch_profile.py)，AUTOMATION_ROOT 是实际安装目录，FRAMEWORK 来自本次实验（sglang、vllm、trtllm 或 tokenspeed），TRACE 是选定文件。

```bash
python3 "$AUTOMATION_ROOT/profiling/torch-triage/analyze_llm_torch_profile.py" --framework "$FRAMEWORK" --input "$TRACE"
```

默认先读单份 trace。若图重放遮蔽调用位置且已有可比的双份采集，MAPPING_TRACE 使用可读性较好的 graph-off 配置定位调用链，FORMAL_TRACE 使用实际服务配置量化耗时与重叠。两份须核对模型、框架版本、rank、阶段及负载；有融合差异时只关联仍能对应的调用点。工具将结果写入标准输出。

```bash
python3 "$AUTOMATION_ROOT/profiling/torch-triage/analyze_llm_torch_profile.py" --framework "$FRAMEWORK" --mapping-input "$MAPPING_TRACE" --formal-input "$FORMAL_TRACE"
```

| 结果 | 在本项目怎样使用 |
|---|---|
| Kernel table | 核对 kernel、累计占比、CPU op 和 Python scope；缺少映射的行回到 trace 查证。展示默认有约 1% 的占比筛选，小算子仍可能处于尾延迟关键路径。 |
| Overlap opportunity | 双 trace 时读取 formal 的跨 stream 同时活动比例，结合 mapping 的调用链判断依赖风险。单 trace 模式不生成双 trace 的机会行。时间重叠只能说明同时活动；只有对齐后继等待与最慢 rank 才能说明服务影响。 |
| Fuse opportunity | 将命中的候选与当前部署 commit 的注册、dispatch、dtype、shape 及已启用配置对照。区分已运行、实现存在但未命中、尚在上游 PR 和待验证的模式。连续出现的 kernel 名字本身无法证明可以融合。 |

阶段以验收过的角色目录与事件标记为依据。单服务混合窗口保留无法分期的活动；报告注明工具选择的设备进程与范围，逐 rank 检查，补看被筛掉的短事件。三表属于离线统计，正式结论使用[分析报告规范](../../references/analysis-report.md)。
