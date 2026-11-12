'''
api/workflow_api.py
工作流可观测接口（M9）：进度与事件。

两个接口都只读，不提供 start / resume —— `DESIGN §7.2` 明确「不开放」，
启动由 submit / 补件触发，恢复由审批接口触发。

**双存储分工在这里体现得最清楚**：
- 进度里的「当前节点 / 是否在等人工」读的是 SQLite 检查点（工作流快照）；
- 事件时间线读的是 MySQL `kyc_workflow_log`（业务可读记录）。
所以检查点丢了时，进度接口必须降级到「业务状态 + 最后事件」，
而不是 500 —— 历史演示数据的检查点本来就可能不在当前库里（M8 对账实测 5 条）。
'''
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import backend.models as m
from backend.database.connection import get_db
from backend.schemas.response import ok
from backend.services.application_service import ApplicationNotFound
from backend.utils import security

router = APIRouter(prefix="/api/kyc", tags=["workflows"])

# 中断 payload 里的阶段编码 → 给用户看的等待原因。
_STAGE_LABELS = {
    "KYC_MANUAL_REVIEW": "等待 KYC 审核员处理",
    "KYC_COMPLIANCE_REVIEW": "等待合规主管复核",
}


def _iso(value):
    """时间转 ISO 8601（秒精度）；None 原样返回。"""
    return value.isoformat(timespec="seconds") if value else None


def _read_snapshot(application_id: str) -> dict:
    """
    读图快照，任何异常都吞掉并标记不可用。

    为什么连异常都要吞：进度页是只读展示，SQLite 文件被删、被锁、
    甚至 langgraph 版本升级导致反序列化失败，都不应该让页面变成 500。
    """
    from backend.workflow import graph  # 惰性导入：避免 api ↔ workflow 循环引用

    try:
        state = graph.get_workflow_state(application_id)
        pending = graph.get_pending_interrupt(application_id)
    except Exception:  # noqa: BLE001 —— 可观测性不得反噬业务可用性
        return {"available": False}
    return {"available": bool(state.get("values")),
            "values": state.get("values") or {},
            "pending": pending}


@router.get("/workflows/{application_id}/status")
def get_workflow_status(application_id: str,
                        _: dict = Depends(security.require_application_owner),
                        db: Session = Depends(get_db)):
    """
    返回某申请的进度摘要：业务状态 + 图快照（若可用）+ 等待原因。

    字段说明：
    - `application_status`：来自 MySQL，**永远有值**（业务事实）；
    - `checkpoint_available`：图快照是否读得到；False 时其余节点字段为空，
      前端显示「节点信息不可用，仅展示业务状态」，不白屏；
    - `current_step` / `is_waiting`：来自检查点，仅用于展示；
    - `waiting_reason`：把「为什么停在这里」翻译成人话，前端不用拼字符串。
    """
    application = db.get(m.KycApplication, application_id)
    if application is None:
        raise ApplicationNotFound("申请不存在")

    snapshot = _read_snapshot(application_id)
    values = snapshot.get("values") or {}
    pending = snapshot.get("pending") or {}

    if not snapshot.get("available"):
        # 降级分支：检查点不可用时只讲业务状态，并把原因说清，别让用户以为是坏了。
        waiting_reason = "流程图快照不可用（可能已归档或被清理），当前仅显示业务状态"
    elif pending:
        stage = str((pending.get("payload") or {}).get("review_type") or "")
        waiting_reason = _STAGE_LABELS.get(stage, "等待人工处理")
    elif values.get("workflow_status") == "COMPLETED":
        waiting_reason = "流程已结束"
    else:
        waiting_reason = None

    last_event = db.scalar(
        select(m.KycWorkflowLog)
        .where(m.KycWorkflowLog.application_id == application_id)
        .order_by(m.KycWorkflowLog.started_at.desc())
        .limit(1)
    )

    return ok({
        "thread_id": application_id,          # thread_id 恒等于 application_id（硬约束）
        "application_id": application_id,
        "application_status": application.status,
        "final_decision": application.final_decision,
        "account_status": application.account_status,
        "current_review_stage": application.current_review_stage,
        "checkpoint_available": bool(snapshot.get("available")),
        "workflow_status": values.get("workflow_status"),
        "current_step": values.get("current_step"),
        "is_waiting": bool(pending),
        "waiting_reason": waiting_reason,
        "last_event_at": _iso(last_event.started_at) if last_event else None,
    })


@router.get("/workflows/{application_id}/events")
def list_workflow_events(application_id: str,
                         page: int = Query(1, ge=1),
                         page_size: int = Query(50, ge=1, le=200),
                         _: dict = Depends(security.require_application_owner),
                         db: Session = Depends(get_db)):
    """
    分页返回脱敏的节点事件（时间正序，配合时间线组件直接渲染）。

    刻意不返回 `input_summary / output_summary`：那是排障用的内部摘要，
    里面是状态键名与计数值，对客户没有意义，还容易泄露内部结构。
    审核页需要的话走 `/review-detail`（按角色鉴权）。
    """
    if db.get(m.KycApplication, application_id) is None:
        raise ApplicationNotFound("申请不存在")

    base = select(m.KycWorkflowLog).where(m.KycWorkflowLog.application_id == application_id)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(
        base.order_by(
            m.KycWorkflowLog.started_at,
            # 事件表时间精度是「秒」：同一节点常在同一秒内先 STARTED（finished_at 为空）
            # 再 SUCCEEDED（有值）。按 finished_at 排序可让 NULL（未结束）排在前，
            # 保证同一节点的「开始」出现在「结束」之前。
            m.KycWorkflowLog.finished_at,
            m.KycWorkflowLog.node_name,
        )
        .offset((page - 1) * page_size).limit(page_size)
    ).all()

    return ok({
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": [
            {
                "event_id": row.event_id,
                "node_name": row.node_name,
                "event_type": row.event_type,
                "status": row.status,
                "duration_ms": row.duration_ms,
                "attempt": row.attempt,
                "reason_code": row.reason_code,
                "started_at": _iso(row.started_at),
                "finished_at": _iso(row.finished_at),
            }
            for row in rows
        ],
    })
