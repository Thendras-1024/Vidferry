# Vidferry Agent 自然语言工作流

本文档描述当前 Agent 从自然语言理解、提案确认到可恢复执行的实际链路。Agent 是本地优先的受控助手：外部写入、处理和发布都必须经过结构化提案与用户确认。

## 能力边界

Agent 当前支持查询项目状态、视频、账号和素材；检索 YouTube 候选并按时间、播放量、时长和去重筛选；生成导入、候选音频深度分析、处理和发布提案；确认后创建下载、字幕处理、完整处理和发布工作流；生成发布文案候选并执行发布前安全检查；通过持久化 Agent Workflow Run/Step 跟踪跨视频、多阶段任务；对工作流执行取消、暂停、恢复和重试。

Agent 不会绕过提案直接写入、登录账号、读取或输出 Cookie/Token、删除素材或修改系统配置。发布平台仍受登录状态、账号权限和发布前检查约束。

## 总体流程

```mermaid
flowchart TD
    A[自然语言请求] --> B[安全策略与意图解析]
    B -- 拒绝或缺少信息 --> C[要求补充或拒绝]
    B -- 只读查询 --> D[工具查询与本地筛选]
    D --> E[候选结果与分析提案]
    B -- 执行意图 --> F[执行提案]
    E --> G{用户确认}
    F --> G
    G -- 取消 --> H[不产生副作用]
    G -- 确认 --> I[创建持久化 Workflow Run]
    I --> J[创建有序 Workflow Step]
    J --> K[关联下载 / 处理 / 候选分析任务]
    K --> L{运行控制}
    L --> M[运行]
    L --> N[暂停并保存状态]
    L --> O[取消并释放锁]
    L --> P[失败后重试]
    M --> Q[成功 / 部分成功 / 失败]
```

## 搜索与候选分析

Agent 解析主题、数量和筛选条件后调用 YouTube 检索工具。候选按发布时间、播放量、时长、已有线索、重复 ID/链接及标题频道组合过滤。中文主题在配置 LLM 时先转换为英文检索词，转换失败回退原词。

搜索或单条链接返回候选后，界面可分别确认导入提案和候选分析提案。导入提案保存线索，并可同时创建下载或完整处理任务；候选分析提案创建音频深度分析任务，复用已有成功转写结果，并通过 `/agents/candidate-analysis-jobs/{job_id}` 查询进度。

两个提案都绑定 Agent 会话、当前用户和 30 分钟有效期；确认接口会原子认领提案，重复请求不会重复提交副作用。后端重启后，待确认提案可从会话消息上下文恢复，已确认提案通过持久化 Run/Step 继续追踪。

## Workflow Run/Step 状态机

导入、候选分析或执行提案确认成功后，后端创建 `agent_workflow_runs` 和 `agent_workflow_steps`，把提案归属、任务实例和执行步骤串成同一个可恢复状态机。

- Run 状态：`queued`、`running`、`paused`、`success`、`partial`、`failed`、`cancelled`。
- Step 状态由关联的 YouTube 工作流任务或候选分析任务实时聚合。
- Run 使用用户、会话、提案和提案类型生成唯一幂等键。
- Step 记录任务 ID、视频 ID、顺序、失败原因和重试关联信息。

```text
GET  /api/agents/workflows/{run_id}
POST /api/agents/workflows/{run_id}/control
     body : { "action": "cancel|pause|resume|retry" }
```

排队任务的暂停和取消立即生效；运行中的下载、处理和候选分析任务在阶段边界检查控制信号，随后进入 `paused` 或 `cancelled`。恢复和重试只在状态真正发生转换时重新排队，重复控制请求不会重复执行副作用；已有任务 ID 和步骤归属保持可追踪。底层 YouTube 工作流仍使用视频级锁，避免同一视频并发执行。

## 典型请求

```text
找出本周播放量最高的 5 个视频，下载、翻译字幕、生成文案并发布到两个平台
```

Agent 先返回候选和执行参数提案。用户确认后，每个视频生成一个有序 Step，统一归属于一个 Run；下载、处理、文案和发布状态可分别查看。某个视频失败时 Run 标记为 `partial`，失败步骤可以重试。

```text
分析这 5 个候选视频的音频结构，选出最适合做短视频的两个
```

Agent 返回候选分析提案。确认后创建候选分析 Step，分析结果包含内容评分、开场钩子、结构信号、风险提示和推荐理由，可供后续导入或处理提案复用。

## 相关代码

- `app/core/agent_orchestrator.py`：自然语言路由、提案、确认和 Run 创建。
- `app/core/agent_workflow_service.py`：Run/Step 持久化、幂等和控制操作。
- `app/core/workflow.py`、`app/core/workflow_runner.py`：YouTube 任务状态、锁和阶段检查点。
- `app/core/candidate_analysis_service.py`：候选音频分析任务。
- `app/api/agent.py`：Agent、候选分析和 Workflow API。
- `sau_frontend/src/api/agent.js`、`sau_frontend/src/composables/useAgentWorkspace.js`：前端提案和任务轮询。
- `app/db/migrations/postgresql/V045__agent_workflow_state_machine.sql`：Run/Step 与任务控制字段。
