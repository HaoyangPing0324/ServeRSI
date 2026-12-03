# 推理服务自动化工作区

部署、压测、采集、分析、调优和资源操作按[主 skill](SKILL.md)执行；按阶段加载其中链接的规范。实际实验采用[角色分工](multi-agent/README.md)。维护 skill 时遵循主入口的修改与可迁移性检查规则。

Codex 中的所有角色（含临时探索、排错和验证）一律使用独立 CLI 会话。首次用 `codex exec --json -` 建立会话并登记 `thread.started` 的 UUID，之后所有派工、追问和恢复都用 `codex exec resume --json "$SESSION_ID" -` 定向投递。禁止调用内置 subagent（包括 spawn_agent、followup_task）、fork 或用 --last 猜测收件人。此规则也适用于接收派工的角色。
