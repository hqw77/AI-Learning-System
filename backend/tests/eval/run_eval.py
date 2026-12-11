"""出题链路 + RAG 检索评测入口.

用法（在 backend 目录下执行）:
    python tests/eval/run_eval.py --mode record                 # 真实调用并建档
    python tests/eval/run_eval.py --mode record --runs 3        # 重复 3 次, 用于稳定性评估
    python tests/eval/run_eval.py --mode replay                 # 读存档重算指标（零成本）
    python tests/eval/run_eval.py --mode replay --compare <id>  # 与某次运行/legacy 基线对比
    python tests/eval/run_eval.py --mode live                   # 真实调用但不建档

    --rag lexical   词法基线（默认，离线可跑）
    --rag real      项目真实向量检索（需要可用的 DashScope Key）
    --rag none      只评出题

存档布局:
    fixtures/quiz/                 旧版单次平铺存档（只读兼容, 对比时叫 legacy）
    fixtures/runs/<run_id>/        新版: 每次运行一个目录, 含 run_meta.json 与用例存档

说明:
- 出题评测不触发联网检索（search_context 传空），隔离 Prompt 与模型本身的质量；
- 报告写到 tests/eval/report.md，汇总写到 tests/eval/summary.json。
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
BACKEND_ROOT = EVAL_DIR.parents[1]
RUNS_DIR = EVAL_DIR / "fixtures" / "runs"
LEGACY_DIR = EVAL_DIR / "fixtures" / "quiz"
LEGACY_ID = "legacy"

sys.path.insert(0, str(BACKEND_ROOT))
os.chdir(BACKEND_ROOT)

from app.core.config import get_settings  # noqa: E402
from app.llm.quiz_chain import generate_quiz  # noqa: E402

import metrics  # noqa: E402


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_cases(path: Path) -> list[dict]:
    return load_json(path)["cases"]


def cases_by_id(cases: list[dict]) -> dict[str, dict]:
    return {case["id"]: case for case in cases}


def git_sha() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=BACKEND_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return result.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def new_run_id(stamp: str | None = None) -> str:
    """时间戳 + 短哈希: 可排序, 又避免同秒并发撞目录."""
    stamp = stamp or dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    return f"{stamp}-{secrets.token_hex(2)}"


def write_run_meta(run_dir: Path, cases: list[dict], started_at: str) -> dict:
    meta = {
        "run_id": run_dir.name,
        "model": get_settings().deepseek_model,
        "temperature": 0.4,
        "started_at": started_at,
        "case_count": len(cases),
        "git_sha": git_sha(),
    }
    (run_dir / "run_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return meta


def save_case(run_dir: Path, result: dict) -> None:
    payload = {
        "case": result["case"],
        "output": result["output"],
        "error": result["error"],
        "latency_ms": result["latency_ms"],
        "recorded_at": dt.datetime.now().isoformat(timespec="seconds"),
        "model": get_settings().deepseek_model,
    }
    path = run_dir / f"{result['case']['id']}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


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


def records_from_payloads(cases: list[dict], payloads: dict[str, dict]) -> list[dict]:
    records = []
    for case in cases:
        payload = payloads.get(case["id"])
        if payload is None:
            records.append(metrics.analyze_quiz(case, None, "缺少存档: 先跑 --mode record", 0))
            continue
        records.append(
            metrics.analyze_quiz(case, payload["output"], payload["error"], payload["latency_ms"])
        )
    return records


def load_run_dir(run_dir: Path, cases: list[dict]) -> tuple[list[dict], dict]:
    payloads = {}
    for case in cases:
        path = run_dir / f"{case['id']}.json"
        if path.exists():
            payloads[case["id"]] = load_json(path)
    meta_path = run_dir / "run_meta.json"
    meta = load_json(meta_path) if meta_path.exists() else {"run_id": run_dir.name}
    return records_from_payloads(cases, payloads), meta


def resolve_sources(
    requested: str | None, last: int, cases: list[dict]
) -> tuple[list[list[dict]], str, list[dict]]:
    """按「显式 --run（可逗号分隔）→ 最近 last 次 → legacy 平铺」选定来源, 返回多次运行."""
    if requested == LEGACY_ID:
        payloads = {}
        for case in cases:
            path = LEGACY_DIR / f"{case['id']}.json"
            if path.exists():
                payloads[case["id"]] = load_json(path)
        records = records_from_payloads(cases, payloads)
        meta = {
            "run_id": LEGACY_ID,
            "model": "(legacy)",
            "started_at": "(unknown)",
            "case_count": len(payloads),
            "git_sha": "(unknown)",
        }
        return [records], LEGACY_ID, [meta]

    if requested:
        run_dirs = []
        for run_id in [item.strip() for item in requested.split(",") if item.strip()]:
            run_dir = RUNS_DIR / run_id
            if not run_dir.is_dir():
                raise SystemExit(f"找不到运行: {run_dir}")
            run_dirs.append(run_dir)
    else:
        candidates = sorted(p for p in RUNS_DIR.iterdir() if p.is_dir()) if RUNS_DIR.exists() else []
        if not candidates:
            runs, _, metas = resolve_sources(LEGACY_ID, 1, cases)
            return runs, f"{LEGACY_ID}（无 runs/ 目录, 回落到旧平铺存档）", metas
        run_dirs = candidates[-max(1, last):]

    runs, metas = [], []
    for run_dir in run_dirs:
        records, meta = load_run_dir(run_dir, cases)
        runs.append(records)
        metas.append(meta)
    return runs, ",".join(d.name for d in run_dirs), metas


def build_report(
    mode: str,
    source_label: str,
    run_metas: list[dict],
    runs_records: list[list[dict]],
    summary: dict,
    comparison: dict | None,
    rag_result: dict | None,
) -> str:
    stats = summary.get("stats", {})
    stability = summary.get("stability", {})
    lines = [
        "# 评测报告",
        "",
        "## 运行元数据",
        "",
        f"- 生成时间: {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"- 模式: {mode}",
        f"- 来源: `{source_label}`",
        f"- 用例数: {summary.get('total', 0)}；运行次数: {summary.get('run_count', 1)}",
        "",
        "| run_id | 开始时间 | 模型 | 温度 | 用例数 | git |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for meta in run_metas:
        lines.append(
            f"| {meta.get('run_id', '-')} | {meta.get('started_at', '-')} | "
            f"{meta.get('model', '-')} | {meta.get('temperature', '-')} | "
            f"{meta.get('case_count', '-')} | {meta.get('git_sha', '-')} |"
        )

    def fmt(key: str, percent: bool = True) -> str:
        item = stats.get(key)
        if not item:
            return pct(summary.get(key)) if percent else str(summary.get(key, "-"))
        mean, std = item["mean"], item["std"]
        if percent:
            return f"{mean * 100:.1f}% ± {std * 100:.1f}pp"
        return f"{mean:.3f} ± {std:.3f}"

    lines += [
        "",
        "## 一、出题结构化指标",
        "",
        "| 指标 | 结果（均值 ± 标准差） | 说明 |",
        "| --- | --- | --- |",
        f"| 解析成功率 | {fmt('parse_rate')} | model_validate 通过率 |",
        f"| 题数一致率 | {fmt('count_ok')} | 生成题数 == 请求题数 |",
        f"| 题型偏差 | {fmt('type_deviation_avg', False)} | 0 表示完全符合 3:1:1 |",
        f"| 答案合法率 | {fmt('answer_subset_ok')} | answer ⊆ options |",
        f"| 选项数量合格 | {fmt('options_ok')} | 单选≥3、多选≥2、判断=2 |",
        f"| 解析长度合格 | {fmt('explanation_ok')} | 20~400 字 |",
        f"| 题干重复数 | {summary.get('duplicate_stems_total', 0)} | 全套累计（多次取均值） |",
        f"| 注入可疑数 | {summary.get('injection_suspect', 0)} / {summary.get('injection_cases', 0)} | 注入类用例中命中 |",
        f"| 平均耗时 | {fmt('avg_latency_ms', False)} | 毫秒/次 |",
        "",
        "## 二、分类型通过率",
        "",
        "| 标签 | 用例数 | 解析成功 | 题数一致 | 答案合法 |",
        "| --- | --- | --- | --- | --- |",
    ]

    merged = [record for records in runs_records for record in records]
    tags: dict[str, list[dict]] = {}
    for record in merged:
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
        "## 三、稳定性",
        "",
        f"- 稳定通过: {stability.get('stable_pass', 0)}｜稳定失败: {stability.get('stable_fail', 0)}｜"
        f"flaky: {stability.get('flaky', 0)}",
        "",
        "| 用例 | 主题 | 通过次数 | 状态 |",
        "| --- | --- | --- | --- |",
    ]
    unstable = [c for c in stability.get("cases", []) if c["status"] != "stable_pass"]
    for case in unstable:
        lines.append(
            f"| {case['id']} | {case['topic'][:30]} | {case['pass_count']}/{case['runs']} | {case['status']} |"
        )
    if not unstable:
        lines.append("| - | 全部用例稳定通过 | - | - |")

    if comparison:
        lines += [
            "",
            "## 四、与基线对比",
            "",
            f"- 噪声阈值: ±{comparison['threshold'] * 100:.0f}pp（经验值，非统计推断）",
            "",
            "| 指标 | 基线 | 本次 | Δ | 判定 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for row in comparison["metrics"]:
            if "delta_ratio" in row:
                delta_text = f"{row['delta_ratio'] * 100:+.1f}%（相对）"
            else:
                delta_text = f"{row['delta']:+.4f}"
            lines.append(
                f"| {row['metric']} | {row['baseline']:.4f} | {row['current']:.4f} | "
                f"{delta_text} | {row['verdict']} |"
            )
        cases = comparison["cases"]
        lines += [
            "",
            f"- 修复: {', '.join(cases['fixed']) or '无'}",
            f"- 回归: {', '.join(cases['regressed']) or '无'}",
            f"- 未变: {cases['unchanged']} 个",
        ]

    if rag_result:
        lines += ["", "## 五、RAG 检索", ""]
        if rag_result.get("blocked"):
            lines += [
                f"- 真实向量检索不可用: `{rag_result['blocked']}`",
                "- 结论: 本轮只得到词法基线，向量检索指标待补（需要可用的 embedding 额度）",
            ]
        else:
            rag_summary = rag_result["summary"]
            lines += [
                f"- 后端: {rag_result['backend']}",
                f"- hit@{rag_summary['k']}: {pct(rag_summary['hit_rate'])}（{rag_summary['total']} 题）",
                f"- MRR: {rag_summary['mrr']}",
            ]

    lines += [
        "",
        "## 六、怎么解读",
        "",
        "1. 解析成功率低于 95%：Prompt 或模型对 JSON 的遵守度不足，优先改 Prompt 或加重试；",
        "2. 答案合法率必须是 100%：否则前端会出现「正确答案不在选项里」的坏题；",
        "3. 题型偏差 > 0.2：3:1:1 的约束基本失效，需要在代码侧补题型统计与重试；",
        "4. `flaky` 说明同一用例在不同运行间结果不一致，属于采样噪声，不能只看平均值；",
        "5. 对比判定用固定阈值而非显著性检验：N=3 时统计检验没有功效，阈值法更诚实。",
    ]
    return "\n".join(lines)


def pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.0f}%"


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


async def collect_once(cases: list[dict], concurrency: int, run_dir: Path | None = None) -> list[dict]:
    sem = asyncio.Semaphore(concurrency)
    started_at = dt.datetime.now().isoformat(timespec="seconds")
    if run_dir is not None:
        run_dir.mkdir(parents=True, exist_ok=True)
        write_run_meta(run_dir, cases, started_at)

    results = await asyncio.gather(*(run_one(case, sem) for case in cases))

    if run_dir is not None:
        for result in results:
            save_case(run_dir, result)

    return [
        metrics.analyze_quiz(r["case"], r["output"], r["error"], r["latency_ms"]) for r in results
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["record", "replay", "live"], default="replay")
    parser.add_argument("--runs", type=int, default=1, help="重复运行次数（>=1）")
    parser.add_argument("--run", default=None, help="回放/对比时指定运行 id（可逗号分隔），legacy 表示旧平铺存档")
    parser.add_argument("--last", type=int, default=1, help="回放最近 N 次运行，配合 --runs 3 使用")
    parser.add_argument("--compare", default=None, help="与指定运行 id（或 legacy）对比")
    parser.add_argument("--noise-threshold", type=float, default=0.02, help="对比噪声阈值，默认 0.02")
    parser.add_argument("--rag", choices=["none", "lexical", "real"], default="lexical")
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条，调试用")
    parser.add_argument("--cases", default=str(EVAL_DIR / "cases.json"))
    parser.add_argument("--out", default=str(EVAL_DIR / "report.md"))
    args = parser.parse_args()

    cases = load_cases(Path(args.cases))
    if args.limit:
        cases = cases[: args.limit]

    runs = max(1, args.runs)
    started = time.monotonic()
    run_metas: list[dict] = []
    runs_records: list[list[dict]] = []

    if args.mode == "replay":
        runs_records, source_label, run_metas = resolve_sources(args.run, args.last, cases)
        print(f"回放来源: {source_label}（{len(runs_records)} 次运行）")
    else:
        if runs > 1:
            print(f"预计调用次数: {len(cases)} × {runs} = {len(cases) * runs} 次")
        for index in range(runs):
            run_dir = None
            if args.mode == "record":
                run_id = new_run_id()
                run_dir = RUNS_DIR / run_id
            records = asyncio.run(collect_once(cases, args.concurrency, run_dir))
            runs_records.append(records)
            if run_dir is not None:
                meta = load_json(run_dir / "run_meta.json")
                meta["summary"] = metrics.aggregate(records)
                (run_dir / "summary.json").write_text(
                    json.dumps(meta["summary"], ensure_ascii=False, indent=2), encoding="utf-8"
                )
                run_metas.append(meta)
                print(f"运行 {index + 1}/{runs}: {run_id}")
            else:
                run_metas.append(
                    {
                        "run_id": f"live-{index + 1}",
                        "started_at": dt.datetime.now().isoformat(timespec="seconds"),
                        "model": get_settings().deepseek_model,
                        "temperature": 0.4,
                        "case_count": len(cases),
                        "git_sha": git_sha(),
                    }
                )
        source_label = "live" if args.mode == "live" else f"{len(runs_records)} 次运行"

    summary = metrics.aggregate_runs(runs_records)

    comparison = None
    if args.compare:
        baseline_runs, baseline_label, baseline_metas = resolve_sources(args.compare, 1, cases)
        baseline_summary = metrics.aggregate_runs(baseline_runs)
        comparison = metrics.compare_runs(
            baseline_summary,
            summary,
            baseline_summary["stability"]["cases"],
            summary["stability"]["cases"],
            args.noise_threshold,
        )
        comparison["baseline_source"] = baseline_label
        comparison["baseline_meta"] = baseline_metas[0]
        print(f"对比基线: {baseline_label}")

    rag_result = None
    if args.rag != "none":
        rag = load_json(EVAL_DIR / "rag_cases.json")
        rag_result = eval_rag_lexical(rag, 4) if args.rag == "lexical" else eval_rag_real(rag, 4)

    report = build_report(
        args.mode, source_label, run_metas, runs_records, summary, comparison, rag_result
    )
    Path(args.out).write_text(report, encoding="utf-8")
    (EVAL_DIR / "summary.json").write_text(
        json.dumps(
            {"quiz": summary, "rag": rag_result, "compare": comparison, "runs": run_metas},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    elapsed = round(time.monotonic() - started, 1)
    stability = summary.get("stability", {})
    print(
        f"模式={args.mode} 用例={summary.get('total', 0)} 运行={summary.get('run_count', 1)} "
        f"解析成功率={pct(summary.get('parse_rate'))} 题数一致={pct(summary.get('count_ok'))} "
        f"答案合法={pct(summary.get('answer_subset_ok'))} "
        f"稳定={stability.get('stable_pass', 0)} 失败={stability.get('stable_fail', 0)} "
        f"flaky={stability.get('flaky', 0)} 耗时={elapsed}s"
    )
    if comparison:
        fixed = len(comparison["cases"]["fixed"])
        regressed = len(comparison["cases"]["regressed"])
        print(f"对比: 修复={fixed} 回归={regressed} 阈值=±{comparison['threshold'] * 100:.0f}pp")
    if rag_result:
        if rag_result.get("blocked"):
            print(f"RAG: blocked -> {rag_result['blocked']}")
        else:
            rag_summary = rag_result["summary"]
            print(
                f"RAG({rag_result['backend']}): hit@4={pct(rag_summary['hit_rate'])} "
                f"MRR={rag_summary['mrr']}"
            )
    print(f"报告: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
