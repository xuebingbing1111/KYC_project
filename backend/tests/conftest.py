'''
test/conftest.py
测试配置
'''

import os

# 环境变量必须在导入应用之前设置，
# 避免应用或其依赖在 import 阶段读到真实配置 / 触发外部连接。
os.environ.setdefault("DEEPSEEK_API_KEY", "test-placeholder")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_kyc.db")

import pytest
from starlette.testclient import TestClient
from backend.main import app


@pytest.fixture
def client():
    """测试客户端 fixture，所有测试用例可以直接注入 client"""
    return TestClient(app)


# ---------------------------------------------------------------------------
# M3 共享夹具：SQLite 内存库 + 依赖覆盖 + 虚构演示数据
# 说明：所有 M3 测试都通过 kyc_env 访问数据库，绝不连本机 MySQL 业务库；
#       文件存储目录重定向到 pytest 的 tmp_path，避免污染项目 storage/。
# ---------------------------------------------------------------------------

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend import config
from backend.database.connection import Base, get_db
from backend.utils import security
import backend.models as m


def _m3_engine():
    """创建 M3 测试专用内存库；StaticPool 保证多个会话复用同一连接。"""
    return create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


def _m3_seed(engine):
    """写入虚构角色、两个客户、两个用户及一条他人申请，供权限测试使用。"""
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        for rid, code in [("R-C", "CUSTOMER"), ("R-R", "KYC_REVIEWER"),
                          ("R-O", "COMPLIANCE_OFFICER"), ("R-A", "ADMIN")]:
            s.add(m.SysRole(role_id=rid, role_code=code, role_name=code))
        for uid, uname in [("U-A", "cust_demo"), ("U-B", "b_demo")]:
            s.add(m.SysUser(user_id=uid, username=uname,
                            password_hash=security.hash_password("123456"),
                            status="ACTIVE"))
            s.add(m.SysUserRole(user_role_id=f"UR-{uid}", user_id=uid, role_id="R-C"))
        s.add(m.KycCustomer(customer_id="C-A", user_id="U-A"))
        s.add(m.KycCustomer(customer_id="C-B", user_id="U-B"))
        # APP-B 属于客户 B，用于验证客户 A 不能越权访问（KYC-015）。
        s.add(m.KycApplication(application_id="APP-B", customer_id="C-B",
                               status="DRAFT", account_type="Ⅰ类账户"))
        s.commit()


@pytest.fixture
def kyc_env(monkeypatch, tmp_path):
    """
    M3 测试环境：把 get_db 覆盖到内存库、把文件存储重定向到临时目录。

    返回字典含 client（测试客户端）、engine（内存库引擎）与两个角色的 Token 请求头，
    测试结束后清理依赖覆盖，避免影响其他测试文件。
    """
    engine = _m3_engine()
    _m3_seed(engine)

    def override_db():
        """把 get_db 覆盖为内存库会话，隔离测试与 MySQL 业务库。"""
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    # 上传文件写入 pytest 临时目录，不落到项目 storage/。
    monkeypatch.setattr(config, "STORAGE_DIR", str(tmp_path))
    # M9 起 submit / 补件会启动 LangGraph。本夹具只验证申请与资料的状态机，
    # 图执行在别的库里（会找不到这条申请），既没必要跑也没有意义 ——
    # 显式把它挡掉，避免测试暗中写其他库、也避免用例因外部原因变慢。
    # 工作流启动本身的覆盖在 test_console_api.py（那套夹具连的是同一个内存库）。
    from backend.services import workflow_service
    monkeypatch.setattr(workflow_service, "start_after", lambda *args, **kwargs: {
        "status": "SKIPPED", "workflow_status": None, "reason": "测试夹具不启动工作流"})

    env = {
        "client": TestClient(app),
        "engine": engine,
        "headers": {"Authorization": "Bearer " + security.create_access_token(
            "U-A", "CUSTOMER", "cust_demo")},
        "other_headers": {"Authorization": "Bearer " + security.create_access_token(
            "U-B", "CUSTOMER", "b_demo")},
        "other_application_id": "APP-B",
        "storage_dir": tmp_path,
    }
    yield env
    app.dependency_overrides.clear()
