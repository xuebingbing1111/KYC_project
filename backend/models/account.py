'''
账户模型
'''
from datetime import datetime
from sqlalchemy import String, DateTime, func, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.connection import Base


class KycAccount(Base):
    '''
    模拟账户表。application_id UNIQUE 保证一笔申请至多一个账户，
    开户操作必须幂等；审批通过但开户失败时这里记 OPEN_FAILED。

    状态域（DESIGN §5.1）：`NOT_OPENED → OPENING → OPENED | OPEN_FAILED`。
    `OPENING` 不是装饰：它代表「请求已发出、结果未知」，是开户超时后
    「先查外部再决定要不要重发」的唯一判据（M8）。
    '''
    __tablename__ = 'kyc_account'
    account_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    application_id: Mapped[str] = mapped_column(
        String(36), ForeignKey('kyc_application.application_id'), unique=True, nullable=False
    )
    account_ref_masked: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default='NOT_OPENED')
    opened_at: Mapped[datetime | None] = mapped_column(DateTime)
    # ── V1.0.5 补列（M8）──
    # failure_reason：为什么没开成，结果页直接展示（脱敏，不含证件号/姓名）。
    failure_reason: Mapped[str | None] = mapped_column(String(255))
    # updated_at：最后一次状态变化时间，对账用它判断 OPENING 是否悬空太久。
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
