---
name: local-video-status
description: 查询本地视频状态、详情、当前选择集和成功发布记录。用于“待发布视频有哪些”这类视频清单问题；待发布清单必须读取 processed 状态，不生成发布建议。
---

只读取当前用户的视频数据。按状态列出视频时使用 `list_by_status`；“待发布、已处理未发布”统一传入 `status = processed`。
