'''
双存储对账服务（M8 微任务 8 / 9，对应 PLAN_M8.md §六）

背景（DESIGN §6.3 / 06 详设 §9）：业务事实在 MySQL，图执行快照在 SQLite Checkpointer，
两者**不共享事务**，所以必然存在短暂的、甚至永久的不一致。本模块的职责是：
1. `scan()`：把不一致**列出来**，不改任何数据（只读）；
2. `fix()`：按**显式指定**的动作修复一条，并写审计。

三条纪律：
- **不自动批量修复**：教学项目里"自动修"最容易把一次事故放大成一片；
- **动作必须与问题类型匹配**：越权开户（`ACCOUNT_WITHOUT_APPROVAL`）只能人工查，不接受任何自动动作；
- **修复也要留痕**：每修一条写一行 `kyc_audit_log`（`action=RECONCILE_FIX`），失败也写。
'''
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

import backend.models as m
from backend import config
from backend.services import account_service, application_service

# 五类问题（判定条件见 PLAN_M8 §六）。
ISSUE_CODES = (
    "WORKFLOW_STALLED",
    "STALE_REVIEW_TASK",
    "APPROVED_WITHOUT_ACCOUNT",
    "ACCOUNT_WITHOUT_APPROVAL",
    "OPENING_TOO_LONG",
)

# 三个显式修复动作；没有"自动推断"，调用方必须自己说要修什么。
FIX_ACTIONS = ("RERUN_WORKFLOW", "RELEASE_LOCK", "SYNC_ACCOUNT")

# 问题 → 允许的修复动作。None 表示**只能人工处理**（越权开户属于这一档）。
_ACTION_BY_CODE: dict[str, str | None] = {
    "WORKFLOW_STALLED": "RERUN_WORKFLOW",
    "STALE_REVIEW_TASK": "RELEASE_LOCK",
    "APPROVED_WITHOUT_ACCOUNT": "SYNC_ACCOUNT",
    "OPENING_TOO_LONG": "SYNC_ACCOUNT",
    "ACCOUNT_WITHOUT_APPROVAL": None,
}

# 需要检查「图是否真的在等」的申请状态：只有这两个状态才允许长时间停留。
_PENDING_STATES = ("PROCESSING", "WAITING_REVIEW")


def _pending_interrupt(application_id: str) -> dict | None:
    """
    读 Checkpointer 里的挂起中断（惰性导入，避免 services ↔ workflow 顶层成环）。

    对从未启动过工作流的申请，`get_state` 返回空快照而不是报错，
    所以调用方拿到 `None` 就代表「没有可恢复的下一步」。
    """
    from backend.workflow import graph  # noqa: PLC0415 —— 惰性导入打破循环依赖

    return graph.get_pending_interrupt(application_id)


def _issue(code: str, application_id: str, detail: str) -> dict:
    """构造一条问题记录；`suggested_action` 为 None 表示只能人工处理。"""
    return {
        "code": code,
        "application_id": application_id,
        "detail": detail,
        "suggested_action": _ACTION_BY_CODE[code],
    }


def scan(db: Session, limit: int = 200) -> dict:
    """
    只读扫描五类不一致，返回 `{"scanned": n, "issues": [...]}`。

    不写任何表、不改任何状态：`test_reconcile_scan_is_read_only` 用「前后快照相等」钉住这一点。
    输出按 (code, application_id) 稳定排序，方便人工比对与截图。
    """
    issues: list[dict] = []

    # ① 有 PROCESSING/WAITING_REVIEW 的申请，却没有任何挂起中断 → 图停了但业务没结论。
    apps = db.execute(
        select(m.KycApplication)
        .where(m.KycApplication.status.in_(_PENDING_STATES))
        .limit(limit)
    ).scalars().all()
    for app in apps:
        if _pending_interrupt(app.application_id) is None:
            issues.append(_issue(
                "WORKFLOW_STALLED", app.application_id,
                f"申请状态 {app.status} 但没有待恢复的中断，图可能已异常终止"))

    # ② 任务 PROCESSING 但租约已失效（空或过期）→ 恢复失败遗留，占着任务不放。
    now = datetime.now()
    tasks = db.execute(
        select(m.KycReviewTask)
        .where(m.KycReviewTask.task_status == "PROCESSING")
        .limit(limit)
    ).scalars().all()
    for task in tasks:
        app = db.get(m.KycApplication, task.application_id)
        expires = app.review_lock_expires_at if app is not None else None
        if expires is None or expires < now:
            issues.append(_issue(
                "STALE_REVIEW_TASK", task.application_id,
                f"任务 {task.task_id} 处于 PROCESSING 但租约已失效"))

    # ③ 审批通过却没有账户事实（或账户仍停在 NOT_OPENED）。
    approved = db.execute(
        select(m.KycApplication)
        .where(m.KycApplication.final_decision == "APPROVED")
        .limit(limit)
    ).scalars().all()
    for app in approved:
        account = account_service.get_account(db, app.application_id)
        if account is None or account.status == "NOT_OPENED":
            issues.append(_issue(
                "APPROVED_WITHOUT_ACCOUNT", app.application_id,
                "结论为 APPROVED 但 kyc_account 缺失或未开立"))

    # ④ 账户已开但申请没有通过结论 → 越权开户，最严重，只能人工查。
    accounts = db.execute(select(m.KycAccount).where(m.KycAccount.status == "OPENED")
                          .limit(limit)).scalars().all()
    for account in accounts:
        app = db.get(m.KycApplication, account.application_id)
        if app is None or app.final_decision != "APPROVED":
            actual = "申请不存在" if app is None else f"结论为 {app.final_decision}"
            issues.append(_issue(
                "ACCOUNT_WITHOUT_APPROVAL", account.application_id,
                f"账户已 OPENED 但{actual}，疑似越权开户"))

    # ⑤ 账户悬在 OPENING 太久 → 结果未知的时间过长，必须查外部收敛。
    threshold = now - timedelta(
        minutes=int(getattr(config, "RECONCILE_OPENING_TIMEOUT_MINUTES", 10)))
    opening = db.execute(select(m.KycAccount).where(m.KycAccount.status == "OPENING")
                         .limit(limit)).scalars().all()
    for account in opening:
        changed_at = account.updated_at or account.created_at
        if changed_at is not None and changed_at < threshold:
            issues.append(_issue(
                "OPENING_TOO_LONG", account.application_id,
                f"账户自 {changed_at:%Y-%m-%d %H:%M} 起停留 OPENING，结果未知"))

    issues.sort(key=lambda item: (item["code"], item["application_id"]))
    return {"scanned": len(apps) + len(tasks) + len(approved) + len(accounts) + len(opening),
            "issues": issues}


def _write_audit(db: Session, application_id: str, operator_id: str,
                 result: str) -> None:
    """写一行对账审计；`result` 记动作名或 FAILED，便于事后追溯「谁修了什么」。"""
    db.add(m.KycAuditLog(
        audit_id=str(uuid.uuid4()),
        application_id=application_id,
        operator_id=operator_id,
        action="RECONCILE_FIX",
        result=result,
    ))
    db.commit()


def fix(db: Session, code: str, application_id: str, action: str,
        operator_id: str) -> dict[str, Any]:
    """
    执行一个显式修复动作，并写审计。

    校验顺序（任一不满足就 `ValueError`，且**不产生任何写入**）：
    1. `code` 必须是已知问题类型；
    2. 该类型必须允许自动修复（越权开户不允许）；
    3. `action` 必须与类型匹配，且在动作白名单内；
    4. `RERUN_WORKFLOW` 不得作用在仍有挂起中断的申请上（在途审批走 Command 恢复）。

    动作语义：
    - `RELEASE_LOCK`：清空申请级租约，让任务重新可被接管；
    - `SYNC_ACCOUNT`：重跑一次开户编排（幂等，已有账户不会重复开）；
    - `RERUN_WORKFLOW`：重新启动工作流；安全性依赖账户幂等（见 PLAN_M8 §六）。
      申请停在 WAITING_REVIEW 且检查点已丢时，会先把状态重置回 PROCESSING 再重跑
      （2026-11-11 补充：否则 validate_application 会拒绝，建议动作修不动自己报出的问题）。
    """
    if code not in ISSUE_CODES:
        raise ValueError(f"未知问题类型：{code}")

    expected = _ACTION_BY_CODE[code]
    if expected is None:
        raise ValueError(f"{code} 必须人工处理，不支持自动修复")
    if action not in FIX_ACTIONS:
        raise ValueError(f"未知修复动作：{action}")
    if action != expected:
        raise ValueError(f"{code} 只允许 {expected}，收到 {action}")

    row = db.get(m.KycApplication, application_id)
    if row is None:
        raise ValueError(f"申请不存在：{application_id}")

    # 在途中断守卫：有挂起中断说明审批仍在等 Command(resume)，
    # 重跑会把在途审批作废。CLI 侧已有 scan 前置校验，这里防的是绕过 CLI 直接调服务层。
    if action == "RERUN_WORKFLOW" and _pending_interrupt(application_id) is not None:
        raise ValueError("该申请仍有待恢复的中断（审批在途），应走审批恢复而不是重跑")

    try:
        detail = _apply(db, action, application_id)
    except Exception as exc:  # noqa: BLE001 —— 失败也要留痕，再原样抛出
        _write_audit(db, application_id, operator_id, "FAILED")
        raise exc.__class__(f"修复失败（{action}）：{exc}") from exc

    _write_audit(db, application_id, operator_id, action)
    return {"code": code, "application_id": application_id,
            "action": action, "detail": detail}


def _apply(db: Session, action: str, application_id: str) -> str:
    """按动作执行修复；返回一句人类可读的结果摘要。"""
    if action == "RELEASE_LOCK":
        db.execute(
            m.KycApplication.__table__.update()
            .where(m.KycApplication.application_id == application_id)
            .values(review_lock_owner=None, review_lock_expires_at=None)
        )
        # 只清锁不够：任务仍是 PROCESSING 的话，它既不能被别人抢（没有锁），
        # 又不会消失，scan 会一直报同样的异常。回退到 PENDING 才是"可被重新接管"。
        rolled_back = db.execute(
            m.KycReviewTask.__table__.update()
            .where(m.KycReviewTask.application_id == application_id,
                   m.KycReviewTask.task_status == "PROCESSING")
            .values(task_status="PENDING")
        ).rowcount
        db.commit()
        return f"已释放申请级租约锁，{rolled_back} 个任务回到 PENDING"

    if action == "SYNC_ACCOUNT":
        result = account_service.open_account(db, application_id)
        application_service.mirror_account_status(db, application_id, result["status"])
        return f"账户状态已同步为 {result['status']}"

    # RERUN_WORKFLOW：先清锁，避免自己被 M7 的租约挡住；再按同一 thread_id 重跑。
    db.execute(
        m.KycApplication.__table__.update()
        .where(m.KycApplication.application_id == application_id)
        .values(review_lock_owner=None, review_lock_expires_at=None)
    )
    # WAITING_REVIEW 不在 validate_application 的可启动集合里（那是防并发双跑的正常防线），
    # 但「检查点已丢、业务停在 WAITING_REVIEW」正是 WORKFLOW_STALLED 的形态之一：
    # 此刻在途图执行已不存在（中断已丢），条件更新回 PROCESSING 再重跑是安全的。
    # 条件限定仍为 WAITING_REVIEW：抢不到就说明状态刚被并发改过，交给 validate 再拦一次。
    reverted = db.execute(
        m.KycApplication.__table__.update()
        .where(m.KycApplication.application_id == application_id,
               m.KycApplication.status == "WAITING_REVIEW")
        .values(status="PROCESSING")
    ).rowcount
    db.commit()

    from backend.workflow import graph  # noqa: PLC0415 —— 惰性导入打破循环依赖

    graph.run_workflow(application_id)
    return ("WAITING_REVIEW 悬账已重置为 PROCESSING 并重跑工作流" if reverted
            else "已重跑工作流")
