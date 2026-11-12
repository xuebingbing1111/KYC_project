'''
工作流节点（M5 微任务 4 / 5 / 6 / 9，M6 微任务 3 / 6 / 7 / 8，M7 微任务 3 / 4）

节点分五类：
1. 前段直线节点：validate_application → extract_documents → check_document_complete；
2. 身份核验：identity_subgraph（M6 起调用真实身份子图，并幂等落 `kyc_verification`）；
3. 并行三支：parallel_dispatch（派发）→ fan_out_parallel（返回 3 个 Send）→
   sanctions_screening_worker / customer_profile_worker / anomaly_check_worker；
4. 风险与结果节点：aggregate_results / calculate_risk / generate_report；
5. 审批与收尾：manual_review / compliance_review（两级 interrupt）→
   generate_report / finalize_reject / request_materials，以及 mock_open_account /
   archive_result / account_exception。

M6 的三条并行硬约束（写在这里，改 worker 前先看）：
- **worker 只写自己的结果键 + `parallel_results` + `error_messages`**，
  绝不写 `risk_score / risk_level / final_decision / account_status`；
- **失败隔离**：单路异常必须在 worker 内部捕获并降级成保守结果
  （`UNAVAILABLE` / `contradiction=True`），不许把异常抛给图；
- **`Send` 只能由条件边路由函数（`fan_out_parallel`）返回**，不能由节点返回。

M7 的 interrupt 硬约束（改审批节点前先看）：
- LangGraph 恢复时会**从被中断节点的第一行重新执行**，所以 `interrupt()` 之前
  只允许「条件更新」这类幂等写（`mark_waiting_review` 命中 0 行即为幂等）；
- 任何 `INSERT`（审核任务、审核记录、审计）一律放在图暂停之后，由
  `services/review_service` 统一处理，节点内绝不写；
- 非法决定要 fail-loud（路由函数抛错），不允许静默走「通过」分支。

硬约束（写在每个节点里，改代码前先看这里）：
- **评分只走 `services/rules/risk_rules.assess`**，节点里不做任何加减分；
- **不默认放行**：服务不可用、结果缺失、核验非 PASS 一律留给路由转人工；
- **业务事实只写 MySQL**（通过 `SESSION_FACTORY` 拿会话）；Checkpointer 只由
  LangGraph 自己读写 SQLite，本模块完全不碰 `CHECKPOINT_DB`；
- **事件摘要脱敏**：只记录状态码与计数，姓名/证件号/用途原文一律不落日志；
- **可重跑**：开户用 `application_id` 幂等键，归档对已 COMPLETED 的申请不重复写。
'''
import functools
import json
import re
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Callable

from sqlalchemy import or_, update
from sqlalchemy.orm import Session

import backend.models as m
from backend.database.connection import SessionLocal, get_engine
from backend.integrations import mock_account_api
from backend.schemas.response import get_request_id
from backend.services import account_service, application_service, document_service
from backend.services.rules import risk_rules
from backend.utils.logger import get_logger, mask_sensitive
from langgraph.errors import GraphInterrupt
from langgraph.types import Send, interrupt

from backend.workflow.constants import PURPOSE_MIN_LENGTH, TEACHING_INPUT_SOURCE
from backend.workflow.routers import RUNNABLE_APPLICATION_STATUS
from backend.workflow.state import KYCState
from backend.workflow.subgraphs.identity import run_identity_subgraph
from backend.workflow.subgraphs.profile import run_profile_subgraph
from backend.workflow.subgraphs.screening import run_screening_subgraph

log = get_logger("kyc.workflow")

# 两级人工审核的阶段名与允许的决定（06 详设 §8.1）。
# 合规阶段刻意不含 ESCALATE：再往上没有第三级，允许它只会产生无法处理的任务。
STAGE_MANUAL = "KYC_MANUAL_REVIEW"
STAGE_COMPLIANCE = "KYC_COMPLIANCE_REVIEW"
MANUAL_DECISIONS: tuple[str, ...] = ("APPROVE", "REJECT", "RETURN", "ESCALATE")
COMPLIANCE_DECISIONS: tuple[str, ...] = ("APPROVE", "REJECT", "RETURN")

# 用途完整性阈值与教学输入标记统一放在 `workflow/constants.py`（画像子图也要用），
# 这里再导入是为了保持 `nodes.PURPOSE_MIN_LENGTH` 这一既有引用路径不变。
__all_constant_reexports__ = (PURPOSE_MIN_LENGTH, TEACHING_INPUT_SOURCE)

# 故障注入点：worker 通过这两个间接层调用子图，测试可 monkeypatch 成抛异常的函数，
# 用来验证「单路崩溃不拖垮整体」；生产代码不需要改它们。
SCREENING_RUNNER: Callable[[dict[str, Any]], dict[str, Any]] = run_screening_subgraph
PROFILE_RUNNER: Callable[[dict[str, Any]], dict[str, Any]] = run_profile_subgraph

# 三个并行任务的固定名称：既做事件节点名，也做 `parallel_results` 里的 task 标识。
PARALLEL_TASKS: tuple[str, ...] = (
    "sanctions_screening_worker",
    "customer_profile_worker",
    "anomaly_check_worker",
)


def _default_session_factory() -> Session:
    """生产默认会话工厂：绑定 config.DATABASE_URL 指向的 MySQL 业务库。"""
    return SessionLocal(bind=get_engine())


# 节点唯一的数据库入口。测试（以及将来的批量任务）可以替换它注入自己的会话，
# 从而做到「节点绝不连真实 MySQL」；不要在节点里直接调用 SessionLocal。
SESSION_FACTORY: Callable[[], Session] = _default_session_factory


def set_session_factory(factory: Callable[[], Session] | None) -> None:
    """替换节点会话工厂；传 None 恢复默认（生产代码不需要调用）。"""
    global SESSION_FACTORY
    SESSION_FACTORY = factory or _default_session_factory


@contextmanager
def _session():
    """打开一个业务库会话并保证关闭；异常时由外层节点统一处理。"""
    db = SESSION_FACTORY()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope():
    """
    供工作流层之外复用的会话上下文（审批服务在 `db` 未传入时用它）。

    为什么不各自新建 `SessionLocal`：节点的注入点只有一个 `SESSION_FACTORY`，
    测试只要替换这一个地方，就能保证「节点 + 审批服务」都不连真实 MySQL；
    多开一个入口就等于多一个测试漏网的口子。
    """
    with _session() as db:
        yield db


def _summarize(payload: dict[str, Any]) -> str:
    """
    把节点输入/输出压成可安全落库的一行摘要。

    只保留布尔、数字、计数和「全大写状态码」这类短值；姓名、用途、错误原文
    等自由文本统一替换成 `<text>`，最后再过一遍 `mask_sensitive` 兜底手机号/证件号。
    """
    safe: dict[str, Any] = {}
    for key, value in payload.items():
        if value is None or isinstance(value, (bool, int, float)):
            safe[key] = value
        elif isinstance(value, str):
            # 只有形如 PASS / PROCESSING / risk-rules-v1.0 的状态码才保留原文。
            safe[key] = value if len(value) <= 32 and re.fullmatch(r"[A-Za-z0-9_.\-]+", value) else "<text>"
        elif isinstance(value, (list, tuple)):
            safe[key] = f"len={len(value)}"
        elif isinstance(value, dict):
            safe[key] = f"keys={len(value)}"
        else:
            safe[key] = "<obj>"
    return mask_sensitive(json.dumps(safe, ensure_ascii=False))[:200]


def _write_event(application_id: str | None, node_name: str, event_type: str,
                 started_at: datetime, finished_at: datetime | None,
                 duration_ms: int | None, status: str | None,
                 reason_code: str | None, summary: str | None,
                 attempt: int = 1) -> None:
    """
    写一条 `kyc_workflow_log` 事件（MySQL 业务可读记录，不是 Checkpointer）。

    失败只记标准日志、不抛出：事件表写不进去不应该让整条业务链中断，
    对账会以业务表与图状态为准重新补齐事件。

    `attempt` 由装饰器按节点重入次数传入（06 详设 §11 要求），只做可观测，
    **不参与任何业务判断**——重试次数一旦被路由读取，故障就会改变业务行为。
    """
    try:
        with _session() as db:
            db.add(m.KycWorkflowLog(
                event_id=str(uuid.uuid4()),
                application_id=application_id or "UNKNOWN",
                thread_id=application_id,          # thread_id 恒等于 application_id
                node_name=node_name,
                event_type=event_type,
                started_at=started_at,
                finished_at=finished_at,
                duration_ms=duration_ms,
                attempt=attempt,
                status=status,
                reason_code=reason_code,
                input_summary=summary if event_type == "STARTED" else None,
                output_summary=summary if event_type != "STARTED" else None,
                request_id=get_request_id(),        # HTTP 上下文里有值，CLI 下为 None
            ))
            db.commit()
    except Exception as exc:  # noqa: BLE001 —— 事件写入失败不得影响业务流程
        log.warning("工作流事件写入失败 node=%s event=%s err=%s",
                    node_name, event_type, type(exc).__name__)


# 节点重入计数：键为 (application_id, node_name)，成功一次即清零。
# 为什么需要它：LangGraph 的 RetryPolicy 在节点函数**外面**重试，节点自己不知道是第几次；
# 又因为事件表要与重试次数对齐，所以在这里按「进入次数」累计。
# 只用来说明"这是第几次"，绝不参与业务判断（见 `_write_event` 的说明）。
_ATTEMPTS: dict[tuple[str, str], int] = {}


def _attempt_key(state: KYCState | None, node_name: str) -> tuple[str, str]:
    """构造重试计数键：同一申请的同名节点才共享计数。"""
    application_id = str((state or {}).get("application_id") or "UNKNOWN")
    return application_id, node_name


def log_node_event(node_name: str):
    """
    节点装饰器：记录 STARTED / SUCCEEDED / FAILED / INTERRUPTED 四种事件与耗时。

    为什么用装饰器而不是每个节点自己写：事件字段（attempt、request_id、脱敏摘要、
    耗时）在所有节点上完全一致，集中一处才能保证「不会漏记、不会记出敏感原文」。

    为什么要单独识别 `GraphInterrupt`（M7 实测踩到的坑）：`interrupt()` 在 LangGraph
    内部是靠抛 `GraphInterrupt` 实现的，而它继承 `Exception`。若按普通异常处理，
    每次正常暂停都会被记成 `FAILED / reason_code=GraphInterrupt`，事件表和统计全被污染。
    这里把它记成 `INTERRUPTED`（reason_code 用审核阶段名），再原样抛出交给 LangGraph。
    """
    def decorator(func: Callable[[KYCState], dict]):
        """包装单个节点函数；`functools.wraps` 保留原函数名，图里注册名不受影响。"""
        @functools.wraps(func)
        def wrapper(state: KYCState) -> dict:
            """执行节点并记录开始/结束事件；节点异常先记 FAILED 再原样抛出。"""
            application_id = (state or {}).get("application_id")
            key = _attempt_key(state, node_name)
            # 进入即计数：RetryPolicy 重试会重新调用本 wrapper，于是第二次就是 attempt=2。
            attempt = _ATTEMPTS.get(key, 0) + 1
            _ATTEMPTS[key] = attempt
            started_at = datetime.now()
            begin = time.perf_counter()
            _write_event(application_id, node_name, "STARTED", started_at,
                         None, None, None, None,
                         _summarize({"state_keys": sorted((state or {}).keys()),
                                     "attempt": attempt}),
                         attempt=attempt)
            try:
                result = func(state)
            except GraphInterrupt as exc:
                # 正常暂停：不是失败，记 INTERRUPTED 后交给 LangGraph 保存检查点。
                _write_event(application_id, node_name, "INTERRUPTED", started_at,
                             datetime.now(),
                             int((time.perf_counter() - begin) * 1000),
                             "WAITING_REVIEW", _interrupt_reason(exc),
                             _summarize({"paused": True}),
                             attempt=attempt)
                raise
            except Exception as exc:  # noqa: BLE001 —— 记完事件后原样抛出
                _write_event(application_id, node_name, "FAILED", started_at,
                             datetime.now(),
                             int((time.perf_counter() - begin) * 1000),
                             "FAILED", type(exc).__name__,
                             _summarize({"error": type(exc).__name__}),
                             attempt=attempt)
                raise
            _write_event(application_id, node_name, "SUCCEEDED", started_at,
                         datetime.now(),
                         int((time.perf_counter() - begin) * 1000),
                         result.get("workflow_status") or "OK",
                         result.get("current_step"),
                         _summarize(result or {}),
                         attempt=attempt)
            # 成功即清零：下一次业务重跑应该重新从 1 开始，而不是接着上次的计数。
            _ATTEMPTS.pop(key, None)
            return result
        return wrapper
    return decorator


def _interrupt_reason(exc: GraphInterrupt) -> str:
    """
    从 `GraphInterrupt` 里取出审核阶段名，作为 `INTERRUPTED` 事件的 reason_code。

    LangGraph 不同版本把中断参数放在 `args` 里的形态略有差异，所以这里做防御式提取：
    优先取 payload 的 `review_type`，取不到就退回节点名，绝不让日志代码自己抛异常。
    """
    try:
        for arg in getattr(exc, "args", ()) or ():
            candidates = arg if isinstance(arg, (list, tuple)) else [arg]
            for item in candidates:
                value = getattr(item, "value", item)
                if isinstance(value, dict) and value.get("review_type"):
                    return str(value["review_type"])
    except Exception:  # noqa: BLE001 —— 取不到就用兜底值，日志代码不能影响主流程
        pass
    return "REVIEW_PAUSED"


# ---------------------------------------------------------------------------
# 前段：校验 → 提取 → 完整性
# ---------------------------------------------------------------------------

@log_node_event("validate_application")
def validate_application(state: KYCState) -> dict:
    """
    校验申请节点。

    前置：入口只保证有 application_id。
    处理：确认申请存在、状态允许启动，并用条件更新把状态置为 PROCESSING；
          同时装载客户上下文（字段最小化，敏感值只放脱敏结果）。
    后继：状态为 PROCESSING 才继续，否则整条流程以 FAILED 结束。
    """
    application_id = state.get("application_id")
    if not application_id:
        return {"workflow_status": "FAILED",
                "error_messages": ["缺少 application_id，无法启动工作流"]}

    with _session() as db:
        row = db.get(m.KycApplication, application_id)
        if row is None:
            return {"workflow_status": "FAILED",
                    "error_messages": ["申请不存在，已终止工作流"]}
        if row.status not in RUNNABLE_APPLICATION_STATUS:
            # DRAFT 必须先提交；COMPLETED/FAILED 不允许无脑重跑，避免重复开户。
            return {"workflow_status": "FAILED",
                    "error_messages": [f"申请状态 {row.status} 不允许启动工作流"]}

        # 条件更新：只有状态仍在允许集合内才改成 PROCESSING，防并发双跑。
        updated = db.execute(
            update(m.KycApplication)
            .where(m.KycApplication.application_id == application_id,
                   m.KycApplication.status.in_(RUNNABLE_APPLICATION_STATUS))
            .values(status="PROCESSING",
                    version=m.KycApplication.version + 1)
        ).rowcount
        if updated != 1:
            db.rollback()
            return {"workflow_status": "FAILED",
                    "error_messages": ["申请状态已被并发修改，请刷新后重试"]}
        db.commit()

        customer = db.get(m.KycCustomer, row.customer_id)
        documents = document_service.list_documents(db, application_id)
        # to_out 会按 M3 的教学编码还原展示用姓名；姓名只在流程内用于名单比对。
        full_name = application_service.to_out(db, row).full_name or ""

        return {
            "customer_id": row.customer_id,
            "account_type": row.account_type,
            "account_purpose": row.purpose or "",
            "customer_name": full_name,
            "customer_info": {
                "age": row.age,
                "occupation": row.occupation,
                "phone_masked": row.phone_masked or (customer.phone_masked if customer else None),
                "purpose_length": len((row.purpose or "").strip()),
                "document_count": len(documents),
            },
            "workflow_status": "PROCESSING",
            # 每轮启动都换令牌：并行任务记录靠它区分「本次」与「历史轮次」，
            # 否则补件重跑时上一轮的 degraded 记录会把申请永久压成 NEEDS_MANUAL。
            "run_token": uuid.uuid4().hex,
            "current_step": "APPLICATION_VALIDATED",
            "processing_logs": [f"申请校验通过，资料 {len(documents)} 份，进入处理中"],
        }


def _teaching_id_masked(application_id: str) -> str:
    """
    生成教学用证件号掩码（只保留末 4 位形态）。

    教学项目不做 OCR，也没有真实证件号；这里用申请 id 派生一个稳定的掩码值，
    既满足模拟核验接口的字段完整性要求，又不引入任何真实个人信息。
    """
    tail = re.sub(r"[^0-9A-Za-z]", "", application_id)[-4:].upper()
    return f"****{tail}"


def build_extracted_information(full_name: str, application_id: str,
                                sample_fields: dict | None,
                                age: Any, occupation: Any, purpose: str) -> dict:
    """
    组装 `extracted_information`（V1.0.7 起字段可来自上传的教学样张）。

    两路来源，结论都确定可复现：
    1. `sample_fields` 非空 —— 资料命中教学模拟样张：证件号掩码、是否过期、
       姓名策略全部取自样张登记表，`input_source=M11_TEACHING_SAMPLE`；
       `doc_name_mode=FROM_APPLICATION` 表示证件姓名沿用申请表单（正常演示），
       `OVERRIDE` 则给出不同姓名，用来触发 KYC-004 姓名不一致。
    2. `sample_fields` 为空 —— 历史 PENDING 资料或未走 HTTP 上传的造数：
       回退 M5 的教学推定输入（申请 id 派生掩码、未过期、姓名一致），
       不推翻既有演示数据（PLAN_M11 决策点 8）。

    本函数**不读图片正文、不调 OCR / 大模型**，只消费确定性登记表；
    身份子图据此比对，最终结论仍由规则模块给出（DESIGN.md 硬约束 2）。
    """
    common = {
        "full_name": full_name,
        "age": age,
        "occupation": occupation,
        "purpose_length": len((purpose or "").strip()),
    }
    if sample_fields:
        # 正常样张沿用表单姓名，专门的「姓名不一致」样张才覆盖。
        if sample_fields.get("doc_name_mode") == "OVERRIDE":
            doc_name = sample_fields.get("doc_name_override") or full_name
        else:
            doc_name = full_name
        return {
            **common,
            "doc_name": doc_name,
            "id_number_masked": sample_fields["id_number_masked"],
            "doc_expired": bool(sample_fields["doc_expired"]),
            "input_source": sample_fields.get("input_source",
                                              document_service.TEACHING_SAMPLE_INPUT),
            "sample_id": sample_fields.get("sample_id"),
        }
    return {
        **common,
        "doc_name": full_name,
        "id_number_masked": _teaching_id_masked(application_id),
        "doc_expired": False,
        "input_source": TEACHING_INPUT_SOURCE,
    }


@log_node_event("extract_documents")
def extract_documents(state: KYCState) -> dict:
    """
    提取文档节点（V1.0.7：字段来自教学样张，仍不解析图片正文）。

    前置：申请校验通过。
    处理：读资料元数据生成 `uploaded_documents`；按 `file_hash` 找出命中的
          教学样张字段，与申请表单快照一起组装 `extracted_information`。
          没有样张字段（历史 PENDING 资料）时回退 M5 教学推定输入。
    后继：交给完整性检查节点。
    """
    application_id = state["application_id"]
    with _session() as db:
        row = db.get(m.KycApplication, application_id)
        docs = document_service.list_documents(db, application_id)
        # V1.0.7：第一次让「上传的文件」真正影响核验输入；无 OCR、无大模型。
        sample_fields = document_service.sample_fields_for(db, application_id)
        purpose = (row.purpose or "") if row is not None else ""
        age = row.age if row is not None else None
        occupation = row.occupation if row is not None else None

    uploaded = [
        {
            "doc_type": doc.doc_type,
            "file_name": doc.file_name,
            "review_status": doc.review_status,
            # 只留哈希前缀用于去重/对账提示，不落完整哈希，更不落文件内容。
            "file_hash_prefix": (doc.file_hash or "")[:8],
        }
        for doc in docs
    ]

    full_name = state.get("customer_name") or ""
    extracted = build_extracted_information(
        full_name, application_id, sample_fields, age, occupation, purpose,
    )
    source_note = (f"样张 {extracted['sample_id']}" if extracted.get("sample_id")
                   else "教学推定输入（历史/未识别资料）")
    return {
        "uploaded_documents": uploaded,
        "extracted_information": extracted,
        "current_step": "DOCUMENTS_EXTRACTED",
        "processing_logs": [
            f"资料提取完成：{len(uploaded)} 份（无 OCR，字段来源：{source_note}）"
        ],
    }


@log_node_event("check_document_complete")
def check_document_complete(state: KYCState) -> dict:
    """
    检查资料完整性节点。

    前置：提取完成。
    处理：复用 M3 的 `document_service.check_completeness`，按账户类型算缺失清单，
          规则只在那一处维护，节点不重复实现。
    后继：由 route_document_status 决定去核验还是去补件。
    """
    application_id = state["application_id"]
    with _session() as db:
        row = db.get(m.KycApplication, application_id)
        account_type = row.account_type if row is not None else state.get("account_type", "")
        completeness = document_service.check_completeness(db, application_id, account_type)

    missing = list(completeness.missing_documents)
    return {
        "document_complete": completeness.document_complete,
        "missing_documents": missing,
        "current_step": "DOCUMENT_CHECKED",
        "processing_logs": [
            "资料齐全，进入核验" if completeness.document_complete
            else f"资料缺失：{'、'.join(missing)}"
        ],
    }


@log_node_event("request_materials")
def request_materials(state: KYCState) -> dict:
    """
    请求补件节点（DESIGN §5.4 的恢复策略：不占用 interrupt 长等待）。

    前置：资料缺失或审核退回（RETURN）。
    处理：PROCESSING / WAITING_REVIEW → WAITING_CUSTOMER 的条件更新，写清缺失清单；
          审核退回时把审核意见并进理由，客户才知道该补什么；
          客户之后通过补件接口上传，由业务服务重新触发校验。
    后继：END（本次执行段结束）。
    """
    application_id = state["application_id"]
    missing = state.get("missing_documents") or []
    opinion = _latest_review_opinion(state)
    if missing:
        reason = "资料不齐，需补件：" + "、".join(missing)
    elif opinion:
        # 资料本来就齐，是审核退回：把审核意见写进理由，避免客户只看到「需补件」。
        reason = "审核退回，需补件：" + opinion
    else:
        reason = "审核退回，需补件"

    with _session() as db:
        db.execute(
            update(m.KycApplication)
            .where(m.KycApplication.application_id == application_id,
                   # 审核退回时申请正值 WAITING_REVIEW，一起纳入允许迁移的来源状态。
                   m.KycApplication.status.in_(("PROCESSING", "WAITING_REVIEW")))
            .values(status="WAITING_CUSTOMER",
                    current_review_stage=None,
                    # M8 结论落库：退回也是一次决定（DESIGN §5.1 的 RETURNED）。
                    # 与状态迁移放在同一条 UPDATE 里，避免"状态改了、结论没写"的半成品；
                    # 重跑时客户补件后申请回到 PROCESSING，新结论会覆盖这里的值。
                    final_decision="RETURNED",
                    decision_reason=reason,
                    version=m.KycApplication.version + 1)
        )
        db.commit()

    return {
        "workflow_status": "WAITING_CUSTOMER",
        "decision_reason": reason,
        "current_step": "WAITING_CUSTOMER",
        "processing_logs": [reason],
    }


# ---------------------------------------------------------------------------
# 身份核验：真实子图 + 明细落库
# ---------------------------------------------------------------------------

def _persist_verification(application_id: str, identity_result: dict[str, Any]) -> None:
    """
    幂等写一条身份核验明细（`kyc_verification`）。

    为什么「先删后插」：工作流允许重跑（补件后重新提交、故障恢复），
    如果只 insert 就会越积越多行，审核页会看到同一申请多条核验记录。
    这里按（application_id, check_type）删除旧行再写一行，保证明细唯一。

    `evidence_json` 只放布尔与掩码值：姓名原文、完整证件号一律不落库。
    """
    with _session() as db:
        (db.query(m.KycVerification)
         .filter_by(application_id=application_id, check_type="IDENTITY")
         .delete())
        db.add(m.KycVerification(
            verification_id=str(uuid.uuid4()),
            application_id=application_id,
            check_type="IDENTITY",
            status=identity_result.get("status") or "REVIEW",
            provider=identity_result.get("provider"),
            evidence_json={
                "evidence": identity_result.get("evidence") or {},
                "reason": identity_result.get("reason"),
                "force_manual": identity_result.get("force_manual"),
            },
        ))
        db.commit()


@log_node_event("identity_subgraph")
def identity_subgraph(state: KYCState) -> dict:
    """
    身份核验节点（M6：调用真实身份子图的 6 个节点）。

    前置：资料齐全。
    处理：把提取字段交给身份子图（规范化 → 字段校验 → 有效期 → 一致性 →
          模拟核验 → 汇总），子图结论 PASS / FAIL / REVIEW / UNAVAILABLE
          由 M4 模拟服务与子图规则共同决定，节点本身不重新判断；
          随后幂等写 `kyc_verification` 明细。
    后继：parallel_dispatch 派发三个并行任务。

    注意：身份非 PASS 时**不短路**后面的并行任务——审核员需要看到名单/画像/异常
    的完整证据；「不自动放行」由 `route_risk_status` 保证。
    """
    application_id = state["application_id"]
    result = run_identity_subgraph({
        "application_id": application_id,
        "extracted_information": state.get("extracted_information") or {},
    })
    identity_result = result["identity_result"]
    _persist_verification(application_id, identity_result)

    return {
        "identity_result": identity_result,
        "identity_status": result["identity_status"],
        "current_step": "IDENTITY_CHECKED",
        "processing_logs": [
            f"身份核验结果 {result['identity_status']}（{identity_result.get('provider')}）"
        ],
    }


# ---------------------------------------------------------------------------
# 并行三支：派发 → 三个 worker
# ---------------------------------------------------------------------------

def _task_entry(task: str, status: str, degraded: bool, note: str | None = None,
                run_token: str | None = None) -> dict[str, Any]:
    """
    构造一条并行任务记录（写进 `parallel_results`，用追加 reducer 合并）。

    三个 worker 各写自己的一条，`aggregate_results` 靠 `task` 统计任务数、
    靠 `degraded` 判断是否降级——所以字段名必须稳定，不要各写各的。
    `run_token` 标明这条记录属于哪一轮执行：同一申请补件重跑时，
    聚合节点只看本轮记录，避免上一轮的失败记录影响本轮判定。
    """
    entry: dict[str, Any] = {"task": task, "status": status, "degraded": degraded,
                             "run_token": run_token}
    if note:
        entry["note"] = note
    return entry


def _persist_screening(application_id: str, screening_result: dict[str, Any]) -> None:
    """
    幂等写名单筛查明细（`kyc_screening`）。

    每个候选一行（`candidate_ref` + `match_score` + 名单版本）；
    `NO_MATCH` / `UNAVAILABLE` 写一行 `candidate_ref=None` 的摘要行，
    保证「这次确实查过」这件事有据可查。

    与核验明细同样先删后插：重跑不得累积行数。
    """
    candidates = screening_result.get("candidates") or []
    with _session() as db:
        (db.query(m.KycScreening)
         .filter_by(application_id=application_id)
         .delete())
        for item in (candidates or [None]):
            db.add(m.KycScreening(
                screening_id=str(uuid.uuid4()),
                application_id=application_id,
                candidate_ref=(item or {}).get("candidate_ref"),
                match_score=(item or {}).get("similarity"),
                # 候选是否被人工核实由 M7 的审批流更新，这里固定 PENDING。
                review_status="PENDING",
                data_version=screening_result.get("list_version"),
            ))
        db.commit()


@log_node_event("parallel_dispatch")
def parallel_dispatch(state: KYCState) -> dict:
    """
    并行派发节点（M6-T08）。

    只做一件事：记下「已派发」与派发了哪三路，供事件时间线与排障使用。
    **不返回 Send**——LangGraph 的 `Send` 必须由条件边路由函数返回，
    节点返回 Send 会抛 `InvalidUpdateError`（已实测，见 PLAN_M6 边界 1）。
    后继：`fan_out_parallel` 决定目标节点。
    """
    return {
        "current_step": "PARALLEL_DISPATCHED",
        "processing_logs": ["三路并行任务已派发：名单筛查 / 客户画像 / 异常检查"],
    }


def fan_out_parallel(state: KYCState) -> list[Send]:
    """
    并行路由函数：返回 3 个 `Send`，把任务分发给三个 worker（M6-T08）。

    关键点（实测过的坑）：
    - **`Send` 的 payload 就是 worker 的全部输入**，worker 读不到父状态其他字段，
      所以每个任务要用的字段必须在这里显式带全；
    - 目标节点名必须与 `graph.py` 里注册的名字逐字一致，否则运行期才报错；
    - payload 只带最小必要字段，证件号只给掩码值，姓名仅因名单比对需要而传。
    """
    application_id = state.get("application_id")
    info = state.get("extracted_information") or {}
    customer_info = state.get("customer_info") or {}
    # 姓名的取法与 M5 一致：优先提取结果，其次客户上下文（都为空时名单子图会给 UNAVAILABLE）。
    full_name = info.get("full_name") or state.get("customer_name") or ""
    evidence = (state.get("identity_result") or {}).get("evidence") or {}
    # 本轮令牌：随 payload 传给 worker，worker 写回任务记录时带上，供聚合节点筛选。
    run_token = state.get("run_token")

    return [
        Send("sanctions_screening_worker", {
            "application_id": application_id,
            "full_name": full_name,
            "customer_info": customer_info,
            "run_token": run_token,
        }),
        Send("customer_profile_worker", {
            "application_id": application_id,
            "account_type": state.get("account_type"),
            "account_purpose": state.get("account_purpose") or "",
            "customer_info": customer_info,
            "extracted_information": info,
            "run_token": run_token,
        }),
        Send("anomaly_check_worker", {
            "application_id": application_id,
            "extracted_information": info,
            "customer_info": customer_info,
            # 只带布尔证据，不带证件号/姓名原文。
            "identity_status": state.get("identity_status"),
            "identity_evidence": {
                "name_consistent": evidence.get("name_consistent"),
                "doc_expired": evidence.get("doc_expired"),
            },
            "run_token": run_token,
        }),
    ]


@log_node_event("sanctions_screening_worker")
def sanctions_screening_worker(payload: dict[str, Any]) -> dict:
    """
    名单筛查 worker（并行分支 1，M6-T09）。

    前置：由 `fan_out_parallel` 派发，payload 含 `application_id / full_name / customer_info`。
    处理：调名单子图（5 节点）→ 幂等写 `kyc_screening` → 只写 `screening_result /
          screening_status / parallel_results / error_messages` 这些**自己的**字段。
    异常：捕获后降级为 `UNAVAILABLE`（绝不 `NO_MATCH`），并记 `FAILED` 任务记录；
          **不向图抛异常**，保证另外两路照常完成。
    """
    application_id = payload.get("application_id")
    task = "sanctions_screening_worker"
    try:
        result = SCREENING_RUNNER({
            "application_id": application_id,
            "full_name": payload.get("full_name") or "",
            "customer_info": payload.get("customer_info") or {},
        })
        screening_result = result["screening_result"]
        status = result["screening_status"]
        if application_id:
            _persist_screening(application_id, screening_result)
        return {
            "screening_result": screening_result,
            "screening_status": status,
            "parallel_results": [_task_entry(task, "OK", False, run_token=payload.get("run_token"))],
            # 注意：并行 worker **不写 current_step** —— 它是单值字段，
            # 三路同时写会触发 LangGraph 的 INVALID_CONCURRENT_GRAPH_UPDATE。
            "processing_logs": [f"名单筛查结果 {status}（{screening_result.get('list_version')}）"],
        }
    except Exception as exc:  # noqa: BLE001 —— 单路失败必须隔离，不能中断整条流程
        log.warning("名单筛查分支失败 app=%s err=%s", application_id, type(exc).__name__)
        degraded = {
            "status": "UNAVAILABLE",
            "provider": "unavailable-due-to-error",
            "list_version": None,
            "candidates": [],
            "reason": "名单筛查分支异常，已降级为不可用并转人工",
            "force_manual": True,
            "conclusion": "NEEDS_MANUAL_REVIEW",
            "degraded": True,
        }
        return {
            "screening_result": degraded,
            "screening_status": "UNAVAILABLE",
            "error_messages": [f"名单筛查分支异常（{type(exc).__name__}），已降级为 UNAVAILABLE 并转人工"],
            "parallel_results": [_task_entry(task, "FAILED", True, type(exc).__name__,
                                             payload.get("run_token"))],
            "processing_logs": ["名单筛查降级，等待人工复核"],
        }


@log_node_event("customer_profile_worker")
def customer_profile_worker(payload: dict[str, Any]) -> dict:
    """
    客户画像 worker（并行分支 2，M6-T09）。

    前置：payload 含 `application_id / account_type / account_purpose /
          customer_info / extracted_information`。
    处理：调画像子图（4 节点）→ 只写 `customer_profile_result` 与本任务记录。
    异常：降级为空画像（`degraded=True`，`purpose_length=0`），由聚合节点判
          NEEDS_MANUAL，**不允许拿空画像当低风险**。
    """
    application_id = payload.get("application_id")
    task = "customer_profile_worker"
    try:
        result = PROFILE_RUNNER({
            "application_id": application_id,
            "account_type": payload.get("account_type"),
            "account_purpose": payload.get("account_purpose") or "",
            "customer_info": payload.get("customer_info") or {},
            "extracted_information": payload.get("extracted_information") or {},
        })
        profile = result["customer_profile_result"]
        return {
            "customer_profile_result": profile,
            "parallel_results": [_task_entry(task, "OK", False, run_token=payload.get("run_token"))],
            # 同样不写 current_step（并行写单值字段会冲突）。
            "processing_logs": [f"客户画像完成（缺失 {len((profile.get('completeness') or {}).get('missing_fields') or [])} 项）"],
        }
    except Exception as exc:  # noqa: BLE001 —— 单路失败必须隔离
        log.warning("客户画像分支失败 app=%s err=%s", application_id, type(exc).__name__)
        degraded = {
            "age": None,
            "occupation": None,
            "account_type": payload.get("account_type"),
            # 0 会让 PURPOSE_INCOMPLETE 命中，从而拉高分数并要求人工——这是有意的保守默认。
            "purpose_length": 0,
            "doc_count": 0,
            "completeness": {"complete": False, "missing_fields": ["profile_unavailable"]},
            "degraded": True,
        }
        return {
            "customer_profile_result": degraded,
            "error_messages": [f"客户画像分支异常（{type(exc).__name__}），已降级并转人工"],
            "parallel_results": [_task_entry(task, "FAILED", True, type(exc).__name__,
                                             payload.get("run_token"))],
            "processing_logs": ["客户画像降级，等待人工复核"],
        }


def _detect_anomaly(payload: dict[str, Any]) -> dict[str, Any]:
    """
    异常/矛盾检查的纯规则（异常 worker 内部使用，不单独建子图）。

    检查项都是可解释的确定性判断：
    - 画像关键字段（年龄/职业）缺失；
    - 年龄不在 18~100 的合理区间；
    - 身份核验 FAIL（证件过期等确定性问题）；
    - 姓名与证件姓名不一致。
    任一命中即 `contradiction=True`（作为风险因素 INFO_CONTRADICTION 的输入）。
    """
    info = payload.get("extracted_information") or {}
    customer = payload.get("customer_info") or {}
    evidence = payload.get("identity_evidence") or {}

    age = customer.get("age") or info.get("age")
    occupation = customer.get("occupation") or info.get("occupation")
    missing = [key for key, value in (("age", age), ("occupation", occupation)) if not value]

    reasons: list[str] = []
    if missing:
        reasons.append("画像关键字段缺失：" + "、".join(missing))
    if age is not None:
        try:
            if not 18 <= int(age) <= 100:
                reasons.append("年龄不在 18~100 的合理区间")
        except (TypeError, ValueError):
            reasons.append("年龄字段格式异常")
    if payload.get("identity_status") == "FAIL":
        reasons.append("身份核验失败")
    if evidence.get("name_consistent") is False:
        reasons.append("申请姓名与证件姓名不一致")

    return {
        "contradiction": bool(reasons),
        "missing_fields": missing,
        "reason": "；".join(reasons) if reasons else "未发现明显异常",
        "rule_source": "anomaly-rule-v1.0",
    }


@log_node_event("anomaly_check_worker")
def anomaly_check_worker(payload: dict[str, Any]) -> dict:
    """
    异常与冲突检查 worker（并行分支 3，M6-T09）。

    前置：payload 含 `application_id / extracted_information / customer_info /
          identity_status / identity_evidence`。
    处理：跑确定性的矛盾规则（见 `_detect_anomaly`），只写 `anomaly_result` 与任务记录。
    异常：降级为 `contradiction=True`（保守方向），并记 FAILED 任务记录。
    """
    application_id = payload.get("application_id")
    task = "anomaly_check_worker"
    try:
        anomaly = _detect_anomaly(payload)
        return {
            "anomaly_result": anomaly,
            "parallel_results": [_task_entry(task, "OK", False, run_token=payload.get("run_token"))],
            "processing_logs": [f"异常检查完成，矛盾标记 {anomaly['contradiction']}"],
        }
    except Exception as exc:  # noqa: BLE001 —— 单路失败必须隔离
        log.warning("异常检查分支失败 app=%s err=%s", application_id, type(exc).__name__)
        return {
            "anomaly_result": {
                "contradiction": True,
                "missing_fields": [],
                "reason": "异常检查分支异常，按存在矛盾处理并转人工",
                "degraded": True,
            },
            "error_messages": [f"异常检查分支异常（{type(exc).__name__}），已降级并转人工"],
            "parallel_results": [_task_entry(task, "FAILED", True, type(exc).__name__,
                                             payload.get("run_token"))],
            "processing_logs": ["异常检查降级，等待人工复核"],
        }


# ---------------------------------------------------------------------------
# 汇总与风险
# ---------------------------------------------------------------------------

@log_node_event("aggregate_results")
def aggregate_results(state: KYCState) -> dict:
    """
    结果汇总节点（M6：增加并行任务数与降级校验）。

    前置：三个并行 worker 全部结束（LangGraph 会等三条边都到达才执行本节点）。
    处理：三项检查——① 四类结果是否都在；② 三路任务是否都上报过；
          ③ 是否有任务降级（`degraded=True`）。任一不满足就标记 NEEDS_MANUAL
          （**不完整或被降级的结果不能用来定分**），并写 error_messages。
    后继：calculate_risk；`route_risk_status` 会优先识别 NEEDS_MANUAL 转人工。

    注意：本节点只做「完整性校验」，不做任何评分与结论判断。
    """
    required = ("identity_result", "screening_result",
                "customer_profile_result", "anomaly_result")
    missing = [key for key in required if not state.get(key)]

    # 并行任务记录：只统计**本轮**（run_token 相同）的条目——
    # 同一申请补件重跑时，上一轮的 FAILED/degraded 记录不能影响本轮判定。
    token = state.get("run_token")
    entries = [item for item in (state.get("parallel_results") or [])
               if isinstance(item, dict) and item.get("run_token") == token]
    reported = {item.get("task") for item in entries if item.get("task")}
    missing_tasks = [task for task in PARALLEL_TASKS if task not in reported]
    degraded_tasks = [item.get("task") for item in entries if item.get("degraded")]

    summary = [
        {"node": key, "present": bool(state.get(key))}
        for key in required
    ]
    out: dict[str, Any] = {
        "parallel_results": summary,
        "current_step": "RESULTS_AGGREGATED",
    }

    problems: list[str] = []
    if missing:
        problems.append(f"缺少分支结果：{'、'.join(missing)}")
    if missing_tasks:
        problems.append(f"并行任务未上报：{'、'.join(missing_tasks)}")
    if degraded_tasks:
        problems.append(f"并行任务降级：{'、'.join(str(task) for task in degraded_tasks)}")

    if problems:
        out["workflow_status"] = "NEEDS_MANUAL"
        out["error_messages"] = [item + "，转人工复核" for item in problems]
        out["processing_logs"] = [f"结果不完整（{len(problems)} 项问题），已标记转人工"]
    else:
        out["processing_logs"] = [f"三路并行结果齐全（{len(reported)}/3），进入风险评估"]
    return out


def _build_factor_flags(state: KYCState) -> dict[str, bool]:
    """
    把核验/画像结果翻译成 DESIGN §9.2 的风险因素编码（只翻译，不打分）。

    缺结果时按「不确定即风险」处理：身份无结果 → IDENTITY_REVIEW_OR_UNAVAILABLE，
    保证不会因为字段缺失而得到 0 分低风险。
    """
    identity = state.get("identity_result") or {}
    screening = state.get("screening_result") or {}
    profile = state.get("customer_profile_result") or {}
    anomaly = state.get("anomaly_result") or {}
    evidence = identity.get("evidence") or {}
    identity_status = identity.get("status")

    return {
        "IDENTITY_FAIL": identity_status == "FAIL",
        "IDENTITY_REVIEW_OR_UNAVAILABLE": identity_status in ("REVIEW", "UNAVAILABLE")
        or identity_status is None,
        "SCREENING_POSSIBLE_MATCH": screening.get("status") == "POSSIBLE_MATCH",
        "NAME_MISMATCH": evidence.get("name_consistent") is False,
        "DOC_EXPIRED": evidence.get("doc_expired") is True,
        "PURPOSE_INCOMPLETE": (profile.get("purpose_length") or 0) < PURPOSE_MIN_LENGTH,
        "INFO_CONTRADICTION": bool(anomaly.get("contradiction")),
    }


@log_node_event("calculate_risk")
def calculate_risk(state: KYCState) -> dict:
    """
    风险评估节点：唯一允许写 `risk_score / risk_level` 的地方。

    前置：结果汇总完成。
    处理：`_build_factor_flags` 翻译因素 → `risk_rules.assess` 确定性计分 →
          追加一行 `kyc_risk_assessment`（含因素明细与规则版本）。
    后继：route_risk_status 决定自动继续还是人工。
    """
    application_id = state["application_id"]
    flags = _build_factor_flags(state)
    result = risk_rules.assess(flags)

    with _session() as db:
        db.add(m.KycRiskAssessment(
            assessment_id=str(uuid.uuid4()),
            application_id=application_id,
            score=result.score,
            level=result.level,
            # 同时留存「哪些因素被触发」与「每个因素多少分」，审核页可逐条解释。
            factors_json={"flags": {key: bool(value) for key, value in flags.items()},
                          "factors": result.factors_detail},
            rule_version=result.rule_version,
        ))
        db.commit()

    return {
        "risk_score": result.score,
        "risk_level": result.level,
        "risk_factors": [dict(item) for item in result.factors_detail],
        "rule_version": result.rule_version,
        "current_step": "RISK_CALCULATED",
        "processing_logs": [f"风险评分 {result.score}/{result.level}（{result.rule_version}）"],
    }


# ---------------------------------------------------------------------------
# 报告与收尾
# ---------------------------------------------------------------------------

def _record_decision(application_id: str, decision: str, reason: str | None) -> None:
    """
    把最终决定落到 `kyc_application`（M8 结论落库，补齐 M5~M7 只写 state 的遗留）。

    为什么必须有这一步：`DESIGN §5.3` 要求结论落库、分别展示；只写图状态时，
    「SQLite 丢了」就等于结论丢了，双存储对账也无从比对。

    幂等：`application_service.record_decision` 是条件 UPDATE，重复执行结果一致。
    归档后再调用会命中 0 行——这是有意的：历史结论不允许被重跑覆盖。
    """
    with _session() as db:
        application_service.record_decision(db, application_id, decision, reason)


def _mirror_account_status(application_id: str, status: str) -> None:
    """把账户状态镜像到申请表；`kyc_account` 仍是账户事实的唯一来源（M8）。"""
    with _session() as db:
        application_service.mirror_account_status(db, application_id, status)


@log_node_event("generate_report")
def generate_report(state: KYCState) -> dict:
    """
    生成报告节点（自动通过路径，或人工 APPROVE 之后）。

    前置：低风险 + 身份 PASS + 名单 NO_MATCH（自动），或人工/合规 APPROVE。
    处理：组装报告摘要，`final_decision=APPROVED`，并把结论落库（M8）；
          证据只放状态与计数，不写证件号、手机号、姓名等原文。
    后继：mock_open_account。注意「审批通过 ≠ 开户成功」，账户状态另行记录。
    """
    identity = state.get("identity_result") or {}
    screening = state.get("screening_result") or {}
    reason = "低风险且必要核验通过，同意开户"
    report = {
        "application_id": state["application_id"],
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "decision": "APPROVED",
        "reason": reason,
        "risk": {
            "score": state.get("risk_score"),
            "level": state.get("risk_level"),
            "rule_version": state.get("rule_version"),
            "factor_codes": [item.get("code") for item in state.get("risk_factors") or []],
        },
        "evidence_summary": {
            "identity": {"status": identity.get("status"), "provider": identity.get("provider")},
            "screening": {
                "status": screening.get("status"),
                "list_version": screening.get("list_version"),
                "candidate_count": len(screening.get("candidates") or []),
            },
            "documents": {"count": len(state.get("uploaded_documents") or [])},
        },
    }
    # 结论必须落库（M8）：放在 return 之前、开户之前，保证「通过」这件事先成为业务事实。
    _record_decision(state["application_id"], "APPROVED", reason)
    return {
        "final_decision": "APPROVED",
        "decision_reason": reason,
        "final_report": report,
        "current_step": "REPORT_GENERATED",
        "processing_logs": ["已生成审核报告摘要（含规则版本与证据摘要）"],
    }

@log_node_event("mock_open_account")
def mock_open_account(state: KYCState) -> dict:
    """
    模拟开户节点（M8 起改为走 `account_service`，不再直接调 mock）。

    前置：`final_decision == APPROVED`；未获批准直接跳过，绝不越权开户。
    处理：`account_service.open_account` 负责「先查本地 → 查外部幂等键 → 最多发一次」，
          并把结果落进 `kyc_account`；本节点只把状态镜像回申请表并映射进 state。
          账户事实的写入口只有 account_service 一处，节点不自己拼 account_status。
    后继：route_account_result 分流到 archive_result 或 account_exception。
    """
    application_id = state["application_id"]
    if state.get("final_decision") != "APPROVED":
        return {
            "account_status": "NOT_OPENED",
            "error_messages": ["未获得批准结论，不调用开户接口"],
            "current_step": "ACCOUNT_SKIPPED",
        }

    with _session() as db:
        result = account_service.open_account(db, application_id)
        # 申请表上的账户状态只是镜像（列表页免 JOIN），一致性由对账 C 类守住。
        application_service.mirror_account_status(db, application_id, result["status"])

    if result["status"] == "OPENED":
        return {
            "account_status": "OPENED",
            "account_reference": result["account_ref_masked"],
            "current_step": "ACCOUNT_OPENED",
            "processing_logs": [
                "模拟开户成功" + ("（幂等命中，未重复开户）" if result.get("idempotent_hit") else "")
            ],
        }

    # 超时/失败/结果未知都不重试成「成功」，也不伪造账户引用；交给异常分支归档待对账。
    # OPENING 与 OPEN_FAILED 的区别很重要：前者是"不知道开没开"，后者是"确定没开成"，
    # 对账的修复动作因此不同（前者查外部收敛，后者可以安全重发一次）。
    return {
        "account_status": result["status"],
        "account_reference": None,
        "error_messages": [f"模拟开户未成功：{result.get('reason')}"],
        "decision_reason": ("开户结果未知（调用超时），需人工对账"
                            if result["status"] == "OPENING"
                            else "开户未成功（服务返回失败），需人工对账"),
        "current_step": "ACCOUNT_FAILED",
    }


def _archive_application(application_id: str) -> None:
    """
    把申请归档为 COMPLETED 的内部工具。

    只在 PROCESSING / WAITING_REVIEW 时更新，已 COMPLETED 的申请不再改，
    保证节点重跑不会覆盖历史结论、也不会把状态反复来回改。
    """
    with _session() as db:
        db.execute(
            update(m.KycApplication)
            .where(m.KycApplication.application_id == application_id,
                   m.KycApplication.status.in_(("PROCESSING", "WAITING_REVIEW")))
            .values(status="COMPLETED",
                    version=m.KycApplication.version + 1)
        )
        db.commit()


@log_node_event("archive_result")
def archive_result(state: KYCState) -> dict:
    """
    归档成功结果节点。

    前置：开户返回 OPENED。
    处理：申请置 COMPLETED（`kyc_account` 落库与对账由 M8 负责，本节点不重复写）。
    后继：END。
    """
    _archive_application(state["application_id"])
    return {
        "workflow_status": "COMPLETED",
        "current_step": "ARCHIVED",
        "processing_logs": ["开户成功，结果已归档（申请置 COMPLETED）"],
    }


@log_node_event("account_exception")
def account_exception(state: KYCState) -> dict:
    """
    开户异常节点。

    前置：开户失败或超时。
    处理：申请同样归档 COMPLETED，但保留 `account_status=OPEN_FAILED` 与
          `final_decision=APPROVED`（允许 APPROVED + OPEN_FAILED，DESIGN §5.3），
          并明确标注「需人工对账」。
    后继：END。
    """
    _archive_application(state["application_id"])
    previous = state.get("decision_reason") or ""
    reason = (previous + "；" if previous else "") + "开户未成功，已归档，需人工对账"
    return {
        "workflow_status": "COMPLETED",
        "decision_reason": reason,
        "current_step": "ACCOUNT_EXCEPTION",
        "processing_logs": ["开户异常已归档，等待人工对账"],
    }


@log_node_event("finalize_reject")
def finalize_reject(state: KYCState) -> dict:
    """
    拒绝归档节点（M5 实现 + 单测，M7 接线到人工决策 REJECT 分支）。

    前置：人工审核给出 REJECT（M7 才会走到这里）。
    处理：先把结论落库（M8），再归档 COMPLETED；不调用开户接口。
          顺序不能反：归档后状态变 COMPLETED，结论的条件更新就不再命中。
    后继：END。
    """
    application_id = state["application_id"]
    reason = state.get("decision_reason") or "人工审核拒绝，申请归档"
    _record_decision(application_id, "REJECTED", reason)
    # 拒绝意味着账户从未开立：镜像 NOT_OPENED，前端列表不必猜「字段缺失」的含义。
    _mirror_account_status(application_id, "NOT_OPENED")
    _archive_application(application_id)
    return {
        "final_decision": "REJECTED",
        # 拒绝意味着账户从未开立：显式写 NOT_OPENED，前端与报告不必猜「字段缺失」的含义。
        "account_status": "NOT_OPENED",
        "workflow_status": "COMPLETED",
        "decision_reason": reason,
        "current_step": "REJECTED",
        "processing_logs": ["已按拒绝结论归档"],
    }


# ---------------------------------------------------------------------------
# 两级人工审批（M7）：唯一允许出现 interrupt 的地方
# ---------------------------------------------------------------------------

def write_resumed_event(application_id: str, node_name: str, resume_data: dict[str, Any]) -> None:
    """
    写一条 RESUMED 事件：把「谁在什么时候恢复了哪一级审批」记进事件表。

    与节点装饰器里的 INTERRUPTED 成对出现，前端进度页据此渲染
    「等待审核 → 审核已提交」的完整时间线；摘要只放决定码，不放意见原文。
    """
    now = datetime.now()
    decision = str(resume_data.get("decision") or "UNKNOWN").upper()
    _write_event(application_id, node_name, "RESUMED", now, now, 0,
                 "PROCESSING", decision,
                 _summarize({"decision": decision,
                             "task_id": resume_data.get("task_id")}))


def mark_waiting_review(application_id: str, stage: str) -> None:
    """
    把申请标记为「等待人工审核」并记录当前阶段，**幂等**。

    为什么必须幂等（M7-T04）：LangGraph 恢复时会从被中断节点的第一行重新执行，
    这个函数一定会被调用第二次。条件里带上状态白名单与 `current_review_stage`
    不相等判断，第二次命中 0 行，所以 status 与 version 都不会被重复推进。

    为什么条件里允许 WAITING_REVIEW：ESCALATE 离开一级时申请仍是 WAITING_REVIEW，
    进入二级时只需要把 stage 从 KYC_MANUAL_REVIEW 换成 KYC_COMPLIANCE_REVIEW，
    不重新走一次状态迁移（DESIGN §5.3：合规等待不新增申请状态）。
    """
    with _session() as db:
        db.execute(
            update(m.KycApplication)
            .where(
                m.KycApplication.application_id == application_id,
                # 只允许「未归档」的申请被标记：已 COMPLETED / FAILED 的一律不动。
                m.KycApplication.status.in_(("SUBMITTED", "PROCESSING",
                                            "WAITING_REVIEW", "WAITING_CUSTOMER")),
                # 阶段没变就 0 行：这就是重进节点时的幂等保护。
                or_(m.KycApplication.current_review_stage.is_(None),
                    m.KycApplication.current_review_stage != stage),
            )
            .values(status="WAITING_REVIEW",
                    current_review_stage=stage,
                    version=m.KycApplication.version + 1)
        )
        db.commit()


def resume_to_processing(application_id: str, stage: str) -> None:
    """
    审核结论已产生：把申请从「等待本级审核」带回 PROCESSING。

    条件限定 `current_review_stage == stage`，所以它只会清掉**自己这一级**的标记：
    二级审核期间一级节点即便被重跑，也不会误把合规阶段的标记抹掉。
    这里位于 interrupt 之后，属于「恢复安全」的写，不需要再考虑重复执行。
    """
    with _session() as db:
        db.execute(
            update(m.KycApplication)
            .where(m.KycApplication.application_id == application_id,
                   m.KycApplication.status == "WAITING_REVIEW",
                   m.KycApplication.current_review_stage == stage)
            .values(status="PROCESSING",
                    current_review_stage=None,
                    version=m.KycApplication.version + 1)
        )
        db.commit()


def _review_payload(state: KYCState, stage: str, allowed: tuple[str, ...]) -> dict[str, Any]:
    """
    组装待审摘要：只放等级、分数、因素编码与各类状态码。

    审核界面需要「为什么被拦下来」，但不需要姓名与证件号，所以这里一个原文都不放；
    事件日志与检查点都会存这份 payload，脱敏必须在源头做。
    """
    return {
        "application_id": state["application_id"],
        "review_type": stage,
        "risk_score": state.get("risk_score"),
        "risk_level": state.get("risk_level"),
        "rule_version": state.get("rule_version"),
        "factor_codes": [item.get("code") for item in state.get("risk_factors") or []],
        "identity_status": state.get("identity_status"),
        "screening_status": state.get("screening_status"),
        "allowed_decisions": list(allowed),
    }


def _history_entry(stage: str, review: dict[str, Any]) -> dict[str, Any]:
    """
    把一次审批的 resume 数据整理成可追加的历史条目。

    `review_history` 用追加 reducer，所以每次审批只增不改；意见截断到 200 字，
    避免把长篇自由文本写进检查点；证件号/姓名本来就不在 resume 数据里。
    """
    return {
        "stage": stage,
        "task_id": review.get("task_id"),
        "decision": review.get("decision"),
        "opinion": (review.get("opinion") or "")[:200],
        "reviewer_id": review.get("reviewer_id"),
        "decided_at": review.get("decided_at") or datetime.now().isoformat(timespec="seconds"),
    }


def _latest_review_opinion(state: KYCState) -> str:
    """取最近一条审批意见（RETURN 时写进补件理由，让客户知道要补什么）。"""
    for item in reversed(state.get("review_history") or []):
        if isinstance(item, dict) and item.get("opinion"):
            return str(item["opinion"])
    return ""


@log_node_event("manual_review")
def manual_review(state: KYCState) -> dict:
    """
    一级人工审核节点：置待审状态 → `interrupt(payload)` → 等 `Command(resume)`。

    前置：`route_risk_status` 判定需要人工（中高风险、核验非 PASS、结果缺失）。
    处理：`mark_waiting_review` 是**唯一**允许出现在 interrupt 之前的写，且幂等；
          暂停后由审批服务建任务，审核员提交决定时用同一 thread_id 恢复本节点。
    后继：`route_manual_review` 按决定分流（APPROVE / REJECT / RETURN / ESCALATE）。
    注意：本节点不写 `final_decision / account_status`，结论交给报告与归档节点。
    """
    application_id = state["application_id"]
    payload = _review_payload(state, STAGE_MANUAL, MANUAL_DECISIONS)

    # interrupt 之前只能做幂等写：这里是条件更新，重进时 0 行，不会重复推进 version。
    mark_waiting_review(application_id, STAGE_MANUAL)

    # 执行到此处图暂停；恢复时从函数第一行重来，并在同一位置拿到 resume 数据。
    review = interrupt(payload) or {}
    decision = str(review.get("decision") or "").upper()

    # 结论已产生：把申请带回 PROCESSING，后续节点据此给出最终状态。
    resume_to_processing(application_id, STAGE_MANUAL)

    return {
        "workflow_status": "PROCESSING",
        "current_review_stage": None,
        "manual_review_decision": decision,
        "review_history": [_history_entry(STAGE_MANUAL, {**review, "decision": decision})],
        "current_step": "MANUAL_REVIEW_COMPLETED",
        "processing_logs": [f"一级人工审核完成，决定 {decision or 'UNKNOWN'}"],
    }


@log_node_event("compliance_review")
def compliance_review(state: KYCState) -> dict:
    """
    二级（合规）审核节点：一级 `ESCALATE` 之后进入，同样用 interrupt 等待决定。

    前置：`route_manual_review` 收到 ESCALATE。
    处理：允许的决定只有 APPROVE / REJECT / RETURN（再往上没有第三级，
          `route_compliance_review` 收到 ESCALATE 会直接报错而不是放行）；
          payload 额外带 `escalated_from`，让合规主管看到一级的意见。
    后继：`route_compliance_review`。
    """
    application_id = state["application_id"]
    payload = _review_payload(state, STAGE_COMPLIANCE, COMPLIANCE_DECISIONS)
    # 一级意见是合规审核的判断依据，但只带决定与意见摘要，不带任何客户原文。
    history = [item for item in state.get("review_history") or [] if isinstance(item, dict)]
    if history:
        payload["escalated_from"] = {
            "stage": history[-1].get("stage"),
            "decision": history[-1].get("decision"),
            "opinion": (history[-1].get("opinion") or "")[:200],
        }

    mark_waiting_review(application_id, STAGE_COMPLIANCE)

    review = interrupt(payload) or {}
    decision = str(review.get("decision") or "").upper()

    resume_to_processing(application_id, STAGE_COMPLIANCE)

    return {
        "workflow_status": "PROCESSING",
        "current_review_stage": None,
        "compliance_review_decision": decision,
        "review_history": [_history_entry(STAGE_COMPLIANCE, {**review, "decision": decision})],
        "current_step": "COMPLIANCE_REVIEW_COMPLETED",
        "processing_logs": [f"合规审核完成，决定 {decision or 'UNKNOWN'}"],
    }
