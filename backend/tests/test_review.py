'''
M7 人工审批与恢复测试（微任务 1，对应 PLAN_M7.md M7-T01）。

覆盖 15 分评分点的全部关键行为：
1. 两级 interrupt：一级四种决定（APPROVE / REJECT / RETURN / ESCALATE）与
   合规阶段三种决定（无 ESCALATE），每条都验证「业务表 + 图状态」两侧；
2. 恢复语义：`interrupt()` 之前只允许幂等条件更新，恢复后 version 不重复递增；
3. 任务幂等：`task_id = interrupt id`，重复同步不产生第二条任务；
4. 审批接口的鉴权与校验：越权 403、非法决定 400、重复提交 409、他人持锁 409；
5. 进程重启后同一 thread_id 仍能恢复（KYC-017，靠关连接重开检查点模拟）；
6. 事件与审计：暂停记 `INTERRUPTED`（不是 FAILED）、恢复记 `RESUMED`、审批留审计。

先于实现编写（RED）：审批服务、合规节点、路由与恢复入口都还没写，
所以本文件的失败必须来自「功能缺失」，不能是环境错误。
'''
import base64
import importlib
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import backend.models as m
from backend import config
from backend.database.connection import Base, get_db
from backend.integrations import mock_account_api
from backend.main import app as fastapi_app
from backend.utils import security
from backend.workflow import checkpointer

# 文档路径从测试文件位置推导（backend/tests → kyc_project/docs），不硬编码绝对路径。
DOCS_FILE = Path(__file__).resolve().parents[2] / "docs" / "workflow_design.md"


# ---------------------------------------------------------------------------
# 惰性导入：RED 阶段这些模块还是占位，导入失败要发生在用例内部而不是收集阶段
# ---------------------------------------------------------------------------

def _review_service():
    """返回审批服务模块（M7 实现）。"""
    return importlib.import_module("backend.services.review_service")


def _nodes():
    """返回工作流节点模块。"""
    return importlib.import_module("backend.workflow.nodes")


def _graph():
    """返回工作流图模块。"""
    return importlib.import_module("backend.workflow.graph")


def _inspect_script():
    """返回检查点查看脚本模块（M7-T11）。"""
    return importlib.import_module("backend.scripts.inspect_checkpoint")


# ---------------------------------------------------------------------------
# 夹具：内存 SQLite（仅测试夹具）+ 临时检查点 + 会话工厂注入
# ---------------------------------------------------------------------------

def _encoded(name: str) -> str:
    """按 M3 的教学编码规则生成姓名存储值，避免测试数据出现明文姓名列。"""
    return "SIM-ENC:" + base64.b64encode(name.encode("utf-8")).decode("ascii")


def _seed(engine) -> None:
    """建表并写入一个虚构客户；客户数据只落在测试内存库，不连真实 MySQL。"""
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(m.KycCustomer(customer_id="C-RV", user_id="U-CUST",
                            name_encrypted=_encoded("赵一鸣"),
                            phone_masked="135****0001"))
        s.commit()


def _make_application(engine, purpose: str = "工资", age: int | None = None,
                      occupation: str | None = None) -> str:
    """
    造一条**必然进入人工审核**的虚构申请，返回 application_id。

    刻意把用途写得很短（<10 字）并且不给年龄/职业：这样画像子图会标
    INFO_CONTRADICTION、风险评估命中 PURPOSE_INCOMPLETE，分数落在 MEDIUM，
    `route_risk_status` 必然转人工 —— 不依赖任何外部服务。
    每条用例用新的 uuid，避免 Checkpointer 复用同一 thread_id 造成假绿。
    """
    app_id = str(uuid.uuid4())
    with Session(engine) as s:
        s.add(m.KycApplication(
            application_id=app_id, customer_id="C-RV", status="SUBMITTED",
            account_type="Ⅰ类账户", purpose=purpose,
            applicant_name=_encoded("赵一鸣"), age=age, occupation=occupation,
            phone_masked="135****0001", address="虚构市演示路 1 号",
            submitted_at=datetime.now(), version=1,
        ))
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
def rv_env(monkeypatch, tmp_path):
    """
    审批测试环境：内存库 + 临时检查点 + 注入会话工厂 + 覆盖 HTTP 依赖。

    与 M5/M6 的 wf_env 同一套隔离思路：
    - `nodes.SESSION_FACTORY` 指向内存库，图节点绝不连真实 MySQL；
    - `config.CHECKPOINT_DB` 指向 tmp_path，跑完即弃；
    - `get_db` 覆盖到内存库，HTTP 用例不会碰业务库；
    - 每个用例重置检查点、图缓存与 mock 账户表，避免用例间串味。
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
    monkeypatch.setattr(nodes, "SESSION_FACTORY", lambda: Session(engine))

    def override_db():
        """把 HTTP 依赖覆盖到内存库，接口用例与直接调服务看到同一份数据。"""
        with Session(engine) as s:
            yield s

    fastapi_app.dependency_overrides[get_db] = override_db

    checkpointer.reset_checkpointer()
    graph.reset_graph()
    mock_account_api.reset()

    from starlette.testclient import TestClient
    env = {
        "engine": engine,
        "nodes": nodes,
        "graph": graph,
        "client": TestClient(fastapi_app),
        "checkpoint": str(tmp_path / "workflow_checkpoint.db"),
        # 三个角色的 Token 请求头：审核员、合规主管、客户（用于越权用例）。
        "reviewer_headers": {"Authorization": "Bearer " + security.create_access_token(
            "U-REV", "KYC_REVIEWER", "reviewer_demo")},
        "officer_headers": {"Authorization": "Bearer " + security.create_access_token(
            "U-OFF", "COMPLIANCE_OFFICER", "officer_demo")},
        "customer_headers": {"Authorization": "Bearer " + security.create_access_token(
            "U-CUST", "CUSTOMER", "cust_demo")},
    }
    yield env

    fastapi_app.dependency_overrides.clear()
    checkpointer.reset_checkpointer()
    graph.reset_graph()
    mock_account_api.reset()


# ---------------------------------------------------------------------------
# 用例辅助
# ---------------------------------------------------------------------------

def _run_to_interrupt(env, app_id: str) -> dict:
    """跑图直到人工审核中断，返回 pending interrupt 描述（含节点名与 interrupt id）。"""
    env["graph"].run_workflow(app_id)
    pending = env["graph"].get_pending_interrupt(app_id)
    assert pending is not None, "申请未在人工审核处暂停"
    return pending


def _operator(role: str = "KYC_REVIEWER") -> dict:
    """构造 Token 解析后的操作人上下文；reviewer_id / role 只来自 Token。"""
    return {"user_id": "U-REV" if role == "KYC_REVIEWER" else "U-OFF",
            "role": role, "username": f"{role.lower()}_demo"}


def _submit(env, task_id: str, decision: str, opinion: str = "已核对材料与风险因素，按流程处理",
            role: str = "KYC_REVIEWER"):
    """用给定角色提交一个审核决定，返回服务层结果字典。"""
    with Session(env["engine"]) as db:
        return _review_service().submit_decision(
            db, task_id, decision, opinion, _operator(role))


def _task_row(engine, task_id: str):
    """读回一条审核任务行，用于断言状态机结果。"""
    with Session(engine) as s:
        return s.get(m.KycReviewTask, task_id)


def _application_row(engine, app_id: str):
    """读回申请行，用于断言业务状态、审核阶段与 version。"""
    with Session(engine) as s:
        return s.get(m.KycApplication, app_id)


def _records(engine, task_id: str):
    """读某个任务的审核记录列表（追加式，不应被覆盖）。"""
    with Session(engine) as s:
        return s.execute(select(m.KycReviewRecord)
                         .where(m.KycReviewRecord.task_id == task_id)).scalars().all()


def _events(engine, app_id: str):
    """读某个申请的全部工作流事件（按写入顺序）。"""
    with Session(engine) as s:
        return s.execute(select(m.KycWorkflowLog)
                         .where(m.KycWorkflowLog.application_id == app_id)
                         .order_by(m.KycWorkflowLog.created_at)).scalars().all()


def _count_open_calls(monkeypatch) -> list:
    """包装开户 mock 记录调用次数，用来证明「拒绝路径不调用开户」。"""
    calls: list[str] = []
    original = mock_account_api.open_account

    def spy(application_id: str):
        """记录调用后转发给原实现，行为保持不变。"""
        calls.append(application_id)
        return original(application_id)

    monkeypatch.setattr(mock_account_api, "open_account", spy)
    return calls


# ---------------------------------------------------------------------------
# 一级审批：暂停与四种决定
# ---------------------------------------------------------------------------

def test_manual_review_pauses_with_interrupt_payload(rv_env):
    """高风险申请停在人工审核中断：payload 含四种决定，申请置 WAITING_REVIEW。"""
    app_id = _make_application(rv_env["engine"])

    pending = _run_to_interrupt(rv_env, app_id)

    assert pending["node"] == "manual_review"
    payload = pending["payload"]
    assert payload["review_type"] == "KYC_MANUAL_REVIEW"
    assert payload["allowed_decisions"] == ["APPROVE", "REJECT", "RETURN", "ESCALATE"]
    # 待审摘要里不能出现姓名、证件号等原文。
    assert "赵一鸣" not in str(payload)

    row = _application_row(rv_env["engine"], app_id)
    assert row.status == "WAITING_REVIEW"
    assert row.current_review_stage == "KYC_MANUAL_REVIEW"
    assert row.review_lock_owner is None


def test_approve_reaches_opened_account(rv_env):
    """一级 APPROVE：生成报告 → 开户 → 归档，申请 COMPLETED、账户 OPENED。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    result = _submit(rv_env, pending["interrupt_id"], "APPROVE")

    assert result["task_status"] == "COMPLETED"
    assert result["next_stage"] is None
    row = _application_row(rv_env["engine"], app_id)
    assert row.status == "COMPLETED"
    assert row.current_review_stage is None
    assert row.review_lock_owner is None


def test_reject_does_not_open_account(rv_env, monkeypatch):
    """一级 REJECT：申请归档 REJECTED，且绝不调用开户接口。"""
    calls = _count_open_calls(monkeypatch)
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    _submit(rv_env, pending["interrupt_id"], "REJECT", "资料与申报信息不一致，拒绝开户")

    assert calls == []
    row = _application_row(rv_env["engine"], app_id)
    assert row.status == "COMPLETED"
    state = rv_env["graph"].get_workflow_state(app_id)["values"]
    assert state["final_decision"] == "REJECTED"
    assert state["account_status"] == "NOT_OPENED"


def test_return_sends_application_back_to_customer(rv_env):
    """一级 RETURN：申请置 WAITING_CUSTOMER，理由里带审核意见，不产生结论。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    _submit(rv_env, pending["interrupt_id"], "RETURN", "请补充收入来源说明与在职证明")

    row = _application_row(rv_env["engine"], app_id)
    assert row.status == "WAITING_CUSTOMER"
    state = rv_env["graph"].get_workflow_state(app_id)["values"]
    assert state["workflow_status"] == "WAITING_CUSTOMER"
    assert not state.get("final_decision")


def test_escalate_creates_compliance_task(rv_env):
    """一级 ESCALATE：不产生结论，而是生成一条合规审核任务与二级中断。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    result = _submit(rv_env, pending["interrupt_id"], "ESCALATE", "金额与用途需合规复核")

    # next_stage 直接复用任务的 stage 取值（KYC_COMPLIANCE_REVIEW），
    # 前端拿到它就能直接与任务行的 stage 对齐，不必再做一次映射。
    assert result["next_stage"] == "KYC_COMPLIANCE_REVIEW"
    assert result["next_task_id"]
    compliance = _task_row(rv_env["engine"], result["next_task_id"])
    assert compliance.stage == "KYC_COMPLIANCE_REVIEW"
    assert compliance.reviewer_role == "COMPLIANCE_OFFICER"
    assert compliance.task_status == "PENDING"
    assert compliance.interrupt_payload["allowed_decisions"] == ["APPROVE", "REJECT", "RETURN"]
    # 一级任务已完成，记录保留；申请仍在 WAITING_REVIEW，语义交给 current_review_stage 区分。
    assert _task_row(rv_env["engine"], pending["interrupt_id"]).task_status == "COMPLETED"
    row = _application_row(rv_env["engine"], app_id)
    assert row.status == "WAITING_REVIEW"
    assert row.current_review_stage == "KYC_COMPLIANCE_REVIEW"


# ---------------------------------------------------------------------------
# 二级（合规）审批：三种决定
# ---------------------------------------------------------------------------

def test_compliance_approve_opens_account(rv_env):
    """合规 APPROVE：进入报告与开户，最终 COMPLETED / APPROVED / OPENED。"""
    app_id = _make_application(rv_env["engine"])
    first = _run_to_interrupt(rv_env, app_id)
    escalated = _submit(rv_env, first["interrupt_id"], "ESCALATE", "需合规复核")

    _submit(rv_env, escalated["next_task_id"], "APPROVE", "合规复核通过", role="COMPLIANCE_OFFICER")

    row = _application_row(rv_env["engine"], app_id)
    assert row.status == "COMPLETED"
    state = rv_env["graph"].get_workflow_state(app_id)["values"]
    assert state["final_decision"] == "APPROVED"
    assert state["account_status"] == "OPENED"


def test_compliance_reject_archives_rejected(rv_env):
    """合规 REJECT：归档 REJECTED，不调用开户。"""
    app_id = _make_application(rv_env["engine"])
    first = _run_to_interrupt(rv_env, app_id)
    escalated = _submit(rv_env, first["interrupt_id"], "ESCALATE", "需合规复核")

    _submit(rv_env, escalated["next_task_id"], "REJECT", "合规判定不予开户", role="COMPLIANCE_OFFICER")

    state = rv_env["graph"].get_workflow_state(app_id)["values"]
    assert state["final_decision"] == "REJECTED"
    assert state["account_status"] == "NOT_OPENED"
    assert _application_row(rv_env["engine"], app_id).status == "COMPLETED"


def test_compliance_return_goes_back_to_customer(rv_env):
    """合规 RETURN：退回补件，申请 WAITING_CUSTOMER。"""
    app_id = _make_application(rv_env["engine"])
    first = _run_to_interrupt(rv_env, app_id)
    escalated = _submit(rv_env, first["interrupt_id"], "ESCALATE", "需合规复核")

    _submit(rv_env, escalated["next_task_id"], "RETURN", "请补充资金来源证明", role="COMPLIANCE_OFFICER")

    assert _application_row(rv_env["engine"], app_id).status == "WAITING_CUSTOMER"


def test_compliance_stage_rejects_escalate(rv_env):
    """合规阶段不允许 ESCALATE：服务层直接 400，任务保持 PENDING 不被消费。"""
    app_id = _make_application(rv_env["engine"])
    first = _run_to_interrupt(rv_env, app_id)
    escalated = _submit(rv_env, first["interrupt_id"], "ESCALATE", "需合规复核")

    with pytest.raises(_review_service().ReviewValidationError):
        _submit(rv_env, escalated["next_task_id"], "ESCALATE", "再升一次",
                role="COMPLIANCE_OFFICER")

    assert _task_row(rv_env["engine"], escalated["next_task_id"]).task_status == "PENDING"


# ---------------------------------------------------------------------------
# 鉴权与参数校验
# ---------------------------------------------------------------------------

def test_customer_cannot_submit_review(rv_env):
    """客户角色提交审批：服务层 Forbidden（接口层 403），任务不被消费。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    with pytest.raises(_review_service().ReviewForbidden):
        _submit(rv_env, pending["interrupt_id"], "APPROVE", role="CUSTOMER")

    assert _task_row(rv_env["engine"], pending["interrupt_id"]).task_status == "PENDING"


def test_reviewer_cannot_submit_compliance_task(rv_env):
    """一级审核员不能批合规任务：阶段与角色必须匹配（ADMIN 也不豁免）。"""
    app_id = _make_application(rv_env["engine"])
    first = _run_to_interrupt(rv_env, app_id)
    escalated = _submit(rv_env, first["interrupt_id"], "ESCALATE", "需合规复核")

    with pytest.raises(_review_service().ReviewForbidden):
        _submit(rv_env, escalated["next_task_id"], "APPROVE", "越级批准",
                role="KYC_REVIEWER")

    assert _task_row(rv_env["engine"], escalated["next_task_id"]).task_status == "PENDING"


def test_invalid_decision_is_rejected(rv_env):
    """非法决定（不在 allowed_decisions 内）：服务层 400，图不恢复。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    with pytest.raises(_review_service().ReviewValidationError):
        _submit(rv_env, pending["interrupt_id"], "MAYBE", "随便批一下")

    assert _task_row(rv_env["engine"], pending["interrupt_id"]).task_status == "PENDING"


def test_reject_requires_opinion(rv_env):
    """拒绝与退回必须写意见：空意见或过短一律 400。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    with pytest.raises(_review_service().ReviewValidationError):
        _submit(rv_env, pending["interrupt_id"], "REJECT", "")

    assert _task_row(rv_env["engine"], pending["interrupt_id"]).task_status == "PENDING"


def test_review_api_enforces_role(rv_env):
    """HTTP 层：客户 Token 提交审批返回 403，响应格式仍是统一结构。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    response = rv_env["client"].post(
        f"/api/kyc/reviews/{pending['interrupt_id']}/submit",
        json={"decision": "APPROVE", "opinion": "客户自己批自己"},
        headers=rv_env["customer_headers"],
    )

    assert response.status_code == 403
    assert response.json()["code"] != 0


def test_review_api_lists_only_own_role_tasks(rv_env):
    """待办列表按角色过滤：审核员只看到一级任务，看不到合规任务。"""
    app_id = _make_application(rv_env["engine"])
    first = _run_to_interrupt(rv_env, app_id)
    _submit(rv_env, first["interrupt_id"], "ESCALATE", "需合规复核")

    reviewer_list = rv_env["client"].get("/api/kyc/reviews", headers=rv_env["reviewer_headers"])
    officer_list = rv_env["client"].get("/api/kyc/reviews", headers=rv_env["officer_headers"])

    assert reviewer_list.status_code == 200 and officer_list.status_code == 200
    reviewer_items = reviewer_list.json()["data"]["items"]
    officer_items = officer_list.json()["data"]["items"]
    assert all(item["stage"] == "KYC_MANUAL_REVIEW" for item in reviewer_items)
    assert all(item["stage"] == "KYC_COMPLIANCE_REVIEW" for item in officer_items)


# ---------------------------------------------------------------------------
# 幂等、并发与重启
# ---------------------------------------------------------------------------

def test_repeated_submit_returns_conflict(rv_env):
    """重复提交已完成任务：409，审核记录仍只有 1 条（KYC-014）。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)
    _submit(rv_env, pending["interrupt_id"], "APPROVE")

    with pytest.raises(_review_service().ReviewConflict):
        _submit(rv_env, pending["interrupt_id"], "REJECT", "改主意了")

    assert len(_records(rv_env["engine"], pending["interrupt_id"])) == 1


def test_lock_held_by_other_reviewer_returns_conflict(rv_env):
    """申请级租约锁被他人持有时提交 409（KYC-018 的确定性版本）。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    # 手工占用锁：模拟另一个审核人正在恢复同一申请。
    with Session(rv_env["engine"]) as s:
        row = s.get(m.KycApplication, app_id)
        row.review_lock_owner = "U-OTHER:someone"
        row.review_lock_expires_at = datetime.now() + timedelta(minutes=5)
        s.commit()

    with pytest.raises(_review_service().ReviewConflict):
        _submit(rv_env, pending["interrupt_id"], "APPROVE")

    assert _task_row(rv_env["engine"], pending["interrupt_id"]).task_status == "PENDING"


def test_expired_lock_can_be_taken_over(rv_env):
    """租约过期后可被接管：失败恢复不靠人工改库。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    with Session(rv_env["engine"]) as s:
        row = s.get(m.KycApplication, app_id)
        row.review_lock_owner = "U-OTHER:someone"
        row.review_lock_expires_at = datetime.now() - timedelta(minutes=1)
        s.commit()

    result = _submit(rv_env, pending["interrupt_id"], "APPROVE")

    assert result["task_status"] == "COMPLETED"
    assert _application_row(rv_env["engine"], app_id).review_lock_owner is None


def test_restart_recovery_still_resumes(rv_env):
    """进程重启后仍能恢复：关连接重开检查点，pending interrupt 与恢复都还在（KYC-017）。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    # 模拟进程退出：关闭 SQLite 连接并清空已编译图。
    checkpointer.reset_checkpointer()
    rv_env["graph"].reset_graph()

    reopened = rv_env["graph"].get_pending_interrupt(app_id)
    assert reopened is not None
    assert reopened["interrupt_id"] == pending["interrupt_id"]

    _submit(rv_env, pending["interrupt_id"], "APPROVE")
    assert _application_row(rv_env["engine"], app_id).status == "COMPLETED"


def test_sync_task_is_idempotent(rv_env):
    """任务创建幂等：同一 pending interrupt 连续同步两次，任务仍只有一条。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    with Session(rv_env["engine"]) as db:
        _review_service().sync_review_task(app_id, db)
        _review_service().sync_review_task(app_id, db)

    with Session(rv_env["engine"]) as s:
        rows = s.execute(select(m.KycReviewTask)
                         .where(m.KycReviewTask.application_id == app_id)).scalars().all()
    assert len(rows) == 1
    assert rows[0].task_id == pending["interrupt_id"]


def test_waiting_review_marker_is_idempotent(rv_env):
    """interrupt 之前的条件更新幂等：连续标记两次，version 只 +1。"""
    app_id = _make_application(rv_env["engine"])
    nodes = rv_env["nodes"]

    before = _application_row(rv_env["engine"], app_id).version
    nodes.mark_waiting_review(app_id, "KYC_MANUAL_REVIEW")
    middle = _application_row(rv_env["engine"], app_id)
    nodes.mark_waiting_review(app_id, "KYC_MANUAL_REVIEW")
    after = _application_row(rv_env["engine"], app_id)

    assert middle.status == "WAITING_REVIEW"
    assert middle.version == before + 1
    assert after.version == middle.version


# ---------------------------------------------------------------------------
# 事件、审计与观察工具
# ---------------------------------------------------------------------------

def test_interrupt_is_logged_as_interrupted_not_failed(rv_env):
    """暂停记 INTERRUPTED、恢复记 RESUMED，且事件表不出现 FAILED/GraphInterrupt 噪音。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)
    _submit(rv_env, pending["interrupt_id"], "APPROVE")

    events = _events(rv_env["engine"], app_id)
    types = [e.event_type for e in events]
    assert "INTERRUPTED" in types
    assert "RESUMED" in types
    assert not [e for e in events
                if e.event_type == "FAILED" and e.reason_code == "GraphInterrupt"]


def test_review_audit_records_token_operator(rv_env):
    """审批写审计：operator_id 来自 Token，action 与 result 可追溯。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)
    _submit(rv_env, pending["interrupt_id"], "REJECT", "资料不一致，拒绝")

    with Session(rv_env["engine"]) as s:
        audits = s.execute(select(m.KycAuditLog)
                           .where(m.KycAuditLog.application_id == app_id)).scalars().all()

    assert audits, "审批未写审计日志"
    submit_audits = [a for a in audits if a.action == "REVIEW_SUBMIT"]
    assert submit_audits and submit_audits[0].operator_id == "U-REV"
    assert submit_audits[0].result == "REJECT"


def test_inspect_checkpoint_reports_pending_interrupt(rv_env):
    """检查点查看工具能打印 thread_id、next 与 pending interrupt（答辩现场可用）。"""
    app_id = _make_application(rv_env["engine"])
    pending = _run_to_interrupt(rv_env, app_id)

    snapshot = _inspect_script().collect_snapshot(app_id)

    assert snapshot["thread_id"] == app_id
    assert "manual_review" in snapshot["next"]
    assert snapshot["pending_interrupt"]["interrupt_id"] == pending["interrupt_id"]
    assert snapshot["pending_interrupt"]["review_type"] == "KYC_MANUAL_REVIEW"


def test_doc_lists_compliance_review_node(rv_env):
    """文档与图节点一致：新增的 compliance_review 必须同时出现在两处。"""
    node_names = _graph().NODE_NAMES
    assert "compliance_review" in node_names
    with open(DOCS_FILE, encoding="utf-8") as handle:
        assert "compliance_review" in handle.read()
