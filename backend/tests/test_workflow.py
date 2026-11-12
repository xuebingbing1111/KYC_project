'''
M5 工作流测试（微任务 1 / 11，对应 PLAN_M5.md M5-T01）。

验证父图能编译并跑通两条主路径（低风险开户、缺件等待补件）、
SQLite Checkpointer 按 thread_id = application_id 落库可读回、
条件路由每条分支与兜底、评分严格来自 M4 规则模块、
故障注入不默认放行、开户幂等、工作流事件脱敏。

先于实现编写（RED）：节点与图尚是占位，用惰性导入让失败发生在用例内部，
避免收集阶段整文件报错。
'''
import ast
import base64
import importlib
import os
import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import backend.models as m
from backend import config
from backend.database.connection import Base
from backend.integrations import mock_account_api
from backend.workflow import checkpointer

DOCS_FILE = Path(__file__).resolve().parents[2] / "docs" / "workflow_design.md"


# ---------------------------------------------------------------------------
# 惰性导入：RED 阶段模块还是占位，导入失败要发生在用例内部而不是收集阶段
# ---------------------------------------------------------------------------

def _nodes():
    """返回工作流节点模块。"""
    return importlib.import_module("backend.workflow.nodes")


def _graph():
    """返回工作流图模块。"""
    return importlib.import_module("backend.workflow.graph")


def _routers():
    """返回工作流路由模块。"""
    return importlib.import_module("backend.workflow.routers")


def _reducers():
    """返回工作流 Reducer 模块。"""
    return importlib.import_module("backend.workflow.reducers")


# ---------------------------------------------------------------------------
# 测试夹具：内存 SQLite（只作测试夹具，不替代 MySQL）+ 独立检查点文件
# ---------------------------------------------------------------------------

def _encoded(name: str) -> str:
    """按 M3 的教学编码规则生成姓名存储值，避免测试里出现明文姓名列。"""
    return "SIM-ENC:" + base64.b64encode(name.encode("utf-8")).decode("ascii")


def _seed(engine) -> None:
    """建表并写入一个虚构客户；客户数据只落在测试内存库。"""
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(m.KycCustomer(customer_id="C-WF", user_id="U-WF",
                            name_encrypted=_encoded("赵一鸣"),
                            phone_masked="135****0001"))
        s.commit()


def _make_application(engine, name: str = "赵一鸣", purpose: str = "工资收入与日常储蓄，用于正常消费",
                      status: str = "SUBMITTED", account_type: str = "Ⅰ类账户") -> str:
    """
    直接落一条虚构申请，返回 application_id。

    每条用例都用新的 uuid，绝不复用旧 id —— 避免 Checkpointer 复用同一 thread_id
    造成状态污染，让测试出现「假绿」。
    """
    app_id = str(uuid.uuid4())
    with Session(engine) as s:
        s.add(m.KycApplication(
            application_id=app_id, customer_id="C-WF", status=status,
            account_type=account_type, purpose=purpose,
            applicant_name=_encoded(name), age=30, occupation="教师",
            phone_masked="135****0001", address="虚构地址",
        ))
        s.commit()
    return app_id


def _add_docs(engine, app_id: str, doc_types=("ID_FRONT", "ID_BACK")) -> None:
    """写入资料元数据（不写真实文件）；完整性检查只读元数据。"""
    with Session(engine) as s:
        for index, doc_type in enumerate(doc_types):
            s.add(m.KycDocument(
                document_id=str(uuid.uuid4()), application_id=app_id,
                doc_type=doc_type, file_name=f"{doc_type.lower()}.jpg",
                file_hash="0" * 64, file_size=1024,
                storage_key=f"mock/{app_id}/{index}.jpg", review_status="PENDING",
            ))
        s.commit()


@pytest.fixture
def wf_env(monkeypatch, tmp_path):
    """
    工作流测试环境：内存库 + 临时检查点 + 注入会话工厂。

    关键：nodes.SESSION_FACTORY 被替换成测试库会话，图节点绝不连真实 MySQL；
    CHECKPOINT_DB 指向 tmp_path，跑完即弃，不污染项目根目录的检查点文件。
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

    # 每个用例从干净状态开始：关闭旧连接、重置编译产物与 mock 账户表。
    checkpointer.reset_checkpointer()
    graph.reset_graph()
    mock_account_api.reset()

    env = {"engine": engine, "nodes": nodes, "graph": graph,
           "checkpoint": str(tmp_path / "workflow_checkpoint.db")}
    yield env

    checkpointer.reset_checkpointer()
    graph.reset_graph()
    mock_account_api.reset()


def _run(env, app_id: str) -> dict:
    """跑一次图，返回最终状态字典。"""
    return env["graph"].run_workflow(app_id)


def _application_status(engine, app_id: str) -> str:
    """读回申请状态，验证节点对业务表的写入。"""
    with Session(engine) as s:
        return s.get(m.KycApplication, app_id).status


# ---------------------------------------------------------------------------
# 主路径
# ---------------------------------------------------------------------------

def test_low_risk_reaches_archive_result(wf_env):
    """资料齐全 + 低风险：跑到归档，申请 COMPLETED、决定 APPROVED、账户 OPENED。"""
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)

    result = _run(wf_env, app_id)

    assert result["workflow_status"] == "COMPLETED"
    assert result["final_decision"] == "APPROVED"
    assert result["account_status"] == "OPENED"
    assert result["risk_level"] == "LOW"
    assert result["rule_version"] == "risk-rules-v1.0"
    assert _application_status(wf_env["engine"], app_id) == "COMPLETED"


def test_missing_document_stops_at_request_materials(wf_env):
    """缺件：停在补件节点，申请 WAITING_CUSTOMER，不进入核验也绝不自动开户。"""
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id, ("ID_FRONT",))

    result = _run(wf_env, app_id)

    assert result["workflow_status"] == "WAITING_CUSTOMER"
    assert "ID_BACK" in result["missing_documents"]
    assert result.get("account_status", "NOT_OPENED") == "NOT_OPENED"
    assert _application_status(wf_env["engine"], app_id) == "WAITING_CUSTOMER"

    # 未进入风险评估：不能留下「已评分」的痕迹，避免被误读为已审核。
    with Session(wf_env["engine"]) as s:
        assert s.query(m.KycRiskAssessment).filter_by(application_id=app_id).count() == 0


def test_validate_application_rejects_unknown_id(wf_env):
    """申请不存在：图以 FAILED 结束且记录错误，不抛异常、不建风险记录。"""
    result = _run(wf_env, str(uuid.uuid4()))

    assert result["workflow_status"] == "FAILED"
    assert result["error_messages"]


def test_validate_application_rejects_draft(wf_env):
    """草稿不能直接跑工作流：必须先 submit（DESIGN §5.2）。"""
    app_id = _make_application(wf_env["engine"], status="DRAFT")
    _add_docs(wf_env["engine"], app_id)

    result = _run(wf_env, app_id)

    assert result["workflow_status"] == "FAILED"
    assert _application_status(wf_env["engine"], app_id) == "DRAFT"


# ---------------------------------------------------------------------------
# Checkpointer 与 Reducer
# ---------------------------------------------------------------------------

def test_checkpoint_file_created_and_state_readable(wf_env):
    """检查点文件真实生成，且能用同一 thread_id 读回状态。"""
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)
    _run(wf_env, app_id)

    assert os.path.exists(wf_env["checkpoint"])

    snapshot = _graph().get_workflow_state(app_id)
    assert snapshot["thread_id"] == app_id
    assert snapshot["values"]["application_id"] == app_id
    assert snapshot["values"]["workflow_status"] == "COMPLETED"


def test_thread_id_is_application_id(wf_env):
    """thread_id 固定为 application_id；换个 id 读不到别的申请状态。"""
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)
    _run(wf_env, app_id)

    compiled = _graph().get_graph()
    mine = compiled.get_state({"configurable": {"thread_id": app_id}})
    other = compiled.get_state({"configurable": {"thread_id": str(uuid.uuid4())}})

    assert mine.values["application_id"] == app_id
    assert not other.values


def test_reducers_append_without_overwrite():
    """Reducer 追加而非覆盖：两次写同一列表字段必须合并。"""
    append_list = _reducers().append_list

    assert append_list(["a"], ["b"]) == ["a", "b"]
    # 只做合并，不修改入参，避免调用方被副作用影响。
    left, right = ["x"], ["y"]
    assert append_list(left, right) == ["x", "y"]
    assert left == ["x"] and right == ["y"]


# ---------------------------------------------------------------------------
# 风险计算与路由
# ---------------------------------------------------------------------------

def test_calculate_risk_matches_rules_module(wf_env):
    """节点分数必须与 M4 纯函数完全一致，并落 kyc_risk_assessment 一行。"""
    from backend.services.rules import risk_rules

    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)
    result = _run(wf_env, app_id)

    expected = risk_rules.assess({})  # 低风险：无因素触发
    assert result["risk_score"] == expected.score
    assert result["risk_level"] == expected.level
    assert result["rule_version"] == expected.rule_version

    with Session(wf_env["engine"]) as s:
        row = s.query(m.KycRiskAssessment).filter_by(application_id=app_id).one()
        assert row.score == expected.score
        assert row.level == expected.level
        assert row.rule_version == risk_rules.RULE_VERSION


def test_purpose_incomplete_adds_factor(wf_env):
    """用途描述过短：命中 PURPOSE_INCOMPLETE 并按 §9.2 记 18 分。"""
    app_id = _make_application(wf_env["engine"], purpose="储蓄")
    _add_docs(wf_env["engine"], app_id)

    result = _run(wf_env, app_id)

    codes = [item["code"] for item in result["risk_factors"]]
    assert "PURPOSE_INCOMPLETE" in codes
    assert result["risk_score"] == 18


def test_identity_fail_forces_manual_review(wf_env):
    """
    身份异常必须转人工：姓名不一致 → REVIEW；证件过期 → FAIL；两条都不自动开户。

    注意状态语义来自 M4 的模拟规则（姓名不一致给 REVIEW 而不是 FAIL），
    M5 只负责按结论路由，不重新定义核验结论。
    """
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)

    def _subject(name, doc_name, expired=False):
        """构造身份核验输入；证件号用掩码值，不出现任何真实号码。"""
        return {
            "application_id": app_id,
            "extracted_information": {
                "full_name": name, "doc_name": doc_name,
                "id_number_masked": "****1234", "doc_expired": expired,
            },
        }

    mismatch = wf_env["nodes"].identity_subgraph(_subject("赵一鸣", "钱二"))
    assert mismatch["identity_status"] == "REVIEW"
    merged = {**_subject("赵一鸣", "钱二"), **mismatch,
              "risk_level": "MEDIUM", "risk_score": 45}
    assert _routers().route_risk_status(merged) == "manual_review"

    expired = wf_env["nodes"].identity_subgraph(_subject("赵一鸣", "赵一鸣", expired=True))
    assert expired["identity_status"] == "FAIL"
    assert _routers().route_risk_status(
        {**expired, "screening_status": "NO_MATCH", "risk_level": "MEDIUM"}) == "manual_review"


def test_identity_unavailable_forces_manual_review(wf_env, monkeypatch):
    """身份服务不可用：图停在人工审核中断，申请 WAITING_REVIEW，不产生账户。"""
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "UNAVAILABLE")
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)

    result = _run(wf_env, app_id)

    assert result["identity_status"] == "UNAVAILABLE"
    # M7 起「转人工」是真正的暂停：invoke 不再跑到 END，而是返回 __interrupt__。
    interrupt_info = (result.get("__interrupt__") or [None])[0]
    assert interrupt_info is not None
    assert interrupt_info.value["review_type"] == "KYC_MANUAL_REVIEW"
    assert _application_status(wf_env["engine"], app_id) == "WAITING_REVIEW"
    assert mock_account_api.account_count() == 0


def test_screening_possible_match_forces_manual_review(wf_env):
    """名单疑似匹配：转人工复核，绝不自动拒绝、也不自动放行。"""
    app_id = _make_application(wf_env["engine"], name="虚构测试人物A")
    _add_docs(wf_env["engine"], app_id)

    result = _run(wf_env, app_id)

    assert result["screening_status"] == "POSSIBLE_MATCH"
    interrupt_info = (result.get("__interrupt__") or [None])[0]
    assert interrupt_info is not None
    assert interrupt_info.value["review_type"] == "KYC_MANUAL_REVIEW"
    assert mock_account_api.account_count() == 0


def test_route_fallbacks_are_safe():
    """路由兜底：缺字段 / 脏值不会 KeyError，也不会被当成通过。"""
    from langgraph.graph import END

    routers = _routers()
    assert routers.route_after_validate({}) == END
    assert routers.route_document_status({}) == "request_materials"
    assert routers.route_risk_status({}) == "manual_review"
    assert routers.route_account_result({}) == "account_exception"


# ---------------------------------------------------------------------------
# 结果与异常
# ---------------------------------------------------------------------------

def test_account_open_failure_routes_to_exception(wf_env, monkeypatch):
    """开户失败：允许 APPROVED + OPEN_FAILED，申请归档为 COMPLETED 并标注需对账。"""
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "OPEN_FAIL")
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)

    result = _run(wf_env, app_id)

    assert result["final_decision"] == "APPROVED"
    assert result["account_status"] == "OPEN_FAILED"
    assert result["workflow_status"] == "COMPLETED"
    assert _application_status(wf_env["engine"], app_id) == "COMPLETED"
    assert "对账" in result["decision_reason"]


def test_open_account_is_idempotent(wf_env):
    """同一申请重复开户：返回同一引用，账户数不增长。"""
    app_id = _make_application(wf_env["engine"])
    nodes = wf_env["nodes"]
    approved = {"application_id": app_id, "final_decision": "APPROVED"}

    first = nodes.mock_open_account(approved)
    second = nodes.mock_open_account(approved)

    assert first["account_status"] == "OPENED"
    assert first["account_reference"] == second["account_reference"]
    assert mock_account_api.account_count() == 1


def test_finalize_reject_node_sets_rejected(wf_env):
    """拒绝节点：申请归档 COMPLETED 且最终决定 REJECTED（M7 才接线到图上）。"""
    app_id = _make_application(wf_env["engine"], status="PROCESSING")
    out = wf_env["nodes"].finalize_reject(
        {"application_id": app_id, "decision_reason": "材料不实"})

    assert out["final_decision"] == "REJECTED"
    with Session(wf_env["engine"]) as s:
        assert s.get(m.KycApplication, app_id).status == "COMPLETED"


# ---------------------------------------------------------------------------
# 事件记录与工程约束
# ---------------------------------------------------------------------------

def test_workflow_log_written_and_masked(wf_env):
    """节点事件写 MySQL 业务表，且摘要不含姓名、证件号、完整手机号。"""
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)
    _run(wf_env, app_id)

    with Session(wf_env["engine"]) as s:
        rows = s.query(m.KycWorkflowLog).filter_by(application_id=app_id).all()

    event_types = {row.event_type for row in rows}
    assert {"STARTED", "SUCCEEDED"} <= event_types
    assert any(row.node_name == "validate_application" for row in rows)

    for row in rows:
        text = f"{row.input_summary or ''}{row.output_summary or ''}"
        assert "赵一鸣" not in text
        assert not re.search(r"1[3-9]\d{9}", text)
        assert not re.search(r"\d{17}[\dXx]", text)


def test_workflow_imports_are_one_way():
    """依赖单向：业务层不得在**模块顶层** import backend.workflow（防止循环依赖）。

    M7 起审批服务要编排「先落业务记录、再恢复图」，所以在函数内惰性导入 workflow
    是允许的（否则无法在同一处保证顺序）；但**顶层导入仍然禁止** ——
    那才是会在 import 阶段就成环、让整个包起不来的写法。
    """
    backend = Path(__file__).resolve().parents[1]
    offenders = []
    for folder in ("services", "integrations", "ai"):
        for path in (backend / folder).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in tree.body:  # 只看模块顶层，不看函数体
                if isinstance(node, ast.Import):
                    targets = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    targets = [node.module or ""]
                else:
                    continue
                if any(target.startswith("backend.workflow") for target in targets):
                    offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []


def test_doc_lists_all_node_names():
    """流程文档的节点名必须与代码 NODE_NAMES 一致（M5-T12 验收）。"""
    text = DOCS_FILE.read_text(encoding="utf-8")
    for name in _graph().NODE_NAMES:
        assert name in text, f"docs/workflow_design.md 缺少节点：{name}"
