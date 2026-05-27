# Paper Optimizer Backend

合规版“多模式论文优化 AI 系统”后端，提供学术润色、重复风险表达优化、长文本分段、Redis 异步队列、OpenAI 调用和 SSE 流式输出。

## 运行方式

1. 复制环境变量：

```bash
cp .env.example .env
```

2. 修改 `.env` 中的 `OPENAI_API_KEY`。

3. 启动 PostgreSQL 和 Redis：

```bash
docker compose up -d
```

4. 安装依赖：

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

5. 启动 API：

```bash
uvicorn app.main:app --reload
```

6. 启动 Worker：

```bash
python -m app.workers.worker
```

## 常用接口

- `GET /health`
- `POST /api/papers/tasks`
- `GET /api/papers/tasks/{task_id}`
- `GET /api/papers/tasks/{task_id}/stream`
- `POST /api/papers/risk`

