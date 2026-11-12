'''
工作流事件模型

注意：本表是 MySQL 里的「业务可读记录」，给前端进度页与审计查询用，
不是 LangGraph Checkpointer 的一部分。图执行快照只存 SQLite CHECKPOINT_DB。
'''
from datetime import datetime
from sqlalchemy import String, Integer, Text, JSON, DateTime, func, Index
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.connection import Base


class KycWorkflowLog(Base):
    '''
    节点执行事件。event_type 取 STARTED / SUCCEEDED / FAILED / INTERRUPTED / RESUMED；
    input_summary 与 output_summary 必须脱敏，不记录敏感原文。
    '''
    __tablename__ = 'kyc_workflow_log'
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    application_id: Mapped[str] = mapped_column(String(36), nullable=False)
    thread_id: Mapped[str | None] = mapped_column(String(36))
    node_name: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str | None] = mapped_column(String(32))
    reason_code: Mapped[str | None] = mapped_column(String(64))
    input_summary: Mapped[str | None] = mapped_column(Text)
    output_summary: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(String(64))
    detail_json: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (
        Index('ix_wf_app_created', 'application_id', 'created_at'),
    )
