'''
审计日志模型
'''
from datetime import datetime
from sqlalchemy import String, DateTime, func, Index
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.connection import Base


class KycAuditLog(Base):
    '''
    关键业务操作审计。operator_id 由后端 Token 解析，不接受前端传值；
    不记录完整证件号、完整手机号与任何密钥。
    '''
    __tablename__ = 'kyc_audit_log'
    audit_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    application_id: Mapped[str | None] = mapped_column(String(36))
    operator_id: Mapped[str] = mapped_column(String(36), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    result: Mapped[str] = mapped_column(String(32), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (
        Index('ix_audit_app_op_created', 'application_id', 'operator_id', 'created_at'),
    )
