"""P0 修复的回归测试: 报告结算事务/幂等, 任务接口归属校验."""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.auth import create_token
from app.main import app
from app.models.quiz import AnswerRecord
from app.models.report import ReportGenerateRequest, ReportOutput
from app.repositories import quiz_repository
from app.services import quiz_service, report_service


# ---- 假连接池: 记录 SQL 顺序, 可注入失败 ----


class _FakeCursor:
    def __init__(self, log, existing=False, fail_on=None):
        self.log = log
        self.existing = existing
        self.fail_on = fail_on
        self.calls = 0

    async def execute(self, sql, params=None):
        self.calls += 1
        self.log.append((" ".join(sql.split()), params))
        if self.fail_on and self.calls == self.fail_on:
            raise RuntimeError("db down")

    async def fetchone(self):
        return {"id": 1} if self.existing else None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _FakeConn:
    def __init__(self, log, existing=False, fail_on=None):
        self.log = log
        self.existing = existing
        self.fail_on = fail_on

    async def begin(self):
        self.log.append(("BEGIN", None))

    async def commit(self):
        self.log.append(("COMMIT", None))

    async def rollback(self):
        self.log.append(("ROLLBACK", None))

    def cursor(self, *args, **kwargs):
        return _FakeCursor(self.log, self.existing, self.fail_on)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _FakePool:
    def __init__(self, log, existing=False, fail_on=None):
        self.conn = _FakeConn(log, existing, fail_on)

    def acquire(self):
        return self.conn


def _bundle_kwargs():
    return {
        "user_id": 7,
        "quiz_id": "quiz_abc",
        "records_json": [{"question_id": "q1"}],
        "total_questions": 1,
        "correct_count": 1,
        "accuracy": 100,
        "report_json": {"accuracy": 100},
        "xp_gain": 12,
    }


# ---- 仓储层: 事务与幂等 ----


@pytest.mark.asyncio
async def test_bundle_commits_and_adds_xp(monkeypatch):
    log = []
    monkeypatch.setattr(quiz_repository, "get_mysql_pool", lambda: _FakePool(log))
    settled = await quiz_repository.save_report_bundle(**_bundle_kwargs())

    assert settled is True
    sqls = [sql for sql, _ in log]
    assert sum(1 for s in sqls if "ON DUPLICATE KEY UPDATE" in s) == 2
    assert any("UPDATE users SET total_xp" in s for s in sqls)
    assert ("COMMIT", None) in log
    assert ("ROLLBACK", None) not in log


@pytest.mark.asyncio
async def test_bundle_skips_xp_when_already_settled(monkeypatch):
    log = []
    monkeypatch.setattr(quiz_repository, "get_mysql_pool", lambda: _FakePool(log, existing=True))
    settled = await quiz_repository.save_report_bundle(**_bundle_kwargs())

    assert settled is False
    assert not any("UPDATE users SET total_xp" in sql for sql, _ in log)
    assert ("COMMIT", None) in log


@pytest.mark.asyncio
async def test_bundle_rolls_back_on_error(monkeypatch):
    log = []
    # 第 1 次是 SELECT, 第 3 次是写 reports: 在这里炸
    monkeypatch.setattr(quiz_repository, "get_mysql_pool", lambda: _FakePool(log, fail_on=3))

    with pytest.raises(RuntimeError):
        await quiz_repository.save_report_bundle(**_bundle_kwargs())

    assert ("ROLLBACK", None) in log
    assert ("COMMIT", None) not in log


@pytest.mark.asyncio
async def test_bundle_without_pool_returns_false(monkeypatch):
    monkeypatch.setattr(quiz_repository, "get_mysql_pool", lambda: None)
    assert await quiz_repository.save_report_bundle(**_bundle_kwargs()) is False


# ---- 服务层: 报告结算 ----


def _report_request(correct: int = 4) -> ReportGenerateRequest:
    records = [
        AnswerRecord(
            question_id=f"q{i}",
            selected_answers=["A"],
            is_correct=i < correct,
            duration_ms=1000,
        )
        for i in range(4)
    ]
    return ReportGenerateRequest(
        quiz_id="quiz_abc",
        topic="JWT",
        questions=[],
        answer_records=records,
    )


def _report_output() -> ReportOutput:
    return ReportOutput(
        accuracy=80,
        mastered_points=["a"],
        weak_points=["b"],
        three_line_summary=["1", "2", "3"],
        advice=["x"],
        share_quote="q",
    )


@pytest.mark.asyncio
async def test_report_service_calls_bundle_with_xp_gain():
    with patch.object(
        report_service, "generate_report", new_callable=AsyncMock, return_value=_report_output()
    ), patch.object(
        quiz_repository, "save_report_bundle", new_callable=AsyncMock, return_value=True
    ) as bundle:
        await report_service.handle_report_generate(_report_request(correct=4), user_id=1)

    assert bundle.call_args.kwargs["xp_gain"] == 10 + 4 * 2
    assert bundle.call_args.kwargs["total_questions"] == 4


@pytest.mark.asyncio
async def test_report_service_guest_skips_bundle():
    with patch.object(
        report_service, "generate_report", new_callable=AsyncMock, return_value=_report_output()
    ), patch.object(quiz_repository, "save_report_bundle", new_callable=AsyncMock) as bundle:
        await report_service.handle_report_generate(_report_request(), user_id=None)

    bundle.assert_not_called()


@pytest.mark.asyncio
async def test_report_service_persist_failure_never_raises():
    with patch.object(
        report_service, "generate_report", new_callable=AsyncMock, return_value=_report_output()
    ), patch.object(
        quiz_repository, "save_report_bundle", new_callable=AsyncMock, side_effect=RuntimeError("db")
    ):
        response = await report_service.handle_report_generate(_report_request(), user_id=1)

    assert response.accuracy == 80


@pytest.mark.asyncio
async def test_report_service_already_settled_returns_report():
    with patch.object(
        report_service, "generate_report", new_callable=AsyncMock, return_value=_report_output()
    ), patch.object(
        quiz_repository, "save_report_bundle", new_callable=AsyncMock, return_value=False
    ):
        response = await report_service.handle_report_generate(_report_request(), user_id=1)

    assert response.share_quote == "q"


# ---- 任务归属 ----


def _task_row(user_id):
    return {
        "task_id": "task_1",
        "user_id": user_id,
        "status": "running",
        "result_json": None,
        "error_message": None,
    }


@pytest.mark.asyncio
async def test_task_status_owner_can_read():
    with patch.object(quiz_service.task_repository, "get_task", new_callable=AsyncMock, return_value=_task_row(7)):
        result = await quiz_service.get_quiz_task_status("task_1", user_id=7)
    assert result is not None and result.status == "running"


@pytest.mark.asyncio
async def test_task_status_other_user_gets_none():
    with patch.object(quiz_service.task_repository, "get_task", new_callable=AsyncMock, return_value=_task_row(7)):
        assert await quiz_service.get_quiz_task_status("task_1", user_id=8) is None


@pytest.mark.asyncio
async def test_task_status_guest_denied_for_owned_task():
    with patch.object(quiz_service.task_repository, "get_task", new_callable=AsyncMock, return_value=_task_row(7)):
        assert await quiz_service.get_quiz_task_status("task_1", user_id=None) is None


@pytest.mark.asyncio
async def test_task_status_guest_allowed_for_guest_task():
    with patch.object(quiz_service.task_repository, "get_task", new_callable=AsyncMock, return_value=_task_row(None)):
        result = await quiz_service.get_quiz_task_status("task_1", user_id=None)
    assert result is not None


@pytest.mark.asyncio
async def test_task_status_missing_returns_none():
    with patch.object(quiz_service.task_repository, "get_task", new_callable=AsyncMock, return_value=None):
        assert await quiz_service.get_quiz_task_status("nope", user_id=1) is None


# ---- 路由层: 4004 ----


def _auth_header(user_id: int = 1) -> dict:
    return {"Authorization": f"Bearer {create_token(user_id=user_id, openid='openid_x')}"}


@pytest.mark.asyncio
async def test_task_route_hides_other_users_task():
    with patch.object(quiz_service.task_repository, "get_task", new_callable=AsyncMock, return_value=_task_row(2)):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/v1/quiz/task/task_1", headers=_auth_header(1))
    assert resp.status_code == 200
    assert resp.json()["code"] == 4004


@pytest.mark.asyncio
async def test_task_route_returns_status_for_owner():
    with patch.object(quiz_service.task_repository, "get_task", new_callable=AsyncMock, return_value=_task_row(1)):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/v1/quiz/task/task_1", headers=_auth_header(1))
    body = resp.json()
    assert body["code"] == 0
    assert body["data"]["status"] == "running"
