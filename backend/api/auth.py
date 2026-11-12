'''
认证接口 api：注册、登录与退出（演示 Token，仅限课堂环境）

V1.0.7 新增 `POST /register`（接口清单第 24 条）：只创建 CUSTOMER，
角色由服务端固定分配；注册不签发 Token，成功后由前端再调登录。
'''
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.database.connection import get_db
from backend.schemas.auth import LoginIn, RegisterIn
from backend.schemas.response import ok
from backend.services import auth_service
from backend.utils import security
import backend.models as m

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register")
def register(body: RegisterIn, db: Session = Depends(get_db)):
    """
    注册演示客户账号（公开接口，不需 Token）。

    请求体里的 role / reviewer_id 等额外字段由 RegisterIn 的
    `extra="ignore"` 静默忽略，角色只能由服务端分配（硬约束 8）。
    重名返回 409；短密码 / 两次不一致 / 非法用户名由 Pydantic 返回 422。
    响应只含 user_id / username / role，不含任何凭据。
    """
    try:
        data = auth_service.register_customer(db, body.username, body.password)
    except auth_service.UsernameTaken as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="用户名已被注册") from exc
    return ok(data)


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    '''校验用户名与 bcrypt 密码哈希，签发只含服务端角色的 Token。'''
    user = db.query(m.SysUser).filter_by(username=body.username).first()
    if user is None or not security.verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="用户名或密码错误")

    link = db.query(m.SysUserRole).filter_by(user_id=user.user_id).first()
    role_row = db.get(m.SysRole, link.role_id) if link else None
    role = role_row.role_code if role_row else "CUSTOMER"

    token = security.create_access_token(user.user_id, role, user.username)
    return ok({
        "access_token": token,
        "token_type": "bearer",
        "role": role,
        "user_id": user.user_id,
    })


@router.post("/logout")
def logout():
    '''演示 Token 无服务端黑名单，登出只需客户端丢弃 Token。'''
    return ok({"message": "已退出"})
