# 项目架构

> 本文讲「为什么这样分层、模块之间怎么依赖」，具体调用链见 [api_call_chains.md](./api_call_chains.md)。

## 一句话定位

一个小程序 + 单服务后端的 AI 学习产品：用户输入主题，后端用 LLM 生成闯关题，用户答题后生成复盘报告并结算经验值。

## 整体形态

```
微信小程序（Taro 4 + React 18）
        │  HTTP / JSON（Bearer JWT）
        ▼
FastAPI 单进程（uvicorn）
   ├── MySQL 8          业务数据，7 张表
   ├── Chroma           知识库向量（本地目录，按用户分 collection）
   ├── DeepSeek         出题 / 报告
   ├── Tavily           联网检索（可选）
   ├── 百炼 DashScope   Embedding / 文生图（可选）
   └── 腾讯云 COS       生成图片的持久化存储（可选）
```

形态上是**模块化单体**：一个进程、一个数据库、模块间是函数调用，没有 RPC 和消息队列。

## 后端分层与依赖方向

```
api/v1/routes      HTTP 入参、鉴权依赖、响应包装（不含业务逻辑）
      ↓
services           业务编排：参数校验、调用链、事务与失败处理
      ↓
repositories       只写 SQL，返回 dict/list
      ↓
core               配置、连接池、JWT、异常、（db 建表）
```

横向能力：

| 目录 | 作用 | 谁在用 |
| --- | --- | --- |
| `llm/` | 模型工厂（`langchain_factory`）与两条 Chain（出题、报告） | services |
| `prompts/` | Prompt 模板与结构化输出约束 | llm |
| `models/` | Pydantic 模型：请求 / 响应 / 领域对象 | routes、services、llm |

**依赖是单向的**：routes 依赖 services，services 依赖 repositories/llm，没有反向引用。这样单测可以只 Mock 下一层。

## 前端分层

```
pages/            5 个页面：每页 = 组件 + 本地状态 + 调用 api.ts
services/api.ts   统一请求层：注入 token、统一错误码、导出类型
app.ts            启动登录与「登录就绪」闸门
```

没有路由表（Taro 按目录生成）、没有全局状态库（页面间靠 URL 传参 + 本地 storage）。

## 数据模型

| 表 | 职责 | 关键约束 |
| --- | --- | --- |
| `users` | 用户与经验值 | `openid` 唯一 |
| `quiz_sessions` | 一次出题的题库快照 | `quiz_id` 唯一；题目整包存 JSON |
| `answer_records` | 一次闯关的答题记录 | `quiz_id` 唯一（重复提交会冲突） |
| `reports` | 复盘报告 | `quiz_id` 唯一 |
| `quiz_tasks` | 异步任务状态机 | `status` 枚举 + `result_json` |
| `kb_documents` | 知识库文档与处理状态 | 状态枚举；随用户级联删除 |
| `image_generation_logs` | 生图额度流水 | 按 `(user_id, created_at)` 统计当日 |

表结构定义集中在 `backend/app/core/db.py` 的 `SCHEMA_STATEMENTS`，启动时 `init_mysql` 建库建表，**没有迁移框架**。

## 关键设计取舍

| 决策 | 原因 | 代价 |
| --- | --- | --- |
| 单体而非微服务 | 单实例部署，避免分布式事务、链路追踪、消息队列的额外复杂度 | 无法按模块独立扩缩容 |
| 出题用任务表 + 轮询 | 一次出题 20~120 秒，同步请求会被网关超时打断 | 进程重启丢任务、无重试 |
| 判分放前端 | 答案随题下发，判分零延迟、少一个接口 | 答案对客户端可见，成绩只信客户端 |
| RAG 每用户一个 collection | 命名即隔离，漏写过滤也不会串数据 | collection 数随用户增长 |
| 游客可用（可选登录） | 降低首次使用门槛 | 未登录无历史、不结算经验值 |
| 报告三步写库无事务 | 先保证「报告可见」 | 中途失败会留半套数据 |

## 外部依赖与降级

| 依赖 | 未配置/失败时 |
| --- | --- |
| DeepSeek | 出题、报告直接失败（返回业务错误码 5001/5002） |
| Tavily | 跳过联网检索，只靠模型知识出题 |
| 百炼 Embedding | 文档上传成功但后台向量化失败（状态 failed） |
| 百炼生图 / COS | 配图静默跳过，题目照常返回 |
| 微信 AppID/Secret | 登录返回「微信登录未配置」，前端降级为游客 |

这套「可选项失败就降级」的策略，让核心链路（出题-答题-报告）只依赖 DeepSeek 一项。
