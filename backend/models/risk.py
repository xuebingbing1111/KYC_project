'''
风险模型：名单筛查候选 + 风险评估结果
'''
from datetime import datetime
from sqlalchemy import String, Integer, Float, JSON, DateTime, func, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.connection import Base


class KycScreening(Base):
    '''
    名单筛查候选表。POSSIBLE_MATCH 只代表需要人工核实，
    相似度分数不得直接触发自动拒绝；数据版本用于审核页追溯。
    '''
    __tablename__ = 'kyc_screening'
    screening_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    application_id: Mapped[str] = mapped_column(String(36), ForeignKey('kyc_application.application_id'), nullable=False)
    candidate_ref: Mapped[str | None] = mapped_column(String(64))
    match_score: Mapped[float | None] = mapped_column(Float)
    review_status: Mapped[str] = mapped_column(String(32), default='PENDING')
    reviewer_id: Mapped[str | None] = mapped_column(String(36))
    data_version: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (
        Index('ix_scr_app_status', 'application_id', 'review_status'),
    )


class KycRiskAssessment(Base):
    '''
    风险评估表。score 由独立规则模块确定性计算，模型不参与定分；
    rule_version 与 factors_json 保证结果可解释、可追溯。
    '''
    __tablename__ = 'kyc_risk_assessment'
    assessment_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    application_id: Mapped[str] = mapped_column(String(36), ForeignKey('kyc_application.application_id'), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    factors_json: Mapped[dict | None] = mapped_column(JSON)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (
        Index('ix_risk_app_created', 'application_id', 'created_at'),
    )
