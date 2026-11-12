'''
文档模型
'''
from datetime import datetime
from sqlalchemy import String, Integer, DateTime, func, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column
from backend.database.connection import Base


class KycDocument(Base):
    '''
    开户资料元数据表。文件本体存 STORAGE_DIR，文件名由服务端随机生成。
    doc_type 用 ID_FRONT / ID_BACK / ADDRESS_PROOF 等大写编码。
    '''
    __tablename__ = 'kyc_document'
    document_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    application_id: Mapped[str] = mapped_column(String(36), ForeignKey('kyc_application.application_id'), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_hash: Mapped[str | None] = mapped_column(String(128))
    # V1.0.3 补列：文件字节数，满足 SRS FR-002-07；与 5MB 上限校验同源。
    file_size: Mapped[int | None] = mapped_column(Integer)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    review_status: Mapped[str] = mapped_column(String(32), default='PENDING')
    uploaded_by: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (
        Index('ix_doc_app_type', 'application_id', 'doc_type'),
    )
