'''
M2 认证、对象级授权、统一异常测试

对应 PLAN_M2.md 微任务 1 / 4 / 14（M2-T01、T02、T04、T05、T09）。
越权测试使用测试专用 app + SQLite 内存库夹具，不提前实现 M3 的业务 API。
'''
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.database.connection import Base, get_db
from backend.main import app
from backend.schemas.response import ok
from backend.utils import security
import backend.models as m

DEMO_PASSWORD = "123456"


# ---------- 密码与 Token（微任务 1） ----------

def test_password_hash_and_verify():
    """验证 bcrypt 哈希与明文不同、正确密码通过、错误密码被拒。"""
    h = security.hash_password(DEMO_PASSWORD)
    assert h != DEMO_PASSWORD
    assert security.verify_password(DEMO_PASSWORD, h)
    assert not security.verify_password("wrong-password", h)


def test_access_token_roundtrip():
    """验证签发的 JWT 能解出 user_id、role、username 且含过期时间。"""
    token = security.create_access_token("USER-CUST-DEMO", "CUSTOMER", "cust_demo")
    payload = security.decode_access_token(token)
    assert payload["user_id"] == "USER-CUST-DEMO"
    assert payload["role"] == "CUSTOMER"
    assert payload["username"] == "cust_demo"
    assert "exp" in payload


def test_tampered_token_rejected():
    """验证篡改签名后的 Token 被 decode_access_token 拒绝。"""
    token = security.create_access_token("USER-CUST-DEMO", "CUSTOMER", "cust_demo")
    tampered = token[:-3] + "AAA" if not token.endswith("AAA") else token[:-3] + "BBB"
    with pytest.raises(ValueError):
        security.decode_access_token(tampered)


def test_expired_token_rejected():
    """验证负有效期生成的过期 Token 被拒绝。"""
    token = security.create_access_token("USER-CUST-DEMO", "CUSTOMER", "cust_demo", expires_hours=-1)
    with pytest.raises(ValueError):
        security.decode_access_token(token)


# ---------- 测试夹具：SQLite 内存库 ----------

def _mem_engine():
    """创建测试专用 SQLite 内存库引擎，StaticPool 保证同一连接被多个会话复用。"""
    return create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


def _seed_auth(engine, with_apps=True):
    """在测试库插入角色、用户、客户与申请，为对象级授权测试准备数据。"""
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        for rid, code in [("R-C", "CUSTOMER"), ("R-R", "KYC_REVIEWER"),
                          ("R-O", "COMPLIANCE_OFFICER"), ("R-A", "ADMIN")]:
            s.add(m.SysRole(role_id=rid, role_code=code, role_name=code))
        for uid, uname, rid in [("U-A", "cust_demo", "R-C"), ("U-B", "b_demo", "R-C"),
                                ("U-R", "reviewer_demo", "R-R"), ("U-O", "officer_demo", "R-O"),
                                ("U-ADM", "admin_demo", "R-A")]:
            s.add(m.SysUser(user_id=uid, username=uname,
                            password_hash=security.hash_password(DEMO_PASSWORD), status="ACTIVE"))
            s.add(m.SysUserRole(user_role_id=f"UR-{uid}", user_id=uid, role_id=rid))
        if with_apps:
            s.add(m.KycCustomer(customer_id="C-A", user_id="U-A"))
            s.add(m.KycCustomer(customer_id="C-B", user_id="U-B"))
            s.add(m.KycApplication(application_id="APP-B", customer_id="C-B",
                                   status="DRAFT", account_type="Ⅰ类账户"))
        s.commit()


def _token(uid, role, uname):
    """构造带 Bearer 演示 Token 的请求头。"""
    return {"Authorization": f"Bearer {security.create_access_token(uid, role, uname)}"}


@pytest.fixture
def client_with_db():
    """生产 app + 内存库覆盖 get_db，测试后清理 override。"""
    engine = _mem_engine()
    _seed_auth(engine)

    def override_db():
        """把 get_db 依赖覆盖为 SQLite 内存库会话，隔离测试与 MySQL 业务库。"""
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_db] = override_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def guarded_app():
    """测试专用 app：验证对象级授权与角色依赖，不引入 M3 业务路由。"""
    engine = _mem_engine()
    _seed_auth(engine)
    test_app = FastAPI()

    def override_db():
        """把 get_db 依赖覆盖为 SQLite 内存库会话，隔离测试与 MySQL 业务库。"""
        with Session(engine) as s:
            yield s

    test_app.dependency_overrides[get_db] = override_db

    @test_app.get("/applications/{application_id}")
    def detail(application_id: str, _=Depends(security.require_application_owner)):
        """测试专用只读申请详情路由，仅用于验证对象级授权依赖。"""
        return ok({"application_id": application_id})

    @test_app.post("/compliance/{task_id}/submit")
    def compliance(task_id: str, _=Depends(security.require_role("COMPLIANCE_OFFICER"))):
        """测试专用合规提交路由，仅用于验证角色依赖。"""
        return ok({"task_id": task_id})

    yield TestClient(test_app)


# ---------- 越权与角色（KYC-015 / KYC-016） ----------

def test_customer_cannot_read_others_application(guarded_app):
    """验证客户 A 访问客户 B 的申请返回 403（KYC-015）。"""
    r = guarded_app.get("/applications/APP-B", headers=_token("U-A", "CUSTOMER", "cust_demo"))
    assert r.status_code == 403


def test_owner_can_read_own_application(guarded_app):
    """验证申请拥有者可以正常读取自己的申请。"""
    r = guarded_app.get("/applications/APP-B", headers=_token("U-B", "CUSTOMER", "b_demo"))
    assert r.status_code == 200
    assert r.json()["data"]["application_id"] == "APP-B"


def test_reviewer_cannot_submit_compliance_task(guarded_app):
    """验证普通审核员提交合规任务返回 403（KYC-016）。"""
    r = guarded_app.post("/compliance/TASK-1/submit",
                         headers=_token("U-R", "KYC_REVIEWER", "reviewer_demo"))
    assert r.status_code == 403


def test_officer_can_submit_compliance_task(guarded_app):
    """验证合规主管可以提交合规任务。"""
    r = guarded_app.post("/compliance/TASK-1/submit",
                         headers=_token("U-O", "COMPLIANCE_OFFICER", "officer_demo"))
    assert r.status_code == 200


def test_missing_token_is_401(guarded_app):
    """验证未携带 Token 的请求返回 401。"""
    assert guarded_app.get("/applications/APP-B").status_code == 401


def test_frontend_supplied_role_is_ignored(guarded_app):
    """请求体里伪造 role 不能提权：角色只从 Token 解出。"""
    r = guarded_app.post("/compliance/TASK-1/submit",
                         headers=_token("U-R", "KYC_REVIEWER", "reviewer_demo"),
                         json={"role": "COMPLIANCE_OFFICER", "reviewer_id": "U-O"})
    assert r.status_code == 403


# ---------- 登录（M2-T04） ----------

def test_four_demo_accounts_can_login(client_with_db):
    """验证 4 个虚构演示账号都能登录并拿到 Token 与服务端角色。"""
    for uname in ("cust_demo", "reviewer_demo", "officer_demo", "admin_demo"):
        r = client_with_db.post("/api/auth/login",
                                json={"username": uname, "password": DEMO_PASSWORD})
        assert r.status_code == 200, uname
        body = r.json()
        assert body["code"] == 0
        assert body["data"]["access_token"]
        assert body["data"]["role"]


def test_wrong_password_returns_401(client_with_db):
    """验证错误密码返回 401 且响应不含堆栈。"""
    r = client_with_db.post("/api/auth/login",
                            json={"username": "cust_demo", "password": "wrong"})
    assert r.status_code == 401
    assert "Traceback" not in r.text


def test_logout_returns_unified_response(client_with_db):
    """验证退出接口返回统一四字段响应。"""
    r = client_with_db.post("/api/auth/logout")
    assert r.status_code == 200
    assert set(r.json()) >= {"code", "message", "data", "request_id"}


# ---------- 统一异常与 request_id（M2-T05） ----------

def test_404_is_unified_response_with_request_id(client_with_db):
    """验证未匹配路由的 404 也走统一响应并带 request_id。"""
    r = client_with_db.get("/no-such-route")
    assert r.status_code == 404
    body = r.json()
    assert set(body) >= {"code", "message", "data", "request_id"}
    assert body["request_id"]
    assert r.headers.get("X-Request-ID")
    assert "Traceback" not in r.text
