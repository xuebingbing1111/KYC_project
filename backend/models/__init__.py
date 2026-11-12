'''
模型包：导入全部 14 个 ORM 类，确保 Base.metadata 收齐所有表。

只要 `import backend.models`，init_db.py 与测试就能拿到完整表清单。
'''
from backend.models.user import SysUser, SysRole, SysUserRole
from backend.models.customer import KycCustomer
from backend.models.application import KycApplication
from backend.models.document import KycDocument
from backend.models.verification import KycVerification
from backend.models.risk import KycScreening, KycRiskAssessment
from backend.models.review import KycReviewTask, KycReviewRecord
from backend.models.account import KycAccount
from backend.models.workflow_log import KycWorkflowLog
from backend.models.audit_log import KycAuditLog

__all__ = [
    "SysUser", "SysRole", "SysUserRole", "KycCustomer", "KycApplication",
    "KycDocument", "KycVerification", "KycScreening", "KycRiskAssessment",
    "KycReviewTask", "KycReviewRecord", "KycAccount", "KycWorkflowLog", "KycAuditLog",
]
