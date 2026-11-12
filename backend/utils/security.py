'''
安全工具：密码哈希、演示 JWT、认证与对象级授权依赖

角色只从服务端签发的 Token 解析，绝不信任请求体里的 role / reviewer_id。
演示 Token 仅限课堂环境；正式环境应换成可靠身份认证并替换 SECRET_KEY。
'''
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend import config
from backend.database.connection import get_db
import backend.models as m

_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    '''用 bcrypt 生成密码哈希。'''
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    '''校验密码；遇到占位值或非法哈希一律返回 False，不放行。'''
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: str, role: str, username: str | None = None,
                        expires_hours: int | None = None) -> str:
    '''签发 HS256 演示 Token，载荷含 user_id / role / username / exp。'''
    hours = config.ACCESS_TOKEN_EXPIRE_HOUR if expires_hours is None else expires_hours
    now = datetime.now(timezone.utc)
    payload = {
        "user_id": user_id,
        "role": role,
        "username": username,
        "iat": now,
        "exp": now + timedelta(hours=hours),
    }
    return jwt.encode(payload, config.SECRET_KEY, algorithm=config.ALGORITHM)


def decode_access_token(token: str) -> dict:
    '''解析并校验签名与有效期；失败统一抛 ValueError。'''
    try:
        return jwt.decode(token, config.SECRET_KEY, algorithms=[config.ALGORITHM])
    except jwt.PyJWTError as exc:
        raise ValueError("Token 无效或已过期") from exc


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict:
    '''从 Bearer Token 解析当前用户上下文。'''
    if creds is None or not creds.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未提供认证 Token")
    try:
        return decode_access_token(creds.credentials)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


def require_role(*roles: str):
    '''生成一个角色依赖：不在允许列表内一律 403。'''
    async def _dependency(user: dict = Depends(get_current_user)) -> dict:
        """角色校验依赖：当前用户角色不在允许列表内时返回 403。"""
        if user.get("role") not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="当前角色无权执行此操作")
        return user
    return _dependency


def require_application_owner(
    application_id: str,
    user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    '''
    对象级授权：客户只能访问本人申请（KYC-015）。
    审核员 / 合规主管 / 管理员按授权任务范围放行；
    真正的任务绑定由 M7 审批模块进一步校验。
    '''
    if user.get("role") in ("KYC_REVIEWER", "COMPLIANCE_OFFICER", "ADMIN"):
        return user

    application = db.get(m.KycApplication, application_id)
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="申请不存在")

    customer = db.get(m.KycCustomer, application.customer_id)
    if customer is None or customer.user_id != user.get("user_id"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问他人申请")
    return user
