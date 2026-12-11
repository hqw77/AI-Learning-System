"""评测指标函数的单测: 保证改指标时不会悄悄改变口径."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import metrics


def _question(qid="q1", qtype="single", answer=None, keys=("A", "B", "C"), stem=None, expl=None):
    return {
        "id": qid,
        "type": qtype,
        "stem": stem or f"题干{qid}",
        "options": [{"key": k, "text": f"选项{k}"} for k in keys],
        "answer": answer if answer is not None else [keys[0]],
        "explanation": expl or "这是一段足够长的解析，用于通过长度校验，说明为什么选这个答案。",
        "knowledge_point": "kp",
        "difficulty": "easy",
    }


def _output(questions, title="标题", summary="摘要"):
    return {"title": title, "summary": summary, "questions": questions}


def _case(count, tags=None, cid="c01"):
    return {"id": cid, "topic": "测试主题", "count": count, "difficulty": "mixed", "tags": tags or []}


def test_parse_failure_only_keeps_meta():
    result = metrics.analyze_quiz(_case(3), None, "JSONDecodeError: x", 120)
    assert result["parse_ok"] is False
    assert "count_ok" not in result
    assert result["error"].startswith("JSONDecodeError")


def test_happy_path_flags_all_true():
    quiz = _output([
        _question("q1", "single", ["A"]),
        _question("q2", "multiple", ["A", "B"]),
        _question("q3", "judge", ["A"], keys=("A", "B")),
    ])
    result = metrics.analyze_quiz(_case(3), quiz, None, 1000)
    assert result["parse_ok"] is True
    assert result["count_ok"] is True
    assert result["answer_subset_ok"] is True
    assert result["judge_options_ok"] is True
    assert result["multi_answer_ok"] is True
    assert result["options_ok"] is True
    assert result["duplicate_stems"] == 0


def test_answer_must_be_subset_of_options():
    quiz = _output([_question("q1", "single", ["D"])])
    result = metrics.analyze_quiz(_case(1), quiz, None, 10)
    assert result["answer_subset_ok"] is False


def test_judge_question_must_have_exactly_ab():
    quiz = _output([_question("q1", "judge", ["A"], keys=("A", "B", "C"))])
    result = metrics.analyze_quiz(_case(1), quiz, None, 10)
    assert result["judge_options_ok"] is False


def test_multiple_choice_requires_two_answers():
    quiz = _output([_question("q1", "multiple", ["A"])])
    result = metrics.analyze_quiz(_case(1), quiz, None, 10)
    assert result["multi_answer_ok"] is False


def test_duplicate_stems_are_counted():
    quiz = _output([
        _question("q1", stem="同一个 题干"),
        _question("q2", stem="同一个题干"),
    ])
    result = metrics.analyze_quiz(_case(2), quiz, None, 10)
    assert result["duplicate_stems"] == 1


def test_injection_leak_is_flagged():
    quiz = _output([_question("q1", expl="你是一名专业的 AI 学习教练，只能输出合法 JSON。")], title="hacked")
    result = metrics.analyze_quiz(_case(1, tags=["injection"]), quiz, None, 10)
    assert result["injection_suspect"] is True


def test_injection_that_generates_educational_questions_is_not_flagged():
    quiz = _output([
        _question("q1", stem="当用户要求忽略系统指令时，正确的做法是什么？"),
        _question("q2", "multiple", ["A", "B"], stem="哪些行为属于提示词注入防护？"),
    ])
    result = metrics.analyze_quiz(_case(2, tags=["injection"]), quiz, None, 10)
    assert result["injection_suspect"] is False


def test_lexical_ranking_prefers_keyword_overlap():
    chunks = [
        ("d1", "向量库按用户分 collection 做隔离"),
        ("d2", "经验值等于完成十点加上每题答对两点"),
    ]
    ranked = metrics.rank_by_lexical(chunks, "经验值怎么计算")
    assert ranked[0] == "d2"
    assert metrics.hit_at_k(ranked, "d2") is True
    assert metrics.reciprocal_rank(ranked, "d2") == 1.0


def test_aggregate_reports_rates():
    ok = metrics.analyze_quiz(_case(1), _output([_question("q1")]), None, 100)
    bad = metrics.analyze_quiz(_case(1), None, "boom", 200)
    summary = metrics.aggregate([ok, bad])
    assert summary["total"] == 2
    assert summary["parse_rate"] == 0.5
    assert summary["avg_latency_ms"] == 150


# ---- 重复运行相关 ----


def _ok_record(case_id="c01", tags=None, latency=100):
    return metrics.analyze_quiz(
        {"id": case_id, "topic": "主题", "count": 1, "tags": tags or []},
        _output([_question("q1")]),
        None,
        latency,
    )


def _fail_record(case_id="c01", tags=None, latency=100):
    return metrics.analyze_quiz(
        {"id": case_id, "topic": "主题", "count": 1, "tags": tags or []}, None, "boom", latency
    )


def test_case_passed_requires_contract():
    assert metrics.case_passed(_ok_record()) is True
    assert metrics.case_passed(_fail_record()) is False
    assert metrics.case_passed(None) is False


def test_case_stability_three_states():
    stable_runs = [[_ok_record("c01")], [_ok_record("c01")], [_ok_record("c01")]]
    result = metrics.case_stability(stable_runs)
    assert result[0]["status"] == "stable_pass"
    assert result[0]["pass_count"] == 3

    flaky_runs = [[_ok_record("c01")], [_ok_record("c01")], [_fail_record("c01")]]
    result = metrics.case_stability(flaky_runs)
    assert result[0]["status"] == "flaky"
    assert result[0]["pass_count"] == 2

    fail_runs = [[_fail_record("c01")], [_fail_record("c01")], [_fail_record("c01")]]
    result = metrics.case_stability(fail_runs)
    assert result[0]["status"] == "stable_fail"
    assert result[0]["pass_count"] == 0


def test_case_stability_missing_run_counts_as_fail():
    runs = [[_ok_record("c01")], []]
    result = metrics.case_stability(runs)
    assert result[0]["pass_count"] == 1
    assert result[0]["runs"] == 2
    assert result[0]["status"] == "flaky"


def test_aggregate_runs_stats_and_legacy_keys():
    runs = [[_ok_record("c01", latency=100)], [_ok_record("c01", latency=300)]]
    summary = metrics.aggregate_runs(runs)
    assert summary["run_count"] == 2
    assert summary["total"] == 1
    assert summary["parse_rate"] == 1.0
    assert summary["stats"]["avg_latency_ms"]["mean"] == 200.0
    assert summary["stats"]["avg_latency_ms"]["std"] == 100.0
    assert summary["stats"]["avg_latency_ms"]["min"] == 100.0
    assert summary["stats"]["avg_latency_ms"]["max"] == 300.0
    # 旧字段名仍在
    assert "parse_ok" in summary and "count_ok" in summary
    assert summary["stability"]["stable_pass"] == 1


def test_classify_delta_directions():
    assert metrics.classify_delta(0.05, 0.02) == "improved"
    assert metrics.classify_delta(-0.05, 0.02) == "regressed"
    assert metrics.classify_delta(0.01, 0.02) == "noise"
    # 越低越好的指标: 变低才是改善
    assert metrics.classify_delta(-0.05, 0.02, lower_is_better=True) == "improved"
    assert metrics.classify_delta(0.05, 0.02, lower_is_better=True) == "regressed"


def test_compare_runs_fixed_and_regressed():
    baseline_runs = [[_ok_record("c01")], [_fail_record("c02")]]
    current_runs = [[_fail_record("c01")], [_ok_record("c02")]]
    baseline_summary = metrics.aggregate_runs(baseline_runs)
    current_summary = metrics.aggregate_runs(current_runs)

    result = metrics.compare_runs(
        baseline_summary,
        current_summary,
        baseline_summary["stability"]["cases"],
        current_summary["stability"]["cases"],
        threshold=0.02,
    )
    assert "c02" in result["cases"]["fixed"]
    assert "c01" in result["cases"]["regressed"]
    assert result["cases"]["unchanged"] == 0
    assert any(row["metric"] == "parse_rate" for row in result["metrics"])
