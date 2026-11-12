'''
申请模型
'''
from datetime import datetime
from sqlalchemy import String, Integer, Text, DateTime, func, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.connection import Base


class KycApplication(Base):
    '''
    开户申请表。status 取 DESIGN.md 5.1 的 7 个编码；
    审批通过不等于开户成功，账户结果在 kyc_account 单独记录。
    '''
    __tablename__ = 'kyc_application'
    application_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(36), ForeignKey('kyc_customer.customer_id'), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default='DRAFT')
    account_type: Mapped[str] = mapped_column(String(32), nullable=False)
    purpose: Mapped[str | None] = mapped_column(Text)
    # V1.0.3 补列：申请级表单快照，满足 SRS FR-001-03。
    # applicant_name 存教学用可逆编码值（SIM-ENC），phone_masked 只存脱敏手机号，
    # 均不存完整敏感信息；age / occupation / address 是 M4 画像分析的结构化输入。
    applicant_name: Mapped[str | None] = mapped_column(String(255))
    age: Mapped[int | None] = mapped_column(Integer)
    occupation: Mapped[str | None] = mapped_column(String(100))
    phone_masked: Mapped[str | None] = mapped_column(String(32))
    address: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # ── V1.0.4 补列：人工审批阶段与申请级租约锁（M7）──
    # current_review_stage：合规等待不新增申请状态，靠它区分「一级人工」与「合规」
    #   （DESIGN §5.3），取值 KYC_MANUAL_REVIEW / KYC_COMPLIANCE_REVIEW / NULL。
    current_review_stage: Mapped[str | None] = mapped_column(String(32))
    # review_lock_owner / review_lock_expires_at：同一申请同一时刻只允许一次 resume。
    # 锁是业务事实（谁在处理、什么时候到期），所以进 MySQL，不放进 SQLite Checkpointer；
    # 到期即可被接管，天然成为「恢复失败队列」，不必人工改库。
    review_lock_owner: Mapped[str | None] = mapped_column(String(64))
    review_lock_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    # ── V1.0.5 补列：结论落库（M8）──
    # 为什么必须落库：M5~M7 只把 final_decision / account_status 写在图状态里，
    # 业务库无法自证「通过了没有、开户了没有」；而双存储对账的前提就是业务库能自证。
    # final_decision：APPROVED / REJECTED / RETURNED（DESIGN §5.1）；
    # account_status：账户状态在申请表上的镜像，免去列表页每次 JOIN kyc_account；
    # decision_reason：前端结果页展示的结论理由（脱敏，不含证件号/姓名）。
    final_decision: Mapped[str | None] = mapped_column(String(32))
    decision_reason: Mapped[str | None] = mapped_column(String(500))
    account_status: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        Index('ix_app_customer_status', 'customer_id', 'status'),
        Index('ix_app_created', 'created_at'),
    )
