'''
M9 控制台接口测试（微任务 2，RED）。

覆盖「13 页前端要用的每一个接口」，以及两个工作流启动接线点：
1. 提交申请真的会启动图（M3 留的边界、M5 没接上，M9 必须闭合）；
2. 缺件 → 补件齐全 → 重跑 → 出结论的完整链路（此前是断的）；
3. 进度/事件接口：正常返回，且**检查点缺失时必须降级**而不是 500；
4. 报告与审核详情从 MySQL 组装：结论与账户结果**分区**，允许 `APPROVED + OPEN_FAILED`；
5. 统计/账户/审计/用户四个只读接口的权限与脱敏；
6. `/reviews/pending` 与既有 `/reviews` 同源（契约路径与兼容路径并存）。

先于实现编写（RED）：这些接口目前要么是 2 行空壳（workflow/account/statistics），
要么返回 501（report），要么根本不存在（review-detail），submit 也不启动图。
所以本文件的失败必须来自「功能缺失」，不能是环境错误。
'''
import base64
import importlib
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import backend.models as m
from backend import config
from backend.database.connection import Base, get_db
from backend.integrations import mock_account_api
from backend.integrations import mock_document_inspector as _inspector
from backend.main import app as fastapi_app
from backend.utils import security
from backend.workflow import checkpointer

# 合法的最小 JPEG 头：只用于「格式合法」断言（KYC-019/020），
# V1.0.7 起它不是教学样张，内容校验会判 NEEDS_REVIEW，不能用来证明「资料齐全」。
JPG_BYTES = b"\xff\xd8\xff" + b"fake-jpg-body"

# 补件重跑等需要「资料齐全」的用例必须上传登记在册的教学模拟样张真字节。
_SAMPLE_ROWS = {s["sample_id"]: s for s in _inspector.list_samples()}


def _sample_bytes(sample_id):
    """读取指定教学样张的真实 PNG 字节，使上传命中 V1.0.7 内容校验。"""
    return (_inspector.SAMPLE_DIR / _SAMPLE_ROWS[sample_id]["file"]).read_bytes()


# ---------------------------------------------------------------------------
# 惰性导入：RED 阶段实现模块可能还不完整，导入失败要发生在用例内部
# ---------------------------------------------------------------------------

def _graph():
    """返回工作流图模块，避免在收集阶段因实现缺失而整体报错。"""
    return importlib.import_module("backend.workflow.graph")


def _nodes():
    """返回工作流节点模块（需要改 SESSION_FACTORY 与个别节点行为时用）。"""
    return importlib.import_module("backend.workflow.nodes")


def _workflow_service():
    """返回工作流启动服务（M9 新增，RED 阶段尚不存在）。"""
    return importlib.import_module("backend.services.workflow_service")


# ---------------------------------------------------------------------------
# 造数辅助
# ---------------------------------------------------------------------------

def _encoded(name: str) -> str:
    """按教学编码规则生成姓名存储值，避免测试数据出现明文姓名列。"""
    return "SIM-ENC:" + base64.b64encode(name.encode("utf-8")).decode("ascii")


def _seed(engine) -> None:
    """
    建表并写入 4 个角色、4 个演示账号、两个客户。

    两个客户是为了验证对象级授权：C-CON 属于客户 A，C-OTH 属于客户 B。
    """
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        for rid, code in [("R-C", "CUSTOMER"), ("R-R", "KYC_REVIEWER"),
                          ("R-O", "COMPLIANCE_OFFICER"), ("R-A", "ADMIN")]:
            s.add(m.SysRole(role_id=rid, role_code=code, role_name=code))
        for uid, uname, rid, role in [
            ("U-CUST", "cust_demo", "R-C", "CUSTOMER"),
            ("U-REV", "reviewer_demo", "R-R", "KYC_REVIEWER"),
            ("U-OFF", "officer_demo", "R-O", "COMPLIANCE_OFFICER"),
            ("U-ADM", "admin_demo", "R-A", "ADMIN"),
        ]:
            s.add(m.SysUser(user_id=uid, username=uname,
                            password_hash=security.hash_password("123456"),
                            status="ACTIVE"))
            s.add(m.SysUserRole(user_role_id=f"UR-{uid}", user_id=uid, role_id=rid))
        s.add(m.KycCustomer(customer_id="C-CON", user_id="U-CUST",
                            name_encrypted=_encoded("钱多多"), phone_masked="135****0001"))
        s.add(m.KycCustomer(customer_id="C-OTH", user_id="U-OTH",
                            name_encrypted=_encoded("孙他人"), phone_masked="135****0002"))
        s.commit()


def _make_application(engine, customer_id: str = "C-CON", status: str = "SUBMITTED",
                      docs=("ID_FRONT", "ID_BACK"), **overrides) -> str:
    """
    落一条虚构申请（默认低风险画像：成年、有职业、用途完整），返回 application_id。

    每条用例都用新 uuid，避免 Checkpointer 复用同一 thread_id 造成假绿。
    资料只写元数据，完整性检查只读元数据（与 M5 用例一致）。
    """
    app_id = str(uuid.uuid4())
    fields = {
        "application_id": app_id, "customer_id": customer_id, "status": status,
        "account_type": "Ⅰ类账户",
        "purpose": "工资收入与日常储蓄，用于正常消费",
        "applicant_name": _encoded("钱多多"), "age": 30, "occupation": "教师",
        "phone_masked": "135****0001", "address": "虚构市演示路 1 号", "version": 1,
    }
    fields.update(overrides)
    with Session(engine) as s:
        s.add(m.KycApplication(**fields))
        for index, doc_type in enumerate(docs):
            s.add(m.KycDocument(
                document_id=str(uuid.uuid4()), application_id=app_id,
                doc_type=doc_type, file_name=f"{doc_type.lower()}.jpg",
                file_hash="0" * 64, file_size=1024,
                storage_key=f"mock/{app_id}/{index}.jpg", review_status="PENDING",
            ))
        s.commit()
    return app_id


def _application(engine, app_id: str):
    """读回申请行，用于断言业务状态与落库结论。"""
    with Session(engine) as s:
        return s.get(m.KycApplication, app_id)


def _events(engine, app_id: str, event_type: str | None = None) -> list:
    """读工作流事件行，按开始时间排序，便于断言「图真的跑了」。"""
    with Session(engine) as s:
        query = s.query(m.KycWorkflowLog).filter_by(application_id=app_id)
        if event_type:
            query = query.filter_by(event_type=event_type)
        return query.order_by(m.KycWorkflowLog.started_at).all()


@pytest.fixture
def api_env(monkeypatch, tmp_path):
    """
    控制台接口测试环境：内存库 + 临时检查点 + 同步启动模式 + 四个角色 Token。

    与 M7 的 rv_env 同一套隔离思路：
    - `nodes.SESSION_FACTORY` 指向内存库，图节点绝不连真实 MySQL；
    - `config.CHECKPOINT_DB` 指向 tmp_path，跑完即弃；
    - `WORKFLOW_START_MODE=sync`：提交后立刻跑完，用例可直接断言结果；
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
    # `raising=False`：这两个开关是 M9 新增的配置项，RED 阶段还不存在，
    # 用 raising=False 让用例继续跑到真正的断言，而不是在夹具里报 AttributeError。
    monkeypatch.setattr(config, "WORKFLOW_START_MODE", "sync", raising=False)
    monkeypatch.setattr(config, "STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(nodes, "SESSION_FACTORY", lambda: Session(engine))

    def override_db():
        """把 HTTP 依赖覆盖到内存库，接口与直接调服务看到同一份数据。"""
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
        "headers": {"Authorization": "Bearer " + security.create_access_token(
            "U-CUST", "CUSTOMER", "cust_demo")},
        "reviewer_headers": {"Authorization": "Bearer " + security.create_access_token(
            "U-REV", "KYC_REVIEWER", "reviewer_demo")},
        "officer_headers": {"Authorization": "Bearer " + security.create_access_token(
            "U-OFF", "COMPLIANCE_OFFICER", "officer_demo")},
        "admin_headers": {"Authorization": "Bearer " + security.create_access_token(
            "U-ADM", "ADMIN", "admin_demo")},
    }
    yield env

    fastapi_app.dependency_overrides.clear()
    checkpointer.reset_checkpointer()
    graph.reset_graph()
    mock_account_api.reset()


# ---------------------------------------------------------------------------
# 1~4：两个启动接线点（submit / materials）
# ---------------------------------------------------------------------------

def test_submit_starts_workflow(api_env):
    """提交草稿后图真的在跑：状态离开 SUBMITTED，且留下 validate_application 事件。"""
    app_id = _make_application(api_env["engine"], status="DRAFT")

    response = api_env["client"].post(
        f"/api/kyc/applications/{app_id}/submit", headers=api_env["headers"])

    assert response.status_code == 200, response.text
    assert response.json()["code"] == 0
    # 低风险 + 资料齐全：同步模式下应当一路跑到归档。
    assert _application(api_env["engine"], app_id).status == "COMPLETED"
    started = _events(api_env["engine"], app_id, "STARTED")
    assert any(row.node_name == "validate_application" for row in started), \
        "提交后必须留下 validate_application 事件，否则说明图根本没启动"


def test_submit_is_idempotent_and_starts_once(api_env):
    """
    两条幂等语义：
    1. 已处于 SUBMITTED（还没跑）时再提交 → 200 + `SKIPPED`，不重复启动；
    2. 已经跑完（COMPLETED）再提交 → 409 状态冲突，同样不会重跑。
    """
    client, headers = api_env["client"], api_env["headers"]

    # 场景 1：状态停在 SUBMITTED（例如上次启动失败），重复提交应明确跳过。
    pending_id = _make_application(api_env["engine"], status="SUBMITTED")
    response = client.post(f"/api/kyc/applications/{pending_id}/submit", headers=headers)
    assert response.status_code == 200
    assert response.json()["data"]["workflow_start"]["status"] == "SKIPPED"
    assert len(_events(api_env["engine"], pending_id)) == 0, "跳过时不应产生任何事件"

    # 场景 2：正常的草稿提交 → 启动 → 跑完；再提交由状态机拒绝。
    app_id = _make_application(api_env["engine"], status="DRAFT")
    first = client.post(f"/api/kyc/applications/{app_id}/submit", headers=headers)
    assert first.status_code == 200
    assert first.json()["data"]["workflow_start"]["status"] == "STARTED"
    before = len(_events(api_env["engine"], app_id))
    assert before > 0, "第一次提交必须真的启动并留下事件"

    second = client.post(f"/api/kyc/applications/{app_id}/submit", headers=headers)
    assert second.status_code == 409, "已完成申请不允许再次提交（既有状态机语义）"
    assert len(_events(api_env["engine"], app_id)) == before, \
        "重复提交不应再次启动工作流"


def test_workflow_start_failure_does_not_break_submit(api_env, monkeypatch):
    """启动失败不把 500 抛给前端：申请留在 PROCESSING，交给对账兜底。"""
    app_id = _make_application(api_env["engine"], status="DRAFT")

    def boom(_application_id):
        """模拟图执行中途炸掉（例如数据库持续故障）。"""
        raise RuntimeError("图启动失败")

    monkeypatch.setattr(api_env["graph"], "run_workflow", boom)

    response = api_env["client"].post(
        f"/api/kyc/applications/{app_id}/submit", headers=api_env["headers"])

    assert response.status_code == 200, "启动失败不应变成 HTTP 500"
    body = response.json()
    assert body["code"] == 0
    # 失败要「说出来」：响应里带 workflow_start.status=FAILED，前端才能提示
    # 「已提交但工作流未启动，将进入对账」，而不是假装一切正常。
    assert body["data"]["workflow_start"]["status"] == "FAILED"
    assert body["data"]["workflow_start"]["reason"]


def test_supplement_materials_restarts_workflow(api_env):
    """缺件 → 补件齐全 → 重跑 → 出结论，整条链闭合。"""
    app_id = _make_application(api_env["engine"], status="DRAFT", docs=("ID_FRONT",))
    client, headers = api_env["client"], api_env["headers"]

    # 第一次：缺 ID_BACK，图停在补件节点后结束。
    assert client.post(f"/api/kyc/applications/{app_id}/submit", headers=headers).status_code == 200
    assert _application(api_env["engine"], app_id).status == "WAITING_CUSTOMER"

    # 补件：上传缺失的反面（V1.0.7 起必须是教学样张，否则内容校验不放行），
    # 状态应回到 PROCESSING 并自动重跑。
    back = "SAMPLE-ID-BACK-01"
    upload = client.post(
        "/api/kyc/applications/{}/materials".format(app_id),
        headers=headers,
        data={"doc_type": "ID_BACK"},
        files={"file": (_SAMPLE_ROWS[back]["file"],
                        _sample_bytes(back), "image/png")},
    )
    assert upload.status_code == 200, upload.text
    assert _application(api_env["engine"], app_id).status in ("WAITING_REVIEW", "COMPLETED"), \
        "补件齐全后必须重跑工作流并推进到结论或人工审核"


# ---------------------------------------------------------------------------
# 5~8：进度与事件
# ---------------------------------------------------------------------------

def test_workflow_status_reports_current_step(api_env):
    """进度接口给出 current_step / is_waiting / thread_id，供进度页时间线使用。"""
    app_id = _make_application(api_env["engine"])
    api_env["graph"].run_workflow(app_id)

    response = api_env["client"].get(
        f"/api/kyc/workflows/{app_id}/status", headers=api_env["headers"])

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["thread_id"] == app_id, "thread_id 必须等于 application_id"
    assert data["checkpoint_available"] is True
    assert data["current_step"], "当前节点不能为空"
    assert data["application_status"] in ("PROCESSING", "COMPLETED", "WAITING_REVIEW")


def test_workflow_status_degrades_without_checkpoint(api_env):
    """检查点缺失时降级返回 200：历史数据不能把页面打成白屏。"""
    app_id = _make_application(api_env["engine"], status="WAITING_REVIEW")

    response = api_env["client"].get(
        f"/api/kyc/workflows/{app_id}/status", headers=api_env["headers"])

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["checkpoint_available"] is False
    assert data["application_status"] == "WAITING_REVIEW", "降级时仍要给出业务状态"
    assert data["waiting_reason"], "降级要说明为什么拿不到节点信息"


def test_workflow_events_are_paged_and_masked(api_env):
    """事件接口分页、按时间正序，且不返回可能含字段名的摘要原文。"""
    app_id = _make_application(api_env["engine"])
    api_env["graph"].run_workflow(app_id)

    response = api_env["client"].get(
        f"/api/kyc/workflows/{app_id}/events?page=1&page_size=50",
        headers=api_env["headers"])

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] >= 5
    first = data["items"][0]
    assert "input_summary" not in first and "output_summary" not in first, \
        "事件摘要不在响应里，避免把字段名带到前端"
    assert first["node_name"] and first["event_type"]
    times = [item["started_at"] for item in data["items"]]
    assert times == sorted(times), "时间线必须按时间正序"


def test_workflow_status_rejects_other_customer(api_env):
    """对象级授权：客户不能看他人申请的进度（KYC-015）。"""
    app_id = _make_application(api_env["engine"], customer_id="C-OTH")

    response = api_env["client"].get(
        f"/api/kyc/workflows/{app_id}/status", headers=api_env["headers"])

    assert response.status_code == 403


# ---------------------------------------------------------------------------
# 9~12：报告与审核详情
# ---------------------------------------------------------------------------

def _seed_finished(engine, app_id: str, decision: str = "APPROVED",
                   account_status: str = "OPENED") -> None:
    """把一条申请补成「已出结论 + 已有账户 + 已有风险与核验」的完整历史数据。"""
    with Session(engine) as s:
        row = s.get(m.KycApplication, app_id)
        row.status = "COMPLETED"
        row.final_decision = decision
        row.decision_reason = "自动审核通过：低风险 + 核验通过 + 名单无匹配"
        row.account_status = account_status
        s.add(m.KycRiskAssessment(
            assessment_id=str(uuid.uuid4()), application_id=app_id,
            score=12, level="LOW", rule_version="risk-rules-v1.0",
            factors_json=[{"code": "PURPOSE_INCOMPLETE", "score": 6,
                           "reason": "开户用途描述过于简单", "force_manual": False}],
        ))
        s.add(m.KycVerification(
            verification_id=str(uuid.uuid4()), application_id=app_id,
            check_type="IDENTITY", status="PASS", provider="mock-identity",
            evidence_json={"doc_expired": False},
        ))
        s.add(m.KycScreening(
            screening_id=str(uuid.uuid4()), application_id=app_id,
            candidate_ref=None, match_score=None, review_status="NO_MATCH",
            data_version="list-v1",
        ))
        s.add(m.KycAccount(
            account_id=str(uuid.uuid4()), application_id=app_id,
            account_ref_masked="ACCT-****0001", status=account_status,
            opened_at=datetime.now() if account_status == "OPENED" else None,
            failure_reason=None if account_status == "OPENED" else "模拟开户超时",
        ))
        s.commit()


def test_report_separates_decision_and_account(api_env):
    """报告把「审核结论」与「账户结果」分区返回，允许 APPROVED + OPEN_FAILED。"""
    app_id = _make_application(api_env["engine"], status="COMPLETED")
    _seed_finished(api_env["engine"], app_id, "APPROVED", "OPEN_FAILED")

    response = api_env["client"].get(
        f"/api/kyc/applications/{app_id}/report", headers=api_env["headers"])

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["phase"] == "COMPLETED"
    assert data["decision"] == "APPROVED"
    assert data["account"]["status"] == "OPEN_FAILED", "审批通过 ≠ 开户成功"
    assert data["account"]["failure_reason"]
    assert data["risk"]["level"] == "LOW"
    assert data["risk"]["rule_version"] == "risk-rules-v1.0"


def test_report_in_progress_has_no_fake_decision(api_env):
    """还没结论的申请：phase=IN_PROGRESS 且 decision 为空，不伪造结果。"""
    app_id = _make_application(api_env["engine"], status="PROCESSING")

    response = api_env["client"].get(
        f"/api/kyc/applications/{app_id}/report", headers=api_env["headers"])

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["phase"] == "IN_PROGRESS"
    assert data["decision"] is None


def test_review_detail_exposes_factor_reasons(api_env):
    """审核详情带逐条因素原因与名单数据版本，工作台才能解释「为什么被拦」。"""
    app_id = _make_application(api_env["engine"], status="WAITING_REVIEW")
    _seed_finished(api_env["engine"], app_id, "APPROVED", "OPENED")
    with Session(api_env["engine"]) as s:
        row = s.get(m.KycApplication, app_id)
        row.status = "WAITING_REVIEW"
        s.add(m.KycReviewTask(
            task_id="TASK-DETAIL", application_id=app_id,
            stage="KYC_MANUAL_REVIEW", reviewer_role="KYC_REVIEWER",
            task_status="PENDING", interrupt_payload={"allowed_decisions": ["APPROVE"]},
        ))
        s.commit()

    response = api_env["client"].get(
        f"/api/kyc/applications/{app_id}/review-detail",
        headers=api_env["reviewer_headers"])

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["risk"]["score"] == 12
    assert data["risk"]["factors"][0]["reason"], "因素必须带原因，不能只有编码"
    assert data["screening"]["data_version"] == "list-v1"
    assert data["verification"]["status"] == "PASS"
    assert data["application"]["application_id"] == app_id


def test_review_detail_rejects_customer(api_env):
    """审核详情只对审核角色开放：客户拿到 403。"""
    app_id = _make_application(api_env["engine"], status="WAITING_REVIEW")

    response = api_env["client"].get(
        f"/api/kyc/applications/{app_id}/review-detail", headers=api_env["headers"])

    assert response.status_code == 403


# ---------------------------------------------------------------------------
# 13~16：统计 / 账户 / 审计 / 用户
# ---------------------------------------------------------------------------

def test_statistics_aggregates_match_table_rows(api_env):
    """统计三组分布的合计与表行数一致，不做假数据。"""
    engine = api_env["engine"]
    for decision, account_status in [("APPROVED", "OPENED"),
                                     ("APPROVED", "OPEN_FAILED"),
                                     ("REJECTED", "NOT_OPENED")]:
        app_id = _make_application(engine, status="COMPLETED")
        _seed_finished(engine, app_id, decision, account_status)

    response = api_env["client"].get("/api/kyc/statistics", headers=api_env["admin_headers"])

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total_applications"] == 3
    decisions = {row["key"]: row["count"] for row in data["decision_distribution"]}
    assert decisions["APPROVED"] == 2 and decisions["REJECTED"] == 1
    accounts = {row["key"]: row["count"] for row in data["account_distribution"]}
    assert accounts["OPENED"] == 1 and accounts["OPEN_FAILED"] == 1
    assert sum(row["count"] for row in data["risk_distribution"]) == 3


def test_accounts_endpoint_filters_and_forbids_customer(api_env):
    """账户列表按状态过滤，且仅管理员可读。"""
    app_id = _make_application(api_env["engine"], status="COMPLETED")
    _seed_finished(api_env["engine"], app_id, "APPROVED", "OPEN_FAILED")

    ok_resp = api_env["client"].get(
        "/api/kyc/accounts?status=OPEN_FAILED", headers=api_env["admin_headers"])
    assert ok_resp.status_code == 200, ok_resp.text
    items = ok_resp.json()["data"]["items"]
    assert len(items) == 1 and items[0]["account_ref_masked"] == "ACCT-****0001"

    forbidden = api_env["client"].get("/api/kyc/accounts", headers=api_env["headers"])
    assert forbidden.status_code == 403


def test_audit_logs_and_users_are_admin_only_and_masked(api_env):
    """审计与用户列表：管理员可读，响应不含任何密码哈希。"""
    with Session(api_env["engine"]) as s:
        s.add(m.KycAuditLog(
            audit_id=str(uuid.uuid4()), application_id=None,
            operator_id="U-ADM", action="RECONCILE_FIX", result="SUCCESS",
            request_id="REQ-TEST-1",
        ))
        s.commit()

    audits = api_env["client"].get("/api/kyc/audit-logs", headers=api_env["admin_headers"])
    assert audits.status_code == 200, audits.text
    assert audits.json()["data"]["total"] == 1
    assert audits.json()["data"]["items"][0]["request_id"] == "REQ-TEST-1"

    users = api_env["client"].get("/api/kyc/users", headers=api_env["admin_headers"])
    assert users.status_code == 200, users.text
    items = users.json()["data"]["items"]
    assert len(items) == 4
    assert all("password_hash" not in item for item in items)
    assert {item["role_code"] for item in items} == {
        "CUSTOMER", "KYC_REVIEWER", "COMPLIANCE_OFFICER", "ADMIN"}

    assert api_env["client"].get(
        "/api/kyc/users", headers=api_env["headers"]).status_code == 403


# ---------------------------------------------------------------------------
# 17~18：契约路径与申请字段
# ---------------------------------------------------------------------------

def test_reviews_pending_alias_matches_reviews(api_env):
    """契约路径 /reviews/pending 与既有 /reviews 同源同结果。"""
    app_id = _make_application(api_env["engine"], status="WAITING_REVIEW")
    with Session(api_env["engine"]) as s:
        s.add(m.KycReviewTask(
            task_id="TASK-PENDING", application_id=app_id,
            stage="KYC_MANUAL_REVIEW", reviewer_role="KYC_REVIEWER",
            task_status="PENDING", interrupt_payload={"risk_level": "MEDIUM"},
        ))
        s.commit()

    legacy = api_env["client"].get("/api/kyc/reviews", headers=api_env["reviewer_headers"])
    alias = api_env["client"].get(
        "/api/kyc/reviews/pending", headers=api_env["reviewer_headers"])

    assert legacy.status_code == 200 and alias.status_code == 200
    assert alias.json()["data"] == legacy.json()["data"]


def test_application_out_exposes_decision_and_account_status(api_env):
    """申请详情必须带 final_decision / decision_reason / account_status（M8 已入库）。"""
    app_id = _make_application(api_env["engine"], status="COMPLETED")
    _seed_finished(api_env["engine"], app_id, "APPROVED", "OPENED")

    response = api_env["client"].get(
        f"/api/kyc/applications/{app_id}", headers=api_env["headers"])

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["final_decision"] == "APPROVED"
    assert data["account_status"] == "OPENED"
    assert data["decision_reason"]
