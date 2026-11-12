'''
M6 并行测试（微任务 1，对应 PLAN_M6.md M6-T01）。

覆盖四类行为：
1. 三个子图各自能编译、节点数与 06 详设 §5 一致，且结论语义与 M4 模拟服务一致；
2. `Send` 派发形态正确（3 个任务、目标名与图注册名一致、payload 带全必需字段）；
3. 并行结果汇总与**失败隔离**：单路异常不拖垮另外两路，且降级方向只能是保守侧
   （`UNAVAILABLE` / `contradiction=True`），绝不默认 `PASS` / `NO_MATCH`；
4. 职责边界：worker 不写决策字段（AST 静态扫描 + 运行时唯一写入），
   子图中间字段不落父状态，核验/筛查明细落库幂等。

先于实现编写（RED）：子图与 worker 尚未实现，用惰性导入让失败发生在用例内部，
避免收集阶段整文件报错。
'''
import ast
import base64
import importlib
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
NODES_FILE = Path(__file__).resolve().parents[1] / "workflow" / "nodes.py"

# 06 详设 §5 规定的子图节点（写在测试里当「规格常量」，不从实现里 import，
# 否则实现少写一个节点测试也照样绿）。
IDENTITY_NODES = (
    "normalize_identity", "validate_id_fields", "check_expiration",
    "compare_application", "mock_identity_verify", "generate_identity_result",
)
SCREENING_NODES = (
    "load_mock_list", "normalize_candidate", "match_candidates",
    "analyze_match", "generate_screening_result",
)
PROFILE_NODES = (
    "extract_profile_features", "analyze_account_purpose",
    "identify_missing_information", "generate_profile_result",
)
WORKER_NODES = (
    "sanctions_screening_worker", "customer_profile_worker", "anomaly_check_worker",
)
# worker 绝对不准写的决策字段（PLAN.md §8 风险表第 1 条）。
FORBIDDEN_WORKER_FIELDS = ("risk_score", "risk_level", "final_decision", "account_status")


# ---------------------------------------------------------------------------
# 惰性导入：RED 阶段子图模块还不存在，导入失败要发生在用例内部
# ---------------------------------------------------------------------------

def _nodes():
    """返回父图节点模块（含 worker 与派发函数）。"""
    return importlib.import_module("backend.workflow.nodes")


def _graph():
    """返回父图模块（NODE_NAMES / run_workflow / get_workflow_state）。"""
    return importlib.import_module("backend.workflow.graph")


def _identity_graph():
    """返回身份子图模块。"""
    return importlib.import_module("backend.workflow.subgraphs.identity.identity_graph")


def _screening_graph():
    """返回名单子图模块。"""
    return importlib.import_module("backend.workflow.subgraphs.screening.screening_graph")


def _profile_graph():
    """返回画像子图模块。"""
    return importlib.import_module("backend.workflow.subgraphs.profile.profile_graph")


# ---------------------------------------------------------------------------
# 夹具：内存 SQLite（只作测试夹具，不替代 MySQL）+ 独立检查点文件
# ---------------------------------------------------------------------------

def _encoded(name: str) -> str:
    """按 M3 的教学编码规则生成姓名的存储值，避免测试里出现明文姓名列。"""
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
    直接落一条虚构申请并返回 application_id。

    每条用例都用新的 uuid，避免 Checkpointer 复用同一 thread_id 造成状态污染（假绿）。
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
    并行测试环境：内存库 + 临时检查点 + 注入会话工厂。

    与 test_workflow.py 保持同一套注入点，保证两套测试跑的是同一条生产路径。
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
    """跑一次父图，返回最终状态字典。"""
    return env["graph"].run_workflow(app_id)


def _application_status(engine, app_id: str) -> str:
    """读回申请状态，验证节点对业务表的写入。"""
    with Session(engine) as s:
        return s.get(m.KycApplication, app_id).status


def _identity_payload(app_id: str = "APP-P", name: str = "赵一鸣",
                      doc_name: str | None = None, expired: bool = False) -> dict:
    """
    构造身份子图输入。

    `doc_name` 为空表示「证件姓名与表单一致」；证件号只用掩码值，不出现真实号码。
    """
    return {
        "application_id": app_id,
        "extracted_information": {
            "full_name": name,
            "doc_name": name if doc_name is None else doc_name,
            "id_number_masked": "****1234",
            "doc_expired": expired,
        },
    }


# ---------------------------------------------------------------------------
# 一、三个子图
# ---------------------------------------------------------------------------

def test_identity_subgraph_has_six_nodes():
    """身份子图必须按 06 详设 §5.1 注册 6 个节点（少写节点意味着规则缺环）。"""
    module = _identity_graph()
    registered = set(module.IDENTITY_GRAPH.get_graph().nodes)
    for name in IDENTITY_NODES:
        assert name in registered, f"身份子图缺少节点：{name}"


def test_identity_subgraph_status_matrix():
    """身份四态语义必须与 M4 模拟服务一致：PASS / REVIEW（姓名不一致）/ FAIL（证件过期）。"""
    run = _identity_graph().run_identity_subgraph

    passed = run(_identity_payload())
    assert passed["identity_status"] == "PASS"
    # 子图证据要能支撑风险因素翻译（_build_factor_flags 依赖这三个布尔值）。
    assert passed["identity_result"]["evidence"]["name_consistent"] is True
    assert passed["identity_result"]["evidence"]["doc_expired"] is False

    mismatch = run(_identity_payload(doc_name="钱二"))
    assert mismatch["identity_status"] == "REVIEW"

    expired = run(_identity_payload(expired=True))
    assert expired["identity_status"] == "FAIL"


def test_identity_subgraph_unavailable_never_pass(monkeypatch):
    """身份服务不可用时子图绝不返回 PASS：不可用只能降级为 UNAVAILABLE（KYC-005）。"""
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "UNAVAILABLE")
    result = _identity_graph().run_identity_subgraph(_identity_payload())

    assert result["identity_status"] == "UNAVAILABLE"
    assert result["identity_result"]["status"] == "UNAVAILABLE"
    assert result["identity_result"]["force_manual"] is True


def test_identity_subgraph_field_incomplete_is_review():
    """证件姓名字段缺失：字段校验不通过 → REVIEW（不得因为「没数据」当通过）。"""
    payload = _identity_payload()
    payload["extracted_information"].pop("doc_name")

    result = _identity_graph().run_identity_subgraph(payload)

    assert result["identity_status"] == "REVIEW"
    assert result["identity_result"]["evidence"]["fields_complete"] is False


def test_screening_subgraph_no_match():
    """名单子图：普通姓名 → NO_MATCH，且结果必须带名单版本号（可追溯）。"""
    result = _screening_graph().run_screening_subgraph(
        {"application_id": "APP-P", "full_name": "王五"})

    assert result["screening_status"] == "NO_MATCH"
    assert result["screening_result"]["list_version"] == "mock-list-v1.0"


def test_screening_subgraph_possible_match():
    """名单子图：相似姓名 → POSSIBLE_MATCH，候选不超过 3 条且带相似度（不构成命中）。"""
    result = _screening_graph().run_screening_subgraph(
        {"application_id": "APP-P", "full_name": "虚构测试人物A"})

    assert result["screening_status"] == "POSSIBLE_MATCH"
    candidates = result["screening_result"]["candidates"]
    assert 1 <= len(candidates) <= 3
    assert all("similarity" in item for item in candidates)
    assert "教学模拟" in candidates[0]["reason"]


def test_screening_subgraph_unavailable(monkeypatch):
    """名单服务不可用：只能给 UNAVAILABLE，绝不能给 NO_MATCH（否则等于默认放行）。"""
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "UNAVAILABLE")
    result = _screening_graph().run_screening_subgraph(
        {"application_id": "APP-P", "full_name": "王五"})

    assert result["screening_status"] == "UNAVAILABLE"


def test_screening_subgraph_empty_name_is_unavailable():
    """姓名为空无法筛查：按不可用处理并强制人工，不给 NO_MATCH。"""
    result = _screening_graph().run_screening_subgraph(
        {"application_id": "APP-P", "full_name": ""})

    assert result["screening_status"] == "UNAVAILABLE"
    assert result["screening_result"]["force_manual"] is True


def test_profile_subgraph_required_keys():
    """画像子图输出必须含 purpose_length 等键：风险评估的 PURPOSE_INCOMPLETE 依赖它。"""
    result = _profile_graph().run_profile_subgraph({
        "application_id": "APP-P",
        "account_type": "Ⅰ类账户",
        "account_purpose": "工资收入与日常储蓄，用于正常消费",
        "extracted_information": {"age": 30, "occupation": "教师"},
    })

    profile = result["customer_profile_result"]
    for key in ("age", "occupation", "account_type", "purpose_length", "doc_count", "completeness"):
        assert key in profile, f"画像结果缺少键：{key}"
    assert profile["purpose_length"] >= 10
    assert profile["completeness"]["complete"] is True


# ---------------------------------------------------------------------------
# 二、Send 派发
# ---------------------------------------------------------------------------

def test_fan_out_returns_three_sends(wf_env):
    """派发函数返回 3 个 Send，目标名必须是图上真实注册的节点名，payload 带 application_id。"""
    from langgraph.types import Send

    nodes = wf_env["nodes"]
    app_id = _make_application(wf_env["engine"])

    state = {
        "application_id": app_id, "customer_name": "赵一鸣",
        "account_type": "Ⅰ类账户", "account_purpose": "工资收入",
        "customer_info": {"age": 30, "occupation": "教师"},
        "extracted_information": {"full_name": "赵一鸣", "age": 30, "occupation": "教师"},
        "identity_status": "PASS",
        "identity_result": {"status": "PASS", "evidence": {"name_consistent": True}},
    }
    tasks = nodes.fan_out_parallel(state)

    assert len(tasks) == 3
    assert all(isinstance(task, Send) for task in tasks)
    targets = {task.node for task in tasks}
    assert targets == set(WORKER_NODES)
    # 目标名必须真的注册在父图上，否则运行期才会报错。
    assert targets <= set(_graph().NODE_NAMES)
    for task in tasks:
        assert task.arg["application_id"] == app_id


def test_parallel_run_collects_all_results(wf_env):
    """完整跑一遍并行路径：三路结果齐全，parallel_results 记到 3 条任务（各一条）。"""
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)

    result = _run(wf_env, app_id)

    assert result["identity_status"] == "PASS"
    assert result["screening_status"] == "NO_MATCH"
    assert result["customer_profile_result"]["age"] == 30
    assert result["anomaly_result"]["contradiction"] is False

    tasks = [item["task"] for item in result["parallel_results"] if item.get("task")]
    assert sorted(tasks) == sorted(WORKER_NODES)


# ---------------------------------------------------------------------------
# 三、失败隔离与降级方向
# ---------------------------------------------------------------------------

def _break_screening(monkeypatch, nodes_module):
    """把名单子图入口替换成必定抛错的函数，模拟「单路崩溃」。"""
    def boom(_payload):
        """模拟名单分支异常，用于验证隔离与降级。"""
        raise RuntimeError("screening branch boom")

    monkeypatch.setattr(nodes_module, "SCREENING_RUNNER", boom)


def test_worker_failure_is_isolated(wf_env, monkeypatch):
    """单路异常不得拖垮整体：另外两路仍有结果，异常进 error_messages 并转人工。"""
    _break_screening(monkeypatch, wf_env["nodes"])
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)

    result = _run(wf_env, app_id)

    assert result["customer_profile_result"] is not None
    assert result["anomaly_result"] is not None
    assert result["screening_status"] == "UNAVAILABLE"
    # M7 起「转人工」是真正的暂停：图停在 manual_review 的 interrupt 上，
    # 不再跑完返回 WAITING_REVIEW；业务表的申请状态仍然是 WAITING_REVIEW。
    interrupt_info = (result.get("__interrupt__") or [None])[0]
    assert interrupt_info is not None
    assert interrupt_info.value["review_type"] == "KYC_MANUAL_REVIEW"
    assert any("名单" in item for item in result["error_messages"])

    failed = [item for item in result["parallel_results"] if item.get("task") == "sanctions_screening_worker"]
    assert failed and failed[0]["status"] == "FAILED" and failed[0]["degraded"] is True


def test_degraded_screening_forces_manual(wf_env, monkeypatch):
    """降级后必须转人工、且不产生账户：任何分支异常都不允许自动开户。"""
    _break_screening(monkeypatch, wf_env["nodes"])
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)

    _run(wf_env, app_id)

    assert _application_status(wf_env["engine"], app_id) == "WAITING_REVIEW"
    assert mock_account_api.account_count() == 0


def test_aggregate_requires_three_tasks(wf_env):
    """聚合节点：三路任务缺一路就标 NEEDS_MANUAL，不能拿不完整结果去定分。"""
    app_id = _make_application(wf_env["engine"], status="PROCESSING")
    state = {
        "application_id": app_id,
        "identity_result": {"status": "PASS"},
        "screening_result": {"status": "NO_MATCH"},
        "customer_profile_result": {"age": 30},
        "anomaly_result": {"contradiction": False},
        "parallel_results": [{"task": "sanctions_screening_worker", "status": "OK", "degraded": False}],
    }

    out = wf_env["nodes"].aggregate_results(state)

    assert out["workflow_status"] == "NEEDS_MANUAL"
    assert any("并行任务" in item for item in out["error_messages"])


# ---------------------------------------------------------------------------
# 四、职责边界：不写决策字段、不污染父状态、落库幂等
# ---------------------------------------------------------------------------

def test_stale_degraded_entry_is_ignored(wf_env):
    """
    补件重跑：上一轮的降级记录不得把本轮压成 NEEDS_MANUAL。

    历史背景：`parallel_results` 是追加 reducer，同一 thread 重跑时旧记录仍在状态里；
    如果聚合节点不区分轮次，一次失败就会让这条申请永远走人工。用 `run_token` 隔离。
    """
    app_id = _make_application(wf_env["engine"], status="PROCESSING")
    state = {
        "application_id": app_id,
        "run_token": "run-new",
        "identity_result": {"status": "PASS"},
        "screening_result": {"status": "NO_MATCH"},
        "customer_profile_result": {"age": 30, "purpose_length": 20},
        "anomaly_result": {"contradiction": False},
        "parallel_results": [
            # 上一轮的失败记录（token 不同，应被忽略）
            {"task": "sanctions_screening_worker", "status": "FAILED", "degraded": True,
             "run_token": "run-old"},
            # 本轮三路都成功
            {"task": "sanctions_screening_worker", "status": "OK", "degraded": False,
             "run_token": "run-new"},
            {"task": "customer_profile_worker", "status": "OK", "degraded": False,
             "run_token": "run-new"},
            {"task": "anomaly_check_worker", "status": "OK", "degraded": False,
             "run_token": "run-new"},
        ],
    }

    out = wf_env["nodes"].aggregate_results(state)

    assert out.get("workflow_status") != "NEEDS_MANUAL"
    assert "三路并行结果齐全" in out["processing_logs"][0]


def test_workers_do_not_write_decision_fields():
    """静态扫描：三个 worker 的源码里不得出现决策字段名（并行分支越权写决策是硬错误）。"""
    tree = ast.parse(NODES_FILE.read_text(encoding="utf-8"))
    offenders = {}

    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name not in WORKER_NODES:
            continue
        used = set()
        for child in ast.walk(node):
            if isinstance(child, ast.Constant) and isinstance(child.value, str):
                used.add(child.value)
            elif isinstance(child, ast.Name):
                used.add(child.id)
        hit = used & set(FORBIDDEN_WORKER_FIELDS)
        if hit:
            offenders[node.name] = sorted(hit)

    assert offenders == {}, f"worker 越权写决策字段：{offenders}"
    # 同时确认三个 worker 真的被扫到了，避免函数改名后这条测试变成空跑。
    defined = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    assert set(WORKER_NODES) <= defined


def test_low_risk_still_auto_opens(wf_env):
    """并行改造后低风险主路径不回退：0/LOW → COMPLETED / APPROVED / OPENED。"""
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)

    result = _run(wf_env, app_id)

    assert result["risk_score"] == 0
    assert result["risk_level"] == "LOW"
    assert result["workflow_status"] == "COMPLETED"
    assert result["final_decision"] == "APPROVED"
    assert result["account_status"] == "OPENED"
    assert result["rule_version"] == "risk-rules-v1.0"


def test_parent_state_has_no_subgraph_fields(wf_env):
    """父状态只保存三路结果，不保留子图中间字段（否则 checkpoint 会越存越大）。"""
    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)
    _run(wf_env, app_id)

    values = wf_env["graph"].get_workflow_state(app_id)["values"]
    for field in ("normalized_identity", "field_validation", "expiration_status",
                  "consistency_result", "provider_result", "candidate_pool",
                  "candidate_matches", "profile_features", "purpose_analysis"):
        assert field not in values, f"父状态被写入子图中间字段：{field}"
    # 但三路结果本身必须在。
    assert {"identity_result", "screening_result",
            "customer_profile_result", "anomaly_result"} <= set(values)


def test_verification_and_screening_rows_idempotent(wf_env):
    """核验/筛查明细落库幂等：同一申请重复执行不累积行数（重跑是常态）。"""
    nodes = wf_env["nodes"]
    app_id = _make_application(wf_env["engine"], status="PROCESSING")
    identity_state = {"application_id": app_id,
                      "extracted_information": _identity_payload()["extracted_information"]}
    screening_payload = {"application_id": app_id, "full_name": "王五"}

    for _ in range(2):
        nodes.identity_subgraph(identity_state)
        nodes.sanctions_screening_worker(screening_payload)

    with Session(wf_env["engine"]) as s:
        verifications = s.query(m.KycVerification).filter_by(application_id=app_id).all()
        screenings = s.query(m.KycScreening).filter_by(application_id=app_id).all()

    assert len(verifications) == 1
    assert verifications[0].check_type == "IDENTITY"
    assert verifications[0].status == "PASS"
    # NO_MATCH 时写一行摘要行（candidate_ref 为空），不应随重跑增长。
    assert len(screenings) == 1
    assert screenings[0].candidate_ref is None
    assert screenings[0].data_version == "mock-list-v1.0"


def test_parallel_events_written(wf_env):
    """事件时间线：派发节点与三个 worker 都要有 STARTED/SUCCEEDED，摘要不得含敏感原文。"""
    import re as _re

    app_id = _make_application(wf_env["engine"])
    _add_docs(wf_env["engine"], app_id)
    _run(wf_env, app_id)

    with Session(wf_env["engine"]) as s:
        rows = s.query(m.KycWorkflowLog).filter_by(application_id=app_id).all()

    names = {row.node_name for row in rows}
    assert "parallel_dispatch" in names
    assert set(WORKER_NODES) <= names
    for row in rows:
        text = f"{row.input_summary or ''}{row.output_summary or ''}"
        assert "赵一鸣" not in text
        assert not _re.search(r"1[3-9]\d{9}", text)
        assert not _re.search(r"\d{17}[\dXx]", text)


def test_node_names_and_doc_consistent():
    """父图节点清单必须包含三个 worker，且 workflow_design.md 逐字覆盖（文档一致性门禁）。"""
    names = _graph().NODE_NAMES
    assert set(WORKER_NODES) <= set(names)
    assert "parallel_dispatch" in names
    assert "screening_subgraph" not in names, "占位节点应已移除"

    text = DOCS_FILE.read_text(encoding="utf-8")
    for name in names:
        assert name in text, f"docs/workflow_design.md 缺少节点：{name}"
