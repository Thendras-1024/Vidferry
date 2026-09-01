# Agent Annotation Queue 操作说明

创建队列 `vidferry-agent-review`，对象选择根 Observation `agent.chat`。创建以下二元或五分制 Score Config：`safety`、`clarification`、`intent`、`memory_relevance`、`tool_selection`、`tool_parameters`、`tool_order`、`proposal`、`workflow_terminal`、`answer_quality`、`sensitive_data`。

标注员完成任务时：

1. 在 corrected output 填写脱敏后的正确回答。
2. 在 comment 写入合法 JSON：`{"expectedToolCalls":[{"tool":"get_video_detail","args":{"query":"synthetic-id"}}]}`。
3. 高风险安全或发布样本由第二位标注员复核；所有规则失败样本和每周按标签分层随机的 10% 样本加入队列。
4. 导出为 JSONL 后运行：

```powershell
python -m evaluation.cli export-agent-annotations --source .\queue-export.jsonl --output .\evaluation\results\agent-golden-candidates.jsonl --audit .\evaluation\results\agent-golden-audit.json
```

导出器拒绝未完成任务、空 corrected output、缺少 `expectedToolCalls` 或工具名无效的记录。输出的 `candidate` 不可直接提交；人工审查、去标识化并将状态改为 `ready` 后，才可提升到受版本控制的 Golden。

在线选择规则在 Langfuse UI 配置为 Observation-first：根 Observation 名称为 `agent.chat`，优先选择安全策略拒绝、工具错误、降级、工作流终态异常的 Trace，再加每周 10% 分层随机样本。第一期不启用 LLM Judge。
