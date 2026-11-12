'''
应用程序接口api
（M3 微任务 11 / 13）申请类 HTTP 端点：创建、列表、详情、编辑、提交、补件、报告占位。

端点与权限（DESIGN.md §7.2）：
- 创建 / 列表：仅 CUSTOMER；列表只返回本人申请。
- 详情 / 编辑 / 提交 / 补件：统一挂 M2 的 require_application_owner 做对象级授权，
  角色由 Token 解析，前端传值不可信；写操作额外要求 CUSTOMER 角色。
- 报告接口在 M4/M10 实现前明确返回 501，不伪造成功数据。
'''
from fastapi import (APIRouter, BackgroundTasks, Depends, File, Form, HTTPException,
                     Query, UploadFile, status)
from sqlalchemy.orm import Session

from backend.database.connection import get_db
from backend.schemas.application import ApplicationCreate, ApplicationUpdate
from backend.schemas.document import DocType
from backend.schemas.response import ok
from backend.services import application_service, document_service, report_service, workflow_service
from backend.services.application_service import ApplicationConflict, ApplicationNotFound
from backend.utils import security

router = APIRouter(prefix="/api/kyc", tags=["applications"])


def _raise_service_error(exc: Exception) -> None:
    """把 Service 层的两类异常映射成 404 / 409，其余原样抛出交给全局处理器。"""
    if isinstance(exc, ApplicationNotFound):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, ApplicationConflict):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    raise exc


@router.post("/applications")
def create_application(body: ApplicationCreate,
                       user: dict = Depends(security.require_role("CUSTOMER")),
                       db: Session = Depends(get_db)):
    """创建申请草稿：customer_id 由 Token 的 user_id 映射，请求体里的同名值被忽略。"""
    try:
        row = application_service.create_draft(db, user["user_id"], body)
    except (ApplicationNotFound, ApplicationConflict) as exc:
        _raise_service_error(exc)
    return ok(application_service.to_out(db, row).model_dump(mode="json"))


@router.get("/applications")
def list_applications(page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100),
                      user: dict = Depends(security.require_role("CUSTOMER")),
                      db: Session = Depends(get_db)):
    """分页返回当前客户本人的申请列表，绝不按前端传入的 customer_id 过滤。"""
    customer_id = application_service.get_customer_id(db, user["user_id"])
    total, rows = application_service.list_applications(db, customer_id, page, page_size)
    return ok({
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": [application_service.to_out(db, r).model_dump(mode="json") for r in rows],
    })


@router.get("/applications/{application_id}")
def get_application(application_id: str,
                    _: dict = Depends(security.require_application_owner),
                    db: Session = Depends(get_db)):
    """读取申请详情；非所有者返回 403（KYC-015），不存在返回 404。"""
    row = application_service.get_application(db, application_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="申请不存在")
    return ok(application_service.to_out(db, row).model_dump(mode="json"))


@router.put("/applications/{application_id}")
def update_application(application_id: str, body: ApplicationUpdate,
                       _: dict = Depends(security.require_application_owner),
                       user: dict = Depends(security.require_role("CUSTOMER")),
                       db: Session = Depends(get_db)):
    """编辑草稿；已提交申请返回 409，并发修改由 version 条件更新拦截。"""
    try:
        row = application_service.update_draft(db, application_id, body)
    except (ApplicationNotFound, ApplicationConflict) as exc:
        _raise_service_error(exc)
    return ok(application_service.to_out(db, row).model_dump(mode="json"))


@router.post("/applications/{application_id}/submit")
def submit_application(application_id: str,
                       background_tasks: BackgroundTasks,
                       _: dict = Depends(security.require_application_owner),
                       user: dict = Depends(security.require_role("CUSTOMER")),
                       db: Session = Depends(get_db)):
    """
    提交申请（幂等）：DRAFT → SUBMITTED，并在响应中附带资料完整性清单。

    M9 起本接口负责**启动工作流**（DESIGN §7.2「提交并启动工作流」）：
    只有本次真的从 DRAFT 迁移成功才启动，重复提交只返回既有结果
    （`workflow_start.status=SKIPPED`），避免同一个人多点几次就跑出几条线。
    """
    # 先记下提交前的状态：它决定「本次是否发生了迁移」，也是启动与否的唯一判据。
    previous_status = application_service.get_application(db, application_id).status
    try:
        row = application_service.submit(db, application_id)
    except (ApplicationNotFound, ApplicationConflict) as exc:
        _raise_service_error(exc)
    completeness = document_service.check_completeness(db, application_id, row.account_type)
    data = application_service.to_out(db, row).model_dump(mode="json")
    data.update({
        "document_complete": completeness.document_complete,
        "missing_documents": completeness.missing_documents,
        "workflow_start": workflow_service.start_after(
            application_id,
            when=previous_status == "DRAFT",
            reason="申请此前已提交，未重复启动工作流",
            background_tasks=background_tasks,
        ),
    })
    return ok(data)


@router.post("/applications/{application_id}/materials")
def supplement_materials(application_id: str,
                         background_tasks: BackgroundTasks,
                         doc_type: DocType = Form(...),
                         file: UploadFile = File(...),
                         _: dict = Depends(security.require_application_owner),
                         user: dict = Depends(security.require_role("CUSTOMER")),
                         db: Session = Depends(get_db)):
    """
    提交补件：仅 WAITING_CUSTOMER 可调用，保存后重新校验完整性。

    按 DESIGN.md §5.4，补件走业务接口重启资料校验，不复用 interrupt；
    文件校验复用 M2 的 file_handler，非法/超大文件返回 400（KYC-019/020）。

    M9 起：补件后**刚好齐全**（状态回到 PROCESSING）会重跑工作流 ——
    缺件路径在 `request_materials` 节点就结束了，不重跑就永远出不了结论。
    """
    content = file.file.read()
    try:
        result = document_service.supplement(
            db, application_id, file.filename or "upload.bin", content,
            file.content_type, doc_type.value, user["user_id"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except (ApplicationNotFound, ApplicationConflict) as exc:
        _raise_service_error(exc)

    # 仅当补件后资料齐全（服务返回 PROCESSING）才重跑；仍缺件就继续等下一次补件。
    result["workflow_start"] = workflow_service.start_after(
        application_id,
        when=result.get("status") == "PROCESSING",
        reason="资料仍不齐全，暂不重跑工作流",
        background_tasks=background_tasks,
    )
    return ok(result)


@router.get("/applications/{application_id}/report")
def get_application_report(application_id: str,
                           _: dict = Depends(security.require_application_owner),
                           db: Session = Depends(get_db)):
    """
    最终报告（M9 由 501 占位转为真实实现）。

    「审核结论」与「账户结果」分区返回，允许 `APPROVED + OPEN_FAILED`；
    还没结论时 `phase=IN_PROGRESS`、`decision=null`，绝不填占位值。
    """
    try:
        return ok(report_service.build_report(db, application_id))
    except ApplicationNotFound as exc:
        _raise_service_error(exc)


@router.get("/applications/{application_id}/review-detail")
def get_review_detail(application_id: str,
                      _: dict = Depends(security.require_role(
                          "KYC_REVIEWER", "COMPLIANCE_OFFICER", "ADMIN")),
                      db: Session = Depends(get_db)):
    """
    审核详情（工作台证据源）：核验、筛查候选、逐条风险因素、历史审核任务。

    只对审核角色开放；客户即使拥有该申请也看不到（避免把「为什么被拦」
    的具体规则暴露给被试者，也不给规避规则留口子）。
    """
    try:
        return ok(report_service.build_review_detail(db, application_id))
    except ApplicationNotFound as exc:
        _raise_service_error(exc)
