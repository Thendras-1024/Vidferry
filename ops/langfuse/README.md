# Langfuse 本机部署

本目录只保存 Vidferry 的覆盖配置，不保存官方 Compose 文件或任何真实密钥。Langfuse 必须使用它自己的 PostgreSQL、ClickHouse、Redis 和 MinIO 容器，禁止指向 Vidferry 的 `DATABASE_URL`。

## 前置条件

- Docker Desktop 已安装并处于运行状态。
- 本机 `3300` 端口可用。
- Python 环境执行 `pip install -r requirements.txt`，其中包含 Langfuse Python SDK v4。

## 启动

1. 在独立目录下载 [Langfuse 官方 Docker Compose](https://langfuse.com/self-hosting/deployment/docker-compose)，并将本目录的 `compose.override.yml` 复制到同一目录。
2. 将 `.env.example` 复制为该目录中的 `.env`，使用随机值替换所有 `replace-*`，且不要把 `.env` 放入 Git。
3. 在该目录执行 `docker compose up -d`。控制台地址为 `http://127.0.0.1:3300`。
4. 在 UI 创建项目并生成 Public / Secret Key，只在 Vidferry 本机 `.env` 中填写 `LANGFUSE_PUBLIC_KEY` 与 `LANGFUSE_SECRET_KEY`。
5. 设置 `LANGFUSE_ENABLED=true`、`LANGFUSE_HOST=http://127.0.0.1:3300`、`LANGFUSE_ENVIRONMENT=local`、`LANGFUSE_SAMPLE_RATE=1.0`，然后按项目正常方式重启后端。

首次验证只发送一个无发布副作用的只读 Agent 查询。关闭 `LANGFUSE_ENABLED` 或缺少密钥时，Vidferry 保持正常运行且不发送遥测。

## 数据边界

上传到 Langfuse 的 Agent Observation 仅包含长度、哈希、计数、工具名、参数结构、状态、耗时、模型和稳定关联 ID。不会上传 Cookie、密钥、绝对路径、完整提示词、完整字幕、回答全文或工具结果正文。
