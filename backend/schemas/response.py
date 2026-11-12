'''
schemas/response.py
统一响应模型：{code, message, data, request_id}
code = 0 表示成功，非 0 为业务错误码；HTTP 状态码另行使用。
request_id 由中间件写入 ContextVar，便于全链路追踪。
'''
import uuid
from contextvars import ContextVar

_request_id: ContextVar[str | None] = ContextVar("kyc_request_id", default=None)


def set_request_id(request_id: str) -> None:
    '''由 HTTP 中间件在请求开始时写入。'''
    _request_id.set(request_id)


def get_request_id() -> str | None:
    """读取当前请求上下文中由中间件写入的 request_id。"""
    return _request_id.get()


def ok(data, message="ok", request_id=None):
    '''成功响应。'''
    return {
        "code": 0,
        "message": message,
        "data": data,
        "request_id": request_id or get_request_id() or uuid.uuid4().hex[:8],
    }


def fail(code, message, request_id=None):
    '''失败响应；message 只放面向用户的说明，不含堆栈或连接信息。'''
    return {
        "code": code,
        "message": message,
        "data": {},
        "request_id": request_id or get_request_id() or uuid.uuid4().hex[:8],
    }
