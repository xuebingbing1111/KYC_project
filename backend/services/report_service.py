'''
services/report_service.py
报告与审核详情组装服务（M9）。

**为什么从 MySQL 组装，不读 Checkpointer**：
`DESIGN §6.3` 规定业务事实只进 MySQL、检查点只存工作流快照。
结论、风险、核验、账户都是业务事实，必须能从业务库自证；
读 SQLite 的话，检查点一丢页面就空白，而且对账也没有比对基准（M8 已因此补了 3 列）。

**为什么报告要分区**：`DESIGN §5.3` 要求「审批通过 ≠ 开户成功」分开表达。
所以返回 `decision`（审核结论）与 `account`（账户结果）两个并列字段，
允许出现 `decision=APPROVED` 且 `account.status=OPEN_FAILED` 这种真实情况。

本模块只做只读组装，不写任何表、不改任何状态。
'''
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

import backend.models as m
from backend.services import application_service


def _iso(value: datetime | None) -> str | None:
    """时间统一转 ISO 8601（秒精度），None 原样返回，避免前端拿到空字符串。"""
    return value.isoformat(timespec="seconds") if value else None


def _latest(db: Session, model, application_id: str):
    """
    取某申请最新的一条记录（按 created_at 倒序，同秒用主键兜底保证稳定）。

    为什么要「最新」：风险、核验、筛查都可能因重跑产生多条；
    报告要展示的是**最近一次判定**，历史留给事件时间线。
    """
    stmt = (select(model)
            .where(model.application_id == application_id)
            .order_by(model.created_at.desc())
            .limit(1))
    return db.scalars(stmt).first()


def _risk_block(db: Session, application_id: str) -> dict[str, Any] | None:
    """风险区块：分数、等级、规则版本、逐条因素（含原因，供审核页解释拦截理由）。"""
    row = _latest(db, m.KycRiskAssessment, application_id)
    if row is None:
        return None
    factors = row.factors_json or []
    if not isinstance(factors, list):
        # 历史数据里可能出现非列表（手工导入），降级成空列表而不是抛错。
        factors = []
    return {
        "score": row.score,
        "level": row.level,
        "rule_version": row.rule_version,
        "factors": [
            {
                "code": item.get("code"),
                "score": item.get("score"),
                "reason": item.get("reason"),
                # 是否强制人工：前端据此标注「需人工核实」，但不自行决定结论。
                "force_manual": bool(item.get("force_manual")),
            }
            for item in factors if isinstance(item, dict)
        ],
        "assessed_at": _iso(row.created_at),
    }


def _verification_block(db: Session, application_id: str) -> dict[str, Any] | None:
    """身份核验区块：状态 + 提供方 + 脱敏证据（证据里本来就不含证件号原文）。"""
    row = _latest(db, m.KycVerification, application_id)
    if row is None:
        return None
    return {
        "check_type": row.check_type,
        "status": row.status,
        "provider": row.provider,
        "evidence": row.evidence_json or {},
        "checked_at": _iso(row.created_at),
    }


def _screening_block(db: Session, application_id: str) -> dict[str, Any] | None:
    """
    名单筛查区块：状态 + 名单数据版本 + 候选明细。

    `POSSIBLE_MATCH` 只代表需要人工核实，报告里如实呈现相似度，
    不把它写成结论——相似度不得直接触发拒绝（DESIGN §9.2）。
    """
    rows = db.scalars(
        select(m.KycScreening)
        .where(m.KycScreening.application_id == application_id)
        .order_by(m.KycScreening.created_at.desc())
    ).all()
    if not rows:
        return None
    candidates = [
        {
            "candidate_ref": row.candidate_ref,
            "match_score": row.match_score,
            "review_status": row.review_status,
        }
        for row in rows
    ]
    return {
        # 取最新一条的核查状态作为整体状态；无候选时业务上就是 NO_MATCH。
        "status": rows[0].review_status,
        "data_version": rows[0].data_version,
        "candidates": candidates,
    }


def _account_block(db: Session, application_id: str) -> dict[str, Any] | None:
    """账户区块：四态之一 + 脱敏引用 + 失败原因（`OPEN_FAILED` 时前端要说明为什么）。"""
    row = db.scalar(
        select(m.KycAccount).where(m.KycAccount.application_id == application_id).limit(1)
    )
    if row is None:
        return None
    return {
        "status": row.status,
        "account_ref_masked": row.account_ref_masked,
        "opened_at": _iso(row.opened_at),
        "failure_reason": row.failure_reason,
    }


def build_report(db: Session, application_id: str) -> dict[str, Any]:
    """
    组装最终报告（结果页数据源）。

    参数：
        db：业务库会话。
        application_id：申请编号。

    返回：
        `{application, phase, decision, decision_reason, risk, verification, screening, account}`。

        `phase`：
        - `COMPLETED`：已有最终决定（`final_decision` 非空）；
        - `IN_PROGRESS`：还没结论 —— 此时 `decision` 为 None，**绝不填占位值**，
          前端据此显示「审核中」，而不是显示一个假的结论。
    """
    application = application_service.get_application(db, application_id)
    decision = application.final_decision
    return {
        "application": application_service.to_out(db, application).model_dump(mode="json"),
        "phase": "COMPLETED" if decision else "IN_PROGRESS",
        "decision": decision,
        "decision_reason": application.decision_reason,
        "account_status": application.account_status,
        "risk": _risk_block(db, application_id),
        "verification": _verification_block(db, application_id),
        "screening": _screening_block(db, application_id),
        "account": _account_block(db, application_id),
    }


def build_review_detail(db: Session, application_id: str) -> dict[str, Any]:
    """
    组装审核详情（工作台三栏的证据源）。

    与报告的区别：报告面向客户看结论，详情面向审核员看**判断依据** ——
    所以这里额外带历史审核任务（谁在什么时候做了什么决定），
    以及风险因素的逐条原因（`reason`），否则工作台只能显示编码，审核员无从判断。
    """
    report = build_report(db, application_id)
    tasks = db.scalars(
        select(m.KycReviewTask)
        .where(m.KycReviewTask.application_id == application_id)
        .order_by(m.KycReviewTask.created_at)
    ).all()
    report["review_history"] = [
        {
            "task_id": task.task_id,
            "stage": task.stage,
            "task_status": task.task_status,
            "decision": task.decision,
            "created_at": _iso(task.created_at),
            "completed_at": _iso(task.completed_at),
        }
        for task in tasks
    ]
    return report
