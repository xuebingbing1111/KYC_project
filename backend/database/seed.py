'''
虚构种子数据（教学模拟）

全部为虚构人物与模拟业务数据，不含任何真实客户信息、证件或名单。
幂等：使用固定 ID，重复执行不会新增行。
运行：cd kyc_project && python -m backend.database.seed
'''
import json
import uuid
from pathlib import Path
from sqlalchemy.orm import Session
from backend.database.connection import get_engine
from backend.utils.security import hash_password, verify_password
import backend.models as m

MOCK_LIST_PATH = Path(__file__).resolve().parents[1] / "integrations" / "data" / "mock_list_v1.json"
DEMO_PASSWORD = "123456"  # 教学演示账号统一密码（应用户要求从 kyc-demo-2026 改为 123456，仅教学模拟，不涉真实凭据）
PLACEHOLDER_HASH = "PLACEHOLDER_HASH_M2"

ROLES = [
    ("ROLE-CUSTOMER", "CUSTOMER", "客户"),
    ("ROLE-REVIEWER", "KYC_REVIEWER", "KYC 审核员"),
    ("ROLE-OFFICER", "COMPLIANCE_OFFICER", "合规主管"),
    ("ROLE-ADMIN", "ADMIN", "系统管理员"),
]

DEMO_USERS = [
    ("USER-CUST-DEMO", "cust_demo", "ROLE-CUSTOMER"),
    ("USER-REVIEWER-DEMO", "reviewer_demo", "ROLE-REVIEWER"),
    ("USER-OFFICER-DEMO", "officer_demo", "ROLE-OFFICER"),
    ("USER-ADMIN-DEMO", "admin_demo", "ROLE-ADMIN"),
]

CUSTOMERS = [
    ("CUST-FICTION-A", "USER-CUST-DEMO", "虚构客户A（加密占位）", "138****0001"),
    ("CUST-FICTION-B", "USER-REVIEWER-DEMO", "虚构客户B（加密占位）", "138****0002"),
]

# 覆盖低风险 / 缺件 / 证件过期 / 姓名不一致 / 疑似匹配 / 多因素高风险
APPLICATIONS = [
    ("APP-FICTION-001", "CUST-FICTION-A", "DRAFT", "Ⅰ类账户", "日常储蓄与工资代发", "正常低风险申请"),
    ("APP-FICTION-002", "CUST-FICTION-A", "WAITING_CUSTOMER", "Ⅰ类账户", "日常储蓄", "缺少身份证反面"),
    ("APP-FICTION-003", "CUST-FICTION-A", "SUBMITTED", "Ⅱ类账户", "理财", "证件过期"),
    ("APP-FICTION-004", "CUST-FICTION-B", "PROCESSING", "Ⅰ类账户", "个人转账", "申请姓名与证件姓名不一致"),
    ("APP-FICTION-005", "CUST-FICTION-B", "WAITING_REVIEW", "Ⅰ类账户", "用途描述较简略", "名单疑似匹配"),
    ("APP-FICTION-006", "CUST-FICTION-B", "WAITING_REVIEW", "Ⅱ类账户", "描述不完整", "多个风险因素叠加"),
]

MOCK_LIST = {
    "version": "mock-list-v1.0",
    "disclaimer": "教学模拟名单，全部人物为虚构，不代表任何真实名单或监管数据",
    "candidates": [
        {"candidate_ref": "FICTION-001", "candidate_name": "虚构测试人物A", "alias": "虚构别名A", "reason": "姓名部分相似"},
        {"candidate_ref": "FICTION-002", "candidate_name": "虚构测试人物B", "alias": "虚构别名B", "reason": "候选对照"},
        {"candidate_ref": "FICTION-003", "candidate_name": "虚构测试人物C", "alias": "虚构别名C", "reason": "多候选场景"},
    ],
}


def _exists(session, model, pk):
    """按主键判断记录是否已存在，保证种子数据幂等。"""
    return session.get(model, pk) is not None


def seed():
    """写入虚构角色、演示账号、客户、申请与模拟名单；重复执行不新增行。"""
    engine = get_engine()
    with Session(engine) as s:
        for role_id, code, name in ROLES:
            if not _exists(s, m.SysRole, role_id):
                s.add(m.SysRole(role_id=role_id, role_code=code, role_name=name))

        for user_id, username, role_id in DEMO_USERS:
            user = s.get(m.SysUser, user_id)
            if user is None:
                s.add(m.SysUser(
                    user_id=user_id, username=username,
                    password_hash=hash_password(DEMO_PASSWORD), status="ACTIVE",
                ))
            elif user.password_hash == PLACEHOLDER_HASH:
                # M2：把 M1 的占位哈希就地升级为真实 bcrypt 哈希（幂等）
                user.password_hash = hash_password(DEMO_PASSWORD)
            elif not verify_password(DEMO_PASSWORD, user.password_hash):
                # 演示账号统一重置为当前 DEMO_PASSWORD：库里旧哈希与新密码不匹配时就地刷新。
                # 只重置四个已知演示账号，不会触碰任何其他用户；重复执行时校验通过、不会再改。
                user.password_hash = hash_password(DEMO_PASSWORD)
            link_id = f"UR-{user_id}"
            if not _exists(s, m.SysUserRole, link_id):
                s.add(m.SysUserRole(
                    user_role_id=link_id, user_id=user_id, role_id=role_id,
                ))

        for customer_id, user_id, name, phone in CUSTOMERS:
            if not _exists(s, m.KycCustomer, customer_id):
                s.add(m.KycCustomer(
                    customer_id=customer_id, user_id=user_id,
                    name_encrypted=name, phone_masked=phone,
                ))

        for app_id, customer_id, status, account_type, purpose, _note in APPLICATIONS:
            if not _exists(s, m.KycApplication, app_id):
                s.add(m.KycApplication(
                    application_id=app_id, customer_id=customer_id,
                    status=status, account_type=account_type,
                    purpose=f"{purpose}（教学模拟）", version=1,
                ))
        s.commit()

        counts = {name: s.query(model).count() for name, model in [
            ("roles", m.SysRole), ("users", m.SysUser),
            ("customers", m.KycCustomer), ("applications", m.KycApplication),
        ]}
        print("seed counts:", counts)

    MOCK_LIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MOCK_LIST_PATH.write_text(json.dumps(MOCK_LIST, ensure_ascii=False, indent=2), encoding="utf-8")
    print("mock list written:", MOCK_LIST_PATH)
    print("all data is fictional / teaching simulation only")


if __name__ == "__main__":
    seed()
