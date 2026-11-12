'''
账户服务（M8 微任务 4，对应 PLAN_M8.md §四 的 8 行开户决策表）

职责：把「开户」这件事收敛成**唯一入口**，保证三件事：
1. `kyc_account` 对一笔申请永远只有 1 行（`application_id` UNIQUE + 先查后写 + 冲突回查）；
2. 任何路径下最多调用 1 次外部开户接口，超时不会被"重试"成重复开户（KYC-013）；
3. `account_status` 走完 DESIGN §5.1 的四态，`OPENING` 表示「请求已发出、结果未知」。

为什么开户不能套用「失败就重试」：外部开户是**写操作**，超时只说明我们不等了，
对方可能已经开成功。所以策略固定为「先查本地 → 再查外部（幂等键）→ 外部明确没有才发一次」。
'''
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import backend.models as m
from backend import config
from backend.integrations import mock_account_api
from backend.utils import resilience

# DESIGN §5.1 的账户状态域。越界值一律 ValueError，避免脏状态流进业务库。
VALID_STATUSES = ("NOT_OPENED", "OPENING", "OPENED", "OPEN_FAILED")

# 外部调用标识，只用于异常消息与日志定位，不参与业务判断。
LABEL_QUERY = "account-query"
LABEL_OPEN = "account-open"


def get_account(db: Session, application_id: str) -> m.KycAccount | None:
    """按申请号读账户事实；没有则返回 None（不是异常，属正常初始状态）。"""
    return db.execute(
        select(m.KycAccount).where(m.KycAccount.application_id == application_id)
    ).scalar_one_or_none()


def record_account_result(db: Session, application_id: str, status: str,
                          account_ref: str | None = None,
                          reason: str | None = None) -> m.KycAccount:
    """
    按 `application_id` 幂等写入账户事实（upsert）。

    - 不存在则插入；插入撞唯一约束时回查既有行（并发下的兜底），保证"只有一行"；
    - 已存在则只更新状态相关字段，绝不动 `account_id`；
    - `OPENED` 只在第一次真正开户时写 `opened_at`，重复收敛不会刷新开户时间；
    - `status` 越界直接 `ValueError`，不静默纠正成某个"看起来合理"的值。
    """
    if status not in VALID_STATUSES:
        raise ValueError(f"非法账户状态：{status}")

    now = datetime.now()
    row = get_account(db, application_id)

    if row is None:
        row = m.KycAccount(
            account_id=str(uuid.uuid4()),
            application_id=application_id,
            status=status,
            account_ref_masked=account_ref,
            opened_at=now if status == "OPENED" else None,
            failure_reason=None if status == "OPENED" else reason,
            updated_at=now,
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            # 并发下两个调用同时插入：后到的那个回查既有行，让唯一约束兜底而不是抛给上层。
            db.rollback()
            row = get_account(db, application_id)
            if row is None:
                raise
        return row

    row.status = status
    if account_ref is not None:
        row.account_ref_masked = account_ref
    if status == "OPENED":
        row.opened_at = row.opened_at or now
        row.failure_reason = None
    else:
        row.failure_reason = reason
    row.updated_at = now
    db.commit()
    return row


def query_external(application_id: str) -> dict:
    """
    用幂等键问外部"这个申请到底开没开"。

    查询是只读的，所以允许有限重试；重试耗尽或外部不可用时返回 `UNAVAILABLE`，
    由调用方保持 `OPENING`——**不猜、不当成 NOT_FOUND**（猜错就是重复开户）。
    """
    retries = max(0, int(getattr(config, "EXTERNAL_CALL_MAX_ATTEMPTS", 2)) - 1)
    try:
        return resilience.call_with_timeout(
            lambda: mock_account_api.query_account(
                application_id, latency_seconds=config.MOCK_LATENCY_SECONDS),
            label=LABEL_QUERY,
            retries=retries,
        )
    except resilience.ExternalCallError as exc:
        return {
            "status": "UNAVAILABLE",
            "provider": mock_account_api.PROVIDER,
            "application_id": application_id,
            "account_ref_masked": None,
            "reason": f"账户查询不可用：{exc}",
        }


def _open_once(db: Session, application_id: str) -> dict:
    """
    真正发起**一次**外部开户，并把结果落库。

    不允许重试：这是一次外部写操作，重试就可能开出第二个户。
    超时或异常一律记 `OPENING`（结果未知），交给对账的 `OPENING_TOO_LONG` 去收敛。
    """
    try:
        result = resilience.call_with_timeout(
            lambda: mock_account_api.open_account(
                application_id, latency_seconds=config.MOCK_LATENCY_SECONDS),
            label=LABEL_OPEN,
            retries=0,
        )
    except resilience.ExternalCallError as exc:
        row = record_account_result(db, application_id, "OPENING",
                                    reason=f"开户调用未返回结果：{exc}")
        return {
            "status": row.status,
            "account_ref_masked": None,
            "idempotent_hit": False,
            "reason": row.failure_reason,
            "attempted": True,
        }

    if result["status"] == "OPENED":
        row = record_account_result(db, application_id, "OPENED",
                                    account_ref=result["account_ref_masked"])
        return {
            "status": row.status,
            "account_ref_masked": row.account_ref_masked,
            "idempotent_hit": bool(result.get("idempotent_hit")),
            "reason": result.get("reason"),
            "attempted": True,
        }

    if result["status"] == "OPEN_FAILED":
        row = record_account_result(db, application_id, "OPEN_FAILED",
                                    reason=result.get("reason") or "开户失败")
        return {
            "status": row.status,
            "account_ref_masked": None,
            "idempotent_hit": False,
            "reason": row.failure_reason,
            "attempted": True,
        }

    # 外部明确返回"不可用"：同样属于结果未知，保持 OPENING 而不是记失败。
    row = record_account_result(db, application_id, "OPENING",
                                reason=result.get("reason") or "开户结果未知")
    return {
        "status": row.status,
        "account_ref_masked": None,
        "idempotent_hit": False,
        "reason": row.failure_reason,
        "attempted": True,
    }


def open_account(db: Session, application_id: str) -> dict:
    """
    开户编排：严格按 PLAN_M8 §四 的决策表执行，返回统一结构。

    返回字段：`status`（落库后的账户状态）、`account_ref_masked`、`idempotent_hit`
    （是否直接命中已有账户）、`reason`、`attempted`（是否真的调了外部开户接口）。

    关键不变式：**任意分支下最多调用 1 次外部开户接口**；`UNAVAILABLE` 从不产出 `OPENED`。
    """
    existing = get_account(db, application_id)

    # ① 本地已开户：直接幂等返回，连外部都不问（省一次调用，也不会误开）。
    if existing is not None and existing.status == "OPENED":
        return {
            "status": "OPENED",
            "account_ref_masked": existing.account_ref_masked,
            "idempotent_hit": True,
            "reason": "该申请已有账户，返回既有结果",
            "attempted": False,
        }

    # ② 本地 OPENING（结果未知）：必须先问外部，问到了就收敛，问不到就继续等。
    if existing is not None and existing.status == "OPENING":
        external = query_external(application_id)
        if external["status"] == "FOUND":
            row = record_account_result(db, application_id, "OPENED",
                                        account_ref=external["account_ref_masked"])
            return {
                "status": row.status,
                "account_ref_masked": row.account_ref_masked,
                "idempotent_hit": True,
                "reason": "外部已存在账户，本地收敛为 OPENED",
                "attempted": False,
            }
        if external["status"] == "UNAVAILABLE":
            # 结果仍然未知：保持 OPENING，不改成就绪也不改成失败。
            row = record_account_result(db, application_id, "OPENING",
                                        reason=external.get("reason"))
            return {
                "status": row.status,
                "account_ref_masked": None,
                "idempotent_hit": False,
                "reason": row.failure_reason,
                "attempted": False,
            }
        # 外部明确没有：可以安全重发一次。
        return _open_once(db, application_id)

    # ③ 本地 OPEN_FAILED：允许重发一次（这是"重试"，不是重复开户）。
    if existing is not None and existing.status == "OPEN_FAILED":
        return _open_once(db, application_id)

    # ④ 本地无记录：先落 OPENING（"请求可能已发出"的事实），再查外部，最后才发一次。
    record_account_result(db, application_id, "OPENING",
                          reason="开户请求已发出，结果待确认")
    external = query_external(application_id)
    if external["status"] == "FOUND":
        row = record_account_result(db, application_id, "OPENED",
                                    account_ref=external["account_ref_masked"])
        return {
            "status": row.status,
            "account_ref_masked": row.account_ref_masked,
            "idempotent_hit": True,
            "reason": "外部已存在账户，直接补记",
            "attempted": False,
        }
    if external["status"] == "UNAVAILABLE":
        return {
            "status": "OPENING",
            "account_ref_masked": None,
            "idempotent_hit": False,
            "reason": external.get("reason"),
            "attempted": False,
        }
    return _open_once(db, application_id)
