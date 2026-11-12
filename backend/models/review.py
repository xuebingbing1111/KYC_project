'''
审核模型：审核任务 + 审核记录
'''
from datetime import datetime
from sqlalchemy import String, Text, JSON, DateTime, func, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.connection import Base


class KycReviewTask(Base):
    '''
    人工审核待办表。task_id 对应 LangGraph 的 interrupt id；
    interrupt_payload 是待审摘要，真正的恢复上下文在 SQLite Checkpointer。
    '''
    __tablename__ = 'kyc_review_task'
    task_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    application_id: Mapped[str] = mapped_column(String(36), ForeignKey('kyc_application.application_id'), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewer_role: Mapped[str] = mapped_column(String(32), nullable=False)
    task_status: Mapped[str] = mapped_column(String(32), default='PENDING')
    interrupt_payload: Mapped[dict | None] = mapped_column(JSON)
    # ── V1.0.4 补列：任务收尾信息（M7）──
    # decision：任务完成时的最终决定，审核列表直接展示，不必再关联记录表；
    # completed_at：完成时间，用于统计审核时长；
    # resume_request_id：06 详设 §8.4 要求的「恢复请求 ID」，出问题时能对上一次恢复。
    decision: Mapped[str | None] = mapped_column(String(32))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    resume_request_id: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        Index('ix_task_app_status_role', 'application_id', 'task_status', 'reviewer_role'),
    )


class KycReviewRecord(Base):
    '''
    审核历史表：追加式保存，只 insert 不 update，
    更新待办状态不得抹去任何一条历史决定。
    '''
    __tablename__ = 'kyc_review_record'
    record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(36), nullable=False)
    application_id: Mapped[str] = mapped_column(String(36), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(36), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    opinion: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (
        Index('ix_record_task_app', 'task_id', 'application_id'),
    )
