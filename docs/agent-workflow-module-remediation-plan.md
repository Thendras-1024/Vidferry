# Agent 工作流模块修复方案

## 目标

本次修复 Agent 工作流的任务归属、状态聚合、批量控制和轮询开销。所有读写接口以当前登录用户为边界；运行中的工作流通过单个 Run 快照接口驱动前端展示。

## 状态机

- `running` 和 `waiting_publish` 优先表示任务仍会自动推进。
- `queued` 表示等待后台资源；`waiting_confirmation` 和 `paused` 等待用户操作，不轮询。
- 全部成功或复用为 `success`；成功与失败混合或任一步骤为 `partial` 时为 `partial`。
- `needs_verification` 表示需要用户核验；未知终态也降级为该状态，不能回退为 `queued`。
- 其余失败、取消状态仅在不存在活动步骤时生效。

## 数据与缓存

- `V047__candidate_analysis_ownership.sql` 为候选分析任务增加 `owner_user_id`，根据 Agent 会话回填旧记录；无归属旧记录保持不可读。
- 所有候选分析查询、控制和复用均按任务所有者过滤。
- Redis 由 `VIDFERRY_REDIS_ENABLED` 控制；关闭、连接失败或超时时直接回源 PostgreSQL。
- 仅缓存 `queued`、`running`、`waiting_publish` 的 Run 快照，TTL 由 `VIDFERRY_AGENT_WORKFLOW_CACHE_TTL_SECONDS` 控制；控制操作和终态都会失效缓存。

## 接口与前端

- `GET /agents/workflows/{run_id}` 保持原接口，返回批量查询得到的 Step 状态和 `job` 摘要。
- `POST /agents/workflows/{run_id}/control` 增加 `controlResult`，描述成功、失败、跳过和无需操作的步骤。
- 前端只轮询有 `workflowRun` 的消息，每 5 秒读取一次 Run；暂停、等待确认、部分完成、待核验和终态依赖用户操作或浏览器刷新。

## 验收

- 跨用户不能读取、控制或复用候选分析任务。
- 失败与运行、排队、等待确认混合时 Run 不提前终止。
- `partial`、`needs_verification` 和未知终态不会显示为 `queued`。
- 一条消息只有一个轮询器，Run 有效时不再逐任务请求。
- Redis 故障不影响工作流接口；迁移、后端测试、前端构建和 `git diff --check` 通过。
