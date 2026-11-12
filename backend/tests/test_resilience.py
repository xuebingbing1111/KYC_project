'''
M8 容错、降级与对账测试（微任务 1，对应 PLAN_M8.md M8-T01）。

覆盖四组行为，每组都同时断言「业务表」与「图/状态」两侧：
1. 调用级容错：真实超时、有限重试、模型降级，且**绝不把不可用翻成通过**；
2. 节点级容错：数据库瞬时错误由 RetryPolicy 重试，持续错误让图失败但申请保留 PROCESSING；
3. 开户幂等：8 行决策表的关键分支，保证任何路径下 `kyc_account` 只有 1 行、不开第二个户；
4. 双存储对账：5 类不一致可检出、scan 只读、fix 动作白名单 + 审计。

先于实现编写（RED）：`utils/resilience`、`services/account_service`、`services/reconcile`
都还没写，失败必须来自「功能缺失」，不能是收集阶段的语法/导入错误。
'''
import importlib
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import backend.models as m
from backend import config
from backend.database.connection import Base
from backend.integrations import mock_account_api, mock_identity_api, mock_screening_api
from backend.workflow import checkpointer

import base64


# ---------------------------------------------------------------------------
# 惰性导入：RED 阶段这些模块还不存在，导入失败要落在用例内部
# ---------------------------------------------------------------------------

def _resilience():
    """返回容错工具模块（M8 实现）。"""
    return importlib.import_module("backend.utils.resilience")


def _account_service():
    """返回账户服务模块（M8 实现）。"""
    return importlib.import_module("backend.services.account_service")


def _reconcile():
    """返回对账服务模块（M8 实现）。"""
    return importlib.import_module("backend.services.reconcile")


def _extractor():
    """返回文档提取器模块（M4 已实现，这里用于验证降级形态）。"""
    return importlib.import_module("backend.ai.document_extractor")


def _nodes():
    """返回工作流节点模块。"""
    return importlib.import_module("backend.workflow.nodes")


def _graph():
    """返回工作流图模块。"""
    return importlib.import_module("backend.workflow.graph")


# ---------------------------------------------------------------------------
# 夹具与造数
# ---------------------------------------------------------------------------

def _encoded(name: str) -> str:
    """按 M3 的教学编码规则生成姓名存储值，避免测试数据出现明文姓名列。"""
    return "SIM-ENC:" + base64.b64encode(name.encode("utf-8")).decode("ascii")


def _seed(engine) -> None:
    """建表并写入一个虚构客户；客户数据只落在测试内存库。"""
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(m.KycCustomer(customer_id="C-RS", user_id="U-RS",
                            name_encrypted=_encoded("赵一鸣"),
                            phone_masked="135****0001"))
        s.commit()


def _make_application(engine, purpose: str = "工资收入与日常储蓄，用于正常消费",
                      status: str = "SUBMITTED", with_docs: bool = True) -> str:
    """
    造一条虚构申请，返回 application_id。

    默认参数（用途充足、年龄职业齐全、资料齐全）会走到低风险自动通过路径，
    这样才测得到开户；需要人工审核的用例显式传短用途。
    每条用例都换新的 uuid，避免 Checkpointer 复用 thread_id 造成假绿。
    """
    app_id = str(uuid.uuid4())
    manual = len(purpose.strip()) < 10
    with Session(engine) as s:
        s.add(m.KycApplication(
            application_id=app_id, customer_id="C-RS", status=status,
            account_type="Ⅰ类账户", purpose=purpose,
            applicant_name=_encoded("赵一鸣"),
            age=None if manual else 30,
            occupation=None if manual else "教师",
            phone_masked="135****0001", address="虚构市演示路 1 号",
            submitted_at=datetime.now(), version=1,
        ))
        if with_docs:
            for index, doc_type in enumerate(("ID_FRONT", "ID_BACK")):
                s.add(m.KycDocument(
                    document_id=str(uuid.uuid4()), application_id=app_id,
                    doc_type=doc_type, file_name=f"{doc_type.lower()}.jpg",
                    file_hash="0" * 64, file_size=1024,
                    storage_key=f"mock/{app_id}/{index}.jpg", review_status="PENDING",
                ))
        s.commit()
    return app_id


@pytest.fixture
def rs_env(monkeypatch, tmp_path):
    """
    容错测试环境：内存库 + 临时检查点 + 注入会话工厂。

    与 M5/M7 完全一致的隔离思路：节点绝不连真实 MySQL，检查点跑完即弃，
    每个用例重置检查点、图缓存与 mock 账户表。
    """
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _seed(engine)

    nodes = _nodes()
    graph = _graph()
    monkeypatch.setattr(config, "CHECKPOINT_DB", str(tmp_path / "workflow_checkpoint.db"))
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "NONE")
    monkeypatch.setattr(config, "MOCK_LATENCY_SECONDS", 0.0)
    monkeypatch.setattr(config, "EXTERNAL_CALL_TIMEOUT_SECONDS", 3.0)
    monkeypatch.setattr(nodes, "SESSION_FACTORY", lambda: Session(engine))

    checkpointer.reset_checkpointer()
    graph.reset_graph()
    mock_account_api.reset()

    yield {"engine": engine, "nodes": nodes, "graph": graph,
           "checkpoint": str(tmp_path / "workflow_checkpoint.db")}

    checkpointer.reset_checkpointer()
    graph.reset_graph()
    mock_account_api.reset()


def _run(env, app_id: str) -> dict:
    """跑一次工作流，返回结束状态字典。"""
    return env["graph"].run_workflow(app_id)


def _application(engine, app_id: str):
    """读回申请行，用于断言业务状态与结论列。"""
    with Session(engine) as s:
        return s.get(m.KycApplication, app_id)


def _accounts(engine, app_id: str) -> list:
    """读回某申请的账户行；正常情况下应当只有 1 行。"""
    with Session(engine) as s:
        return s.query(m.KycAccount).filter_by(application_id=app_id).all()


def _events(engine, app_id: str, node_name: str | None = None) -> list:
    """读回工作流事件，可按节点名过滤（用于 attempt 与降级断言）。"""
    with Session(engine) as s:
        query = s.query(m.KycWorkflowLog).filter_by(application_id=app_id)
        if node_name:
            query = query.filter_by(node_name=node_name)
        return query.order_by(m.KycWorkflowLog.created_at).all()


def _slow_identity(seconds: float = 0.2):
    """返回一个「先睡再核验」的身份服务替身，用于制造真实超时而不是假状态。"""
    real = mock_identity_api.verify_identity

    def wrapper(subject, fail_mode=None, latency_seconds=0.0):
        """睡满指定时长后调用真实实现，让超时预算必然被击穿。"""
        time.sleep(seconds)
        return real(subject, fail_mode=fail_mode, latency_seconds=latency_seconds)

    return wrapper


def _slow_open_account(seconds: float = 0.2):
    """返回一个「先睡再开户」的开户服务替身，用于制造开户超时。"""
    real = mock_account_api.open_account

    def wrapper(application_id, fail_mode=None, latency_seconds=0.0):
        """睡满指定时长后调用真实实现。"""
        time.sleep(seconds)
        return real(application_id, fail_mode=fail_mode, latency_seconds=latency_seconds)

    return wrapper


# ---------------------------------------------------------------------------
# 一、调用级容错（3 条工具用例 + 3 条业务用例）
# ---------------------------------------------------------------------------

def test_call_with_timeout_raises_on_latency():
    """超过时间预算必须抛 ExternalCallTimeout，而不是一直等下去。"""
    resilience = _resilience()

    def slow():
        """故意睡 0.2 秒，远超 0.02 秒预算。"""
        time.sleep(0.2)
        return "done"

    with pytest.raises(resilience.ExternalCallTimeout):
        resilience.call_with_timeout(slow, timeout=0.02, label="identity")


def test_call_with_timeout_retries_then_succeeds():
    """有限重试：第一次抛连接错误、第二次成功时，返回成功结果且调用次数为 2。"""
    resilience = _resilience()
    calls = {"n": 0}

    def flaky():
        """第一次抛 ConnectionError，第二次返回结果。"""
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("connection reset")
        return "ok"

    result = resilience.call_with_timeout(flaky, timeout=1.0, retries=1, label="screening")
    assert result == "ok"
    assert calls["n"] == 2


def test_retry_on_db_error_matches_only_connection_errors():
    """retry_on 只认连接类瞬时错误：业务异常与唯一约束冲突都不得重试。"""
    resilience = _resilience()

    assert resilience.retry_on_db_error(ValueError("业务异常")) is False
    assert resilience.retry_on_db_error(
        IntegrityError("INSERT", {}, Exception("duplicate"))) is False
    assert resilience.retry_on_db_error(
        OperationalError("SELECT 1", {}, Exception("connection reset"))) is True


def test_identity_timeout_degrades_to_manual_review(rs_env, monkeypatch):
    """身份服务真实超时：降级 UNAVAILABLE 并停在人工审核，绝不判 PASS（KYC-005）。"""
    monkeypatch.setattr(config, "EXTERNAL_CALL_TIMEOUT_SECONDS", 0.02)
    monkeypatch.setattr(mock_identity_api, "verify_identity", _slow_identity(0.2))

    app_id = _make_application(rs_env["engine"])
    _run(rs_env, app_id)

    pending = rs_env["graph"].get_pending_interrupt(app_id)
    assert pending is not None, "身份超时必须转人工，而不是继续自动放行"
    values = rs_env["graph"].get_workflow_state(app_id)["values"]
    identity = values.get("identity_result") or {}
    assert identity.get("status") == "UNAVAILABLE"
    # 调用级必须真的重试过：降级原因里带「第 2/2 次尝试」，证明不是一次就放弃。
    assert "第 2/2 次尝试" in (identity.get("reason") or "")
    assert _application(rs_env["engine"], app_id).status == "WAITING_REVIEW"


def test_screening_unavailable_never_becomes_no_match(rs_env, monkeypatch):
    """名单服务不可用：结论必须是 UNAVAILABLE，绝不能被当成 NO_MATCH 放行。"""
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "UNAVAILABLE")

    app_id = _make_application(rs_env["engine"])
    _run(rs_env, app_id)

    values = rs_env["graph"].get_workflow_state(app_id)["values"]
    assert (values.get("screening_result") or {}).get("status") == "UNAVAILABLE"
    assert (values.get("screening_result") or {}).get("status") != "NO_MATCH"


def test_model_failure_degrades_without_fake_fields(monkeypatch):
    """模型服务故障：返回 AI_ANALYSIS_DEGRADED 且字段为空，不伪造成功（KYC-008）。"""
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "AI_FAIL")

    result = _extractor().extract_identity("虚构证件文本（教学模拟）")

    assert result["status"] == "AI_ANALYSIS_DEGRADED"
    assert result["fields"] == {}


# ---------------------------------------------------------------------------
# 二、节点级容错（数据库瞬时/持续故障）
# ---------------------------------------------------------------------------

def _wrap_with_retry_logging(monkeypatch, nodes, name: str, behaviour):
    """
    把某个已注册节点替换成「带装饰器 + 自定义失败行为」的版本。

    为什么用 `__wrapped__`：原函数已被 `log_node_event` 包过，直接再包一层会重复写事件；
    取原始函数再重新装饰，才能让 RetryPolicy 重试时事件 `attempt` 如实递增。
    用 monkeypatch 替换而不是 setattr，用例结束后会自动还原，避免污染其他用例。
    """
    raw = getattr(nodes, name).__wrapped__

    def wrapper(state):
        """先执行自定义行为，再交给原实现。"""
        return behaviour(raw, state)

    monkeypatch.setattr(nodes, name, nodes.log_node_event(name)(wrapper))


def test_db_transient_error_is_retried_by_graph(rs_env, monkeypatch):
    """数据库瞬时错误：RetryPolicy 重试整个节点，第二次成功，事件 attempt 递增到 2。"""
    nodes = rs_env["nodes"]
    calls = {"n": 0}

    def flaky(raw, state):
        """第一次抛连接错误，之后正常执行。"""
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("SELECT 1", {}, Exception("connection reset"))
        return raw(state)

    _wrap_with_retry_logging(monkeypatch, nodes, "validate_application", flaky)

    app_id = _make_application(rs_env["engine"])
    result = _run(rs_env, app_id)

    assert calls["n"] >= 2, "第一次节点执行必须失败并触发重试"
    assert result["workflow_status"] == "COMPLETED"
    attempts = {row.attempt for row in _events(rs_env["engine"], app_id, "validate_application")}
    assert 2 in attempts, f"事件 attempt 未记录重试次数：{attempts}"


def test_db_persistent_error_keeps_application_processing(rs_env, monkeypatch):
    """数据库持续故障：重试耗尽后图失败，但申请保留 PROCESSING，不自动置 FAILED。"""
    nodes = rs_env["nodes"]

    def always_fail(raw, state):
        """每次都抛连接错误，模拟数据库持续不可用。"""
        raise OperationalError("SELECT 1", {}, Exception("database is gone"))

    _wrap_with_retry_logging(monkeypatch, nodes, "aggregate_results", always_fail)

    app_id = _make_application(rs_env["engine"])
    with pytest.raises(OperationalError):
        _run(rs_env, app_id)

    row = _application(rs_env["engine"], app_id)
    assert row.status == "PROCESSING"
    assert row.final_decision is None


# ---------------------------------------------------------------------------
# 三、开户幂等与账户落库
# ---------------------------------------------------------------------------

def test_account_row_written_on_success(rs_env):
    """开户成功：`kyc_account` 落 1 行 OPENED，带脱敏引用与开户时间。"""
    app_id = _make_application(rs_env["engine"])
    _run(rs_env, app_id)

    rows = _accounts(rs_env["engine"], app_id)
    assert len(rows) == 1
    assert rows[0].status == "OPENED"
    assert rows[0].account_ref_masked
    assert rows[0].opened_at is not None
    assert _application(rs_env["engine"], app_id).account_status == "OPENED"


def test_account_timeout_records_opening_not_opened(rs_env, monkeypatch):
    """开户超时：结果未知只能记 OPENING，绝不能写成 OPENED（KYC-013）。"""
    monkeypatch.setattr(config, "EXTERNAL_CALL_TIMEOUT_SECONDS", 0.02)
    monkeypatch.setattr(mock_account_api, "open_account", _slow_open_account(0.2))

    app_id = _make_application(rs_env["engine"])
    _run(rs_env, app_id)

    rows = _accounts(rs_env["engine"], app_id)
    assert len(rows) == 1
    assert rows[0].status == "OPENING"
    assert rows[0].status != "OPENED"
    assert rows[0].account_ref_masked is None
    assert rows[0].failure_reason


def test_account_service_is_idempotent_across_calls(rs_env):
    """同一申请连续两次开户编排：账户仍 1 行、引用不变、外部只创建一次。"""
    app_id = _make_application(rs_env["engine"])
    _run(rs_env, app_id)
    first = _accounts(rs_env["engine"], app_id)[0]
    created = mock_account_api.account_count()

    service = _account_service()
    with Session(rs_env["engine"]) as s:
        second = service.open_account(s, app_id)

    rows = _accounts(rs_env["engine"], app_id)
    assert len(rows) == 1
    assert rows[0].account_ref_masked == first.account_ref_masked
    assert second["status"] == "OPENED"
    assert mock_account_api.account_count() == created, "已有 OPENED 时不得再创建账户"


def test_existing_opened_account_skips_external_call(rs_env, monkeypatch):
    """本地已是 OPENED：再次编排直接返回幂等结果，外部开户接口调用次数为 0。"""
    app_id = _make_application(rs_env["engine"])
    _run(rs_env, app_id)

    calls = {"n": 0}
    real = mock_account_api.open_account

    def counting(application_id, fail_mode=None, latency_seconds=0.0):
        """记录外部开户调用次数后转调真实实现。"""
        calls["n"] += 1
        return real(application_id, fail_mode=fail_mode, latency_seconds=latency_seconds)

    monkeypatch.setattr(mock_account_api, "open_account", counting)

    service = _account_service()
    with Session(rs_env["engine"]) as s:
        result = service.open_account(s, app_id)

    assert calls["n"] == 0
    assert result["status"] == "OPENED"
    assert result["idempotent_hit"] is True


def test_opening_with_external_found_converges(rs_env):
    """本地 OPENING + 外部已开：收敛为 OPENED，不重复创建（决策表第 5 行）。"""
    app_id = _make_application(rs_env["engine"])
    # 造一行「请求已发出但结果未知」的账户事实，并让外部声称已开户。
    with Session(rs_env["engine"]) as s:
        s.add(m.KycAccount(account_id=str(uuid.uuid4()), application_id=app_id,
                           status="OPENING",
                           failure_reason="模拟：上次调用结果未知"))
        s.commit()
    mock_account_api.open_account(app_id)  # 在外部登记一个账户（模拟"其实开成功了"）
    created = mock_account_api.account_count()

    service = _account_service()
    with Session(rs_env["engine"]) as s:
        result = service.open_account(s, app_id)

    rows = _accounts(rs_env["engine"], app_id)
    assert len(rows) == 1
    assert rows[0].status == "OPENED"
    assert result["status"] == "OPENED"
    assert mock_account_api.account_count() == created, "外部已有账户时不得再开"


def test_open_failed_is_retried_once(rs_env, monkeypatch):
    """本地 OPEN_FAILED：允许重发一次，成功后收敛为 OPENED（不是重复开户）。"""
    app_id = _make_application(rs_env["engine"])
    with Session(rs_env["engine"]) as s:
        s.add(m.KycAccount(account_id=str(uuid.uuid4()), application_id=app_id,
                           status="OPEN_FAILED", failure_reason="模拟：上次开户失败"))
        s.commit()

    calls = {"n": 0}
    real = mock_account_api.open_account

    def counting(application_id, fail_mode=None, latency_seconds=0.0):
        """记录调用次数后转调真实实现。"""
        calls["n"] += 1
        return real(application_id, fail_mode=fail_mode, latency_seconds=latency_seconds)

    monkeypatch.setattr(mock_account_api, "open_account", counting)

    service = _account_service()
    with Session(rs_env["engine"]) as s:
        result = service.open_account(s, app_id)

    assert calls["n"] == 1, "OPEN_FAILED 只允许重发一次"
    assert result["status"] == "OPENED"
    assert len(_accounts(rs_env["engine"], app_id)) == 1


# ---------------------------------------------------------------------------
# 四、结论落库（M5/M7 只写 state 的遗留补齐）
# ---------------------------------------------------------------------------

def test_approved_decision_is_persisted(rs_env):
    """自动通过路径：`final_decision` 与理由必须能从 MySQL 查到，不依赖 Checkpointer。"""
    app_id = _make_application(rs_env["engine"])
    _run(rs_env, app_id)

    row = _application(rs_env["engine"], app_id)
    assert row.final_decision == "APPROVED"
    assert row.decision_reason
    assert row.account_status == "OPENED"


def test_rejected_decision_is_persisted(rs_env):
    """人工拒绝：结论落库为 REJECTED，账户状态 NOT_OPENED，不调用开户。"""
    app_id = _make_application(rs_env["engine"], purpose="工资")
    _run(rs_env, app_id)
    pending = rs_env["graph"].get_pending_interrupt(app_id)
    assert pending is not None

    from backend.services import review_service
    with Session(rs_env["engine"]) as s:
        review_service.submit_decision(
            s, pending["interrupt_id"], "REJECT", "材料存疑，按流程拒绝",
            {"user_id": "U-REV", "role": "KYC_REVIEWER", "username": "reviewer_demo"},
        )

    row = _application(rs_env["engine"], app_id)
    assert row.final_decision == "REJECTED"
    assert row.account_status == "NOT_OPENED"
    assert _accounts(rs_env["engine"], app_id) == []


def test_returned_decision_persisted_and_overwritten_on_rerun(rs_env):
    """审核退回：先落 RETURNED；补件重跑成功后必须被新结论覆盖，不残留旧值。"""
    app_id = _make_application(rs_env["engine"], purpose="工资")
    _run(rs_env, app_id)
    pending = rs_env["graph"].get_pending_interrupt(app_id)

    from backend.services import review_service
    with Session(rs_env["engine"]) as s:
        review_service.submit_decision(
            s, pending["interrupt_id"], "RETURN", "请补充收入证明材料",
            {"user_id": "U-REV", "role": "KYC_REVIEWER", "username": "reviewer_demo"},
        )
    assert _application(rs_env["engine"], app_id).final_decision == "RETURNED"

    # 客户补件后重跑：把用途改充足，让风险降到 LOW 走自动通过。
    with Session(rs_env["engine"]) as s:
        row = s.get(m.KycApplication, app_id)
        row.status = "PROCESSING"
        row.purpose = "工资收入与日常储蓄，用于正常消费与缴费"
        row.age = 30
        row.occupation = "教师"
        s.commit()
    _run(rs_env, app_id)

    assert _application(rs_env["engine"], app_id).final_decision == "APPROVED"


# ---------------------------------------------------------------------------
# 五、双存储对账：scan
# ---------------------------------------------------------------------------

def test_reconcile_scan_detects_stalled_workflow(rs_env, monkeypatch):
    """图失败留下 PROCESSING 且没有 pending interrupt：必须被判为 WORKFLOW_STALLED。"""
    nodes = rs_env["nodes"]

    def always_fail(raw, state):
        """每次都抛连接错误，制造"图停了但业务没结论"。"""
        raise OperationalError("SELECT 1", {}, Exception("database is gone"))

    _wrap_with_retry_logging(monkeypatch, nodes, "aggregate_results", always_fail)

    app_id = _make_application(rs_env["engine"])
    with pytest.raises(OperationalError):
        _run(rs_env, app_id)

    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        report = reconcile.scan(s)
    codes = {(item["code"], item["application_id"]) for item in report["issues"]}
    assert ("WORKFLOW_STALLED", app_id) in codes


def test_reconcile_scan_detects_stale_review_task(rs_env):
    """任务 PROCESSING 且租约已过期：必须被判为 STALE_REVIEW_TASK。"""
    app_id = _make_application(rs_env["engine"], purpose="工资")
    with Session(rs_env["engine"]) as s:
        s.add(m.KycReviewTask(
            task_id=str(uuid.uuid4()), application_id=app_id,
            stage="KYC_MANUAL_REVIEW", reviewer_role="KYC_REVIEWER",
            task_status="PROCESSING",
        ))
        row = s.get(m.KycApplication, app_id)
        row.status = "WAITING_REVIEW"
        row.review_lock_owner = "U-REV:old:deadbeef"
        row.review_lock_expires_at = datetime.now() - timedelta(minutes=5)
        s.commit()

    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        report = reconcile.scan(s)
    codes = {(item["code"], item["application_id"]) for item in report["issues"]}
    assert ("STALE_REVIEW_TASK", app_id) in codes


def test_reconcile_scan_detects_approved_without_account(rs_env):
    """审批通过但账户事实缺失：必须被判为 APPROVED_WITHOUT_ACCOUNT。"""
    app_id = _make_application(rs_env["engine"], status="COMPLETED")
    with Session(rs_env["engine"]) as s:
        row = s.get(m.KycApplication, app_id)
        row.final_decision = "APPROVED"
        row.account_status = "NOT_OPENED"
        s.commit()

    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        report = reconcile.scan(s)
    codes = {(item["code"], item["application_id"]) for item in report["issues"]}
    assert ("APPROVED_WITHOUT_ACCOUNT", app_id) in codes


def test_reconcile_scan_detects_account_without_approval(rs_env):
    """账户已开但申请没有通过结论：越权开户，必须被判为 ACCOUNT_WITHOUT_APPROVAL。"""
    app_id = _make_application(rs_env["engine"], status="COMPLETED")
    with Session(rs_env["engine"]) as s:
        s.add(m.KycAccount(account_id=str(uuid.uuid4()), application_id=app_id,
                           status="OPENED", account_ref_masked="****0001",
                           opened_at=datetime.now()))
        s.commit()

    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        report = reconcile.scan(s)
    codes = {(item["code"], item["application_id"]) for item in report["issues"]}
    assert ("ACCOUNT_WITHOUT_APPROVAL", app_id) in codes


def test_reconcile_scan_detects_opening_too_long(rs_env):
    """账户悬在 OPENING 超过阈值：必须被判为 OPENING_TOO_LONG。"""
    app_id = _make_application(rs_env["engine"], status="PROCESSING")
    with Session(rs_env["engine"]) as s:
        s.add(m.KycAccount(account_id=str(uuid.uuid4()), application_id=app_id,
                           status="OPENING", failure_reason="模拟：结果未知",
                           updated_at=datetime.now() - timedelta(minutes=30)))
        row = s.get(m.KycApplication, app_id)
        row.final_decision = "APPROVED"
        s.commit()

    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        report = reconcile.scan(s)
    codes = {(item["code"], item["application_id"]) for item in report["issues"]}
    assert ("OPENING_TOO_LONG", app_id) in codes


def test_reconcile_scan_is_read_only(rs_env):
    """scan 只读：调用前后各表行数与申请版本号完全不变。"""
    app_id = _make_application(rs_env["engine"], status="COMPLETED")
    with Session(rs_env["engine"]) as s:
        row = s.get(m.KycApplication, app_id)
        row.final_decision = "APPROVED"
        row.account_status = "NOT_OPENED"
        s.commit()

    def snapshot() -> dict:
        """拍一张只读快照：各表行数 + 申请版本 + 更新时间。"""
        with Session(rs_env["engine"]) as s:
            row = s.get(m.KycApplication, app_id)
            return {
                "applications": s.query(m.KycApplication).count(),
                "accounts": s.query(m.KycAccount).count(),
                "tasks": s.query(m.KycReviewTask).count(),
                "audits": s.query(m.KycAuditLog).count(),
                "version": row.version,
                "updated_at": row.updated_at,
            }

    before = snapshot()
    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        report = reconcile.scan(s)
    assert report["issues"], "构造的不一致必须被检出，否则这条用例没有意义"
    assert snapshot() == before


# ---------------------------------------------------------------------------
# 六、双存储对账：fix
# ---------------------------------------------------------------------------

def test_reconcile_fix_release_lock_writes_audit(rs_env):
    """RELEASE_LOCK：清空租约、任务回 PENDING（可被接管），并写 1 行审计。"""
    app_id = _make_application(rs_env["engine"], purpose="工资")
    with Session(rs_env["engine"]) as s:
        s.add(m.KycReviewTask(
            task_id=str(uuid.uuid4()), application_id=app_id,
            stage="KYC_MANUAL_REVIEW", reviewer_role="KYC_REVIEWER",
            task_status="PROCESSING",
        ))
        row = s.get(m.KycApplication, app_id)
        row.status = "WAITING_REVIEW"
        row.review_lock_owner = "U-REV:old:deadbeef"
        row.review_lock_expires_at = datetime.now() - timedelta(minutes=5)
        s.commit()

    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        result = reconcile.fix(s, "STALE_REVIEW_TASK", app_id, "RELEASE_LOCK", "USER-ADMIN")

    row = _application(rs_env["engine"], app_id)
    assert row.review_lock_owner is None
    assert row.review_lock_expires_at is None
    assert result["action"] == "RELEASE_LOCK"
    with Session(rs_env["engine"]) as s:
        task = s.query(m.KycReviewTask).filter_by(application_id=app_id).one()
        audits = s.query(m.KycAuditLog).filter_by(
            application_id=app_id, action="RECONCILE_FIX").all()
    # 只清锁不够：任务必须回到 PENDING，否则它既不能被接管也不会消失，scan 会一直报。
    assert task.task_status == "PENDING"
    assert len(audits) == 1
    assert audits[0].operator_id == "USER-ADMIN"


def test_reconcile_fix_rejects_mismatched_action(rs_env):
    """动作与问题类型不匹配：直接 ValueError，且不产生任何写入。"""
    app_id = _make_application(rs_env["engine"], status="COMPLETED")
    with Session(rs_env["engine"]) as s:
        row = s.get(m.KycApplication, app_id)
        row.final_decision = "APPROVED"
        s.commit()

    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        with pytest.raises(ValueError):
            reconcile.fix(s, "STALE_REVIEW_TASK", app_id, "SYNC_ACCOUNT", "USER-ADMIN")

    with Session(rs_env["engine"]) as s:
        assert s.query(m.KycAuditLog).filter_by(
            application_id=app_id, action="RECONCILE_FIX").count() == 0


def test_reconcile_fix_sync_account_backfills_row(rs_env):
    """SYNC_ACCOUNT：审批通过却缺账户行时，补一次开户编排并落库。"""
    app_id = _make_application(rs_env["engine"], status="COMPLETED")
    with Session(rs_env["engine"]) as s:
        row = s.get(m.KycApplication, app_id)
        row.final_decision = "APPROVED"
        row.account_status = "NOT_OPENED"
        s.commit()
    assert _accounts(rs_env["engine"], app_id) == []

    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        result = reconcile.fix(s, "APPROVED_WITHOUT_ACCOUNT", app_id, "SYNC_ACCOUNT", "USER-ADMIN")

    rows = _accounts(rs_env["engine"], app_id)
    assert len(rows) == 1
    assert rows[0].status == "OPENED"
    assert result["action"] == "SYNC_ACCOUNT"


def test_reconcile_cli_prints_issues(rs_env, capsys):
    """CLI dry-run：打印问题清单并返回统计，不写任何业务表。"""
    app_id = _make_application(rs_env["engine"], status="COMPLETED")
    with Session(rs_env["engine"]) as s:
        row = s.get(m.KycApplication, app_id)
        row.final_decision = "APPROVED"
        s.commit()

    cli = importlib.import_module("backend.scripts.reconcile")
    summary = cli.main([])

    out = capsys.readouterr().out
    assert summary["issues"] >= 1
    assert "APPROVED_WITHOUT_ACCOUNT" in out
    with Session(rs_env["engine"]) as s:
        assert s.query(m.KycAuditLog).filter_by(action="RECONCILE_FIX").count() == 0


def test_reconcile_fix_rerun_workflow_recovers_lost_checkpoint(rs_env, monkeypatch, tmp_path):
    """
    WORKFLOW_STALLED + WAITING_REVIEW（检查点已丢）：RERUN_WORKFLOW 必须能重置状态并重跑，
    而不是被 validate_application 的状态机拒绝后原地不动。

    这是 2026-11-11 清理真实库存量时发现的 M8 缺陷：
    scan 认定 WAITING_REVIEW 悬账并建议 RERUN_WORKFLOW，但该状态不在
    RUNNABLE_APPLICATION_STATUS 里，重跑第一步就被拒绝，建议动作修不动自己报出的问题。
    """
    app_id = _make_application(rs_env["engine"], purpose="工资")
    _run(rs_env, app_id)
    assert rs_env["graph"].get_pending_interrupt(app_id) is not None, "前置：正常停在人工审核"

    # 模拟「检查点丢失」：换一个空检查点文件，业务库仍停在 WAITING_REVIEW。
    # 与线上存量场景一致：检查点文件存在，只是没有这条 thread 的历史。
    monkeypatch.setattr(config, "CHECKPOINT_DB", str(tmp_path / "checkpoint_lost.db"))
    checkpointer.reset_checkpointer()
    rs_env["graph"].reset_graph()

    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        # 复现存量问题：WAITING_REVIEW 且无待恢复中断。
        report = reconcile.scan(s)
        codes = {(item["code"], item["application_id"]) for item in report["issues"]}
        assert ("WORKFLOW_STALLED", app_id) in codes
        result = reconcile.fix(s, "WORKFLOW_STALLED", app_id, "RERUN_WORKFLOW", "USER-ADMIN")

    assert result["action"] == "RERUN_WORKFLOW"
    # 重跑后图必须重新收敛到「有待恢复中断」（回到人工审核），而不是又一次空转。
    assert rs_env["graph"].get_pending_interrupt(app_id) is not None
    with Session(rs_env["engine"]) as s:
        report2 = reconcile.scan(s)
    codes2 = {(item["code"], item["application_id"]) for item in report2["issues"]}
    assert ("WORKFLOW_STALLED", app_id) not in codes2, "修复后不得再被 scan 报为悬账"


def test_reconcile_fix_rerun_workflow_refuses_live_interrupt(rs_env):
    """
    WAITING_REVIEW 且仍有 pending interrupt（审批在途）：必须拒绝 RERUN_WORKFLOW。

    在途审批的正确出路是 Command(resume) 走审批接口；重跑会把在途审批作废，
    该守卫防止有人绕过 CLI 的 scan 前置校验、直接调服务层覆盖活中断。
    """
    app_id = _make_application(rs_env["engine"], purpose="工资")
    _run(rs_env, app_id)
    assert rs_env["graph"].get_pending_interrupt(app_id) is not None

    reconcile = _reconcile()
    with Session(rs_env["engine"]) as s:
        with pytest.raises(ValueError, match="待恢复的中断"):
            reconcile.fix(s, "WORKFLOW_STALLED", app_id, "RERUN_WORKFLOW", "USER-ADMIN")

    # 校验类拒绝不写审计（与动作不匹配的既有语义一致）。
    with Session(rs_env["engine"]) as s:
        assert s.query(m.KycAuditLog).filter_by(
            application_id=app_id, action="RECONCILE_FIX").count() == 0
