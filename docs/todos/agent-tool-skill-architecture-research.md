# Vidferry Agent Tool / Skill 架构调研与渐进式重构方案

状态：调研与设计建议

范围：Vidferry Web Agent 与飞书复用的后端能力层

结论日期：2026-08-29

## 1. 结论先行

Vidferry 当前不应把任何现有业务查询 Tool 直接改成 Skill。视频、账号、素材、发布、工作流、YouTube 和快手数据都依赖实时数据、用户范围、参数校验或隐私控制，应继续是受控 Tool。

Skill 的职责是按需提供知识、SOP 和路由提示；它不能授予执行权限，也不能替代后端校验。对必须稳定执行的限制，例如当前用户归属、发布确认、评论读取确认、Cookie 和风控处理，必须放在 Tool policy、提案确认链路或平台服务中。

建议采用渐进式重构：保留现有 API、PostgreSQL、确认语义和飞书会话隔离，拆分 `agent_orchestrator.py` 与 `agent_tools.py` 的职责，并在内部建立 Tool 注册和派发边界。不引入 MCP、任意 Shell、任意 SQL、浏览器自动化或新的插件运行时。

## 2. 资料与证据范围

| 对象 | 一手来源 | 本文采用的事实 |
| --- | --- | --- |
| OpenAI / Codex | [OpenAI Responses Tools](https://developers.openai.com/api/reference/cli/resources/responses/methods/create)、[OpenAI Skills API](https://developers.openai.com/api/reference/go/resources/skills) | Tool 可以是内建、MCP 或强类型 custom function；Skill 有项目级目录、内容和版本接口。OpenAI 官方文档没有公开 Codex Desktop 内部 Tool dispatcher 的实现细节，因此本文不臆测其内部模块。 |
| Claude Code | [Extend Claude Code](https://code.claude.com/docs/en/features-overview)、[Tools reference](https://code.claude.com/docs/en/tools-reference) | 内建 Tool / MCP 提供真实外部能力；Skill 是可按需加载的 Markdown 知识和工作流，沿用已有 `Skill` Tool，不增加一个新的执行 Tool。必须强制的约束使用 permission 或 hook，而不是只写进 Skill。 |
| DeepSeek Harness | [官方开发预览](https://www.deepseek.com/harness/en/)、[Skills 子系统](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/skills.md)、[Tools 子系统](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/tools/README.md) | Skill registry 只返回名称和描述，按需读取正文；Tool plugin 注册 schema 与 executor，并通过可扩展的执行管线统一控制。GitHub 链接是该项目的官方开源实现文档。 |
| Vidferry 当前实现 | `app/core/agent_tools.py`、`app/core/agent_orchestrator.py`、`app/core/agent_skill_loader.py`、`app/core/agent_policy.py` | 以当前 checkout 的 Tool 注册、Skill 加载、提案确认和运行时组装为准。 |

外部资料用于比较架构边界，不用于复制协议、依赖、产品策略或未公开实现。

## 3. 三种通用 Agent 的设计取向

| 维度 | OpenAI / Codex 可观察模型 | Claude Code | DeepSeek Harness | 对 Vidferry 的启发 |
| --- | --- | --- | --- |
| Tool | Responses 可声明内建、MCP 或 custom function；模型通过 Tool schema 选择调用。 | 内建 Tool 完成文件、搜索、执行等能力；外部系统通过 MCP 加 Tool。 | Tool plugin 同时提供 schema 和 executor。 | 有实时数据、外部调用、权限或副作用的能力必须保持 Tool。 |
| Skill | 项目级资源可单独列举、读取内容并版本化。 | 按需加载的 Markdown 知识/工作流；不新增独立执行 Tool。 | catalog 先暴露 name + description，模型经 `skill({name})` 读取正文。 | 保留“元数据先注入，正文与 references 按需读取”的现有实现。 |
| 安全与确定性 | Tool choice 限制可收窄模型可调用集合。 | 权限、hook 与 MCP server 是硬边界；Skill 中的说明不是强制执行。 | `pre-execute`、guard、execute wrapper、post-execute 与观察事件构成执行边界。 | Skill 不得成为授权条件；后端策略应在每个 Tool 调用前后生效。 |
| 插件 | OpenAI API 区分 Tools 与 Skills；不以此要求应用接入新的运行时。 | plugin 是 Skill、MCP、hook、subagent 等的打包层。 | 以 plugin 注册能力，但提供 native / code / both 的多种呈现模式。 | 单机 Vidferry 当前不需要引入插件运行时或 Code Mode；先建立内部 registry 即可。 |

### 3.1 Tool 与 Skill 的判定规则

将能力定义为 Tool，当且仅当它至少满足一项：

1. 需要读取当前数据或调用外部服务。
2. 需要校验参数、当前登录用户、资源所有权或平台范围。
3. 产生副作用，或需要生成与会话绑定的受控提案。
4. 需要脱敏、限长、审计、重试、超时或结构化错误处理。

将内容定义为 Skill，当它只满足以下用途：

1. 可复用的领域解释、字段约定、SOP、输出格式和故障处理指南。
2. 解释如何在已授权的 Tool 集合内完成任务。
3. 在正文未加载时不影响安全或正确性；加载后也不能扩大 Tool 白名单、权限或用户确认范围。

必须每次执行的规则不属于 Skill。它们应落在 Tool policy、提案确认、平台服务或其他确定性 guard 中。

### 3.2 DeepSeek Harness 可借鉴的执行管线

DeepSeek Harness 的 Tool 子系统将注册表、schema、executor 和拦截点分开。对 Vidferry 的等价目标管线为：

```text
模型 Tool call
  -> Tool schema / 参数规范化
  -> 当前用户与资源范围校验
  -> 效果等级和确认状态校验
  -> 域 executor
  -> 脱敏、限长和结果卡片投影
  -> 审计、耗时和错误事件
```

这不是要求 Vidferry 复制 DeepSeek Harness 的 native / code / both 工具呈现模式。Vidferry 保持当前 JSON Tool call 与服务端函数调用即可。

## 4. Vidferry 当前状态

### 4.1 当前链路

`AGENT_TOOL_SPECS` 在 `app/core/agent_tools.py` 定义 18 个模型可见 Tool schema。`app/core/agent_orchestrator.py` 每轮将全部 Tool schema 和所有 Skill 的名称/描述注入 ReAct prompt，再由 `_run_agent_tool()` 做分支派发。`app/core/agent_skill_loader.py` 只在 `load_skill()` 时读取 `SKILL.md` 正文，且 `read_skill_reference()` 仅允许对应目录下的 `references/*.md`。

执行性操作并不由 Tool 直接完成：`prepare_video_action()` 只返回待确认提案，实际工作流在 `/agents/import-proposals/<proposal_id>/confirm` 与 `/agents/execution-proposals/<proposal_id>/confirm` 等 API 确认后创建。该边界必须保留。

当前两个文件的职责已经过宽：`agent_orchestrator.py` 约 2,193 行，同时承担会话、路由、ReAct、Tool dispatch、导入提案、执行提案、SSE 与图节点；`agent_tools.py` 约 844 行，已超过项目的单文件限制。`app/backend/runtime.py` 以共享命名空间组装模块，重构时必须验证组装后的运行时，不能只验证常规 import。

### 4.2 18 个当前 Tool 的处理决定

| Tool | 当前作用 | 结论 | 原因 |
| --- | --- | --- | --- |
| `load_skill` | 读取登记 Skill 正文 | 保留元 Tool | 提供渐进式披露，不执行业务操作。 |
| `read_skill_reference` | 读取单个 `references/*.md` | 保留元 Tool | 维持路径白名单和按需正文。 |
| `list_videos_by_status` | 视频状态查询 | 保持 Tool | 读取实时、用户范围内数据。 |
| `get_video_detail` | 视频及发布记录详情 | 保持 Tool | 需要当前数据库事实和结果脱敏。 |
| `get_publish_platforms` | 成功发布平台记录 | 保持 Tool | 为发布冲突校验提供实时事实。 |
| `list_publish_tasks` | 发布任务查询 | 保持 Tool | 读取实时任务状态。 |
| `list_failed_jobs` | 异常工作流查询 | 保持 Tool | 读取实时异常与诊断数据。 |
| `get_account_status` | 平台账号状态 | 保持 Tool | 账号归属和登录状态不可由 Skill 代替。 |
| `get_agent_run_overview` | Agent 运行统计 | 保持 Tool | 是实时观测数据。 |
| `get_workflow_settings` | 当前工作流配置 | 保持 Tool | 读取当前用户的配置快照。 |
| `list_material_records` | 素材查询 | 保持 Tool | 读取实时素材状态和范围。 |
| `search_youtube_candidates` | YouTube 候选搜索 | 保持 Tool | 调用外部查询并需限制结果。 |
| `inspect_youtube_url` | YouTube URL 元数据 | 保持 Tool | 调用外部查询，不应由提示词伪造。 |
| `generate_pending_publish_plan` | 待发布计划 | 保持 Tool | 由当前视频、账号和排期风险派生。 |
| `get_published_video_metrics` | 单条快手作品指标 | 保持 Tool | 需要平台、账号和作品参数校验。 |
| `list_account_video_metrics` | 快手账号时间段指标 | 保持 Tool | 需要范围、日期和数量限制。 |
| `get_published_video_comments` | 快手评论样本 | 保持 Tool | 涉及最小化采样和 `userConfirmed` 隐私确认。 |
| `prepare_video_action` | 已选视频的操作提案摘要 | 移为编排层内部服务 | 不读取外部事实，也不执行业务能力；不应占用模型 Tool 名额。 |

因此，“把 Tool 改为 Skill”的答案是：当前没有适合直接转换的业务 Tool。唯一不适合继续暴露为模型 Tool 的 `prepare_video_action` 也不应变成 Skill，而应成为提案编排内部函数。

### 4.3 5 个当前 Skill 的处理决定

| Skill | 当前状态 | Web Agent 的建议 | 原因 |
| --- | --- | --- | --- |
| `kuaishou-analytics` | 快手指标、评论与澄清 SOP；当前被强制要求先加载。 | 保留为可调用 Skill。 | 它适合承载口径、澄清和输出约定，但不应充当权限闸门。 |
| `bilibili-upload` | `sau` CLI 登录、检查、上传说明。 | 保留为 CLI 文档，不进入 Web Agent catalog。 | Web Agent 没有受控 Shell，加载后无法执行其中命令；Bilibili 登录还要求用户在真实终端处理二维码。 |
| `douyin-upload` | `sau` CLI 登录、检查、视频/图文上传说明。 | 保留为 CLI 文档，不进入 Web Agent catalog。 | 当前 Web Agent 无 Shell；登录二维码、Cookie 与定时发布仍需人工和确认链路。 |
| `kuaishou-upload` | `sau` CLI 登录、检查、视频/图文上传说明。 | 保留为 CLI 文档，不进入 Web Agent catalog。 | 同上。 |
| `xiaohongshu-upload` | `sau` CLI 登录、检查、视频/图文上传说明。 | 保留为 CLI 文档，不进入 Web Agent catalog。 | 同上。 |

快手分析中的硬规则必须由 Tool policy 承担：`platform` 只能为 `kuaishou`、评论读取要求当前用户明确确认、账号或作品不唯一时要求选择、出现登录失效/验证码/风控/限流时停止。未来实现应移除“已调用 `load_skill('kuaishou-analytics')` 才允许调用分析 Tool”的授权语义，因为 Skill 加载不应决定 Tool 权限。

第一阶段不新增 Skill。后续只有在形成稳定、可复用、且不需要新权限的发布字段约定、人工确认说明和异常处置 SOP 后，才评估新增“平台发布策略”Skill；它仍只能指导既有 Typed Tool。

## 5. 推荐的渐进式模块边界

### 5.1 保持不变的外部契约

- 现有 `/agents/*` 路由、SSE 事件、Tool 名称、Tool 参数和结果形状保持不变。
- PostgreSQL schema、Cookie 存储边界、用户所有权、导入/执行/文案提案 API 与 TTL 语义保持不变。
- 飞书继续复用受控 Agent 服务，但不共享 Web 的会话、待确认项或用户上下文。

### 5.2 目标职责划分

| 模块 | 目标职责 | 不承担的职责 |
| --- | --- | --- |
| `agent_orchestrator.py` | 会话准备、ReAct / 图编排、模型消息组装、结果聚合和 SSE。 | 不包含域 Tool 实现、提案状态机或长分支 dispatcher。 |
| `agent_tool_registry.py` | 声明 Tool 名称、模型 schema、效果等级、审计事件名、参数规范化器、授权/策略函数、executor 和结果投影器。 | 不直接承载数据库业务逻辑。 |
| `agent_tool_dispatch.py` | 统一执行上述 registry 的调用管线，拒绝未知 Tool，记录标准化审计结果。 | 不根据 Skill 内容增加权限。 |
| 域 Tool 模块 | 按视频/素材、发布/账号、YouTube、分析/诊断拆分现有 `agent_tools.py` 中的查询与服务调用。 | 不自行决定模型可见性或会话确认。 |
| `agent_actions.py` | 导入/执行提案构建、TTL 清理、确认时再校验、任务提交和结果归档。 | 不处理 ReAct 循环或普通只读查询。 |
| `agent_skill_loader.py` | catalog、按需正文、受限 reference 读取、模型可调用范围。 | 不做业务授权或平台操作。 |

内部 Tool 定义至少包含以下不可变元数据：模型可见 schema、效果等级（只读/提案/确认后执行）、参数规范化器、当前用户与资源范围校验、executor、脱敏结果投影器、审计事件名。模型只能看到 schema 和描述；Skill 只能影响模型的选择与参数建议，不能修改定义本身。

### 5.3 后续实现顺序

1. 先引入 registry 与 dispatcher，但让其输出与现有 `_run_agent_tool()` 完全兼容；以测试锁定 18 个 Tool 的白名单、输入和结果。
2. 拆出只读域 Tool 模块，逐个迁移现有函数，不改变其 SQL、外部调用或输出形状。
3. 拆出 `agent_actions.py`，迁移导入和执行提案状态机；确认 API 继续调用同名服务函数。
4. 将 `prepare_video_action` 改为编排层内部调用并从模型可见 registry 移除；前端和确认 API 不依赖它的 Tool name。
5. 为 Skill catalog 增加内部 scope 或 `model_invocable` 标记：Web Agent 仅暴露 `kuaishou-analytics`，四个 CLI Skill 仍供 CLI / 人工操作文档使用。
6. 将快手分析的硬约束留在 normalizer / policy：移除“先加载 Skill”的授权 gate，同时保留 Skill 正文中的操作指导。

每一步都应保持单文件限制，且不合并为一次大重写。

## 6. 策略、确认与日志要求

Tool dispatcher 在调用前必须完成当前用户识别、参数规范化、资源归属、效果等级和确认状态检查。查询 Tool 不需要确认；提案 Tool 只创建会话绑定、可过期的提案；真正的下载、处理、发布、定时发布和文案保存仍只能由已有确认 API 在再次校验后提交。

日志必须采用项目规范的稳定字段，例如：

```text
agent tool start : tool_name = get_video_detail | session_id = ... | owner_user_id = ...
agent tool completed : tool_name = get_video_detail | status = success | duration_ms = ... | result_count = ...
agent tool failed : tool_name = get_video_detail | error_type = ... | fallback = false
```

不得记录 Cookie、Token、密码、连接字符串、完整提示词、字幕全文、绝对凭据路径或完整平台响应。Tool result 进入模型上下文前继续执行现有脱敏与长度限制。

## 7. 后续实现验收

1. 运行时 `create_backend_module()` 组装后，18 个现有 Tool 名称、schema 和 dispatcher 行为与重构前一致，除 `prepare_video_action` 不再对模型公开。
2. 未知 Tool、参数错误、跨用户资源、重复发布、过期提案和无确认评论读取均被后端拒绝。
3. 快手分析 Tool 不因 Skill 未加载而获得或失去权限；其平台、确认和停止条件仍由后端强制。
4. Web Agent catalog 不再暴露四个 CLI 上传 Skill；这些文件仍可被对应 CLI 使用，且不读取或输出 Cookie。
5. 导入、执行与文案确认 API 的路径、请求/响应、TTL、会话绑定和飞书隔离保持兼容。
6. 新增或迁移的测试覆盖 Tool registry、dispatcher、Skill scope、快手评论确认、提案 TTL/会话绑定、owner 校验和 runtime namespace 组装；运行 `git diff --check`。

## 8. 明确不做的事项

- 不引入 MCP server、第三方插件市场、任意 Shell、任意 SQL 或浏览器自动化。
- 不把平台登录、验证码、风控处置或 Cookie 操作交给 Web Agent 自动执行。
- 不让 Skill 正文绕过 Tool schema、确认 API、用户范围、日志脱敏或平台安全停止条件。
- 不修改公共 API、数据结构、数据库 schema 或现有发布确认语义。
