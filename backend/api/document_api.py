'''
文档接口api
（M3 微任务 12 / 13）资料类 HTTP 端点：上传、清单、元数据、提取占位。

安全约定：
- 上传、清单、元数据、提取全部经过 M2 的 require_application_owner 做对象级授权；
  multipart 表单里的 application_id 无法直接挂路径依赖，因此在路由内显式调用同一函数，
  不手写 user_id 比较，保证授权逻辑只存在于 M2 一处。
- 角色一律来自 Token；文件校验复用 M2 的 file_handler，本层不另写一套。
'''
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

import backend.models as m
from backend.database.connection import get_db
from backend.schemas.document import DocType, DocumentOut
from backend.schemas.response import ok
from backend.services import document_service
from backend.utils import security

router = APIRouter(prefix="/api/kyc", tags=["documents"])

# 这些状态下工作流已推进或已归档，不允许再补传资料改变输入。
_CLOSED_STATUSES = {"PROCESSING", "WAITING_REVIEW", "COMPLETED", "FAILED"}


@router.post("/documents/upload")
def upload_document(application_id: str = Form(...),
                    doc_type: DocType = Form(...),
                    file: UploadFile = File(...),
                    user: dict = Depends(security.require_role("CUSTOMER")),
                    db: Session = Depends(get_db)):
    """
    上传一份开户资料：先做对象级授权，再校验文件，最后写元数据。

    文件本体进 STORAGE_DIR、元数据进 MySQL（DESIGN.md §6.3）；
    非法类型 / 文件头不符 / MIME 不符 / 超 5MB 一律 400（KYC-019/020）。
    """
    # 表单参数无法由路径依赖自动注入，显式调用 M2 的授权函数，保持单一授权实现。
    security.require_application_owner(application_id, user, db)

    application = db.get(m.KycApplication, application_id)
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="申请不存在")
    if application.status in _CLOSED_STATUSES:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="当前申请状态不允许上传资料")

    content = file.file.read()
    try:
        row = document_service.save_document(
            db, application_id, file.filename or "upload.bin", content,
            file.content_type, doc_type.value, user["user_id"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return ok(DocumentOut.model_validate(row).model_dump(mode="json"))


@router.get("/applications/{application_id}/documents")
def list_application_documents(application_id: str,
                               _: dict = Depends(security.require_application_owner),
                               db: Session = Depends(get_db)):
    """
    返回某申请的资料清单与完整性检查结果。

    KYC-002：缺件时 document_complete=False 且 missing_documents 非空，
    M3 不因此启动工作流或修改申请状态。
    """
    application = db.get(m.KycApplication, application_id)
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="申请不存在")
    result = document_service.check_completeness(db, application_id, application.account_type)
    return ok(result.model_dump(mode="json"))


@router.get("/documents/{document_id}")
def get_document(document_id: str,
                 user: dict = Depends(security.get_current_user),
                 db: Session = Depends(get_db)):
    """读取单份资料元数据；先按资料反查申请，再做对象级授权。"""
    row = document_service.get_document(db, document_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="资料不存在")
    security.require_application_owner(row.application_id, user, db)
    return ok(DocumentOut.model_validate(row).model_dump(mode="json"))


@router.post("/documents/{document_id}/extract")
def extract_document(document_id: str,
                     user: dict = Depends(security.get_current_user),
                     db: Session = Depends(get_db)):
    """
    资料结构化提取占位：M4 才会接入模型客户端。

    即使尚未实现也先校验归属，避免占位接口成为越权读取入口；
    明确返回 501 而不是伪造成功结果（模型不得决定风险或结论）。
    """
    row = document_service.get_document(db, document_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="资料不存在")
    security.require_application_owner(row.application_id, user, db)
    raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED,
                        detail="资料结构化提取将在 M4 实现")
