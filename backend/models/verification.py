'''
验证模型
'''
from datetime import datetime
from sqlalchemy import String, JSON, DateTime, func, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.connection import Base


class KycVerification(Base):
    '''
    身份核验记录表。status 取 PASS / FAIL / REVIEW / UNAVAILABLE；
    服务不可用绝不映射为 PASS。evidence_json 只存脱敏证据摘要。
    '''
    __tablename__ = 'kyc_verification'
    verification_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    application_id: Mapped[str] = mapped_column(String(36), ForeignKey('kyc_application.application_id'), nullable=False)
    check_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(64))
    evidence_json: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (
        Index('ix_ver_app_type', 'application_id', 'check_type'),
    )
