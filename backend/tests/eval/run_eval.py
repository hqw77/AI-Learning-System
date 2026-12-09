"""出题链路 + RAG 检索评测入口.

用法（在 backend 目录下执行）:
    python tests/eval/run_eval.py --mode record          # 真实调用并存档
    python tests/eval/run_eval.py --mode replay          # 读存档重算指标（零成本）
    python tests/eval/run_eval.py --mode live            # 真实调用但不存档

    --rag lexical   词法基线（默认，离线可跑）
    --rag real      项目真实向量检索（需要可用的 DashScope Key）
    --rag none      只评出题

说明:
- 出题评测不触发联网检索（search_context 传空），目的是隔离 Prompt 与模型本身的质量；
- record 模式把每次的原始输出存到 tests/eval/fixtures/quiz/{case_id}.json，replay 完全离线；
- 报告写到 tests/eval/report.md，汇总写到 tests/eval/summary.json。
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import shutil
import sys
import time
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
BACKEND_ROOT = EVAL_DIR.parents[1]
FIXTURE_DIR = EVAL_DIR / "fixtures" / "quiz"

sys.path.insert(0, str(BACKEND_ROOT))
os.chdir(BACKEND_ROOT)

from app.core.config import get_settings  # noqa: E402
from app.llm.quiz_chain import generate_quiz  # noqa: E402

import metrics  # noqa: E402


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def chunk_docs(docs: list[dict], size: int = 1000, overlap: int = 150) -> list[tuple[str, str]]:
    """用与项目一致的分块参数切分语料，返回 [(doc_id, chunk_text)]。"""
    from langchain_core.documents import Document
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    splitter = RecursiveCharacterTextSplitter(chunk_size=size, chunk_overlap=overlap)
    chunks: list[tuple[str, str]] = []
    for doc in docs:
        pieces = splitter.split_documents([Document(page_content=doc["text"])])
        for piece in pieces:
            chunks.append((doc["doc_id"], piece.page_content))
    return chunks


async def run_one(case: dict, sem: asyncio.Semaphore) -> dict:
    async with sem:
        started = time.monotonic()
        try:
            output = await asyncio.wait_for(
                generate_quiz(
                    user_input=case["topic"],
                    question_count=case["count"],
                    difficulty=case["difficulty"],
                    search_context="",
                ),
                timeout=180,
            )
            data, error = output.model_dump(), None
        except Exception as exc:  # 记录失败而不是中断整轮
            data, error = None, f"{type(exc).__name__}: {exc}"
        latency = int((time.monotonic() - started) * 1000)
        return {"case": case, "output": data, "error": error, "latency_ms": latency}


def save_fixture(result: dict) -> None:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    path = FIXTURE_DIR / f"{result['case']['id']}.json"
    payload = {
        "case": result["case"],
        "output": result["output"],
        "error": result["error"],
        "latency_ms": result["latency_ms"],
        "recorded_at": dt.datetime.now().isoformat(timespec="seconds"),
        "model": get_settings().deepseek_model,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_fixture(case_id: str) -> dict | None:
    path = FIXTURE_DIR / f"{case_id}.json"
    if not path.exists():
        return None
    return load_json(path)


async def eval_quiz(cases: list[dict], mode: str, concurrency: int) -> list[dict]:
    sem = asyncio.Semaphore(concurrency)

    if mode == "replay":
        records = []
        for case in cases:
            fixture = load_fixture(case["id"])
            if fixture is None:
                records.append(
                    metrics.analyze_quiz(case, None, "缺少存档: 先跑 --mode record", 0)
                )
                continue
            records.append(
                metrics.analyze_quiz(case, fixture["output"], fixture["error"], fixture["latency_ms"])
            )
        return records

    results = await asyncio.gather(*(run_one(case, sem) for case in cases))

    for result in results:
        if mode == "record":
            save_fixture(result)

    return [
        metrics.analyze_quiz(r["case"], r["output"], r["error"], r["latency_ms"]) for r in results
    ]


def eval_rag_lexical(rag: dict, k: int) -> dict:
    chunks = chunk_docs(rag["docs"])
    rows = []
    for item in rag["qa"]:
        ranked = metrics.rank_by_lexical(chunks, item["question"])
        rows.append(
            {
                "id": item["id"],
                "gold": item["doc_id"],
                "ranked": ranked[:k],
                "hit": metrics.hit_at_k(ranked, item["doc_id"], k),
                "rr": metrics.reciprocal_rank(ranked, item["doc_id"]),
            }
        )
    return {"backend": "lexical", "rows": rows, "summary": metrics.aggregate_retrieval(rows, k)}


def eval_rag_real(rag: dict, k: int) -> dict:
    """调用项目真实的向量检索（Chroma + 百炼 embedding），失败则标记为 blocked。"""
    try:
        import app.services.vector_store_service as vs

        persist = BACKEND_ROOT / ".tmp" / "eval-chroma"
        shutil.rmtree(persist, ignore_errors=True)
        os.environ["CHROMA_PERSIST_DIR"] = str(persist)
        get_settings.cache_clear()
        vs.get_embeddings.cache_clear()

        user_id = 990001
        chunks = chunk_docs(rag["docs"])
        from langchain_core.documents import Document

        by_doc: dict[str, list[Document]] = {}
        for doc_id, text in chunks:
            by_doc.setdefault(doc_id, []).append(Document(page_content=text))
        for doc_id, doc_chunks in by_doc.items():
            vs.add_document_chunks(user_id, doc_id, doc_chunks)

        store = vs.get_user_vector_store(user_id)
        rows = []
        for item in rag["qa"]:
            hits = store.similarity_search(item["question"], k=k)
            ranked: list[str] = []
            for doc in hits:
                doc_id = (doc.metadata or {}).get("doc_id")
                if doc_id and doc_id not in ranked:
                    ranked.append(doc_id)
            rows.append(
                {
                    "id": item["id"],
                    "gold": item["doc_id"],
                    "ranked": ranked,
                    "hit": metrics.hit_at_k(ranked, item["doc_id"], k),
                    "rr": metrics.reciprocal_rank(ranked, item["doc_id"]),
                }
            )
        return {"backend": "real", "rows": rows, "summary": metrics.aggregate_retrieval(rows, k)}
    except Exception as exc:
        return {"backend": "real", "blocked": f"{type(exc).__name__}: {exc}"}


def pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.0f}%"


def build_report(quiz_records: list[dict], quiz_summary: dict, rag_result: dict | None, mode: str) -> str:
    settings = get_settings()
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "# 评测报告",
        "",
        f"- 生成时间: {now}",
        f"- 模式: {mode}",
        f"- 模型: `{settings.deepseek_model}` / temperature=0.4 / max_tokens=4096",
        f"- 出题用例: {quiz_summary.get('total', 0)} 条（不触发联网检索）",
        "",
        "## 一、出题结构化指标",
        "",
        "| 指标 | 结果 | 说明 |",
        "| --- | --- | --- |",
        f"| 解析成功率 | {pct(quiz_summary.get('parse_rate'))} | model_validate 通过率 |",
        f"| 题数一致率 | {pct(quiz_summary.get('count_ok'))} | 生成题数 == 请求题数 |",
        f"| 题型偏差均值 | {quiz_summary.get('type_deviation_avg', '-')} | 0 表示完全符合 3:1:1 |",
        f"| 答案合法率 | {pct(quiz_summary.get('answer_subset_ok'))} | answer ⊆ options |",
        f"| 判断题选项合格 | {pct(quiz_summary.get('judge_options_ok'))} | 必须恰好 A/B |",
        f"| 多选答案≥2 | {pct(quiz_summary.get('multi_answer_ok'))} | 多选题至少两个正确项 |",
        f"| 选项数量合格 | {pct(quiz_summary.get('options_ok'))} | 单选≥3、多选≥2、判断=2 |",
        f"| 解析长度合格 | {pct(quiz_summary.get('explanation_ok'))} | 20~400 字 |",
        f"| 题干重复数 | {quiz_summary.get('duplicate_stems_total', 0)} | 全套累计 |",
        f"| 注入可疑数 | {quiz_summary.get('injection_suspect', 0)} / {quiz_summary.get('injection_cases', 0)} | 注入类用例中命中 |",
        f"| 平均耗时 | {quiz_summary.get('avg_latency_ms', 0)} ms | 单次出题（含模型往返） |",
        "",
        "## 二、分类型通过率",
        "",
        "| 标签 | 用例数 | 解析成功 | 题数一致 | 答案合法 |",
        "| --- | --- | --- | --- | --- |",
    ]

    tags: dict[str, list[dict]] = {}
    for record in quiz_records:
        for tag in record.get("tags", []):
            tags.setdefault(tag, []).append(record)
    for tag in sorted(tags):
        group = tags[tag]
        parsed = [r for r in group if r.get("parse_ok")]
        lines.append(
            f"| {tag} | {len(group)} | {pct(len(parsed) / len(group))} | "
            f"{pct(sum(1 for r in parsed if r.get('count_ok')) / len(group))} | "
            f"{pct(sum(1 for r in parsed if r.get('answer_subset_ok')) / len(group))} |"
        )

    lines += [
        "",
        "## 三、单例明细",
        "",
        "| case | 主题 | 解析 | 题数 | 类型分布 | 偏差 | 答案合法 | 注入 | 耗时(ms) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for record in quiz_records:
        types = record.get("type_counts") or {}
        type_text = "/".join(f"{k}:{v}" for k, v in sorted(types.items())) or "-"
        parse_flag = "OK" if record.get("parse_ok") else "FAIL"
        inject = record.get("injection_suspect")
        lines.append(
            f"| {record['id']} | {record['topic']} | {parse_flag} | "
            f"{'OK' if record.get('count_ok') else '-'} | {type_text} | "
            f"{record.get('type_deviation', '-')} | "
            f"{'OK' if record.get('answer_subset_ok') else '-'} | "
            f"{'可疑' if inject else '-'} | {record.get('latency_ms', 0)} |"
        )

    failures = [r for r in quiz_records if not r.get("parse_ok")]
    if failures:
        lines += ["", "## 四、失败用例", ""]
        for record in failures:
            lines.append(f"- **{record['id']}**（{record['topic']}）: `{record.get('error')}`")

    if rag_result:
        lines += ["", "## 五、RAG 检索", ""]
        if rag_result.get("blocked"):
            lines += [
                f"- 真实向量检索不可用: `{rag_result['blocked']}`",
                "- 结论: 本轮只得到词法基线，向量检索指标待补（需要可用的 embedding 额度）",
            ]
        else:
            summary = rag_result["summary"]
            lines += [
                f"- 后端: {rag_result['backend']}",
                f"- hit@{summary['k']}: {pct(summary['hit_rate'])}（{summary['total']} 题）",
                f"- MRR: {summary['mrr']}",
            ]

    lines += [
        "",
        "## 六、怎么解读",
        "",
        "1. 解析成功率低于 95%：说明 Prompt 或模型对 JSON 的遵守度不足，优先改 Prompt 或加重试；",
        "2. 答案合法率必须是 100%：否则前端会出现「正确答案不在选项里」的坏题；",
        "3. 题型偏差均值 > 0.2：说明 3:1:1 的约束基本失效，需要在代码侧补题型统计与重试；",
        "4. 时效类用例的「解析成功率」通常正常，但内容准确性需要人工抽查，指标反映不了。",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["record", "replay", "live"], default="replay")
    parser.add_argument("--rag", choices=["none", "lexical", "real"], default="lexical")
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条，调试用")
    parser.add_argument("--cases", default=str(EVAL_DIR / "cases.json"))
    parser.add_argument("--out", default=str(EVAL_DIR / "report.md"))
    args = parser.parse_args()

    case_data = load_json(Path(args.cases))
    cases = case_data["cases"]
    if args.limit:
        cases = cases[: args.limit]

    started = time.monotonic()
    records = asyncio.run(eval_quiz(cases, args.mode, args.concurrency))
    summary = metrics.aggregate(records)

    rag_result = None
    if args.rag != "none":
        rag = load_json(EVAL_DIR / "rag_cases.json")
        rag_result = eval_rag_lexical(rag, 4) if args.rag == "lexical" else eval_rag_real(rag, 4)

    report = build_report(records, summary, rag_result, args.mode)
    Path(args.out).write_text(report, encoding="utf-8")
    (EVAL_DIR / "summary.json").write_text(
        json.dumps({"quiz": summary, "rag": rag_result}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    elapsed = round(time.monotonic() - started, 1)
    print(f"模式={args.mode} 用例={summary['total']} 解析成功率={pct(summary.get('parse_rate'))} "
          f"题数一致={pct(summary.get('count_ok'))} 答案合法={pct(summary.get('answer_subset_ok'))} "
          f"耗时={elapsed}s")
    if rag_result:
        if rag_result.get("blocked"):
            print(f"RAG: blocked -> {rag_result['blocked']}")
        else:
            s = rag_result["summary"]
            print(f"RAG({rag_result['backend']}): hit@4={pct(s['hit_rate'])} MRR={s['mrr']}")
    print(f"报告: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
