'''
测试演示客户注册（M11 / DESIGN V1.0.7，RED 先行）

对应 KYC-023 与 §7.2 第 24 条接口。重点守四条边界：
1. 只创建 CUSTOMER，请求体伪造 role 一律无效（硬约束 8：前端传值不可信）；
2. 同步创建虚构客户档案 —— 否则注册用户能登录却建不了申请；
3. 不采集真实 PII、不返回 Token 或密码哈希；
4. 注册用户依然受对象级鉴权约束，只能访问本人申请。

测试用 kyc_env 独立内存库，不污染 `test_console_api.py` 里
「/users 恰好 4 个演示账号」的断言。
'''
from sqlalchemy.orm import Session

import backend.models as m
from backend.utils import security

REGISTER = "/api/auth/register"
LOGIN = "/api/auth/login"
APPS = "/api/kyc/applications"


def _register(client, username="new_demo", password="123456", **extra):
    """发起一次注册请求；extra 用于构造伪造字段（如 role）。"""
    body = {"username": username, "password": password, "confirm_password": password}
    body.update(extra)
    return client.post(REGISTER, json=body)


def _token_for(client, username, password):
    """用刚注册的账号登录，返回 Bearer 请求头。"""
    r = client.post(LOGIN, json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    return {"Authorization": f"Bearer {data['access_token']}"}, data


# ---------- 基本契约 ----------

def test_register_creates_customer_account_without_token(kyc_env):
    """注册只回 user_id / username / role，绝不回 Token 或任何凭据。"""
    r = _register(kyc_env["client"])
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["role"] == "CUSTOMER"
    assert data["username"] == "new_demo"
    assert data["user_id"]
    assert "access_token" not in data
    assert "password_hash" not in data
    assert "password" not in data

    with Session(kyc_env["engine"]) as s:
        user = s.query(m.SysUser).filter_by(username="new_demo").one()
        assert security.verify_password("123456", user.password_hash)
        assert user.status == "ACTIVE"
        # 角色绑定只给 CUSTOMER，且角色 ID 按角色表查询得出（不写死某个编码）。
        link = s.query(m.SysUserRole).filter_by(user_id=user.user_id).one()
        role = s.get(m.SysRole, link.role_id)
        assert role.role_code == "CUSTOMER"
        # 关键：必须同时建客户档案，否则 get_customer_id 会让新建申请失败。
        customer = s.query(m.KycCustomer).filter_by(user_id=user.user_id).one()
        assert customer.customer_id
        # 教学边界：注册不采集任何真实身份信息。
        assert customer.name_encrypted is None
        assert customer.phone_masked is None


def test_duplicate_username_is_rejected(kyc_env):
    """重名必须明确拒绝，且不覆盖既有账号的密码哈希。"""
    assert _register(kyc_env["client"], "new_demo").status_code == 200
    r = _register(kyc_env["client"], "new_demo", "654321")
    assert r.status_code == 409
    # 项目的统一异常处理器把 HTTPException 转成 {code, message} 信封，不是 detail。
    assert "已被注册" in r.json()["message"]
    # 原密码仍有效，新密码无效 —— 证明没有发生覆盖。
    assert kyc_env["client"].post(LOGIN, json={
        "username": "new_demo", "password": "123456"}).status_code == 200
    assert kyc_env["client"].post(LOGIN, json={
        "username": "new_demo", "password": "654321"}).status_code == 401


def test_weak_password_and_mismatch_are_rejected(kyc_env):
    """短密码、非法用户名、两次密码不一致都在入参层被拒。"""
    cases = [
        {"username": "ab", "password": "123456", "confirm_password": "123456"},
        {"username": "bad name!", "password": "123456", "confirm_password": "123456"},
        {"username": "ok_demo", "password": "12345", "confirm_password": "12345"},
        {"username": "ok_demo", "password": "123456", "confirm_password": "654321"},
    ]
    for body in cases:
        r = kyc_env["client"].post(REGISTER, json=body)
        assert r.status_code == 422, f"{body} 应被拒绝：{r.text}"
    with Session(kyc_env["engine"]) as s:
        assert s.query(m.SysUser).filter_by(username="ok_demo").count() == 0


def test_frontend_supplied_role_is_ignored(kyc_env):
    """KYC-023 核心：注册请求里塞 role=ADMIN 也不能提权（硬约束 8）。"""
    r = _register(kyc_env["client"], "evil_demo", role="ADMIN",
                  reviewer_id="someone", is_admin=True)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["role"] == "CUSTOMER"
    _, login_data = _token_for(kyc_env["client"], "evil_demo", "123456")
    assert login_data["role"] == "CUSTOMER"
    # Token 解出的角色同样只能是 CUSTOMER。
    payload = security.decode_access_token(login_data["access_token"])
    assert payload["role"] == "CUSTOMER"


# ---------- 注册后的完整业务闭环 ----------

def test_registered_user_can_login_and_create_application(kyc_env):
    """注册 → 登录 → 建申请全程可走，证明客户档案接线正确。"""
    assert _register(kyc_env["client"], "flow_demo").status_code == 200
    headers, _ = _token_for(kyc_env["client"], "flow_demo", "123456")
    body = {
        "full_name": "新用户（虚构）", "age": 26, "occupation": "测试员",
        "phone": "13900000000", "address": "虚构市虚构路 9 号",
        "account_type": "Ⅰ类账户", "purpose": "日常储蓄",
    }
    r = kyc_env["client"].post(APPS, json=body, headers=headers)
    assert r.status_code == 200, r.text
    app_id = r.json()["data"]["application_id"]

    # 本人申请可读；列表只应包含自己这一条。
    assert kyc_env["client"].get(f"{APPS}/{app_id}", headers=headers).status_code == 200
    listing = kyc_env["client"].get(APPS, headers=headers).json()["data"]
    assert [x["application_id"] for x in listing["items"]] == [app_id]


def test_registered_user_cannot_read_others_application(kyc_env):
    """新注册用户访问他人申请仍返回 403（对象级鉴权不因注册而放松）。"""
    assert _register(kyc_env["client"], "guard_demo").status_code == 200
    headers, _ = _token_for(kyc_env["client"], "guard_demo", "123456")
    r = kyc_env["client"].get(f"{APPS}/{kyc_env['other_application_id']}", headers=headers)
    assert r.status_code == 403


def test_generated_ids_fit_mysql_varchar36(kyc_env):
    """回归（真实库 500 教训）：SQLite 不校验 VARCHAR 长度，MySQL 会。

    sys_user.user_id / sys_user_role.user_role_id / kyc_customer.customer_id
    三列都是 VARCHAR(36)，注册生成的 ID 必须 ≤36 字符，否则真实库报
    `Data too long for column` 而测试库全绿。
    """
    r = _register(kyc_env["client"], "length_demo")
    assert r.status_code == 200, r.text
    with Session(kyc_env["engine"]) as s:
        user = s.query(m.SysUser).filter_by(username="length_demo").one()
        link = s.query(m.SysUserRole).filter_by(user_id=user.user_id).one()
        customer = s.query(m.KycCustomer).filter_by(user_id=user.user_id).one()
        assert len(user.user_id) <= 36, f"user_id 超长：{user.user_id}"
        assert len(link.user_role_id) <= 36, f"user_role_id 超长：{link.user_role_id}"
        assert len(customer.customer_id) <= 36, f"customer_id 超长：{customer.customer_id}"
        assert customer.user_id == user.user_id


def test_registration_does_not_change_demo_accounts(kyc_env):
    """注册不影响 4 角色基线与既有演示账号，/users 权限与脱敏保持原样。"""
    with Session(kyc_env["engine"]) as s:
        before = s.query(m.SysUser).count()
        roles_before = sorted(r.role_code for r in s.query(m.SysRole).all())
    assert _register(kyc_env["client"], "extra_demo").status_code == 200
    with Session(kyc_env["engine"]) as s:
        assert s.query(m.SysUser).count() == before + 1
        assert sorted(r.role_code for r in s.query(m.SysRole).all()) == roles_before
