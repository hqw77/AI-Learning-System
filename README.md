# AI 闯关学习系统（ai-learn）

> 输入一句想学的内容，AI 自动检索资料并生成一套闯关题；边答边看解析，通关后拿到一份复盘报告。

[![Taro 4](https://img.shields.io/badge/Taro-4.1-0066FF.svg)](https://taro.zone/)
[![React](https://img.shields.io/badge/React-18-61DAFB.svg)](https://react.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-ReAct-FF6B6B.svg)](https://langchain-ai.github.io/langgraph/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

![Python](https://img.shields.io/badge/Python-3.11+-3776AB.svg)
![MySQL](https://img.shields.io/badge/MySQL-8.0-4479A1.svg)
![Chroma](https://img.shields.io/badge/VectorDB-Chroma-FF6B35.svg)

---

## 目录

- [项目简介](#-项目简介)
- [核心能力](#-核心能力)
- [系统架构](#-系统架构)
- [技术选型](#-技术选型)
- [目录结构](#-目录结构)
- [快速开始](#-快速开始)
- [环境变量](#-环境变量)
- [API 一览](#-api-一览)
- [数据模型](#-数据模型)
- [关键设计说明](#-关键设计说明)
- [已知限制](#-已知限制)
- [工程文档](#-工程文档)
- [License](#-license)

---

## ✨ 项目简介

`ai-learn` 是一套「AI 出题 + 游戏化闯关」的全栈微信小程序。它把任何一句学习诉求（一个概念、一段笔记、一个网页链接、一份私有文档）变成一组可玩的闯关题：

- **怎么出题**：后端用 LangGraph 构建 ReAct Agent，自主决定检索关键词与轮数，把最新资料作为出题依据；也可以直接对用户自己上传的文档做 RAG 检索出题。
- **怎么闯关**：单选题、多选题、判断题三种题型，提交后立刻高亮正确答案并展示解析，不会做题也能当场看懂。
- **怎么复盘**：整组答完后由大模型生成掌握度评分、薄弱知识点、三句总结与下一步建议，并结算经验值。
- **怎么上线**：后端自带针对容器平台的 `Dockerfile`，前端编译产物直接交给微信开发者工具调试与提审。

前端为 Taro 4 + React 18 跨端工程（默认输出微信小程序），后端为 Python FastAPI 异步服务，数据落在 MySQL 与本地 Chroma 向量库，AI 生成图片转存对象存储。

## 🎯 核心能力

| 能力 | 说明 |
| --- | --- |
| 一句话起题 | 任意主题输入即可出题，不依赖固定题库 |
| 联网检索出题 | ReAct Agent 调 Tavily 做「轻量搜索 / 深度搜索 / URL 正文提取」，并把检索结果作为出题参考资料 |
| 私有文档 RAG | 上传 PDF / Word / Markdown / TXT，自动解析分块、向量化入 Chroma，按文档维度检索出题 |
| 即时判分讲解 | 前端本地判分，答对答错立即高亮，同步展示解析与知识点标签 |
| AI 复盘报告 | 掌握度、已掌握 / 薄弱知识点、三句精华总结、学习建议、分享金句 |
| AI 题目配图 | 按知识点与题干生成配图，转存对象存储得到永久链接；带每日额度与并发控制 |
| 可选登录 | 微信 `jscode2session` 静默登录；未登录访客也能完整走完出题与闯关 |
| 历史回看 | 分页查看历史闯关，任意一条都能重新打开当时的复盘报告与题目回顾 |

## 🧭 系统架构

```mermaid
flowchart LR
  subgraph MP["微信小程序 · Taro 4 + React 18"]
    P1["首页<br/>输入主题"]
    P2["闯关页<br/>答题 + 即时讲解"]
    P3["报告页<br/>复盘 / 历史详情"]
    P4["知识库<br/>上传与管理文档"]
    P5["我的<br/>经验值 / 历史"]
    P1 --> P2
    P2 --> P3
    P4 --> P1
  end

  subgraph BE["FastAPI 后端 · /api/v1"]
    R["路由层"]
    S1["出题服务<br/>quiz_tasks 任务表"]
    S2["知识获取<br/>ReAct Agent"]
    S3["RAG 检索<br/>Chroma"]
    S4["报告服务"]
    S5["配图服务"]
    R --> S1
    R --> S4
    R --> S5
    S1 --> S2
    S1 --> S3
  end

  P1 -->|"POST /quiz/generate/async"| R
  P2 -->|"POST /report/generate"| R
  P4 -->|"POST /knowledge/documents"| R
  P3 -->|"GET /user/quizzes/{id}"| R

  S2 --> TAV["Tavily 联网搜索"]
  S3 --> EMB["百炼 Embedding"]
  S5 --> IMG["百炼 文生图"]
  S5 --> COS["对象存储 COS"]
  S2 --> LLM["DeepSeek"]
  S4 --> LLM
  S1 --> DB[("MySQL")]
  R --> DB
```

出题链路是异步任务模式，避免长耗时请求被网关或小程序超时中断：

```mermaid
sequenceDiagram
  autonumber
  participant U as 小程序
  participant A as FastAPI
  participant T as quiz_tasks 表
  participant K as 知识获取（RAG / 联网）
  participant L as DeepSeek
  U->>A: POST /quiz/generate/async
  A->>T: 建任务 pending，立即返回 task_id
  A->>T: running
  A->>K: 有 doc_id 走 RAG，否则走联网 ReAct
  K-->>A: 参考资料（截断后拼进 Prompt）
  A->>L: 结构化出题 Prompt
  L-->>A: JSON 题目
  A->>T: completed + 完整结果
  loop 每 8 秒轮询
    U->>A: GET /quiz/task/{task_id}
    A-->>U: status / result / error_message
  end
```

## 🛠 技术选型

| 层面 | 选型 |
| --- | --- |
| 小程序前端 | Taro 4.1 · React 18 · TypeScript · Sass · Webpack 5 |
| 后端服务 | Python 3.11+ · FastAPI · Pydantic v2 · Uvicorn · asyncio |
| AI 编排 | LangChain（Prompt / 模型工厂）· LangGraph（ReAct Agent）· `langchain-openai` 调 DeepSeek |
| 检索与向量 | Tavily（联网搜索 / 正文提取）· 百炼 `text-embedding-v4` · Chroma（每用户一个 collection） |
| 生图 | 百炼 `qwen-image-2.0`（DashScope 原生 SDK） |
| 数据与存储 | MySQL 8.0（`aiomysql` 异步连接池）· 腾讯云 COS |
| 鉴权 | 微信 `jscode2session` + JWT（HS256） |
| 测试 | pytest · pytest-asyncio（19 个测试模块，外部调用全部 Mock） |
| 部署 | Docker 多阶段构建 · 容器托管平台 · 云数据库 MySQL |

## 📁 目录结构

```text
ai-learn/
├── backend/                     # FastAPI 后端服务
│   ├── app/
│   │   ├── api/v1/routes/       # 路由：quiz / report / user / knowledge / health
│   │   ├── core/                # 配置、MySQL 连接池与建表、JWT 鉴权、异常、敏感词
│   │   ├── llm/                 # LangChain 模型工厂、出题链、报告链
│   │   ├── models/              # Pydantic 请求 / 响应 / 领域模型
│   │   ├── prompts/             # 出题、报告、联网 Agent、RAG Agent 的 Prompt 模板
│   │   ├── repositories/        # 数据访问层（quiz / task / knowledge / user / image）
│   │   ├── services/            # 业务服务（出题、搜索、RAG、文档、配图、报告、计分…）
│   │   ├── utils/
│   │   └── main.py              # 应用入口、路由注册、全局异常处理
│   ├── scripts/init_mysql.py    # 手动初始化数据库与表
│   ├── sql/init_mysql.sql       # 旧版建表脚本（见「已知限制」）
│   ├── tests/                   # pytest 测试套件
│   ├── Dockerfile               # 容器化构建
│   ├── requirements.txt
│   └── .env.example             # 环境变量模板
├── frontend/                    # Taro 微信小程序
│   ├── config/                  # dev / prod 常量（注入 API_BASE_URL）
│   ├── src/
│   │   ├── pages/               # index / quiz / report / profile / knowledge
│   │   ├── services/api.ts      # 请求封装、登录就绪机制、全部类型定义
│   │   ├── app.config.ts        # 页面注册、tabBar、网络超时
│   │   ├── app.ts               # 启动时静默登录
│   │   └── assets/              # tabBar 图标
│   ├── package.json
│   └── project.config.json
├── docs/                        # 需求分析、方案设计、运行排错、Bug 清单
├── openspec/                    # 规范驱动开发（SDD）的 spec 与变更归档
├── prototypes/                  # UI 高保真原型（HTML 静态页）
└── doc/images/                  # 仓库配图资源
```

## 🚀 快速开始

### 0. 前置条件

| 依赖 | 版本 | 用途 |
| --- | --- | --- |
| Python | 3.11+ | 后端运行时 |
| Node.js | 18+（推荐 20+） | 前端编译 |
| MySQL | 8.0+ | 业务数据 |
| 微信开发者工具 | 最新稳定版 | 预览与调试小程序 |

第三方凭证按需准备：DeepSeek Key（出题与报告必需）、Tavily Key（联网搜索）、百炼 Key（RAG 与生图）、COS 存储桶（配图持久化）、小程序 AppID / AppSecret（登录）。

### 1. 启动后端

```bash
cd backend

# 创建虚拟环境
python -m venv venv
# Windows
venv\Scripts\activate
# macOS / Linux
source venv/bin/activate

# 安装依赖（国内可加 -i https://pypi.tuna.tsinghua.edu.cn/simple）
pip install -r requirements.txt

# 配置环境变量：至少填写 DEEPSEEK_API_KEY 与 MYSQL_PASSWORD
cp .env.example .env        # Windows: copy .env.example .env

# 启动服务（表会在启动时自动创建）
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

启动后打开 <http://localhost:8000/docs> 查看自动生成的接口文档。

> 数据库无需手动创建：`MYSQL_AUTO_INIT=true` 时启动会自动建库建表；也可以执行 `python scripts/init_mysql.py`。
> 不要使用 `sql/init_mysql.sql`，它是早期脚本，缺少 `quiz_tasks`、`kb_documents`、`image_generation_logs` 三张表。

### 2. 启动小程序前端

```bash
cd frontend
npm install                          # 国内可加 --registry=https://registry.npmmirror.com
npm run dev:weapp                    # 编译到 dist/ 并进入监听模式
```

微信开发者工具新建项目，目录指向 `frontend/dist`，AppID 填自己的小程序或测试号；在「详情 → 本地设置」勾选**不校验合法域名**，否则 `localhost` 请求会被拦截。

开发环境的接口地址来自 `frontend/config/dev.ts` 中的 `defineConstants`（默认 `http://localhost:8000/api/v1`），生产环境在 `frontend/config/prod.ts` 中配置，**部署前务必改成自己的域名**。

生产构建：

```bash
npm run build:weapp
```

### 3. 运行后端测试

```bash
cd backend
pytest
```

测试通过 Mock 隔离了大模型与全部第三方 API，运行不消耗额度。

### 4. 容器化部署

```bash
cd backend
docker build -t ai-learn-backend .
docker run -p 80:80 --env-file .env ai-learn-backend
```

镜像默认监听 80（可用 `PORT` 覆盖），健康检查路径为 `/api/v1/health`。所有密钥请通过部署平台的环境变量注入，不要写进仓库。

## ⚙️ 环境变量

后端配置集中在 `backend/app/core/config.py`，从 `.env` 读取。

| 变量 | 必需 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `DEEPSEEK_API_KEY` | 是 | - | 出题与报告的大模型 Key |
| `DEEPSEEK_BASE_URL` | 否 | `https://api.deepseek.com` | 兼容 OpenAI 协议的端点 |
| `DEEPSEEK_MODEL` | 否 | `deepseek-chat` | 模型名 |
| `MYSQL_HOST` / `MYSQL_PORT` / `MYSQL_USER` / `MYSQL_PASSWORD` | 是 | `localhost` / `3306` / `root` / `123456` | 数据库连接 |
| `MYSQL_DATABASE` | 否 | `ai_learn` | 业务库名 |
| `MYSQL_AUTO_INIT` | 否 | `true` | 启动时自动建库建表 |
| `JWT_SECRET` | 生产必改 | `change-me-in-production` | JWT 签名密钥，泄露可伪造登录 |
| `TAVILY_API_KEY` | 否 | 空 | 不填则跳过联网搜索，直接凭模型知识出题 |
| `ENABLE_WEB_SEARCH` | 否 | `true` | 联网检索总开关 |
| `DASHSCOPE_API_KEY` | 否 | 空 | 百炼 Key，RAG 与生图共用 |
| `DASHSCOPE_EMBEDDING_MODEL` | 否 | `text-embedding-v4` | 向量模型 |
| `DASHSCOPE_IMAGE_API_KEY` | 否 | 空 | 生图单独 Key，留空回退到上者 |
| `CHROMA_PERSIST_DIR` | 否 | `./data/chroma` | 向量库持久化目录 |
| `KB_UPLOAD_DIR` | 否 | `./data/uploads` | 上传文件落地目录 |
| `KB_MAX_DOCUMENTS_PER_USER` | 否 | `10` | 每人文档数上限 |
| `KB_MAX_FILE_SIZE_MB` | 否 | `10` | 单文件大小上限 |
| `KB_CHUNK_SIZE` / `KB_CHUNK_OVERLAP` | 否 | `1000` / `150` | 分块参数 |
| `KB_RETRIEVE_TOP_K` | 否 | `4` | 检索返回片段数 |
| `IMAGE_GEN_SIZE` | 否 | `512*512` | 出图尺寸 |
| `IMAGE_GEN_DAILY_LIMIT` | 否 | `20` | 每人每日生图额度 |
| `IMAGE_GEN_MAX_CONCURRENCY` | 否 | `5` | 生图并发上限 |
| `COS_SECRET_ID` / `COS_SECRET_KEY` / `COS_REGION` / `COS_BUCKET` | 否 | 空 | 任一项缺失则跳过图片上传 |
| `COS_UPLOAD_PREFIX` / `COS_DOMAIN` | 否 | `quiz-images/` / 空 | 对象前缀与自定义访问域名 |
| `WECHAT_APP_ID` / `WECHAT_APP_SECRET` | 否 | 空 | 不填则登录接口返回「微信登录未配置」 |
| `APP_HOST` / `APP_PORT` / `APP_DEBUG` | 否 | `0.0.0.0` / `8000` / `true` | 服务监听与调试开关 |
| `LOG_LEVEL` | 否 | `INFO` | 日志级别（structlog） |

## 🔌 API 一览

统一响应结构：`{ "code": 0, "message": "ok", "data": ... }`，`code != 0` 即业务失败；鉴权走 `Authorization: Bearer <token>`。

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/health` | 无 | 健康检查 |
| POST | `/api/v1/quiz/generate` | 可选 | 同步出题（耗时较长，保留兼容） |
| POST | `/api/v1/quiz/generate/async` | 可选 | 创建出题任务，立即返回 `task_id` |
| GET | `/api/v1/quiz/task/{task_id}` | 无 | 轮询任务状态与结果 |
| POST | `/api/v1/report/generate` | 可选 | 生成复盘报告；登录时同时落库并结算经验值 |
| POST | `/api/v1/user/login` | 无 | 微信 `code` 换 JWT |
| GET | `/api/v1/user/profile` | 需登录 | 用户资料 + 统计聚合 |
| PUT | `/api/v1/user/profile` | 需登录 | 修改昵称 / 头像 |
| GET | `/api/v1/user/quizzes` | 需登录 | 闯关历史（分页） |
| GET | `/api/v1/user/quizzes/{quiz_id}` | 需登录 | 单次闯关详情（含答题记录与报告） |
| POST | `/api/v1/knowledge/documents` | 需登录 | 上传知识库文档（multipart，字段名 `file`） |
| GET | `/api/v1/knowledge/documents` | 需登录 | 文档列表 |
| GET | `/api/v1/knowledge/documents/{doc_id}` | 需登录 | 文档处理状态 |
| DELETE | `/api/v1/knowledge/documents/{doc_id}` | 需登录 | 删除文档（同时清理向量与本地文件） |

出题请求体关键字段：`user_input`（1–2000 字）、`question_count`（3–10）、`difficulty`（`easy`/`medium`/`hard`/`mixed`）、`doc_id`（可选，指定知识库文档）、`generate_images`（是否配图）。

## 🗄 数据模型

启动时由 `backend/app/core/db.py` 建表，共 7 张：

| 表 | 作用 | 关键字段 |
| --- | --- | --- |
| `users` | 用户与经验值 | `openid` 唯一、`nickname`、`avatar_url`、`total_xp` |
| `quiz_sessions` | 一次出题的题库快照 | `quiz_id` 唯一、`questions_json`、`user_input` |
| `answer_records` | 一次闯关的答题记录 | `quiz_id` 唯一、`records_json`、`accuracy` |
| `reports` | AI 复盘报告 | `quiz_id` 唯一、`report_json` |
| `quiz_tasks` | 异步出题任务状态机 | `status`(`pending`/`running`/`completed`/`failed`)、`result_json` |
| `kb_documents` | 知识库文档与处理状态 | `status`(`processing`/`ready`/`failed`)、`chunk_count` |
| `image_generation_logs` | 生图额度计数 | `user_id` + `created_at`、`image_url` |

外键关系：`quiz_sessions` / `answer_records` / `reports` / `kb_documents` 关联 `users`（用户删除时按 `SET NULL` 或 `CASCADE` 处理），`answer_records` / `reports` 通过 `quiz_id` 关联 `quiz_sessions`。

## 🧠 关键设计说明

1. **判分放在客户端**：题目连同正确答案一起下发，前端本地比对，所以没有「提交单题答案」接口；只有在生成报告时才把整组答题记录回传后端落库。好处是答题零延迟、交互最顺，代价是答案对客户端可见——教学场景下可以接受。
2. **出题异步化**：`quiz_tasks` 表记录状态，`asyncio.create_task` 后台执行，前端每 8 秒轮询一次，最多 100 次。任务结果整体存 `result_json`，不重复占用会话表。
3. **知识获取双通道**：请求带 `doc_id` 时走 RAG Agent（Chroma 检索工具 + 可选 Tavily，60 秒超时、上下文截断 3000 字符）；不带时走纯联网 ReAct Agent（3 个 Tavily 工具，120 秒超时、截断 5000 字符）。两处的工具描述本身就是 Agent 的行为指令，调整检索策略优先改这里。
4. **配图不阻断主流程**：生图失败、额度不足、未登录都只返回 `image_notice` 提示，题目照常返回。额度按 `image_generation_logs` 当日条数计算。
5. **可选登录**：出题与报告接口用 `get_optional_user`，未登录也能完整体验，但没有历史、不结算经验值、不能生图；知识库与用户资料接口强制登录。
6. **经验值结算**：报告生成成功后统一加 `10 + 正确题数 × 2`，由后端结算，前端只做展示与缓存刷新。

## ⚠️ 已知限制

按「二次开发前最值得知道」排序，均可在后续迭代中处理：

- 页面间通过 URL query 传递整份题库与答题记录 JSON，题量或解析变长后有超长截断风险，建议改为本地存储 + 服务端取数。
- `GET /quiz/task/{task_id}` 未校验任务归属，知道 `task_id` 即可读取结果。
- 后台任务是进程内 `asyncio` 任务，进程重启会丢失；没有重试与任务并发上限。
- LLM 输出用正则提取 JSON 代码块后直接反序列化，解析失败即整单失败，没有重试或修复。
- 出题 / 报告接口没有频率限制，公开部署前需要补限流与成本护栏。
- `sql/init_mysql.sql` 是旧版脚本，缺 3 张表，请用启动自动初始化或 `scripts/init_mysql.py`。
- 报告里的 `accuracy` 由模型给出，前端另有基于答题记录的本地兜底计算，两者可能不一致。
- CORS 当前全开，仅适合本地与内网联调；生产应改为白名单。
- 前端没有单元测试与 lint 脚本，`frontend/config/prod.ts` 的接口地址写死在代码里。
- `LICENSE` 的版权署名与部分历史文档仍沿用旧工程名，需要随项目改名统一替换。

## 📚 工程文档

| 位置 | 内容 |
| --- | --- |
| `docs/` | 需求分析、方案设计、用户系统设计、OpenSpec 使用教程、历史 Bug 清单 |
| `openspec/specs/` | 知识库文档、知识库出题等已固化的能力规格 |
| `openspec/changes/archive/` | 两次真实迭代的提案、设计、任务与规格变更记录 |
| `prototypes/` | 核心流程与扩展功能的 HTML 高保真原型 |

这些文档保留了从需求到实现的完整推演过程，适合在二次开发前快速补齐上下文。

## 📄 License

本项目基于 [MIT License](./LICENSE) 开源。二次分发或商用请保留许可证声明；如需替换版权署名，请同步修改 `LICENSE` 文件。
