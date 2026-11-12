'''
申请服务
（M3 微任务 5 / 6 / 7 / 10）申请草稿 CRUD、状态校验、提交幂等、补件状态迁移。

职责边界：
- 只写 MySQL 业务库（DATABASE_URL），不碰 SQLite Checkpointer（M5 才用）。
- 本模块**不启动 LangGraph 工作流**：submit 只把 DRAFT 置为 SUBMITTED，
  SUBMITTED 是 M5 的待启动标记，接口契约在 M5 接入时不变。
- 所有状态编码取自 DESIGN.md §5.1，迁移规则取自 §5.2。
'''
import base64
import uuid
from datetime import datetime

from sqlalchemy import func, update
from sqlalchemy.orm import Session

import backend.models as m
from backend.schemas.application import (
    ApplicationCreate,
    ApplicationOut,
    ApplicationUpdate,
)


class ApplicationNotFound(Exception):
    """申请不存在；由 API 层转成 HTTP 404。"""


class ApplicationConflict(Exception):
    """状态不允许或发生并发修改；由 API 层转成 HTTP 409。"""


def _simulated_encrypt(name: str) -> str:
    """
    教学用姓名编码：仅做可逆 base64，不是真实加密。

    项目全部使用虚构数据；真实客户姓名必须换成合规的加密存储方案。
    """
    return "SIM-ENC:" + base64.b64encode(name.encode("utf-8")).decode("ascii")


def _decode_name(value: str | None) -> str | None:
    """把教学用编码还原成展示用姓名；非本模块写入的值原样返回。"""
    if not value or not value.startswith("SIM-ENC:"):
        return value
    try:
        return base64.b64decode(value[len("SIM-ENC:"):]).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def mask_phone(phone: str) -> str:
    """手机号脱敏：只保留前 3 后 4 位，避免业务表里出现完整号码。"""
    return phone[:3] + "****" + phone[-4:] if len(phone) == 11 else phone


def get_customer_id(db: Session, user_id: str) -> str:
    """
    由 Token 的 user_id 查客户档案，得到 customer_id。

    关键安全约束：customer_id 永远不取自请求体，前端传值不可信（DESIGN.md §7.2）。
    """
    customer = db.query(m.KycCustomer).filter_by(user_id=user_id).first()
    if customer is None:
        raise ApplicationNotFound("当前用户没有客户档案")
    return customer.customer_id


def create_draft(db: Session, user_id: str, payload: ApplicationCreate) -> m.KycApplication:
    """
    创建申请草稿，返回 ORM 对象。

    application_id 由服务端 uuid4 生成，保证全局唯一且不可被客户端指定。
    落库字段：account_type / purpose 与 V1.0.3 补的 5 个表单快照字段进 kyc_application；
    姓名编码值与脱敏手机号同步写 kyc_customer 档案，保持两处口径一致。
    """
    customer_id = get_customer_id(db, user_id)
    row = m.KycApplication(
        application_id=str(uuid.uuid4()),
        customer_id=customer_id,
        status="DRAFT",
        account_type=payload.account_type,
        purpose=payload.purpose,
        # V1.0.3：申请级表单快照。姓名存教学编码值、手机号只存脱敏值，
        # 保证 14 张业务表里不出现完整手机号；age/occupation/address 供 M4 画像分析使用。
        applicant_name=_simulated_encrypt(payload.full_name),
        age=payload.age,
        occupation=payload.occupation,
        phone_masked=mask_phone(payload.phone),
        address=payload.address,
        version=1,
    )
    db.add(row)

    # 客户档案只更新脱敏字段；教学模拟，不存完整手机号。
    customer = db.get(m.KycCustomer, customer_id)
    if customer is not None:
        customer.name_encrypted = _simulated_encrypt(payload.full_name)
        customer.phone_masked = mask_phone(payload.phone)

    db.commit()
    db.refresh(row)
    return row


def get_application(db: Session, application_id: str) -> m.KycApplication | None:
    """按主键读取申请；不存在返回 None，由调用方决定 404 语义。"""
    return db.get(m.KycApplication, application_id)


def list_applications(db: Session, customer_id: str,
                      page: int = 1, page_size: int = 10) -> tuple[int, list[m.KycApplication]]:
    """
    分页查询某客户的申请列表，返回 (total, items)。

    只按 customer_id 过滤，天然实现「客户只能看到本人申请」；
    排序用 created_at + application_id 保证同秒创建时顺序稳定。
    """
    query = db.query(m.KycApplication).filter_by(customer_id=customer_id)
    total = query.with_entities(func.count()).scalar() or 0
    rows = (query.order_by(m.KycApplication.created_at.desc(),
                           m.KycApplication.application_id)
            .offset((page - 1) * page_size).limit(page_size).all())
    return total, rows


def to_out(db: Session, row: m.KycApplication) -> ApplicationOut:
    """把 ORM 申请与客户档案的脱敏字段组装成统一响应模型。"""
    customer = db.get(m.KycCustomer, row.customer_id)
    return ApplicationOut(
        application_id=row.application_id,
        customer_id=row.customer_id,
        status=row.status,
        account_type=row.account_type,
        purpose=row.purpose,
        submitted_at=row.submitted_at,
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
        # 优先读申请级快照；M1 的 6 笔旧种子申请没有这些列，回退到客户档案的脱敏值。
        full_name=(_decode_name(row.applicant_name)
                   or (_decode_name(customer.name_encrypted) if customer else None)),
        phone_masked=row.phone_masked or (customer.phone_masked if customer else None),
        age=row.age,
        occupation=row.occupation,
        address=row.address,
        # M8 落库的结论字段（V1.0.6 起出口）：列表页两列状态与结果页理由都读这里。
        final_decision=row.final_decision,
        decision_reason=row.decision_reason,
        account_status=row.account_status,
        current_review_stage=row.current_review_stage,
    )


def update_draft(db: Session, application_id: str,
                 payload: ApplicationUpdate) -> m.KycApplication:
    """
    编辑草稿：仅 DRAFT 可改（DESIGN.md §5.2），用 version 做乐观并发控制。

    条件更新同时校验 status 与 version；rowcount != 1 说明记录被并发改动，
    直接报冲突而不是静默覆盖，避免 M7 之前出现「最后写入者获胜」。
    """
    row = get_application(db, application_id)
    if row is None:
        raise ApplicationNotFound("申请不存在")
    if row.status != "DRAFT":
        raise ApplicationConflict("仅草稿状态可以修改，已提交的申请请走补件流程")

    data = payload.model_dump(exclude_unset=True, exclude_none=True)
    if not data:
        return row

    # 把请求字段名映射到申请表的列名；姓名和手机号要先做教学编码 / 脱敏，
    # 不能把原始敏感值直接写进业务表（V1.0.3 补列后同样适用）。
    app_fields = {}
    for key, value in data.items():
        if key == "full_name":
            app_fields["applicant_name"] = _simulated_encrypt(value)
        elif key == "phone":
            app_fields["phone_masked"] = mask_phone(value)
        elif key in ("account_type", "purpose", "age", "occupation", "address"):
            app_fields[key] = value

    result = db.execute(
        update(m.KycApplication)
        .where(m.KycApplication.application_id == application_id,
               m.KycApplication.status == "DRAFT",
               m.KycApplication.version == row.version)
        .values(**app_fields, version=m.KycApplication.version + 1)
    )
    if result.rowcount != 1:
        db.rollback()
        raise ApplicationConflict("申请已被并发修改，请刷新后重试")

    # 客户档案与申请级快照同步更新；档案表仍只存编码 / 脱敏值。
    customer = db.get(m.KycCustomer, row.customer_id)
    if customer is not None:
        if data.get("full_name"):
            customer.name_encrypted = _simulated_encrypt(data["full_name"])
        if data.get("phone"):
            customer.phone_masked = mask_phone(data["phone"])

    db.commit()
    db.refresh(row)
    return row


def submit(db: Session, application_id: str) -> m.KycApplication:
    """
    提交申请：DRAFT → SUBMITTED 的条件更新，写 submitted_at，重复调用幂等。

    **临时边界（PLAN_M3 微任务 7）**：本函数不触发任何图执行、不写 Checkpointer。
    M5 会以 SUBMITTED 为待启动标记启动工作流，届时接口契约与字段不变。
    """
    row = get_application(db, application_id)
    if row is None:
        raise ApplicationNotFound("申请不存在")
    if row.status == "SUBMITTED":
        # 幂等：已提交直接返回既有结果，不重复写 submitted_at、不重复启动。
        return row
    if row.status != "DRAFT":
        raise ApplicationConflict(f"当前状态 {row.status} 不允许提交")

    result = db.execute(
        update(m.KycApplication)
        .where(m.KycApplication.application_id == application_id,
               m.KycApplication.status == "DRAFT")
        .values(status="SUBMITTED", submitted_at=datetime.now(),
                version=m.KycApplication.version + 1)
    )
    if result.rowcount != 1:
        db.rollback()
        raise ApplicationConflict("提交发生并发冲突，请重试")

    db.commit()
    db.refresh(row)
    return row


def ensure_waiting_customer(db: Session, application_id: str) -> None:
    """补件前置校验：只有 WAITING_CUSTOMER 允许补件（DESIGN.md §5.4）。"""
    row = get_application(db, application_id)
    if row is None:
        raise ApplicationNotFound("申请不存在")
    if row.status != "WAITING_CUSTOMER":
        raise ApplicationConflict("当前状态不在等待补件，不能提交补件材料")


def restore_processing(db: Session, application_id: str) -> None:
    """
    补件齐全后把 WAITING_CUSTOMER → PROCESSING（DESIGN.md §5.2）。

    Checkpointer 不参与本流程：按裁决 11，补件走业务接口保存 + 重启资料校验，
    不复用 interrupt 长等待，避免 interrupt 前出现不可幂等的副作用。
    """
    result = db.execute(
        update(m.KycApplication)
        .where(m.KycApplication.application_id == application_id,
               m.KycApplication.status == "WAITING_CUSTOMER")
        .values(status="PROCESSING", version=m.KycApplication.version + 1)
    )
    if result.rowcount != 1:
        db.rollback()
        raise ApplicationConflict("补件状态已变化，请刷新后重试")
    db.commit()


# DESIGN §5.1 的最终决定域：写库前先校验，越界值不落库。
VALID_DECISIONS = ("APPROVED", "REJECTED", "RETURNED")

# 允许写结论的来源状态：只有「正在处理」或「等待人工」的申请才会产生结论。
# 已 COMPLETED 的申请不得被重跑覆盖历史结论（归档后结论只读）。
DECISION_WRITABLE_STATUS = ("PROCESSING", "WAITING_REVIEW")


def record_decision(db: Session, application_id: str, decision: str,
                    reason: str | None = None) -> int:
    """
    把最终决定与理由落到 `kyc_application`（M8 补的结论落库）。

    为什么必须落库：M5~M7 只把 `final_decision` 写进图状态，业务库无法自证结论，
    双存储对账与结果页都只能去读 SQLite，违背 DESIGN §6.3 的职责划分。

    幂等性：条件 UPDATE（仅 `PROCESSING`/`WAITING_REVIEW` 生效），重复执行结果一致；
    返回受影响行数，0 表示申请已归档或不存在，由调用方决定是否需要提示。

    `RETURNED` 不是终局：客户补件重跑后会被新的 `APPROVED`/`REJECTED` 覆盖，
    因为重跑时申请已回到 `PROCESSING`，条件命中。
    """
    if decision not in VALID_DECISIONS:
        raise ValueError(f"非法最终决定：{decision}")

    result = db.execute(
        update(m.KycApplication)
        .where(m.KycApplication.application_id == application_id,
               m.KycApplication.status.in_(DECISION_WRITABLE_STATUS))
        .values(final_decision=decision,
                decision_reason=reason,
                version=m.KycApplication.version + 1)
    )
    db.commit()
    return result.rowcount


def mirror_account_status(db: Session, application_id: str, status: str) -> int:
    """
    把账户状态镜像到申请表（`kyc_account` 仍是账户事实的唯一来源）。

    为什么要镜像：客户申请列表要显示「审核结论 + 账户状态」两列，
    每次都 JOIN `kyc_account` 既慢又容易漏；镜像列让列表页一次查询就够。
    一致性由对账的 `APPROVED_WITHOUT_ACCOUNT` 守住（两边不一致会被检出）。

    不加 `version`：账户状态不是申请生命周期迁移，混进版本号会让
    M7 的「一次审批只 +1」断言失去意义。
    """
    result = db.execute(
        update(m.KycApplication)
        .where(m.KycApplication.application_id == application_id)
        .values(account_status=status)
    )
    db.commit()
    return result.rowcount
