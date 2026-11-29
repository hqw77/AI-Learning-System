# 核心业务流程

> 文档里的每个流程都能在源码里找到对应实现，括号内是入口位置。

## 流程 1：游客一键出题（未登录）

```
① 首页输入主题 → 点「开始生成题目」
② 前端校验非空 → POST /quiz/generate/async（不带 token）
③ 后端：敏感词校验 → 建 quiz_tasks(pending) → 返回 task_id
④ 后台：running → 取参考资料 → DeepSeek 出题 → 校验 JSON
⑤ 因为 user_id 为空：不落 quiz_sessions、不配图
⑥ completed，result_json 存整包题目
⑦ 前端每 8 秒轮询，拿到题目跳到答题页
```

**结果**：能完整玩一局，但**没有历史记录、不加经验值、没有配图**。

## 流程 2：登录用户的完整闭环

```
启动 → wx.login → POST /user/login → jscode2session → 查/建用户 → 返回 JWT
  ↓
出题（同流程 1，但带 token）→ 落 quiz_sessions（user_id 有值）
  ↓
答题（纯前端判分）→ 生成 answer_records 数组
  ↓
报告 → POST /report/generate（带 token）
     → 生成报告 → 写 answer_records + reports → users.total_xp += 10 + 正确数×2
  ↓
「我的」页 → GET /user/profile + GET /user/quizzes → 看到统计与历史
```

**状态表**：`users.total_xp`、`quiz_sessions`、`answer_records`、`reports` 四张表在这一条链路上被写入。

## 流程 3：知识库出题（RAG）

```
① 知识库页上传文档（需登录）
② 后端三道校验 → 落盘 → kb_documents(processing) → 后台解析
③ 前端每 3 秒轮询文档状态，直到 ready / failed
④ ready 后点「开始闯关」→ 带 doc_id 调 /quiz/generate/async
⑤ 后端校验文档归属与状态 → RAG Agent 检索本文档片段 → 出题
⑥ 之后的答题、报告与流程 2 相同
```

**关键差异**：第 ⑤ 步走的是 RAG 通道（`rag_service`），不是联网检索；检索范围被 `filter={"doc_id": ...}` 限制在这一篇文档。

## 流程 4：AI 配图（可选）

```
出题请求带 generate_images=true
  → 查当日已用额度（image_generation_logs）
  → 剩余额度内，为前 N 题并发生图（信号量 5）
  → 每题：调百炼生成 → 下载临时 URL → 上传 COS → 得到永久 URL
  → 图片 URL 回填到题目，同时写额度流水
```

**失败策略**：任何一步失败或额度不足，只影响"这题没图"，出题结果照常返回，前端用 toast 提示 `image_notice`。

## 流程 5：历史回看

```
我的页 → GET /user/quizzes（分页）→ 列表项含 quiz_id / 标题 / 正确率 / 题数
点击某条 → 报告页（只带 quizId）→ GET /user/quizzes/{quiz_id}
        → 返回题库 + 答题记录 + 报告 → 页面直接渲染，不再调 AI
```

**注意**：历史进入不重新生成报告，用的是当时落库的结果；若当时报告生成失败，这里就没有报告。

## 业务规则汇总

| 规则 | 值 | 位置 |
| --- | --- | --- |
| 题目数量 | 3~10 | `models/quiz.py` `question_count` |
| 难度 | easy / medium / hard / mixed | 同上 |
| 题型比例 | 单选:多选:判断 ≈ 3:1:1 | `prompts/quiz_prompt.py`（仅 Prompt 约束，未做程序校验） |
| 知识库格式 | pdf / docx / md / txt | `knowledge_service.SUPPORTED_EXTENSIONS` |
| 单文件大小 | 10MB | `kb_max_file_size_mb` |
| 每人文档数 | 10 篇 | `kb_max_documents_per_user` |
| 分块 | 1000 字 / 重叠 150 | `kb_chunk_size` / `kb_chunk_overlap` |
| 检索条数 | top_k = 4 | `kb_retrieve_top_k` |
| 生图额度 | 20 张/人/天，并发 5 | `image_gen_daily_limit` / `image_gen_max_concurrency` |
| 经验值 | 完成 +10，每答对 +2 | `report_service.handle_report_generate` |
| 正确率 | 答对数 / 总题数，四舍五入取整 | `scoring_service.compute_score_summary` |
| 报告 / 出题超时 | 报告 1s 级、出题 5~30s | 前端轮询 8s×100 |

## 失败分支与用户可见结果

| 失败点 | 用户看到 | 数据状态 |
| --- | --- | --- |
| 输入含敏感词 | toast「输入内容包含不当内容」 | 无记录 |
| 出题失败（模型异常/JSON 不合法） | toast「题库生成失败：…」 | `quiz_tasks.failed` |
| 轮询超时 | toast「生成超时，请稍后重试」 | 任务可能仍在后台跑 |
| 文档解析失败 | 列表显示「解析失败 + 原因」 | `kb_documents.failed` |
| 报告生成失败 | 页面用本地正确率兜底，报告区为空 | 无 `reports` 记录 |
| 未登录访问知识库 | 401，「登录已过期」 | — |

## 状态流转

```
quiz_tasks:      pending → running → completed
                                   ↘ failed
kb_documents:    processing → ready
                            ↘ failed
answer_records/reports: 一次性写入（无状态）
```

两张状态表都**没有"重试"入口**：失败只能重新发起，旧记录留在表里。
