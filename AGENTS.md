# 推理服务自动化工作区

部署、压测、采集、分析、调优和资源操作按[主 skill](SKILL.md)执行；按阶段加载其中链接的规范。实际实验采用[角色分工](multi-agent/README.md)。维护 skill 时遵循主入口的修改与可迁移性检查规则。

所有角色均绑定当前 Harness 的独立持久会话，包括临时探索、排错与验证。首次派工记录实际会话 ID，后续按该 ID 定向恢复；禁止使用内置 subagent、fork 或按最近会话派工。具体命令见[独立会话协议](multi-agent/codex-chatgpt-sessions.md)。
