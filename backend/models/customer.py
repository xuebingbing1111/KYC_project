'''
客户模型
'''
from datetime import datetime
from sqlalchemy import String, DateTime, func, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.connection import Base


class KycCustomer(Base):
    '''
    客户档案表：一名系统用户对应一条客户档案。
    敏感字段只存加密值或脱敏值，日志与工作流事件不记录完整证件号/手机号。
    '''
    __tablename__ = 'kyc_customer'
    customer_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey('sys_user.user_id'), unique=True, nullable=False)
    name_encrypted: Mapped[str | None] = mapped_column(String(255))
    phone_masked: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
