'''
api/statistics_api.py
管理端只读接口（M9）：统计聚合、审计日志、用户与角色。

三个接口都只给管理员，且**全部只读**：
- 统计只做 `GROUP BY` 聚合，不缓存、不落快照表 —— 教学项目的数据量下，
  每次实时算比维护一张「统计表」更不容易撒谎（数字与业务表永远一致）；
- 审计日志本来就是追加式记录，接口不允许改删；
- 用户列表只出 `username / role_code / status`，**绝不返回 password_hash**。

`GET /users` 是 `DESIGN §7.2` 22 条契约之外新增的第 23 条（V1.0.6）：
前端「用户与角色」页需要真实 RBAC 数据，否则只能在前端写死矩阵，
那等于让前端伪造权限信息。
'''
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import backend.models as m
from backend.database.connection import get_db
from backend.schemas.response import ok
from backend.utils import security

router = APIRouter(prefix="/api/kyc", tags=["statistics"])


def _distribution(db: Session, column) -> list[dict]:
    """
    对某一列做分组计数，返回 `[{key, count}]`，按数量倒序。

    空值不统计：`final_decision` 为 NULL 表示「还没有结论」，
    把它算进某个桶里会让「已决策数量」虚高。
    """
    rows = db.execute(
        select(column, func.count()).where(column.is_not(None)).group_by(column)
        .order_by(func.count().desc())
    ).all()
    return [{"key": key, "count": count} for key, count in rows]


@router.get("/statistics")
def get_statistics(_: dict = Depends(security.require_role("ADMIN")),
                   db: Session = Depends(get_db)):
    """
    统计面板数据：三个总数 + 三组分布。

    分组口径：
    - 决策分布看 `kyc_application.final_decision`（业务结论）；
    - 风险分布看 `kyc_risk_assessment.level`（规则模块的确定性结果）；
    - 账户分布看 `kyc_account.status`（四态）。
    三者来源不同表、不互相推导，避免「用结论反推风险」这种假数据。
    """
    pending_reviews = db.scalar(
        select(func.count()).select_from(m.KycReviewTask)
        .where(m.KycReviewTask.task_status == "PENDING")
    ) or 0
    opened_accounts = db.scalar(
        select(func.count()).select_from(m.KycAccount).where(m.KycAccount.status == "OPENED")
    ) or 0
    total_applications = db.scalar(
        select(func.count()).select_from(m.KycApplication)) or 0

    return ok({
        "total_applications": total_applications,
        "pending_reviews": pending_reviews,
        "opened_accounts": opened_accounts,
        "decision_distribution": _distribution(db, m.KycApplication.final_decision),
        "risk_distribution": _distribution(db, m.KycRiskAssessment.level),
        "account_distribution": _distribution(db, m.KycAccount.status),
    })


@router.get("/audit-logs")
def list_audit_logs(page: int = Query(1, ge=1),
                    page_size: int = Query(20, ge=1, le=100),
                    application_id: str | None = Query(None),
                    action: str | None = Query(None),
                    _: dict = Depends(security.require_role("ADMIN")),
                    db: Session = Depends(get_db)):
    """
    分页返回审计日志（时间倒序，最近的先看到）。

    审计只暴露操作人 ID、动作、结果与 request_id：
    这些足够追责与串联日志，又不含客户原文，符合「审计可查但不泄密」。
    """
    base = select(m.KycAuditLog)
    if application_id:
        base = base.where(m.KycAuditLog.application_id == application_id)
    if action:
        base = base.where(m.KycAuditLog.action == action.upper())

    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(
        base.order_by(m.KycAuditLog.created_at.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()

    return ok({
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": [
            {
                "audit_id": row.audit_id,
                "application_id": row.application_id,
                "operator_id": row.operator_id,
                "action": row.action,
                "result": row.result,
                "request_id": row.request_id,
                "created_at": row.created_at.isoformat(timespec="seconds") if row.created_at else None,
            }
            for row in rows
        ],
    })


@router.get("/users")
def list_users(_: dict = Depends(security.require_role("ADMIN")),
               db: Session = Depends(get_db)):
    """
    返回演示账号与角色（RBAC 矩阵的只读数据源）。

    不返回 `password_hash`，也不返回任何可用于登录的凭据 ——
    界面上只显示「谁是什么角色」，演示密码统一写在 README。
    """
    rows = db.execute(
        select(m.SysUser, m.SysRole)
        .join(m.SysUserRole, m.SysUserRole.user_id == m.SysUser.user_id)
        .join(m.SysRole, m.SysRole.role_id == m.SysUserRole.role_id)
        .order_by(m.SysUser.username)
    ).all()
    items = [
        {
            "user_id": user.user_id,
            "username": user.username,
            "status": user.status,
            "role_code": role.role_code,
            "role_name": role.role_name,
        }
        for user, role in rows
    ]
    return ok({"total": len(items), "items": items})
