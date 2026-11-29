# 前后端调用链

> 每条链路按「页面 → 前端 API → 路由 → 服务 → 存储/外部」写，标出真实函数名与文件，方便对照源码。
> 统一响应结构 `{code, message, data}`：`code=0` 成功，其余为业务错误。

## 错误码速查

| code | HTTP | 含义 | 抛出位置 |
| --- | --- | --- | --- |
| 0 | 200 | 成功 | — |
| 4000 | 400 | 输入命中敏感词 | `quiz_service` |
| 4001 | 400 | 知识库操作失败 | `knowledge_service` |
| 4004 | 200 | 闯关记录不存在 | `routes/user.py:58`（唯一走 200 的业务错误） |
| 4010 | 401 | 未登录 / token 失效 | `core/auth.py` |
| 5001 | 500 | 出题失败 | `quiz_service` |
| 5002 | 500 | 报告失败 | `report_service` |
| 5000 | 500 | 未捕获异常 | `main.py` 兜底 |

## 链路 1：异步出题

```
pages/index/index.tsx  handleGenerate()
  → services/api.ts    generateQuizAsync(userInput, count, docId, generateImages)
  → POST /api/v1/quiz/generate/async    （get_optional_user）
  → routes/quiz.py     quiz_generate_async()
  → services/quiz_service.py  create_quiz_task()
        ① check_content 敏感词
        ② _validate_doc_id  （带 doc_id 时必须登录且文档 ready）
        ③ task_repository.create_task  → quiz_tasks(pending)
        ④ asyncio.create_task(_run_quiz_task)  ← 立刻返回，不等待
  ← {task_id}
```

后台任务 `_run_quiz_task` 内部：

```
① update_task_status(running)
② _fetch_context()
     带 doc_id → rag_service.fetch_rag_context()   → Chroma 检索 + 可选 Tavily，60s
     无 doc_id → search_service.fetch_knowledge_context() → Tavily ReAct，120s
③ llm/quiz_chain.generate_quiz()  → Prompt → DeepSeek → 抠 JSON → Pydantic 校验
④ _maybe_generate_images()（可选，失败只降级）
⑤ 登录态：quiz_repository.save_quiz_session()  → quiz_sessions
⑥ update_task_status(completed, result_json)  或  (failed, error_message)
```

## 链路 2：轮询任务

```
services/api.ts  pollQuizTask(taskId, 8s, 100 次)
  → GET /api/v1/quiz/task/{task_id}     （无鉴权，仅凭 task_id）
  → routes/quiz.py  quiz_task_status()
  → quiz_service.get_quiz_task_status()
  → task_repository.get_task()          → quiz_tasks
  ← {task_id, status, result?, error_message?}
```

前端在 `status=completed && result` 时 resolve，`failed` 时用 `error_message` 抛错，超过 100 次提示超时。

**已知问题**：接口不校验 task_id 归属，知道 id 即可读他人结果。

## 链路 3：生成报告

```
pages/report/index.tsx  fetchReport()
  → api.ts  generateReport({quiz_id, topic, questions, answer_records})
  → POST /api/v1/report/generate       （get_optional_user）
  → routes/report.py  report_generate()
  → report_service.handle_report_generate()
        ① scoring_service.compute_score_summary()   本地算正确率
        ② llm/report_chain.generate_report()        温度 0.5，结构化输出
        ③ 登录态才落库：
             quiz_repository.save_answer_record()   → answer_records
             quiz_repository.save_report()          → reports
             user_repository.add_user_xp(10 + 正确数×2) → users.total_xp
  ← {accuracy, mastered_points, weak_points, three_line_summary, advice, share_quote}
```

**注意**：三步写库没有事务；同一个 `quiz_id` 重复提交会撞 `answer_records` 唯一键，异常被吞掉，经验值不会增加。

## 链路 4：上传知识库文档

```
pages/knowledge/index.tsx  handleUpload()
  → Taro.chooseMessageFile 选文件（含扩展名/大小前端预校验）
  → api.ts  uploadKnowledgeDocument(filePath, fileName)   ← 用 Taro.uploadFile，multipart
  → POST /api/v1/knowledge/documents    （get_current_user，必须登录）
  → routes/knowledge.py  upload_document()   （await file.read() 全量读入内存）
  → knowledge_service.handle_upload()
        ① 扩展名校验（pdf/docx/md/txt）
        ② 大小校验（默认 10MB）
        ③ 数量校验（每人默认 10 篇）
        ④ 落盘 data/uploads/{doc_id}.{ext}
        ⑤ knowledge_repository.create_document(status=processing)
        ⑥ asyncio.create_task(_process_document)
  ← {doc_id, file_name, status: "processing"}
```

后台 `_process_document`：

```
document_loader_service.load_and_split()      1000/150 分块
vector_store_service.add_document_chunks()    每块带 doc_id/user_id → Chroma
→ update_document_status(ready, chunk_count)  失败则 failed + error_message
```

前端随后每 3 秒 `GET /knowledge/documents/{doc_id}` 轮询状态。

## 链路 5：登录

```
app.ts  useEffect
  → Taro.login() 拿 code
  → api.ts loginByCode(code)
  → POST /api/v1/user/login            （唯一免鉴权接口）
  → routes/user.py login()
  → user_service.handle_login()
        ① wx_code_to_openid(code)      httpx → jscode2session（10s 超时）
        ② find_user_by_openid(openid)  没有则 create_user
        ③ core/auth.create_token(user_id, openid)   HS256，30 天
  ← {token, user}
前端 setToken / setCachedUser，并 resolveLogin() 放行页面请求。
```

失败分支：未配置 AppID/Secret → 4010「微信登录未配置」；微信返回 40029/40163/45011 → 4010「微信登录失败，请重试」。

## 链路 6：历史与详情

```
pages/profile/index.tsx（或首页卡片）
  → api.ts getQuizHistory(page, pageSize)
  → GET /api/v1/user/quizzes?page=&page_size=      （get_current_user）
  → history_service.get_quiz_history()
  → quiz_repository.get_user_quiz_list()           LEFT JOIN answer_records
  ← {items, total, page, page_size}

点进某条 → api.ts getQuizDetail(quizId)
  → GET /api/v1/user/quizzes/{quiz_id}             （get_current_user）
  → history_service.get_quiz_detail()
  → quiz_repository.get_quiz_detail()              三查：会话 / 答题记录 / 报告
  ← {quiz_id, title, questions, answer_records?, report?, created_at}
```

## 鉴权在链路中的作用

| 接口 | 依赖 | 未登录时 |
| --- | --- | --- |
| `/quiz/generate*`、`/report/generate` | `get_optional_user` | 正常执行，但不落库、不加 XP、不生图 |
| `/knowledge/*`、`/user/profile`、`/user/quizzes` | `get_current_user` | 401 + `code=4010` |
| `/user/login` | 无 | — |

前端 `api.ts` 收到 `code=4010` 会清掉本地 token 并抛错，页面提示「登录已过期」。
