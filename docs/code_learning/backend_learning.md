# 后端技术原理

> 只讲本项目真实用到的机制，每条都标出代码位置。通用语法不重复。

## 1. FastAPI 异步模型

项目所有路由、服务、仓储都是 `async def`，原因是整条链路几乎都在等 IO：等大模型（秒级）、等向量库、等 MySQL、等对象存储。

| 机制 | 位置 | 说明 |
| --- | --- | --- |
| 异步路由 | `api/v1/routes/*.py` | `async def` + `await service(...)`，一个进程可同时挂起多个请求 |
| 异步数据库 | `core/db.py` `init_mysql` | `aiomysql.create_pool`，`repositories` 里 `async with pool.acquire()` |
| 阻塞调用要丢线程 | `services/image_service.py` `generate_image_for_question` | 百炼 SDK、COS SDK 是同步的，用 `asyncio.to_thread` 包一层，否则会卡住事件循环 |

**容易误解的点**：`async` 不代表"并发执行"，它只是"等待时不占线程"。CPU 密集或同步 IO 混进异步函数，性能会比同步还差。

## 2. 依赖注入

FastAPI 的 `Depends` 在本项目专用于鉴权（`core/auth.py`）：

```python
async def get_current_user(request: Request) -> int      # 必选，失败抛 401
async def get_optional_user(request: Request) -> int|None # 可选，失败返回 None
```

| 依赖 | 用在哪 | 语义 |
| --- | --- | --- |
| `get_current_user` | 知识库、用户资料、历史 | 没有有效 token 直接 401 |
| `get_optional_user` | 出题、报告 | 有 token 就用，没有按游客继续 |

这是"可选登录"架构的落点：同一套 service 代码，游客和登录用户走同一条路径，只靠 `user_id is None` 分流落库与结算。

## 3. Pydantic v2 的三种用途

| 用途 | 例子 | 价值 |
| --- | --- | --- |
| 请求校验 | `models/quiz.py` `QuizGenerateRequest`：`question_count` 限制 3~10、`difficulty` 用 `Literal` | 非法参数在进业务前就被拒 |
| 结构化输出 | `QuizOutput` / `ReportOutput`：`model_validate` 校验模型返回 | 保证前端拿到的题目一定能渲染 |
| 响应约束 | `models/user.py` `UserProfile` | 接口字段稳定，前端类型可对齐 |

## 4. 应用生命周期

`main.py` 用 `lifespan` 管理连接池：

```python
if settings.mysql_auto_init: await init_mysql()   # 建库建表 + 建池
yield
await close_mysql_pool()                          # 关池
```

**为什么建池放在启动阶段**：建池失败应当让进程直接起不来（快速失败），而不是等第一个请求才报错。

## 5. 统一异常与响应

```
service 抛业务异常 → main.py 的 @app.exception_handler 按类型映射 → {code, message, data}
```

| 异常 | HTTP | code |
| --- | --- | --- |
| `ContentFilterError` | 400 | 4000 |
| `KnowledgeBaseError` | 400 | 4001 |
| `AuthenticationError` | 401 | 4010 |
| `QuizGenerationError` | 500 | 5001 |
| `ReportGenerationError` | 500 | 5002 |
| 其他 `Exception` | 500 | 5000 |

**设计意图**：service 层不 import fastapi，只表达"业务上失败了"，HTTP 细节留给 main.py。这样 service 可以被脚本、定时任务复用。

## 6. 数据访问

| 做法 | 位置 | 原因 |
| --- | --- | --- |
| 参数化 SQL（`%s`） | 所有 repository | 防注入；不拼字符串 |
| 连接池复用 | `core/db.py` 全局 `_pool` | 避免每请求建连 |
| 空池兜底 `if pool is None: return` | 所有 repository | 单测或脚本未初始化时不炸 |
| JSON 列整包存 | `quiz_sessions.questions_json`、`answer_records.records_json` | 题目结构随 Prompt 迭代，拆表意味着每次改字段都要迁移 |
| 外键约束 | `quiz_sessions.user_id`、`answer_records.quiz_id` | `ON DELETE SET NULL/CASCADE` 由数据库保证一致性 |

## 7. 异步任务

```python
asyncio.create_task(_run_quiz_task(task_id, req, user_id))
```

| 特性 | 后果 |
| --- | --- |
| 任务绑定当前事件循环 | 进程重启任务丢失（无持久化调度） |
| 无重试、无超时 | 一次失败就 `failed`，靠前端重新发起 |
| 无并发上限 | 大量请求会同时压向模型，需外部限流 |
| 状态写库 | `quiz_tasks` 的 `pending → running → completed/failed` 让前端可轮询 |

## 8. 并发与超时

| 工具 | 位置 | 用途 |
| --- | --- | --- |
| `asyncio.wait_for(agent.ainvoke(...), timeout)` | `search_service`、`rag_service` | 给 ReAct Agent 设总时长上限 |
| `asyncio.Semaphore(5)` + `gather` | `image_service.generate_images_for_quiz` | 控制生图并发，避免上游 429 |
| `asyncio.to_thread` | `image_service`、`cos_service` | 包装同步 SDK |
| `httpx.AsyncClient(timeout=10)` | `user_service` | 微信接口超时保护 |

**超时的处理策略**：检索超时返回空串（"没有参考资料"也能出题），出题超时抛业务异常（没题目无法继续）。这个取舍很关键——不是所有失败都该重试或抛出。

## 9. 结构化输出（三层防御）

1. `prompts/quiz_prompt.py`：System Prompt 要求"只输出 JSON"，Human Prompt 给出完整结构示例与枚举取值；
2. `llm/quiz_chain.py` `_extract_json`：正则兼容 ` ```json ` 包裹，再 `json.loads`；
3. `models/quiz.py` + `model_validate`：`Literal` 校验题型/难度，字段缺失直接抛。

**不足**：解析失败没有重试；只校验结构不校验语义（`answer` 是否真在 `options` 里）。

## 10. LangGraph ReAct

`search_service._build_agent` / `rag_service._build_agent`：

```python
create_react_agent(llm, tools=[tavily_search_basic, tavily_search_deep, tavily_extract], prompt=...)
```

| 概念 | 在本项目里 |
| --- | --- |
| ReAct | 模型自己决定"搜什么、搜几轮"，再基于结果作答 |
| 工具描述 | `TavilySearch(description=...)` 的文字就是给模型的行为指令，改它等于改策略 |
| `recursion_limit=10` | 防死循环；一轮工具调用约占 2 步，等价 4~5 轮工具 |
| 超时兜底 | `wait_for` + 捕获 `TimeoutError` 返回空串 |

## 11. RAG 流水线

```
上传 → 扩展名/大小/数量校验 → 落盘 → kb_documents(processing)
     → 后台解析（PyPDF/Docx2txt/TextLoader）→ 递归分块 1000/150
     → 百炼 text-embedding-v4 向量化 → Chroma（collection: kb_user_{id}）
     → 状态回写 ready/failed + chunk_count

出题 → @tool search_knowledge_base(query) → similarity_search(k=4, filter={doc_id})
     → 片段拼接 → 进 Prompt
```

两个关键点：

- `check_embedding_ctx_length=False`：否则 langchain 会先把文本编码成 token id 数组，DashScope 兼容端点不认；
- `os.makedirs(persist_dir)`：新版 chromadb（Rust 内核）不会自动建目录，缺目录直接抛 `unable to open database file`。

## 12. JWT

`core/auth.py`：`HS256` + payload `{user_id, openid, exp}`，有效期 30 天。

- **无状态**：不存 session 表，校验只验签名与 exp；
- **没有吊销/登出**：只能等过期；
- **密钥泄露 = 任何人可伪造 user_id**，所以 `JWT_SECRET` 必须由环境变量注入。

## 13. 设计模式（实际用到的）

| 模式 | 位置 | 作用 |
| --- | --- | --- |
| Repository | `repositories/*` | SQL 与业务隔离，service 不写 SQL |
| Factory | `llm/langchain_factory.py` | 按 temperature 缓存模型实例（`lru_cache`） |
| Adapter | `services/cos_service.py`、`vector_store_service.py` | 把第三方 SDK 收在一个文件里，换实现只改这里 |
| 依赖注入 | `core/auth.py` + `Depends` | 鉴权与业务解耦 |
| 状态机 | `quiz_tasks.status` + `kb_documents.status` | 长任务的可观测状态 |

## 14. 已知的技术债

| 问题 | 影响 | 方向 |
| --- | --- | --- |
| 报告三步写库无事务 | 中途失败留半套数据 | 包事务或补偿 |
| 无数据库迁移 | 加字段要手写 ALTER | Alembic |
| 无限流 | 出题接口可被刷成本 | 按用户/IP 令牌桶 |
| 任务在进程内 | 重启丢任务 | MQ + worker |
| 全链路无 trace id | 排障靠日志拼接 | 引入 request id 透传 |
