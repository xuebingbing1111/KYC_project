'''
文档模型
- 要做的：DocType 大写枚举（ID_FRONT/ID_BACK/ADDRESS_PROOF）
、DocumentOut、MaterialSupplementIn；
补件清单结构统一。

（M3 微任务 4）资料类型编码、元数据响应、补件请求与完整性结果。
依据 DESIGN.md §5.1（资料状态域）与 §7.2 接口清单；所有编码大写稳定，
避免前端与工作流节点各自解释字符串。
'''
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class DocType(str, Enum):
    """开户资料类型：身份证正面 / 身份证反面 / 地址证明，均为大写编码。"""

    ID_FRONT = "ID_FRONT"
    ID_BACK = "ID_BACK"
    ADDRESS_PROOF = "ADDRESS_PROOF"


class DocumentOut(BaseModel):
    """单份资料的元数据响应；文件本体不在响应里，只给服务端随机存储名。"""

    model_config = ConfigDict(from_attributes=True)

    document_id: str
    application_id: str
    doc_type: str
    file_name: str
    file_hash: str | None = None
    # V1.0.3：上传文件的真实字节数，与 5MB 上限校验同源。
    file_size: int | None = None
    storage_key: str
    review_status: str
    uploaded_by: str | None = None
    created_at: datetime | None = None


class MaterialSupplementIn(BaseModel):
    """
    补件请求的字段约束（资料本体走 multipart 文件，本模型描述其余字段）。

    当前由 API 的 Form 参数承担校验，本模型供 M4 结构化补件与文档对照使用，
    保证「补件清单」与「补件请求」共用同一套 DocType 编码。
    """

    doc_type: DocType
    reason: str | None = Field(default=None, max_length=200, description="补件原因说明")


class CompletenessOut(BaseModel):
    """
    资料完整性检查结果。

    document_complete=False 时必须给出非空 missing_documents；
    该结果同时用于 GET 清单、submit 响应与补件响应，保持三处口径一致（KYC-002）。
    """

    document_complete: bool
    missing_documents: list[str]
    items: list[DocumentOut] = Field(default_factory=list)
