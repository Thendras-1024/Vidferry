---
name: youtube-video-search
description: 仅当用户明确要求按主题或关键词搜索、查找或推荐新的 YouTube 视频候选，并可提供发布时间、播放量或视频时长筛选条件时使用；“带下载/待下载/下载队列/下载清单/已导入未下载”是本地状态查询，必须使用 youtube-pending-downloads；不要用于 YouTube URL 导入。
---

# YouTube 关键词检索

只使用 Agent 白名单工具，不直接导入、下载、处理、发布或登录。

1. 用户明确要求按主题或关键词搜索、查找或推荐新的 YouTube 候选时，先调用 `search_youtube_candidates`；仅询问“带下载/待下载/下载队列/下载清单/已导入但未下载”的视频时，禁止调用本 Skill。
2. 可传 `publishedAfter` / `publishedBefore`、`minViews` / `maxViews`、`minDurationSeconds` / `maxDurationSeconds` 和 `limit`；只把用户明确说出的筛选条件放入参数。
3. “导入了但还没有下载”“待下载”“未下载”等本地状态问题必须使用 `youtube-pending-downloads` Skill，不得调用本 Skill。
4. 工具结果只是候选线索；用户确认后才能生成导入提案，不能自动导入或下载。
