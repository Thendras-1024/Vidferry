# Claude Code 记忆模块设计详解

## 1. 结论先行

Claude Code 的“记忆”不是一个组件，而是五套生命周期不同、彼此协作的上下文机制：

1. `CLAUDE.md` / rules：由人维护的持久指令，负责规范和工作约束。
2. Auto memory：由模型维护的跨会话事实与偏好，采用 Markdown 文件和索引。
3. Query-time recall：根据当前用户问题选择少量主题记忆，按需读入。
4. Session memory / compaction：维护当前长会话的连续性，解决上下文窗口压力。
5. Dream consolidation：后台合并、去重、纠错和清理长期记忆。

它的关键不是“用 Markdown 代替数据库”，而是把不同语义拆开：

- 人工规范与模型学习分开。
- 跨会话记忆与当前会话摘要分开。
- 常驻索引与按需正文分开。
- 写入抽取与离线合并分开。
- 原始 transcript 与压缩后的模型 surface 分开。

对 Vidferry 最有价值的不是照搬目录结构，而是借鉴这五个边界，以及每条写入链路独立的触发器、权限、游标、并发控制和失败策略。

## 2. 证据范围与可信度

本文不是把某一个源码快照当成当前线上实现。Claude Code 在 2026 年持续快速迭代，必须同时使用以下证据：

| 等级 | 资料 | 版本 / 日期 | 用途 | 限制 |
|---|---|---|---|---|
| A | [Anthropic 官方 memory 文档](https://code.claude.com/docs/en/memory) | 2026-08-29 核对 | 当前用户可观察行为、目录、限额、配置、compaction 后重载 | 不公开内部调度和全部 prompt |
| A | [Anthropic 官方工作原理](https://code.claude.com/docs/en/how-claude-code-works) | 2026-08-29 核对 | agent loop、上下文清理顺序、subagent 边界 | 只描述稳定产品行为 |
| B | [source map 恢复源码镜像](https://github.com/alex000kim/claude-code/tree/6aa7e7f8789014d42247a0545ab4e9d4e531b0f2) | 2026-03-31 暴露快照 | 函数、状态机、阈值、锁、权限、日志事件 | 是历史快照，不等于 2.1.251 当前源码 |
| B | [2.1.251 prompt 提取仓库](https://github.com/Piebald-AI/claude-code-system-prompts/tree/39058654d70f5241d3e49c338f2e3047414a4831) | Claude Code 2.1.251，2026-08-28 | 当前编译产物中的 prompt 片段、变量和版本变化 | 含条件分支和实验功能，存在不代表默认启用 |
| C | [源码泄露事件报道](https://www.axios.com/2026/03/31/anthropic-leaked-source-code-ai) | 2026-03-31 | 证明 source map 暴露事件及 Anthropic 回应 | 新闻资料，不用于推断代码行为 |

证据使用规则：

- 官方文档与源码快照一致时，可视为高置信度设计。
- 只有恢复源码支持的细节标记为“2.1.88 附近源码快照”。
- 只有 prompt 提取支持的能力标记为“2.1.251 条件 prompt”。
- feature flag、内部代号、Ant-only 分支只用于理解设计空间，不当作所有用户默认功能。
- prompt 文件中出现某个模型、工具或远程 memory store，不证明当前账号一定可用。

## 3. 总体架构

```text
                            Human-maintained instructions
                    CLAUDE.md / CLAUDE.local.md / rules / imports
                                      |
                                      v
+------------------+       +------------------------+       +------------------+
| Session          | ----> | Prompt/context surface | ----> | Main agent loop  |
| transcript       |       | system + user context  |       | tools + model    |
+--------+---------+       +-----------+------------+       +---------+--------+
         |                             ^                              |
         |                             | recall                       | direct save
         v                             |                              v
+------------------+       +-----------+------------+       +------------------+
| Session memory   |       | MEMORY.md index        |       | Topic memories   |
| current-session  |       | bounded, always loaded |       | one fact/file    |
| structured notes |       +-----------+------------+       +---------+--------+
+--------+---------+                   |                              ^
         | compact seed                | selector                     |
         v                             v                              |
+------------------+       +------------------------+                 |
| Compact summary  |       | Relevant-memory agent  |-----------------+
| + retained tail  |       | up to 5 topic files    |
+------------------+       +------------------------+
                                                                    ^
                                                                    |
                         +----------------------+        +-----------+----------+
                         | Per-turn extraction  |------> | Dream consolidation |
                         | bounded forked agent |        | merge/prune/repair   |
                         +----------------------+        +----------------------+
```

从数据职责看：

| 数据 | 权威来源 | 是否常驻模型上下文 | 是否允许模型改写 | 主要失效方式 |
|---|---|---:|---:|---|
| `CLAUDE.md` | 项目 / 用户维护文件 | 是，或按路径懒加载 | 仅正常文件编辑 | 人工过时、冲突、过长 |
| `MEMORY.md` | auto memory 索引 | 前 200 行或 25 KB | 是 | 索引膨胀、陈旧指针 |
| 主题 memory 文件 | auto memory 目录 | 否，按需召回 | 是 | 事实过时、重复、冲突 |
| session memory | 当前 session 私有文件 | 仅压缩或恢复时使用 | 后台 extractor | 摘要漂移、过度增长 |
| transcript JSONL | 原始会话轨迹 | 否 | append-only 为主 | 保留期清理、体量过大 |
| compact summary | 模型生成投影 | 是 | 每次压缩重建 | 遗漏、错误归因、旧指令丢失 |

## 4. `CLAUDE.md`：人工维护的指令记忆

### 4.1 它不是 auto memory

官方文档把两者明确分开：

- `CLAUDE.md` 由用户或团队编写，内容是规则、标准、工作流和项目约束。
- Auto memory 由 Claude 编写，内容是用户纠正、偏好、非代码可推导的项目背景和外部资源入口。
- 两者都是上下文，不是强制配置。必须强制执行的规则需要 permission、sandbox 或 hook。

因此，Claude Code 没有把所有“长期信息”都塞进同一张事实表。它先按所有权拆分：人写的是 policy-like context，模型写的是 learned context。

### 4.2 加载层级

当前官方顺序从广到窄：

1. 组织 managed policy `CLAUDE.md`。
2. 用户级 `~/.claude/CLAUDE.md`。
3. 项目级 `./CLAUDE.md` 或 `./.claude/CLAUDE.md`。
4. 本地个人 `./CLAUDE.local.md`。
5. `.claude/rules/**/*.md`，可通过 `paths` frontmatter 条件加载。
6. 子目录中的 `CLAUDE.md`，在模型读取该子目录文件时懒加载。

同层内容不是覆盖，而是拼接。离当前工作目录越近的文件越靠后进入上下文。

### 4.3 注入位置

官方文档明确说明 `CLAUDE.md` 内容以 system prompt 后的 user message 交付，不属于 system prompt 本体。恢复源码中的 `getClaudeMds()`、`getUserContext()` 和 `getMemoryFiles()` 也说明 instruction files 经过统一解析后进入 user context。

这带来两个设计后果：

- 模型可以遵循它，但不能把它当作硬权限边界。
- compaction 后必须重新读取根级指令，否则摘要可能遗漏早期约束。

### 4.4 解析与安全

恢复源码中的 `src/utils/claudemd.ts` 展示了完整解析管线：

- 支持 `@path` import，限制递归深度。
- 解析 rules 的 `paths` frontmatter。
- 去掉块级 HTML 注释，但保留代码块中的注释。
- 区分启动时 eager load 与目录访问时 lazy load。
- 外部 import 需要信任确认。
- 支持排除规则和按 source 控制加载。
- compaction 后清空相关 cache，再重新读取。

当前官方限制为单个 `CLAUDE.md` 最大 4 MiB；超过则跳过。官方建议每个文件控制在 200 行以内，这是 adherence 建议，不是 200 行硬截断。Auto memory 的 `MEMORY.md` 才有 200 行硬读取上限。

## 5. Auto memory 的存储模型

### 5.1 项目作用域

当前默认目录：

```text
~/.claude/projects/<project>/memory/
├── MEMORY.md
├── user_role.md
├── feedback_testing.md
└── ...
```

`<project>` 基于 canonical Git repository 推导，因此：

- 同一仓库的不同 worktree 和子目录共享 auto memory。
- 非 Git 目录退回 project root。
- 记忆是本机数据，不自动跨机器或云环境同步。
- memory 文件不参与普通 session transcript 的保留期清理。

当前官方支持 `autoMemoryDirectory` 自定义目录，并通过 workspace trust 处理项目级设置。恢复源码快照中项目 settings 被明确排除，避免恶意仓库把 memory 目录指向 `~/.ssh` 后获得写入豁免。这里存在版本演进：实现参考时必须保留“可信配置源 + 路径验证”，不能只照抄当前配置项名称。

### 5.2 路径解析与验证

恢复源码 `src/memdir/paths.ts` 的主要路径优先级：

1. Cowork 专用绝对路径覆盖。
2. 受信任 settings 中的 `autoMemoryDirectory`。
3. `<config>/projects/<sanitized-canonical-git-root>/memory/`。

`validateMemoryPath()` 拒绝：

- 相对路径。
- `/`、盘符根目录等过宽根路径。
- UNC 网络路径。
- null byte。
- `~/` 展开后等于 home 或 home 上级的路径。

这是一个非常重要的设计点：memory directory 同时可能成为文件写工具的 allowlist root，所以“路径配置”本身属于授权面，而不只是存储配置。

### 5.3 索引与正文分离

`MEMORY.md` 是常驻索引，不是正文仓库：

- 每条索引是一行简短指针。
- 主题详情放在独立 `.md` 文件。
- 启动时只载入 `MEMORY.md` 的前 200 行或前 25 KB，先到者为准。
- 主题文件不在启动时全部加载，而是由模型按需读取。
- 写入后接近限额会收到整理提醒；超过限额时写入仍成功，但返回错误要求立即缩短，因为尾部下次加载会不可见。

源码常量：

```text
ENTRYPOINT_NAME = MEMORY.md
MAX_ENTRYPOINT_LINES = 200
MAX_ENTRYPOINT_BYTES = 25_000
```

`truncateEntrypointContent()` 先按行裁剪，再按字节在换行边界裁剪，并把触发原因写入 warning。字节限制是为了处理“不到 200 行但单行极长”的异常索引。

### 5.4 当前 prompt 中的主题文件 schema

2.1.251 的条件 prompt 显示主题记忆逐步收敛为“一文件一事实”：

```yaml
---
name: short-kebab-case-slug
description: 用于召回选择的一行摘要
metadata:
  type: user | feedback | project | reference
---
```

正文要求：

- 一份文件只表达一个可复用事实或规则。
- `feedback` 和 `project` 需要保留 `Why` 与 `How to apply`。
- 相关记忆可通过 wiki-style link 关联。
- `name`、`description` 和正文必须同步更新。

源码快照使用顶层 `type`，当前 prompt 出现 `metadata.type`。这也是版本差异，Vidferry 不应复制某个字段形状，而应复制“有稳定类型、有检索摘要、有来源/时效元数据”的契约。

### 5.5 四类记忆

| 类型 | 保存内容 | 不保存内容 | 读取目的 | 典型时效 |
|---|---|---|---|---|
| `user` | 角色、专业背景、长期偏好、解释深度 | 负面评价、与协作无关的人物画像 | 调整沟通与解释方式 | 较长 |
| `feedback` | 用户纠正、明确认可的非显然做法 | 单次任务命令、当前回合临时偏好 | 避免重复犯错，延续已验证方法 | 中长 |
| `project` | 代码和 Git 无法推导的目标、截止期、事故、决策背景 | 架构、路径、当前代码事实 | 理解“为什么”和协作约束 | 较短，易衰减 |
| `reference` | 外部系统入口及用途 | 外部系统内容全文、凭证 | 知道去哪里查最新事实 | 中等 |

项目事实中的相对日期需要转成绝对日期，避免跨会话后失去语义。

### 5.6 明确禁止保存的内容

当前 prompt 和恢复源码都排除：

- 可从代码读出的架构、路径、约定和项目结构。
- Git history、近期变更和责任归属。
- 调试修复配方，因为代码和 commit 才是权威事实。
- `CLAUDE.md` 已经包含的规则。
- 当前任务进度、临时状态和仅本次会话有效的计划。
- 密钥、Token、Cookie、凭证和连接字符串。

即使用户要求保存活动列表，也应追问其中真正非显然、可跨会话复用的部分，而不是把流水账写进长期记忆。

## 6. 长期记忆写入链路

### 6.1 主 agent 直接写

主 agent 的 system prompt 包含完整 memory 行为规则。用户明确说“记住”时，模型直接写主题文件并维护索引，不需要等待后台抽取。

2.1.251 prompt 进一步要求每次回复前检查：用户最新消息是否提供了 durable、applicable、legible 的长期经验。如果是，必须在同一回复的 tool calls 中写入，而不是等会话结束。

这是一种强 prompt policy，不是事务保证。真正需要强制的 Vidferry 规则仍应由代码检查和数据库约束实现。

### 6.2 每轮后台抽取

恢复源码 `src/services/extractMemories/` 展示了一个独立的 best-effort extractor：

```text
main query loop completed
        |
        v
count model-visible messages after cursor
        |
        +-- main agent already wrote memory? --> advance cursor, skip fork
        |
        v
scan existing memory headers
        |
        v
runForkedAgent(maxTurns = 5, skipTranscript = true)
        |
        +-- success --> advance cursor + emit usage / saved-file metrics
        |
        +-- failure --> keep cursor, retry those messages next time
```

关键状态：

- `lastMemoryMessageUuid`：增量游标。
- `inProgress`：禁止并发抽取。
- `pendingContext`：运行中又来一轮时，只保留最新上下文，当前抽取结束后做 trailing run。
- `turnsSinceLastExtraction`：支持通过远程配置节流。
- `inFlightExtractions`：退出前可等待正在进行的抽取。

关键边界：

- 只在 main agent 上运行，不在 subagent 上运行。
- remote mode 可禁用。
- main agent 已写 memory 时，通过 `hasMemoryWritesSince()` 跳过重复抽取。
- 只有成功后推进游标；失败不会吞掉待处理消息。
- 同时到达的调用合并为一个 trailing extraction，避免重叠写。
- 抽取失败只记录日志，不影响主回答。

### 6.3 抽取 agent 的权限

`createAutoMemCanUseTool()` 构造窄权限：

- 允许 Read、Grep、Glob。
- Bash 只允许被工具判定为 read-only 的命令。
- Edit / Write 只能落在 auto memory 目录内。
- 拒绝 MCP、Agent 和其他写操作。
- fork 使用与主会话相同工具表以保持 prompt cache key，但在实际执行处再次做权限检查。

抽取 prompt 还要求：

- 只使用游标后的最近消息。
- 不读代码或 Git 去验证对话内容。
- 第一个 turn 并行读取所有可能更新的文件，第二个 turn 并行写入。
- 正常 2 至 4 turns，硬上限 5 turns。
- 先注入现有 memory manifest，避免浪费一个 `ls` turn。

### 6.4 当前 prompt 的“耐久经验”收紧

2.1.239 之后的 prompt 更强调：

- 经验必须由用户教给 agent，而不是 agent 自己从代码调查中得出。
- 必须适用于未来多个任务。
- “always / never / whenever”是耐久信号，“this time / for now”是临时信号。
- 不确定时默认不保存。
- 每个文件是一段脱离原始会话仍能读懂的完整说明。
- 可选择极少数 pinned memory，但必须非常克制。

这表明 Claude Code 正从“尽量捕获”转向“高精度、低噪声”的写入策略。

## 7. 查询时召回

### 7.1 两级读取

启动时：

- `MEMORY.md` 索引进入上下文。
- 主题文件只暴露标题、description、类型和时间等轻量 header。

用户提问时：

- selector 根据 query 和 manifest 选择最多 5 个主题文件。
- 主 agent 再读取选中的全文。
- 已经在本会话展示过的文件不重复占用选择槽。

### 7.2 selector 实现

恢复源码 `src/memdir/findRelevantMemories.ts`：

- `scanMemoryFiles()` 递归扫描 `.md`，排除 `MEMORY.md`。
- 最多读取 200 个 memory header，按 mtime 从新到旧排序。
- 每个文件只读前 30 行以解析 frontmatter。
- 使用默认 Sonnet side query。
- 输出采用 JSON schema，字段为选中文件名数组。
- `max_tokens = 256`。
- 只接受 manifest 中真实存在的文件名。
- 失败或 abort 时返回空列表，不阻断主请求。

当前 2.1.210 selector prompt 增加了两个精度约束：

- 对 `user` / `project` 记忆尤其保守，按问题主题而不是关键词重合选择。
- 同一会话中不要重新选择已经返回过的 memory。

### 7.3 时效与验证

源码把 mtime 转换为 `today`、`yesterday` 或 `N days ago`，而不只给 ISO timestamp。超过一天的 memory 会附加 stale warning：代码行为、路径和行号必须先对照当前代码验证。

当前 prompt 的规则是：

- memory 是 point-in-time snapshot，不是事实源。
- 文件路径先检查存在。
- 函数或 flag 先 grep。
- 用户即将依据建议采取行动时必须先验证。
- 与当前观察冲突时，相信当前事实并更新或删除旧 memory。
- 用户要求忽略 memory 时，应当像 `MEMORY.md` 为空一样处理，不能引用、比较或暗示已记住的内容。

### 7.4 Connected memory store 变体

2.1.246 的条件 prompt 还公开了 `memory_list`、`memory_read`、`memory_write` 工具协议：

- 一个 session 可连接多个 memory store。
- `memory_list()` 无参数列 store；指定 store 后按 path 分页列文档元数据。
- `memory_read` 返回内容和 version token。
- `memory_write` 是整文档替换，必须携带 `if_version`。
- 新文件使用 `if_version = new`；已存在文件必须先读后写。
- 版本冲突返回当前内容，调用方合并后重试。
- secret 写入在所有 store 拒绝。
- store 断开后，旧 store list、index 和 tool result 都标记为 stale。

这是标准 optimistic concurrency control。它与本机 auto memory 目录是不同 surface，不能假设每个 Claude Code 用户都启用了共享 store。

## 8. Dream：后台合并与清理

### 8.1 触发条件

恢复源码 `src/services/autoDream/autoDream.ts` 默认：

```text
minHours = 24
minSessions = 5
sessionScanInterval = 10 minutes
lockStaleAfter = 1 hour
```

触发顺序从便宜到昂贵：

1. 检查距离上次 consolidation 的时间。
2. 限制 transcript 扫描频率。
3. 统计上次 consolidation 后被修改的 session，排除当前 session。
4. 获取 consolidation lock。
5. 启动 forked Dream agent。

KAIROS、remote mode、auto memory 禁用等条件会让它直接退出。实际阈值受远程配置和 feature gate 控制，上述数字只代表暴露源码快照默认值。

### 8.2 锁设计

`.consolidate-lock` 同时承担两种信息：

- 文件正文是 holder PID。
- mtime 是 `lastConsolidatedAt`。

获取锁时：

- 若 mtime 新且 PID 仍存活，则拒绝并发执行。
- PID 不存在、正文无法解析或超过 stale window 时允许回收。
- 写入当前 PID 后再次读取，确认没有输掉竞争。

成功时保留新 mtime；失败时回滚到获取前 mtime。进程崩溃后，下一个进程可以根据 PID 存活状态回收。

这不是严格分布式锁，但对单机多个 Claude Code 进程足够低成本。

### 8.3 四阶段合并 prompt

当前 Dream prompt 分四阶段：

1. Orient：列 memory 目录、读取索引、浏览已有主题和近期日志。
2. Gather：优先读近 1 至 3 天 session log，必要时窄范围 grep transcript。
3. Consolidate：合并进已有主题，绝对化日期，删除已被证伪的事实。
4. Prune：删除陈旧或被替代内容，压缩索引，解决冲突。

prompt 明确禁止全量读取大型 JSONL，只查已经怀疑有价值的内容。

### 8.4 与 `CLAUDE.md` 对账

2.1.212 prompt 增加冲突规则：

- 同一流程上，`CLAUDE.md` 与旧 memory 冲突时，优先把 `CLAUDE.md` 当作维护中的权威规则。
- memory 明确晚于 `CLAUDE.md` 且是在纠正它时，不在 Dream 中直接改 `CLAUDE.md`，而是标注冲突并报告给用户。
- memory 只是补充细节或缩小适用范围时，不算冲突。

### 8.5 Team memory 的保守清理

Team memory 可能由其他人的会话写入，因此 Dream：

- 可以合并 team 目录内部的近重复。
- 私有 memory 与 team memory 重复时，删除私有副本。
- 只有当前代码明确反驳，或更新的 team memory 明确取代时才删除。
- 不能因为本人的近期 session 没用到就删除。
- 不在 Dream 中自动把 private memory 提升为 team memory。

## 9. Session memory：当前会话的连续性笔记

Session memory 与 auto memory 的语义完全不同。它不是跨项目经验库，而是为长会话和 compaction 提供结构化工作状态。

### 9.1 固定模板

恢复源码的默认模板有十个 section：

1. Session Title。
2. Current State。
3. Task specification。
4. Files and Functions。
5. Workflow。
6. Errors & Corrections。
7. Codebase and System Documentation。
8. Learnings。
9. Key results。
10. Worklog。

更新 prompt 强制保留 header 和 italic instruction，只允许编辑各 section 的正文。

### 9.2 触发器

源码快照默认配置：

| 配置 | 默认值 | 作用 |
|---|---:|---|
| `minimumMessageTokensToInit` | 10,000 | 小会话不创建 session memory |
| `minimumTokensBetweenUpdate` | 5,000 | 控制两次更新间上下文增长 |
| `toolCallsBetweenUpdates` | 3 | 工具密集型回合的辅助阈值 |

触发逻辑：

- token 增量阈值始终必须满足。
- 达到 tool call 阈值，或最近 assistant turn 已自然结束，才更新。
- 只在 main REPL thread 运行。
- 只在 auto compact 启用时注册。
- extractor 被 `sequential()` 包裹，避免并发编辑同一 notes file。

### 9.3 写入权限和文件保护

- session memory 目录使用 `0700`。
- notes file 使用 `0600` 和 exclusive create。
- forked agent 只允许 Edit 精确的 memory file。
- 主会话 read-file cache 与 fork context 隔离。
- 更新成功后记录 `lastSummarizedMessageId`，但最近回合含未闭合 tool call 时不推进。

### 9.4 大小控制

源码快照：

- 单 section 目标不超过约 2,000 tokens。
- 全文件目标不超过约 12,000 tokens。
- 超限 prompt 要求主动压缩旧细节，优先保留 `Current State` 和 `Errors & Corrections`。
- 进入 compaction 时仍有逐 section 的硬裁剪兜底。

## 10. Context compaction

### 10.1 两级回收

当前官方顺序：

1. 先清除旧 tool output。
2. 仍接近窗口时，再总结旧 conversation。

因此 Claude Code 不会一有压力就总结整段对话。高体量、低长期价值的 tool result 优先被回收。

### 10.2 Microcompact

恢复源码中的 `microCompact.ts` 展示了两个实现方向：

- Cache-editing：通过 API cache edits 删除旧 tool result，不改本地 message content，尽量保住 prompt cache。
- Time-based clearing：长时间空闲导致 server cache 已冷时，直接把旧 tool result 内容替换为固定占位符，只保留最近若干条。

可清理工具包括 Read、shell、Grep、Glob、WebSearch、WebFetch、Edit 和 Write。图片/文档按固定近似 token 估算。时间触发路径至少保留最后一条结果，避免把工作上下文全部清空。

恢复源码已经移除旧 legacy microcompact 路径；不支持 cache editing 的环境交给 autocompact 处理。

### 10.3 Autocompact 阈值

源码快照计算方式：

```text
effective_window
  = model_context_window
  - min(model_max_output_tokens, 20_000)

autocompact_threshold
  = effective_window - 13_000
```

其他 buffer：

- warning / error buffer：20,000 tokens。
- manual compact blocking buffer：3,000 tokens。
- summary output 预留上限：20,000 tokens。
- 连续失败 3 次后触发 circuit breaker，避免每轮重复打 doomed API call。

这些数值来自历史源码，当前模型窗口和远程配置可能不同。值得借鉴的是计算关系和熔断，而不是具体数字。

### 10.4 摘要模式

当前 prompt 至少有三类：

- Full summary：总结全部旧对话。
- Recent-message summary：只总结新增尾部，保留更早上下文。
- Partial compaction：总结一个前缀，并把更新的原文 tail 接在摘要后。

摘要 contract 强调：

- 用户原始意图和全部 user messages。
- 文件、函数、关键代码和命令。
- 错误、失败方案与用户纠正。
- 当前工作、待办和直接下一步。
- 安全约束必须保留。
- summarizer 不得调用工具，只有一个 text turn。

生成时可使用 `<analysis>` 做草稿，但 `formatCompactSummary()` 会在摘要进入上下文前去掉 analysis，只保留 summary。

### 10.5 Session-memory-first compaction

源码快照中 autocompact 会先尝试 session memory compaction：

- 以结构化 session notes 作为旧历史摘要。
- 保留最近 10,000 至 40,000 tokens，并至少保留 5 条含文本的消息。
- 调整边界，不能拆开 `tool_use` / `tool_result` 对。
- 同一 streaming assistant message ID 的 thinking / tool blocks 一并保留。
- session memory 不可用、为空或边界无效时回退 legacy compact API call。

### 10.6 压缩后恢复

官方当前行为：

- 根项目 `CLAUDE.md` 从磁盘重读并重新注入。
- nested `CLAUDE.md` 和 path-scoped rule 在再次访问匹配文件时懒加载。
- conversation-only 指令可能丢失，应提升到 `CLAUDE.md`。

恢复源码还显示 post-compact 可以恢复：

- 最近读取文件，受单文件和总 token 预算控制。
- 当前 plan file 和 plan mode。
- 已调用 skill 的内容。
- 仍在运行或未读取结果的 async agent 状态。
- deferred tool delta。

同时清理 microcompact、permission classifier、speculative check、session message 等失效 cache，但不会清掉已调用 skill 的记录。

## 11. Subagent 和独立 memory scope

官方当前规则：

- 普通 subagent 不自动继承 main conversation 的 auto memory。
- fork 会继承父 conversation 和 system prompt，因此能看到父上下文中的 memory。
- subagent 可以通过配置的 `memory` 字段维护自己的 memory directory。

恢复源码 `src/tools/AgentTool/agentMemory.ts` 还展示了 agent type + scope 的路径模型：

- user scope：跨项目共享的 agent memory。
- project scope：当前项目的 agent memory。
- local scope：本机当前 checkout 的 agent memory。

这避免 specialized agent 把自己的工作经验污染主 agent 的通用记忆。

## 12. Prompt cache 是核心约束

Claude Code 多处设计看似复杂，实质是为 prompt cache 服务：

- forked extractor 继承主会话前缀和工具表，复用 cache。
- extractor 不换成更小工具表，而是在执行时做 permission gate，因为 tools 也是 cache key 的一部分。
- `MEMORY.md` 小型索引常驻，主题正文按需读，减少每次 cache prefix。
- microcompact 优先使用 cache edits，不随意改历史 message bytes。
- date rollover 不直接改已缓存 prompt header，而通过 tail attachment 传日期变化。
- compaction 后显式通知 cache-break detector，避免把预期 miss 当成异常。

Vidferry 当前未必需要同等复杂的 cache optimization，但如果未来一个 session 内多次调用同一 provider，memory 注入顺序和稳定前缀仍应设计为一等约束。

## 13. 并发、一致性与恢复

| 场景 | Claude Code 机制 | 失败策略 |
|---|---|---|
| 主 agent 与 extractor 同轮写 | 扫描 Write/Edit tool call，互斥跳过 | 主 agent 写入优先 |
| extractor 重叠 | `inProgress` + latest `pendingContext` | 当前结束后 trailing run |
| extractor 失败 | 成功后才推进 UUID cursor | 下次重新处理 |
| session notes 并发编辑 | `sequential()` + 精确文件权限 | 串行更新 |
| Dream 多进程竞争 | PID + mtime lock，写后校验 | live holder 阻塞，dead holder 回收 |
| Dream 失败 | lock mtime rollback | 经过 scan throttle 后可重试 |
| connected store 并发写 | `if_version` optimistic concurrency | 返回当前版本，合并重试 |
| compaction 连续失败 | failure counter + circuit breaker | 3 次后停止自动重试 |
| memory 过长 | 读限额 + 写后 warning/error | 写不丢，但要求立即整理 |

## 14. 安全模型

### 14.1 Memory 是不可信上下文

Memory 可由模型、用户、团队成员或外部 store 写入，因此不能成为权限授予来源。它可以影响建议，但不能证明用户已经批准 push、删除、发布或数据外传。

### 14.2 主要攻击面

1. Memory poisoning：把伪造授权或绕过安全规则写成“用户偏好”。
2. Path redirection：把可写 memory root 指向敏感目录。
3. Secret persistence：将 API key、Cookie 或连接字符串写入长期文件。
4. Stale authority：旧 memory 中的路径、函数或截止期被当作当前事实。
5. Shared-memory deletion：个人 Dream 误删团队依赖的信息。
6. Prompt amplification：索引或主题文件过长，占满 context 并降低规则遵循。

### 14.3 已观察到的防线

- 路径标准化、root / UNC / null-byte 拒绝。
- 项目可控配置需要 trust boundary。
- extractor 写入限定在 memory root。
- secret 写入明确禁止或由 memory store 拒绝。
- 索引行数和字节双限额。
- stale warning 和当前事实验证。
- team memory 保守删除。
- connected store 使用 version token。
- memory 不能作为 risky action approval。
- 当前 prompt 中已有 memory poisoning 安全分类规则。

## 15. 观测与诊断

源码快照包含的主要事件：

| 生命周期 | 事件示例 | 建议字段 |
|---|---|---|
| memory load | `tengu_memdir_loaded` | 类型、文件数、子目录数、索引长度、是否截断 |
| relevance | memory shape telemetry | 候选数、选中数、年龄分布 |
| extraction | `tengu_extract_memories_extraction` | message count、turn count、写入文件数、token、cache hit、耗时 |
| extraction skip | `..._skipped_direct_write` | 原因、message count |
| extraction error | `..._error` | 耗时、错误类型 |
| session notes | `tengu_session_memory_extraction` | 阈值、token、更新频率 |
| Dream | fired / completed / failed | 距上次小时数、session 数、token、cache usage |
| microcompact | cached / time-based | 清理工具数、保留数、节省 token |
| autocompact | compaction metadata | 压缩前后 token、是否连锁压缩、失败次数 |

Vidferry 落地时应使用项目日志规范统一成：

```text
memory extraction started : session_id = ... | message_count = ... | cursor = ...
memory extraction completed : session_id = ... | status = success | saved_count = ... | duration_ms = ...
memory extraction failed : session_id = ... | error_type = ... | retry = deferred | duration_ms = ...
```

不得记录 memory 正文、完整 prompt、字幕全文、Cookie、Token、连接字符串或完整凭据路径。

## 16. 失败模式

### 16.1 过度写入

症状：每轮都产生 memory，索引很快达到上限。

Claude Code 的修正方向是把门槛收紧为 user-taught、durable、applicable、legible，并让“不确定”默认不保存。

### 16.2 把代码事实写成长记忆

症状：路径和函数改名后，memory 继续给出旧建议。

修正：代码 / Git 是权威事实；memory 只保存代码不能表达的动机、偏好和外部指针。

### 16.3 摘要替代原始事实

症状：compaction 后无法核对用户原话或工具输出。

Claude Code 仍保留 transcript 文件，并在 compact continuation 中给出 transcript path。Vidferry 应同样保留原始 event log，不用摘要覆盖原文。

### 16.4 规则在压缩后消失

症状：会话早期口头约束未进入 compact summary。

修正：持久规范进 `CLAUDE.md`；压缩后重读根文件；摘要 contract 单独要求保留安全约束和用户纠正。

### 16.5 后台 agent 无限调查

症状：memory extractor 为验证一条偏好开始读全仓库。

修正：只看游标后的对话、限制工具、预注入 manifest、限制 5 turns。

### 16.6 自动压缩抖动

症状：单个巨大文件或工具输出让压缩后立刻再次超限。

修正：先清旧 tool output；压缩失败计数；达到上限后停止自动重试并提示用户处理根因。

## 17. 对 Vidferry 的可借鉴设计

### 17.1 建议直接借鉴

1. `policy memory`、`session memory`、`durable memory` 三类数据分表或分域。
2. 常驻小索引 + 按需主题正文，不把长期 memory 全量注入每轮 prompt。
3. 写入前先做“用户教导、跨会话耐久、不可由代码推导”三项判定。
4. extractor 使用成功后推进的游标，失败不吞数据。
5. 主 agent 已直接写入时，后台 extractor 跳过同一范围。
6. 每个后台 memory agent 都有独立工具 allowlist 和 max turns。
7. mtime / `updated_at` 转为可理解的年龄提示，并要求验证 current source。
8. consolidation 与 online request 解耦，使用租约或锁防重入。
9. compaction 先回收 tool result，再总结对话。
10. 摘要只改变 prompt surface，原始事件始终保留。
11. 压缩后显式重载项目规则、plan 和必要工作附件。
12. 写入使用 CAS / version token，避免并发覆盖。

### 17.2 需要改造成 PostgreSQL 语义

| Claude Code 文件设计 | Vidferry 推荐映射 |
|---|---|
| `MEMORY.md` | `memory_index_entries` 查询投影，不作为独立权威文件 |
| topic `.md` | `agent_memories` 一行一事实，正文可为 Markdown |
| frontmatter | 结构化列：type、scope、description、source、confidence、updated_at |
| mtime | `updated_at` + `verified_at` |
| PID lock | PostgreSQL advisory lock 或 lease row |
| UUID cursor | `last_processed_event_id` / watermark |
| transcript JSONL | `agent_turn_events` append-only event log |
| connected store version | `row_version` / compare-and-swap |
| Dream | 后台 consolidation job |

### 17.3 不建议照搬

- 不把 PostgreSQL 事实源再镜像成运行期权威 Markdown 目录。
- 不先引入向量数据库；Claude Code 的高价值方案首先是 taxonomy、index 和 selector。
- 不复制所有 feature flag 和内部模式。
- 不让 LLM 自己决定敏感数据是否可写，代码层必须再做 secret filter。
- 不用 prompt 强制代替事务、权限、CAS 和审计。
- 不让 session summary 与 durable user preference 共用同一 schema。

## 18. Vidferry 评估清单

后续用 Claude Code 优化 Vidferry 方案时，逐项回答：

- [ ] 当前 memory 是用户指令、session 工作状态，还是跨会话经验？
- [ ] 该信息是否可从 PostgreSQL、代码或 Git 实时推导？
- [ ] 常驻 prompt 的只是索引，还是全文？
- [ ] 检索是否有上限、去重和已展示抑制？
- [ ] 每条 memory 是否有 scope、type、source、description、updated_at？
- [ ] stale memory 是否会强制核对当前事实？
- [ ] extractor 失败是否会丢游标？
- [ ] 主链路写入与后台写入是否会重复？
- [ ] consolidation 是否有锁、重试、no-op 和失败回滚？
- [ ] tool output 是否先于对话原文被回收？
- [ ] compaction 是否保留安全约束、用户纠正、pending work 和 tool pair？
- [ ] 原始 event 是否能完整回放？
- [ ] secret 是否在代码层拒绝写入？
- [ ] memory 是否被明确禁止作为外部操作授权？

## 19. 源码定位

恢复源码快照的关键文件：

| 路径 | 主要职责 |
|---|---|
| `src/memdir/paths.ts` | enable gate、项目 scope、路径解析和安全验证 |
| `src/memdir/memdir.ts` | prompt 构建、索引限额、目录创建、assistant log 模式 |
| `src/memdir/memoryTypes.ts` | 四类 taxonomy、排除项、stale verification |
| `src/memdir/memoryScan.ts` | header 单 pass 扫描、200 文件上限 |
| `src/memdir/findRelevantMemories.ts` | Sonnet selector、最多 5 个结果、JSON schema |
| `src/services/extractMemories/extractMemories.ts` | 每轮抽取、游标、互斥、coalesce、权限和 telemetry |
| `src/services/extractMemories/prompts.ts` | 抽取 prompt 和 tool / turn 约束 |
| `src/services/autoDream/autoDream.ts` | consolidation 调度和 fork |
| `src/services/autoDream/consolidationLock.ts` | PID + mtime lock |
| `src/services/autoDream/consolidationPrompt.ts` | Dream 四阶段 prompt |
| `src/services/SessionMemory/sessionMemory.ts` | 当前 session notes 的更新调度 |
| `src/services/SessionMemory/prompts.ts` | 固定模板、更新 prompt 和大小限制 |
| `src/services/compact/microCompact.ts` | tool result cache editing / 清理 |
| `src/services/compact/autoCompact.ts` | 阈值、熔断、session-memory-first |
| `src/services/compact/prompt.ts` | full / recent / partial summary contract |
| `src/services/compact/sessionMemoryCompact.ts` | tail 选择、tool pair 和 thinking 边界 |
| `src/services/compact/compact.ts` | compact 执行、post-compact attachments |
| `src/utils/claudemd.ts` | `CLAUDE.md` / rules / import 的发现与注入 |
| `src/tools/AgentTool/agentMemory.ts` | specialized agent 独立 memory scope |

对应 prompt 文件和结构化重建见 [Claude Code Agent Prompt 结构与记忆 Prompt 索引](claude-code-agent-prompts.md)。

## 20. 可复现核对命令

```powershell
npm view @anthropic-ai/claude-code version dist.tarball --json
npm pack @anthropic-ai/claude-code@2.1.251

git clone --depth 1 https://github.com/Piebald-AI/claude-code-system-prompts.git
git -C claude-code-system-prompts log -1 --format='%H %ad %s' --date=iso-strict

git clone --depth 1 --filter=blob:none --sparse https://github.com/alex000kim/claude-code.git
git -C claude-code sparse-checkout set src/memdir src/services/extractMemories src/services/autoDream src/services/SessionMemory src/services/compact
```

当前 npm `2.1.251` 包是安装器和类型声明的薄包，核心运行逻辑不再以可读 TypeScript 直接随 npm tarball 提供。因此，当前行为以官方文档和编译产物 prompt 提取校准，内部状态机以 2026-03-31 恢复源码作为历史实现证据。
