'''
文档服务
（M3 微任务 8 / 9 / 10）资料保存、完整性检查、补件恢复。

双存储边界（DESIGN.md §6.3）：
- 文件本体写入 STORAGE_DIR，文件名由 M2 的 file_handler 随机生成；
- 资料元数据（doc_type / file_hash / storage_key / review_status）只写 MySQL；
- SQLite Checkpointer 不参与本模块，pytest 的 sqlite 内存库仅是测试夹具。
'''
import hashlib
import uuid

from sqlalchemy.orm import Session

import backend.models as m
from backend.integrations import mock_document_inspector as inspector
from backend.schemas.document import CompletenessOut, DocType, DocumentOut
from backend.services import application_service
from backend.utils import file_handler

# 教学规则：身份证正反面必需；Ⅱ类账户额外要求地址证明。
# 规则集中在此常量，调整时只改这里，不散落在 API / 工作流节点。
REQUIRED_DOC_TYPES = (DocType.ID_FRONT.value, DocType.ID_BACK.value)
ADDRESS_PROOF_REQUIRED_ACCOUNT_TYPES = {"Ⅱ类账户"}
ADDRESS_PROOF_DOC_TYPE = DocType.ADDRESS_PROOF.value

# V1.0.7：资料审核状态。NEEDS_REVIEW 的资料不计入「资料齐全」，
# 历史 PENDING 资料按「历史演示数据」保留既有口径（不推翻已完成演示）。
REVIEW_NEEDS_REVIEW = inspector.NEEDS_REVIEW
REVIEW_ACCEPTED = inspector.ACCEPTED
TEACHING_SAMPLE_INPUT = inspector.INPUT_SOURCE_SAMPLE


def save_document(db: Session, application_id: str, filename: str, content: bytes,
                  declared_mime: str | None, doc_type: str,
                  uploaded_by: str) -> m.KycDocument:
    """
    校验并保存一份资料，返回元数据 ORM 对象。

    两层校验（V1.0.7）：
    1. M2 的 file_handler.save_upload —— 扩展名 / MIME / 文件头 / 5MB 大小，
       ValueError 由 API 层统一转成 HTTP 400（KYC-019/020）；
    2. 教学模拟证件检验 —— 按 SHA-256 命中内置虚构样张且 doc_type 匹配才
       `ACCEPTED`，否则 `NEEDS_REVIEW`。**不合格文件不直接 400**：保留文件与
       结论作为证据，由完整性门禁挡在工作流之外，前端能看到被打回的原因。

    检验服务异常同样降级为 NEEDS_REVIEW（绝不默认 PASS，DESIGN.md §10）。
    file_hash 用 SHA-256，既用于去重对账，也是样张字段注入的关联键。
    """
    # 先校验后落盘：validate_upload 在写文件之前执行，非法文件不会留下孤儿文件。
    storage_key = file_handler.save_upload(content, filename, declared_mime)
    inspection = inspector.inspect_upload(content, doc_type)
    row = m.KycDocument(
        document_id=str(uuid.uuid4()),
        application_id=application_id,
        doc_type=doc_type,
        file_name=filename,
        file_hash=hashlib.sha256(content).hexdigest(),
        # V1.0.3：记录真实字节数，满足 SRS FR-002-07；校验时已确保不超过 5MB。
        file_size=len(content),
        storage_key=storage_key,
        review_status=inspection["status"],
        uploaded_by=uploaded_by,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_documents(db: Session, application_id: str) -> list[m.KycDocument]:
    """按上传时间升序列出某申请的全部资料元数据。"""
    return (db.query(m.KycDocument)
            .filter_by(application_id=application_id)
            .order_by(m.KycDocument.created_at, m.KycDocument.document_id)
            .all())


def get_document(db: Session, document_id: str) -> m.KycDocument | None:
    """按主键读取单份资料元数据；不存在返回 None。"""
    return db.get(m.KycDocument, document_id)


def required_doc_types(account_type: str) -> list[str]:
    """按账户类型返回必需的资料类型清单（教学规则，可在配置中调整）。"""
    required = list(REQUIRED_DOC_TYPES)
    if account_type in ADDRESS_PROOF_REQUIRED_ACCOUNT_TYPES:
        required.append(ADDRESS_PROOF_DOC_TYPE)
    return required


def check_completeness(db: Session, application_id: str,
                       account_type: str) -> CompletenessOut:
    """
    检查资料是否齐全，返回 document_complete 与明确按类型排序的 missing_documents。

    KYC-002：缺 ID_BACK 时必须给出清单，且不得进入自动审核。
    V1.0.7（KYC-021）：`NEEDS_REVIEW` 的资料**不算齐全** —— 内容不是教学
    证件样张（或类型错配 / 检验服务异常）时，即便 doc_type 标签齐了也要
    被挡在自动流程之外。历史 `PENDING` 资料按「历史演示数据」照常计入，
    保证既有演示申请不被推翻（PLAN_M11 决策点 8）。
    items 里保留每份资料的 review_status，前端据此展示被打回的原因。
    """
    rows = list_documents(db, application_id)
    # 只把「未被判为需复核」的资料计入标签集合；PENDING / ACCEPTED 都放行。
    present = {row.doc_type for row in rows
               if row.review_status != REVIEW_NEEDS_REVIEW}
    missing = [t for t in required_doc_types(account_type) if t not in present]
    return CompletenessOut(
        document_complete=not missing,
        missing_documents=missing,
        items=[DocumentOut.model_validate(row) for row in rows],
    )


def sample_fields_for(db: Session, application_id: str) -> dict | None:
    """
    取本申请应注入 `extracted_information` 的教学样张字段。

    规则：优先取 `ID_FRONT` 且 `ACCEPTED` 的资料（证件信息在正面），
    其次取第一份 ACCEPTED 资料；查不到样张字段返回 None，调用方回退到
    M5 的教学推定输入（兼容历史 PENDING 数据与绕过 HTTP 的测试造数）。
    这样「上传哪张样张」决定 KYC-003/004 分支，结论仍然确定可复现。
    """
    rows = [r for r in list_documents(db, application_id)
            if r.review_status == REVIEW_ACCEPTED]
    rows.sort(key=lambda r: 0 if r.doc_type == DocType.ID_FRONT.value else 1)
    for row in rows:
        fields = inspector.fields_for_hash(row.file_hash)
        if fields is not None:
            return fields
    return None


def supplement(db: Session, application_id: str, filename: str, content: bytes,
               declared_mime: str | None, doc_type: str,
               uploaded_by: str) -> dict:
    """
    保存补件并重新执行完整性校验；齐全则把申请置回 PROCESSING。

    按 DESIGN.md §5.4：补件走业务接口重启资料校验，不复用 interrupt 长等待，
    Checkpointer 不参与。仍缺件时保持 WAITING_CUSTOMER 并返回新的缺件清单。
    """
    application_service.ensure_waiting_customer(db, application_id)
    saved = save_document(db, application_id, filename, content,
                          declared_mime, doc_type, uploaded_by)

    application = application_service.get_application(db, application_id)
    completeness = check_completeness(db, application_id, application.account_type)

    if completeness.document_complete:
        application_service.restore_processing(db, application_id)
        status = "PROCESSING"
    else:
        # 资料仍不齐：不重置为 PROCESSING，保留等待补件状态等待下一次补件。
        status = "WAITING_CUSTOMER"

    return {
        "document_id": saved.document_id,
        "status": status,
        "document_complete": completeness.document_complete,
        "missing_documents": completeness.missing_documents,
    }
