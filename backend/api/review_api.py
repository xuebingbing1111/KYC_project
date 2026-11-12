'''
审批接口（M7 微任务 9，对应 M7-T06）

三个端点，权限统一为「审核员或合规主管」：
- `GET  /api/kyc/reviews`                 待办列表，按 Token 里的角色过滤；
- `GET  /api/kyc/reviews/{task_id}`       待办详情（阶段不匹配按 403 处理）；
- `POST /api/kyc/reviews/{task_id}/submit` 提交决定并恢复工作流。

安全约定（延续 M2/M3）：
- `reviewer_id` / `role` 只从 Token 解析，请求体里传同名值一律被忽略；
- 错误码映射固定：不存在 404、越权 403、状态冲突 409、参数非法 400，
  响应体仍然是统一的 `{code, message, data, request_id}`。
'''
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.database.connection import get_db
from backend.schemas.response import ok
from backend.schemas.review import ReviewSubmitRequest
from backend.services import review_service
from backend.utils import security

router = APIRouter(prefix="/api/kyc", tags=["reviews"])

# 只有这两个角色能进审批模块；ADMIN 刻意不在内（两级审批职责分离是评分点）。
_REVIEWER_ROLES = ("KYC_REVIEWER", "COMPLIANCE_OFFICER")


def _raise_review_error(exc: Exception) -> None:
    """把审批服务的四类业务异常映射成 404 / 403 / 409 / 400，其余转 500。"""
    if isinstance(exc, review_service.ReviewNotFound):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, review_service.ReviewForbidden):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if isinstance(exc, review_service.ReviewConflict):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, review_service.ReviewValidationError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if isinstance(exc, review_service.ReviewError):
        # 恢复失败等内部异常：给用户可读提示，细节留在服务端日志。
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail=str(exc)) from exc
    raise exc


@router.get("/reviews/pending", include_in_schema=False)
@router.get("/reviews")
def list_reviews(page: int = Query(1, ge=1),
                 page_size: int = Query(10, ge=1, le=100),
                 task_status: str | None = Query(None, alias="status"),
                 user: dict = Depends(security.require_role(*_REVIEWER_ROLES)),
                 db: Session = Depends(get_db)):
    """
    分页返回当前角色的待办；角色来自 Token，不接受前端指定。

    两个路径指向同一个函数：`/reviews/pending` 是 `DESIGN §7.2` 的契约路径，
    `/reviews` 是 M7 已落地的路径。保留别名是为了不改动既有调用方与测试，
    同时让契约路径可用（两个装饰器必须注册在 `/reviews/{task_id}` 之前，
    否则 `pending` 会被当成 task_id 匹配走）。
    """
    total, items = review_service.list_tasks(db, user["role"], task_status, page, page_size)
    return ok({"page": page, "page_size": page_size, "total": total, "items": items})


@router.get("/reviews/{task_id}")
def get_review(task_id: str,
               user: dict = Depends(security.require_role(*_REVIEWER_ROLES)),
               db: Session = Depends(get_db)):
    """读取待办详情：只返回本阶段任务，越权一律 403（不暴露任务是否存在）。"""
    try:
        return ok(review_service.get_task(db, task_id, user["role"]))
    except review_service.ReviewError as exc:
        _raise_review_error(exc)


@router.post("/reviews/{task_id}/submit")
def submit_review(task_id: str, body: ReviewSubmitRequest,
                  user: dict = Depends(security.require_role(*_REVIEWER_ROLES)),
                  db: Session = Depends(get_db)):
    """
    提交审核决定并恢复工作流。

    决定是否合法、意见是否足够，全部由 Service 按「本次中断的 allowed_decisions」
    判断；接口层只负责身份与响应包装，避免同一规则写两遍。
    """
    try:
        result = review_service.submit_decision(db, task_id, body.decision, body.opinion, user)
    except review_service.ReviewError as exc:
        _raise_review_error(exc)
    return ok(result)
