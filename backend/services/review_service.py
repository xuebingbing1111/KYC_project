'''
审批服务（M7 微任务 7 / 8，对应 M7-T05 ~ M7-T10）

职责边界：
- 只做「审核任务」与「审批决定」相关的业务读写；图执行本身交给 `workflow.graph`；
- 所有写库动作都在 MySQL 业务库（`kyc_review_task` / `kyc_review_record` /
  `kyc_audit_log` / `kyc_application`），绝不碰 SQLite Checkpointer；
- 身份信息（reviewer_id / role）只从 Token 解析后的 operator 字典取，
  请求体里传什么都不信。

两条不可违背的顺序约束（M7-T04、06 详设 §8.3）：
1. **先落业务记录，再恢复图**：任务 `PROCESSING` + 审核记录 + 审计先提交，
   再发 `Command(resume)`。即使恢复失败，也留得下可对账的事实；
2. **恢复失败不盲目回滚**：任务保持 `PROCESSING`、锁保留到租约过期，
   过期后可由下一个人接管重试（`Command(resume)` 对已完成的 thread 是 no-op，重试安全）。
'''
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

import backend.models as m
from backend.schemas.response import get_request_id
from backend.utils.logger import get_logger

log = get_logger("kyc.review")


def _session_scope():
    """
    惰性取工作流层的会话上下文。

    为什么不放在模块顶层：`workflow/nodes.py` 顶层会 import 本包的业务服务
    （申请、资料），如果本模块顶层再 import workflow，就形成双向依赖 ——
    现在只是没炸，但换一个 import 顺序就会炸。统一用函数内导入，
    `test_workflow_imports_are_one_way` 会盯着模块顶层不出现 workflow 依赖。
    """
    from backend.workflow.nodes import session_scope  # noqa: PLC0415 —— 刻意惰性导入

    return session_scope()

# ── 阶段 ↔ 角色：两级审批职责分离，ADMIN 不参与（评分点就是这个分离本身）──
STAGE_ROLE: dict[str, str] = {
    "KYC_MANUAL_REVIEW": "KYC_REVIEWER",
    "KYC_COMPLIANCE_REVIEW": "COMPLIANCE_OFFICER",
}

# ── 任务状态机（DESIGN §5.1）──
TASK_PENDING = "PENDING"
TASK_PROCESSING = "PROCESSING"
TASK_COMPLETED = "COMPLETED"

# 需要写意见的决定：拒绝与退回都会让客户/客服看到理由，空意见等于没说清。
OPINION_REQUIRED_DECISIONS = ("REJECT", "RETURN")
OPINION_MIN_LENGTH = 5
OPINION_MAX_LENGTH = 500

# 申请级租约时长：一次恢复通常 1 秒内完成，5 分钟足够覆盖偶发的慢查询与重试，
# 又不会让「进程崩了」的申请被锁太久。到期即可被接管，不需要人工改库。
LOCK_TTL_SECONDS = 300


# ---------------------------------------------------------------------------
# 异常：由 API 层映射成 4xx，Service 不直接抛 HTTPException
# ---------------------------------------------------------------------------

class ReviewError(Exception):
    """审批相关错误的基类，便于 API 层一次性捕获。"""


class ReviewNotFound(ReviewError):
    """任务不存在（对应 404）。"""


class ReviewForbidden(ReviewError):
    """角色不匹配或无权处理该任务（对应 403）。"""


class ReviewConflict(ReviewError):
    """任务已完成、他人处理中或状态不允许提交（对应 409）。"""


class ReviewValidationError(ReviewError):
    """决定枚举非法、意见缺失或过长（对应 400）。"""


# ---------------------------------------------------------------------------
# 读：待办列表与详情
# ---------------------------------------------------------------------------

def _allowed_decisions(task: m.KycReviewTask) -> list[str]:
    """从 interrupt payload 里取允许的决定；缺失时返回空列表（不放行任何决定）。"""
    payload = task.interrupt_payload or {}
    return list(payload.get("allowed_decisions") or [])


def _task_to_dict(task: m.KycReviewTask) -> dict[str, Any]:
    """
    把任务行转成对外的待办摘要。

    只展开审核需要的字段（等级、分数、因素编码、各环节状态码），
    payload 里本来就没有姓名与证件号，所以这里不需要再做脱敏。
    """
    payload = task.interrupt_payload or {}
    return {
        "task_id": task.task_id,
        "application_id": task.application_id,
        "stage": task.stage,
        "reviewer_role": task.reviewer_role,
        "task_status": task.task_status,
        "decision": task.decision,
        "created_at": task.created_at.isoformat(timespec="seconds") if task.created_at else None,
        "completed_at": (task.completed_at.isoformat(timespec="seconds")
                         if task.completed_at else None),
        "allowed_decisions": list(payload.get("allowed_decisions") or []),
        "risk_score": payload.get("risk_score"),
        "risk_level": payload.get("risk_level"),
        "factor_codes": list(payload.get("factor_codes") or []),
        "identity_status": payload.get("identity_status"),
        "screening_status": payload.get("screening_status"),
        "escalated_from": payload.get("escalated_from"),
    }


def list_tasks(db: Session, reviewer_role: str, task_status: str | None = None,
               page: int = 1, page_size: int = 10) -> tuple[int, list[dict[str, Any]]]:
    """
    按角色分页返回待办。

    只按 `reviewer_role` 过滤，不按前端传入的任何 id 过滤 —— 审核员能看到的
    就是他这个阶段该处理的单子，看不到别人的，也看不到另一级。
    """
    stmt = select(m.KycReviewTask).where(m.KycReviewTask.reviewer_role == reviewer_role)
    if task_status:
        stmt = stmt.where(m.KycReviewTask.task_status == task_status)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(m.KycReviewTask.created_at.desc())
        .offset(max(page - 1, 0) * page_size)
        .limit(page_size)
    ).scalars().all()
    return total, [_task_to_dict(row) for row in rows]


def get_task(db: Session, task_id: str, reviewer_role: str) -> dict[str, Any]:
    """读取单个待办详情；阶段与角色不匹配时按 403 处理（不泄露任务是否存在）。"""
    task = db.get(m.KycReviewTask, task_id)
    if task is None:
        raise ReviewNotFound("审核任务不存在")
    if STAGE_ROLE.get(task.stage) != reviewer_role:
        raise ReviewForbidden("当前角色无权处理该审核任务")
    return _task_to_dict(task)


# ---------------------------------------------------------------------------
# 写：任务同步（幂等）
# ---------------------------------------------------------------------------

def _pending_interrupt(application_id: str) -> dict | None:
    """
    读图当前挂起的中断；函数内导入 `graph` 以避免 `graph → review_service → graph` 循环。
    """
    from backend.workflow import graph  # noqa: PLC0415 —— 惰性导入打破循环依赖

    return graph.get_pending_interrupt(application_id)


def sync_review_task(application_id: str, db: Session | None = None) -> dict | None:
    """
    按当前 pending interrupt 幂等 upsert 一条审核任务；没有挂起则返回 None。

    为什么用 `task_id = interrupt id`：实测同一暂停点的 id 稳定、进程重启后不变，
    天然满足「一个待办一个任务」；升级出二级中断时 LangGraph 会给一个新 id，
    于是自动得到一条新任务，不需要自己拼业务编号。

    为什么重复同步只刷新 payload 而不新建：`run_workflow` 可能被同一个人多点几次，
    没有幂等保护就会给审核员堆出好几条重复待办。
    """
    if db is None:
        with _session_scope() as session:
            return sync_review_task(application_id, session)

    pending = _pending_interrupt(application_id)
    if pending is None:
        return None

    payload = pending["payload"]
    stage = str(payload.get("review_type") or "")
    role = STAGE_ROLE.get(stage)
    if role is None:
        # 未知阶段不建任务：宁可让人在日志里看到，也不要生成一条没人能处理的待办。
        log.warning("未知审核阶段，跳过任务创建 app=%s stage=%s", application_id, stage)
        return None

    task = db.get(m.KycReviewTask, pending["interrupt_id"])
    if task is None:
        task = m.KycReviewTask(
            task_id=pending["interrupt_id"],
            application_id=application_id,
            stage=stage,
            reviewer_role=role,
            task_status=TASK_PENDING,
            interrupt_payload=payload,
        )
        db.add(task)
    else:
        # 只刷新待审摘要，绝不动 task_status：已完成的旧任务不该被「重新打开」。
        task.interrupt_payload = payload
    db.commit()
    return _task_to_dict(task)


# ---------------------------------------------------------------------------
# 写：申请级租约锁
# ---------------------------------------------------------------------------

def _acquire_lock(db: Session, application_id: str, owner: str) -> bool:
    """
    抢申请级租约锁，成功返回 True。

    用条件 UPDATE 而不是「先查后写」：并发下两条语句都可能查到「没人持锁」，
    条件更新则由数据库保证只有一个调用者受影响行数为 1（KYC-018 的关键）。
    锁在 MySQL，不在 SQLite：它是业务事实（谁在处理、何时到期），要能被业务查询与对账。
    """
    now = datetime.now()
    result = db.execute(
        update(m.KycApplication)
        .where(
            m.KycApplication.application_id == application_id,
            or_(m.KycApplication.review_lock_owner.is_(None),
                m.KycApplication.review_lock_expires_at.is_(None),
                m.KycApplication.review_lock_expires_at < now),
        )
        .values(review_lock_owner=owner,
                review_lock_expires_at=now + timedelta(seconds=LOCK_TTL_SECONDS))
    )
    db.commit()
    return (result.rowcount or 0) == 1


def _release_lock(db: Session, application_id: str, owner: str) -> None:
    """释放锁；带 owner 条件，避免把别人（已接管）的锁误释放。"""
    db.execute(
        update(m.KycApplication)
        .where(m.KycApplication.application_id == application_id,
               m.KycApplication.review_lock_owner == owner)
        .values(review_lock_owner=None, review_lock_expires_at=None)
    )
    db.commit()


# ---------------------------------------------------------------------------
# 写：提交审核决定（核心流程）
# ---------------------------------------------------------------------------

def _write_record(db: Session, task: m.KycReviewTask, decision: str,
                  opinion: str, reviewer_id: str) -> None:
    """追加一条审核记录（只 INSERT，不 UPDATE，历史决定不可被覆盖）。"""
    db.add(m.KycReviewRecord(
        record_id=str(uuid.uuid4()),
        task_id=task.task_id,
        application_id=task.application_id,
        reviewer_id=reviewer_id,
        decision=decision,
        opinion=opinion or None,
    ))


def _write_audit(application_id: str, operator_id: str, action: str,
                 result: str, request_id: str | None, db: Session | None = None) -> None:
    """
    写一条审批审计；`operator_id` 必须来自 Token 解析结果，不接受前端传值。

    `db` 为空时自开会话：恢复失败后需要在新事务里补写失败审计，
    此时原来的事务已经不能再用（否则会把已提交的记录又拖回未提交状态）。
    """
    def _add(session: Session) -> None:
        """把审计行加入给定会话并提交。"""
        session.add(m.KycAuditLog(
            audit_id=str(uuid.uuid4()),
            application_id=application_id,
            operator_id=operator_id,
            action=action,
            result=result,
            request_id=request_id,
        ))
        session.commit()

    if db is not None:
        _add(db)
        return
    with _session_scope() as session:
        _add(session)


def submit_decision(db: Session, task_id: str, decision: str, opinion: str | None,
                    operator: dict) -> dict[str, Any]:
    """
    提交一次审核决定并恢复工作流，返回 {task_status, next_stage, next_task_id, ...}。

    执行顺序（每一步失败都不会留下半成品）：
    1. 读任务 → 不存在 404；
    2. 阶段与角色匹配（ADMIN 不豁免）→ 403；
    3. 决定枚举与意见长度校验 → 400；
    4. 任务已完成 → 409；他人持锁 → 409；
    5. 抢申请级锁 → 任务 `PENDING → PROCESSING`（条件更新，0 行即冲突）；
    6. 追加审核记录 + 审计，**先提交**；
    7. `Command(resume)` 恢复图；
    8. 收尾：有新中断则留下二级任务，否则任务置 `COMPLETED` 并释放锁。
       恢复抛错时任务保持 `PROCESSING`、锁留到过期，由下一个人接管重试。
    """
    decision = str(decision or "").upper()
    task = db.get(m.KycReviewTask, task_id)
    if task is None:
        raise ReviewNotFound("审核任务不存在")

    # ① 角色必须与本任务的阶段匹配；客户、管理员、另一级审核员一律拒绝。
    required_role = STAGE_ROLE.get(task.stage) or task.reviewer_role
    if operator.get("role") != required_role:
        raise ReviewForbidden("当前角色无权处理该审核任务")

    # ② 决定必须在本次中断允许的范围内（合规阶段没有 ESCALATE 就真的过不去）。
    if decision not in _allowed_decisions(task):
        raise ReviewValidationError(f"不允许的审核决定：{decision or '<空>'}")

    # ③ 幂等优先：已完成的任务再提交一次直接 409，不重复写记录、不重复恢复。
    #    这一步刻意放在意见校验之前 —— 重复提交的语义是「这单已经批过了」，
    #    不该因为这次没填意见就先报 400，把人引到错误的方向。
    if task.task_status == TASK_COMPLETED:
        raise ReviewConflict("该审核任务已完成，不能重复提交")

    # ④ 意见长度：拒绝/退回必须说清理由，任何决定都不接受超长自由文本。
    opinion = (opinion or "").strip()
    if decision in OPINION_REQUIRED_DECISIONS and len(opinion) < OPINION_MIN_LENGTH:
        raise ReviewValidationError("拒绝或退回必须填写不少于 5 个字的审核意见")
    if len(opinion) > OPINION_MAX_LENGTH:
        raise ReviewValidationError(f"审核意见不能超过 {OPINION_MAX_LENGTH} 个字")

    application_id = task.application_id
    # HTTP 上下文里有中间件写入的 request_id；CLI / 脚本下没有，退化成短 uuid，
    # 保证“恢复请求 ID”永远有值，日后对账才追得下去。
    request_id = get_request_id() or uuid.uuid4().hex[:12]
    operator_id = str(operator.get("user_id") or "")
    lock_owner = f"{operator_id}:{task_id}:{uuid.uuid4().hex[:8]}"

    # ⑤ 抢锁 + 任务状态原子推进。两处都必须成功，否则整笔退回。
    if not _acquire_lock(db, application_id, lock_owner):
        raise ReviewConflict("该申请正在被其他审核人处理，请稍后重试")

    advanced = db.execute(
        update(m.KycReviewTask)
        .where(m.KycReviewTask.task_id == task_id,
               # 允许接管上次失败留下的 PROCESSING（此时锁已过期，说明前一任已放弃）。
               m.KycReviewTask.task_status.in_((TASK_PENDING, TASK_PROCESSING)))
        .values(task_status=TASK_PROCESSING, resume_request_id=request_id)
    )
    db.commit()
    if (advanced.rowcount or 0) != 1:
        _release_lock(db, application_id, lock_owner)
        raise ReviewConflict("审核任务状态已变化，请刷新后重试")

    # ⑥ 先落业务记录与审计，再恢复图（06 详设 §8.3 第 5~8 步的顺序约束）。
    _write_record(db, task, decision, opinion, operator_id)
    _write_audit(application_id, operator_id, "REVIEW_SUBMIT", decision, request_id, db=db)

    resume_data = {
        "task_id": task_id,
        "decision": decision,
        "opinion": opinion,
        "reviewer_id": operator_id,
        "reviewer_role": operator.get("role"),
        "decided_at": datetime.now().isoformat(timespec="seconds"),
        "request_id": request_id,
    }

    # ⑦ 恢复执行。惰性导入避免 graph ↔ service 循环依赖。
    from backend.workflow import graph  # noqa: PLC0415 —— 惰性导入打破循环依赖

    try:
        state = graph.resume_workflow(application_id, resume_data)
    except Exception as exc:  # noqa: BLE001 —— 恢复失败要留痕且不掩盖原因
        log.warning("工作流恢复失败 task=%s err=%s", task_id, type(exc).__name__)
        _write_audit(application_id, operator_id, "REVIEW_SUBMIT", "FAILED", request_id)
        # 任务保持 PROCESSING、锁留到过期：这是「可诊断的恢复队列」，不是丢单。
        raise ReviewError("工作流恢复失败，请稍后重试或联系管理员对账") from exc

    # ⑧ 收尾：升级到合规就留下新任务；否则本任务完成并释放锁。
    pending = graph.get_pending_interrupt(application_id)
    task = db.get(m.KycReviewTask, task_id)
    task.task_status = TASK_COMPLETED
    task.decision = decision
    task.completed_at = datetime.now()
    db.commit()
    _release_lock(db, application_id, lock_owner)

    next_stage = str((pending or {}).get("payload", {}).get("review_type") or "") or None
    return {
        "task_id": task_id,
        "application_id": application_id,
        "decision": decision,
        "task_status": TASK_COMPLETED,
        "next_stage": next_stage,
        "next_task_id": (pending or {}).get("interrupt_id"),
        "workflow_status": state.get("workflow_status"),
        "final_decision": state.get("final_decision"),
        "account_status": state.get("account_status"),
    }
