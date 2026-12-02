# 压测前预测和压测后反馈

使用 [predict_serving.py](../scripts/predict_serving.py) 调用 [Uni³Sim](https://github.com/thu-nics/uni3sim) 官方 v9 CPU serving runner。复用现有的只含 CPU 建模依赖的环境，按目标执行路径提供额外的框架 SDK。远端路径由本次配置提供。预测日志、数据库和大型仿真报告留在远端。上游生成目录须在其 checkout 的 experiment_logs/ 下，每次新运行使用新的目录。一个卡型的不同任务指定同一份持久数据库，保存到固定预测节点上的本地文件系统。

design 从所用上游版本的 configs/evaluation/experiments/ 选匹配的 v9 清单，按冻结的候选与真实测试负载建立各 cell。predict 核对清单及引用输入，使用原生 loaded_hardware_ids 和 performance_timing_status 判读。未建模的后端、替换源码和不支持的目标只回报覆盖缺口。当前支持输出吞吐、平均 TTFT 和平均 TPOT；逐档分别预测，延迟单位为 ms，吞吐为输出 token/s。其他验收项由实测判断。

同批候选共享一份 plan.json；conditions 从本档供 benchmark 比较使用的条件原样复制。示意字段如下。

```json
{
  "hardware_id": "hardware-id-from-upstream",
  "framework": "engine-version-and-backend",
  "topology": "deployment-and-links",
  "conditions": {"model":"checkpoint-revision","resource_budget":"device-allocation","workload":"load-fingerprint","measurement":"protocol-and-concurrency"},
  "metric": "output_token_throughput_per_s",
  "mechanisms": {"candidate-a":"scheduler","candidate-b":"fusion"}
}
```

先激活预测环境，确保其 Git LFS 等辅助程序在 PATH 中。在远端已有的预测环境执行，study 标识全局唯一，含任务、冻结版本组、并发档和指标。DB 的父目录须已存在。模拟器启动前先确认各 manifest 引用指向不可变的已冻结输入。

```bash
"$SIM_PYTHON" "$TOOLS/predict_serving.py" --db "$PREDICTION_DB" --study "$STUDY" predict \
  --repo "$UNI3SIM_ROOT" --manifest "$MANIFEST" --run-dir "$UNI3SIM_ROOT/experiment_logs/$ATTEMPT" --plan "$PLAN"
"$SIM_PYTHON" "$TOOLS/predict_serving.py" --db "$PREDICTION_DB" --study "$STUDY" observe \
  --candidate "$CANDIDATE" --benchmark "$NORMALIZED_BENCHMARK"
```

脚本复用 [benchmark 校验器](../scripts/compare_tuning_benchmarks.py) 检查无 profiler、请求全部成功、固定条件和版本匹配。相同反馈可重放，冲突反馈拒绝覆盖。每组按卡型、拓扑、模型与负载条件、框架版本、模拟器版本、指标和机制保留历史。以先前实测/原始预测的对数残差中位数作乘法修正。至少三条同组反馈才给出历史残差范围；该范围不保证统计覆盖率。RSI 用后续未参与校正的同条件样本核验排序，抽测不同机制，关注遗漏最快候选的次数。目标达成始终以实际端到端观测为准。

RSI 运行同一入口的 `--db "$PREDICTION_DB" --study "$STUDY" audit` 检查已反馈子集的成对排序一致数、并列最佳及是否进入冻结的候选集合；样本不齐时保留选择偏差说明。

Linux 用户级安装可按 `~/.local/share/benchtotune/uni3sim/<revision>/` 定位。predict 优先用实验已有配置；未给路径时在选定 CPU 节点检查此目录。当前任务固定 revision 时选匹配安装，只有一个兼容安装时直接采用。安装根下的 uni/、venv/bin/python 和 tools/ 分别提供 checkout、模拟器解释器和适配工具；执行前核对实际 git commit。多个兼容版本优先选择已验证且有同版本反馈的安装，并记录选择。
