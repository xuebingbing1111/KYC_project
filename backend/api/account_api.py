'''
api/account_api.py
模拟账户查询接口（M9）。

只读、只给管理员：账户是「审批通过之后」的结果，客户在自己的结果页看
（`GET /applications/{id}/report` 的 `account` 区块），不需要翻全量列表。
管理员用它做运营视角的对账与抽查，所以这里给分页 + 状态过滤。

不做的事：不提供「人工开户 / 人工改账户状态」接口 ——
账户状态只能由工作流的开户节点与对账的 `SYNC_ACCOUNT` 动作改，
开一个能改状态的 HTTP 口子等于绕过「不越权开户」这条硬约束。
'''
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import backend.models as m
from backend.database.connection import get_db
from backend.schemas.response import ok
from backend.utils import security

router = APIRouter(prefix="/api/kyc", tags=["accounts"])


@router.get("/accounts")
def list_accounts(page: int = Query(1, ge=1),
                  page_size: int = Query(10, ge=1, le=100),
                  status: str | None = Query(None, description="按账户状态过滤，如 OPENED"),
                  _: dict = Depends(security.require_role("ADMIN")),
                  db: Session = Depends(get_db)):
    """
    分页返回模拟账户（管理员视角）。

    `account_ref_masked` 落库时已脱敏（只留后四位），这里原样返回，
    再脱一次会把「脱敏后仍然可读」的信息也抹掉，反而不好排障。
    """
    base = select(m.KycAccount)
    if status:
        base = base.where(m.KycAccount.status == status.upper())
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(
        base.order_by(m.KycAccount.created_at.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).all()

    return ok({
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": [
            {
                "account_id": row.account_id,
                "application_id": row.application_id,
                "account_ref_masked": row.account_ref_masked,
                "status": row.status,
                "failure_reason": row.failure_reason,
                "opened_at": row.opened_at.isoformat(timespec="seconds") if row.opened_at else None,
                "created_at": row.created_at.isoformat(timespec="seconds") if row.created_at else None,
            }
            for row in rows
        ],
    })
