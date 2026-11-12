'''
主程序入口
装配 FastAPI 应用：CORS、request_id 中间件、统一异常响应、路由注册。
'''
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware

from backend.api import (account_api, application_api, auth, document_api, review_api,
                         statistics_api, workflow_api)
from backend.schemas.response import fail, ok, set_request_id

app = FastAPI(title="KYC 智能开户与合规审核系统", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    '''为每个请求生成 request_id，写入上下文与响应头。'''
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    set_request_id(rid)
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    '''业务/权限异常统一成 {code,message,data,request_id}，不泄露堆栈。'''
    return JSONResponse(
        status_code=exc.status_code,
        content=fail(exc.status_code, str(exc.detail)),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    '''兜底异常：面向用户只给通用说明，细节写服务端日志。'''
    return JSONResponse(status_code=500, content=fail(500, "服务内部错误"))


app.include_router(auth.router)
# M3：申请与资料路由；必须注册在文件末尾的 404 兜底路由之前。
app.include_router(application_api.router)
app.include_router(document_api.router)
# M7：人工审批待办与提交（两级 interrupt 的恢复入口）。
app.include_router(review_api.router)
# M9：前端 13 页需要的只读接口 —— 进度/事件、账户、统计/审计/用户。
# 全部只读；启动与恢复仍只走 submit / materials / reviews 三类业务动作。
app.include_router(workflow_api.router)
app.include_router(account_api.router)
app.include_router(statistics_api.router)


@app.get("/health")
def health():
    '''健康检查：判断后端服务是否正常启动。'''
    return ok({"status": "ok"})


@app.api_route(
    "/{full_path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    include_in_schema=False,
)
def not_found(full_path: str):
    '''兜底路由：把未匹配的请求也纳入统一响应格式。'''
    raise HTTPException(status_code=404, detail="接口不存在")
