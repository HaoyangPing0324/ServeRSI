# 压测前预测和压测后反馈

使用 [predict_serving.py](../scripts/predict_serving.py) 调用 [Uni³Sim](https://github.com/thu-nics/uni3sim) 官方 v9 CPU serving runner。复用现有的只含 CPU 建模依赖的环境，按目标执行路径提供额外的框架 SDK。远端路径由本次配置提供。预测日志、数据库和大型仿真报告留在远端。上游生成目录须在其 checkout 的 experiment_logs/ 下，每次新运行使用新的目录。一个卡型的不同任务指定同一份持久数据库，保存到固定预测节点上的本地文件系统。

design 从所用上游版本的 configs/evaluation/experiments/ 选匹配的 v9 清单，按冻结的候选与真实测试负载建立各 cell。predict 核对清单及引用输入，使用原生 loaded_hardware_ids 和 performance_timing_status 判读。未建模的后端、替换源码和不支持的目标只回报覆盖缺口。当前支持输出吞吐、平均 TTFT 和平均 TPOT；逐档分别预测，延迟单位为 ms，吞吐为输出 token/s。其他验收项由实测判断。

每个优化任务固定一个持久 task ID、一个用于排序的并发档与主指标。排序档位先于测量确定，其他档位用于端到端约束验收。每轮使用新的 study ID；同批六个候选共享一份 plan.json。conditions 从该档 benchmark 对照条件原样复制。versions 填冻结配置与源码内容清单的 SHA-256（下例为占位符）。ID、摘要、manifest cell 和实际部署的版本须一一对应。

首轮六项均为新方案。续轮沿用相同 task 和排序条件，将 iteration 加一，原样保留上一轮 carry 中的两个 ID、摘要、机制，加入四个历轮未出现的新版本。六项全部重新运行 Uni³Sim。按校正后的指标排序，吞吐降序、延迟升序，同值按候选 ID 字典序。无法建模的方案列出覆盖缺口，修正映射或更换新方案后再提交；未凑齐六个有效预测时不派发真机任务。

```json
{
  "task": "task-a",
  "iteration": 1,
  "hardware_id": "hardware-id-from-upstream",
  "framework": "engine-version-and-backend",
  "topology": "deployment-and-links",
  "conditions": {"model":"checkpoint-revision","resource_budget":"device-allocation","workload":"load-fingerprint","measurement":"protocol-and-concurrency"},
  "metric": "output_token_throughput_per_s",
  "mechanisms": {"a":"chunking","b":"batching","c":"queue","d":"overlap","e":"fusion","f":"prefetch"},
  "versions": {"a":"<sha-a>","b":"<sha-b>","c":"<sha-c>","d":"<sha-d>","e":"<sha-e>","f":"<sha-f>"}
}
```

先激活预测环境，确保其 Git LFS 等辅助程序在 PATH 中。在远端已有的预测环境执行，study 标识全局唯一，含任务、冻结版本组、并发档和指标。DB 的父目录须已存在。模拟器启动前先确认各 manifest 引用指向不可变的已冻结输入。

```bash
"$SIM_PYTHON" "$TOOLS/predict_serving.py" --db "$PREDICTION_DB" --study "$STUDY" predict --tuning-round \
  --repo "$UNI3SIM_ROOT" --manifest "$MANIFEST" --run-dir "$UNI3SIM_ROOT/experiment_logs/$ATTEMPT" --plan "$PLAN" > "$FROZEN_FORECAST"
```

predict 输出 benchmark（唯一实测 ID）、top3 与 carry（未实测的第 2、3 名）。scheduler 向 execute 发送冻结预测文件和唯一冠军 ID。execute 从实际部署的配置、源码重新生成与 design 同格式的内容清单，用下列入口先核对任务、候选和清单摘要，再启动端到端测试。已有工程可同步该入口和共享检查脚本，保留自己的运行配置。

```bash
bash benchmark_test.sh tuning-round "$FROZEN_FORECAST" "$STUDY" "$WINNER" "$DEPLOYED_VERSION_MANIFEST"
```

将已验收的同档结果送回预测节点。

```bash
"$SIM_PYTHON" "$TOOLS/predict_serving.py" --db "$PREDICTION_DB" --study "$STUDY" observe \
  --candidate "$WINNER" --benchmark "$NORMALIZED_BENCHMARK"
"$SIM_PYTHON" "$TOOLS/predict_serving.py" --db "$PREDICTION_DB" --study "$STUDY" finish \
  --candidate "$WINNER" --verdict "$VERDICT" --evidence "$VALIDATION_REPORT"
```

每档按原计划比较正确性、吞吐、延迟等约束。排序档结果先交 observe，再用 finish 封存整套验证报告。符合采用条件记 accepted，已获有效观测但未通过综合目标记 rejected，验证失败或无法形成可比观测记 validation_failed 并保存失败证据。只有已封存的轮次能作为下一轮来源。保存最佳已验证版本；下一轮独立重排储备方案。重连先用 audit 查看已反馈数量和 outcome，核实在途作业，避免重复启动压测。用相同 study 与冻结输入可重放 predict，已完成的 observe/finish 可以原样重放。仅做独立预测或校正历史测量时可以沿用不含 task、iteration 的普通计划。

脚本复用 [benchmark 校验器](../scripts/compare_tuning_benchmarks.py) 检查无 profiler、请求全部成功、固定条件和版本匹配。相同反馈可重放，冲突反馈拒绝覆盖。每组按卡型、拓扑、模型与负载条件、框架版本、模拟器版本、指标和机制保留历史。以先前实测/原始预测的对数残差中位数作乘法修正。至少三条同组反馈才给出历史残差范围；该范围不保证统计覆盖率。每轮只有第 1 名有端到端观测，未实测方案的真实次序仍未知。目标达成始终以实际端到端观测为准。

RSI 运行同一入口的 `--db "$PREDICTION_DB" --study "$STUDY" audit` 检查已反馈子集的成对排序一致数、并列最佳及是否进入冻结的候选集合；样本不齐时保留选择偏差说明。

Linux 用户级安装可按 `~/.local/share/serve-rsi/uni3sim/<revision>/` 定位。predict 优先用实验已有配置；未给路径时在选定 CPU 节点检查此目录。当前任务固定 revision 时选匹配安装，只有一个兼容安装时直接采用。安装根下的 uni/、venv/bin/python 和 tools/ 分别提供 checkout、模拟器解释器和适配工具；执行前核对实际 git commit。多个兼容版本优先选择已验证且有同版本反馈的安装，并记录选择。
