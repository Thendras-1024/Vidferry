最严重的问题
1. 字幕自动判断仍存在危险回退
   今天已有 6 次 source_subtitle_analysis 降级，原因都是多模态模型接口 HTTP 403。但数据库记录显示：
   classification = unknown
   status = degraded
   effectiveAction = mask_and_burn
   也就是说模型无法判断时，系统仍然选择遮挡原字幕并烧录字幕。代码中确实存在这个默认分支：[source_subtitle_service.py:92](E:\\Vidferry\\app\\core\\source_subtitle_service.py)、[source_subtitle_service.py:112](E:\\Vidferry\\app\\core\\source_subtitle_service.py)。
   这是当前最高优先级问题，应改为人工确认或直接失败，不能继续自动 mask_and_burn。
2. Whisper CUDA 初始化失败
   今天 fa15e80d-efbe-468b-b818-848e122aa4c3 在 ASR 阶段失败：
   VF-ASR-RUNTIME-CONFIG
   Whisper CUDA 初始化检测超时 30 秒
   建议当前先使用 WHISPER_DEVICE = cpu 验证稳定性，再处理 NVIDIA/CUDA 环境。
3. 发布阶段非成功比例很高
   数据库共有 49 个发布阶段事件：
   - 成功：18
   - 失败：12
   - 部分成功：12
   - 待核验：7
   非成功合计 31 个，占 63.3%。主要表现为平台结果不确定、平台失败、发布后本地状态未完整持久化。发布和工作流聚合状态不能只显示“完成”，必须保留平台级结果。
各阶段统计
阶段	总数	成功	非成功	非成功率
下载	77	55	22	28.6%
发布	49	18	31	63.3%
分析	82	69	13	15.9%
剪辑	73	65	8	11.0%
转写	86	80	6	7.0%
原字幕分析	81	75	6 warning	7.4%
字幕翻译	81	78	3	3.7%
评论获取/审核/渲染	48/84/76	47/82/73	1/2/3	较低


任务总体为：
success              134
failed                53
partial               12
needs_verification     9
abnormal               5
running                1
53 个失败任务中，24 个仍是 VF-WORKFLOW-UNCLASSIFIED，说明历史错误分类仍不充分。
当前运行中的任务
任务 ae8371d3-cad8-4ec8-86ba-abd2a5ec0676 仍处于 running / subtitle：
- transcript：成功，耗时约 32 分钟
- subtitle：成功
- body_burn：从 21:16 开始，仍运行
- comment_render：从 21:16 开始，仍运行
该视频时长约 3821 秒，4K 转 1080p，因此暂时不能断定是卡死，但两个并行阶段都没有完成记录，需要继续观察。
Agent 对话问题
1. 存在流式对话未闭环
   数据库中：
   agent_turn_events: user_message 36，assistant_message 31
   有 5 个用户回合没有对应助手消息。其中 session_e0ae... 在 2026-09-01 11:47:01 只有用户消息；同一时间日志出现：
   agent telemetry disabled for request : error_type = AttributeError
   流式接口目前只记录“开始”，没有明确的完成/失败日志：[agent.py:41](E:\\Vidferry\\app\\api\\agent.py)。因此前端断流、服务异常、保存失败无法直接统计。
2. Telemetry 关联不完整
   - Agent runs：68
   - 有 evaluation link 的 run：25
   - 无关联记录：43
   - 日志中 agent telemetry ... skipped：34 次
   - evaluation link 中有 1 条指向不存在的 workflow job
   Telemetry 当前是 fail-open，异常只记 warning 后继续返回：[agent_telemetry.py:112](E:\\Vidferry\\app\\core\\agent_telemetry.py)、[agent_telemetry.py:170](E:\\Vidferry\\app\\core\\agent_telemetry.py)。这会导致 Agent 表面成功，但后续无法还原完整工具调用链。
3. Agent 工具结果存在异常形态
   一次 get_selected_video_leads 返回：
   resultType = none
   resultCount = 0
   errorType = str
   其他同类调用返回的是 resultType = dict。这说明工具异常被压缩成类型信息，实际原因没有进入可诊断结果。
日志本身的问题
当前 vidferry.log 有明显测试污染：
- 约 28,465 行
- 787 条 ERROR
- 1,538 条 WARNING
- 4,288 行 traceback
- 426 行包含 tests\
- 261 行包含测试异常文本 db host leaked
- Feishu prompt 记录 616 条，但 reply 只有 140 条，其中大量是 request-1 到 request-4 的测试请求
因此不能直接把日志 ERROR 数量当作生产故障数量。测试应使用独立 logger 或独立日志文件。
另外，当前评论翻译日志大量使用 job_id = -，仅这一类约 6,025 行，导致评论阶段无法可靠和具体工作流关联；不少日志仍使用 job_id=...、selected=... 这种不符合现行检索规范的格式。