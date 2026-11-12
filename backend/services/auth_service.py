'''
演示客户注册服务（M11 / DESIGN V1.0.7 第 24 条接口）

职责：创建一个**只属于 CUSTOMER 角色**的虚构演示账号，并同步建立客户档案。

安全与业务边界（不可违背）：
- 角色由后端固定分配并写 `sys_user_role`，函数签名里根本没有 role 参数；
  请求体里伪造的 role / reviewer_id 在 Pydantic 层就被忽略（硬约束 8）。
- 不采集姓名 / 证件号 / 手机号等任何真实 PII；`kyc_customer` 只建最小档案，
  敏感字段留空，全部数据仍属教学虚构（硬约束 1）。
- **必须同步建 `kyc_customer`**：`application_service.get_customer_id` 按
  user_id 反查客户档案，缺了它用户能登录却建不了申请（本次调查发现的隐藏坑）。
- 密码走 `security.hash_password`（bcrypt），绝不写占位哈希；不新增表/列。
- 不返回 Token：注册与登录职责分离，前端注册成功后再调登录接口。
'''
from __future__ import annotations

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import backend.models as m
from backend.utils import security

# 注册唯一允许的角色编码；角色 ID 从 sys_role 表按编码查出，不写死某个 ID
# （生产 seed 用 "ROLE-CUSTOMER"，测试夹具用 "R-C"，动态查询两边都成立）。
ROLE_CUSTOMER = "CUSTOMER"


class UsernameTaken(Exception):
    """用户名已被占用；API 层据此返回 409，不泄露其他账号信息。"""


def register_customer(db: Session, username: str, password: str) -> dict:
    """
    创建一个演示客户账号，返回 {user_id, username, role}。

    三步写入放在同一个事务里：系统用户 → 角色绑定 → 虚构客户档案。
    任一步失败整体回滚，避免留下「有用户没档案」的半截账号。

    异常：
        UsernameTaken  —— 用户名已存在（含并发下唯一约束冲突）；
        RuntimeError   —— 角色表缺 CUSTOMER，属于环境未初始化，不静默兜底。
    """
    if db.query(m.SysUser).filter_by(username=username).first() is not None:
        raise UsernameTaken(username)

    role_row = db.query(m.SysRole).filter_by(role_code=ROLE_CUSTOMER).first()
    if role_row is None:
        # 不悄悄给个默认角色 ID：角色表没初始化说明环境有问题，必须显式失败。
        raise RuntimeError("角色表缺少 CUSTOMER，请先运行 database/seed.py")

    # 三张表的主键列都是 VARCHAR(36)：SQLite 测试库不校验长度，真实 MySQL 会报
    # `Data too long for column`（1406）。因此统一用 32 位 hex，绝不加前缀后缀。
    # test_registration.py::test_generated_ids_fit_mysql_varchar36 守着这条边界。
    user_id = uuid.uuid4().hex
    customer_id = uuid.uuid4().hex
    try:
        db.add(m.SysUser(
            user_id=user_id,
            username=username,
            password_hash=security.hash_password(password),
            status="ACTIVE",
        ))
        db.add(m.SysUserRole(
            user_role_id=f"UR-{user_id[:28]}",  # 31 字符，且随 user_id 唯一
            user_id=user_id,
            role_id=role_row.role_id,
        ))
        # 最小客户档案：不写姓名 / 电话，全部敏感字段留空（教学虚构数据）。
        db.add(m.KycCustomer(customer_id=customer_id, user_id=user_id))
        db.commit()
    except IntegrityError as exc:
        # 并发注册同一用户名时靠 unique 约束兜底，语义与预检查保持一致。
        db.rollback()
        raise UsernameTaken(username) from exc

    return {"user_id": user_id, "username": username, "role": ROLE_CUSTOMER}
