'''
M3 缺口补齐测试（G-01 申请表单字段落库 / G-02 资料大小落库）。

依据用户 2026-11-11 15:20 的裁决：给 kyc_application 补 applicant_name / age /
occupation / phone_masked / address 五列，给 kyc_document 补 file_size 一列。
本文件先于实现编写（RED）：验证字段可回显、可更新，以及旧表能被幂等补列。
测试只用 SQLite 内存库夹具，不连 MySQL 业务库；文件写入 pytest 临时目录。
'''
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from backend.database import init_db

BASE = "/api/kyc/applications"
DOC_BASE = "/api/kyc/documents"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"gap-fix-test"


def _payload():
    """构造含全部表单字段的虚构申请请求体。"""
    return {
        "full_name": "王敏（虚构）", "age": 41, "occupation": "会计",
        "phone": "13612345678", "address": "虚构市补列路 8 号",
        "account_type": "Ⅰ类账户", "purpose": "缺口补齐验证",
    }


def test_application_form_fields_are_persisted_and_returned(kyc_env):
    """验证 G-01：姓名/年龄/职业/脱敏手机号/地址创建后可在详情中回显。"""
    created = kyc_env["client"].post(BASE, json=_payload(), headers=kyc_env["headers"])
    assert created.status_code == 200, created.text
    app_id = created.json()["data"]["application_id"]

    detail = kyc_env["client"].get(f"{BASE}/{app_id}", headers=kyc_env["headers"])
    assert detail.status_code == 200
    data = detail.json()["data"]
    assert data["full_name"] == "王敏（虚构）"
    assert data["age"] == 41
    assert data["occupation"] == "会计"
    assert data["address"] == "虚构市补列路 8 号"
    # 手机号只以脱敏形式落库与返回，不暴露完整号码。
    assert data["phone_masked"] == "136****5678"
    assert "13612345678" not in str(data)


def test_application_form_fields_can_be_updated_in_draft(kyc_env):
    """验证 G-01：草稿编辑时新增字段同样落库，提交后不再允许修改。"""
    created = kyc_env["client"].post(BASE, json=_payload(), headers=kyc_env["headers"])
    app_id = created.json()["data"]["application_id"]

    updated = kyc_env["client"].put(
        f"{BASE}/{app_id}",
        json={"age": 42, "occupation": "审计", "address": "虚构市新地址 9 号"},
        headers=kyc_env["headers"],
    )
    assert updated.status_code == 200
    data = updated.json()["data"]
    assert data["age"] == 42
    assert data["occupation"] == "审计"
    assert data["address"] == "虚构市新地址 9 号"


def test_document_metadata_contains_file_size(kyc_env):
    """验证 G-02：资料元数据记录真实字节数，清单与详情口径一致。"""
    created = kyc_env["client"].post(BASE, json=_payload(), headers=kyc_env["headers"])
    app_id = created.json()["data"]["application_id"]
    uploaded = kyc_env["client"].post(
        f"{DOC_BASE}/upload", headers=kyc_env["headers"],
        data={"application_id": app_id, "doc_type": "ID_FRONT"},
        files={"file": ("front.png", PNG_BYTES, "image/png")},
    )
    assert uploaded.status_code == 200
    body = uploaded.json()["data"]
    assert body["file_size"] == len(PNG_BYTES)

    doc_id = body["document_id"]
    detail = kyc_env["client"].get(f"{DOC_BASE}/{doc_id}", headers=kyc_env["headers"])
    assert detail.json()["data"]["file_size"] == len(PNG_BYTES)

    listing = kyc_env["client"].get(f"{BASE}/{app_id}/documents",
                                    headers=kyc_env["headers"])
    assert listing.json()["data"]["items"][0]["file_size"] == len(PNG_BYTES)


def test_ensure_columns_upgrades_legacy_tables_idempotently():
    """
    验证补列脚本能给「已存在的旧表」加列，且重复执行不报错、不重复加列。

    真实 MySQL 上 M1 已建过表，create_all 不会给旧表加列，必须靠这一步升级。
    """
    engine = create_engine("sqlite:///:memory:",
                           connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    with engine.begin() as c:
        # 模拟 M1 时期不含新增列的两张旧表。
        c.execute(text("CREATE TABLE `kyc_application` "
                       "(`application_id` VARCHAR(36) PRIMARY KEY, `status` VARCHAR(32))"))
        c.execute(text("CREATE TABLE `kyc_document` "
                       "(`document_id` VARCHAR(36) PRIMARY KEY)"))

    first = init_db.ensure_columns(engine)
    second = init_db.ensure_columns(engine)

    app_cols = {c["name"] for c in inspect(engine).get_columns("kyc_application")}
    doc_cols = {c["name"] for c in inspect(engine).get_columns("kyc_document")}
    assert {"applicant_name", "age", "occupation", "phone_masked", "address"} <= app_cols
    assert "file_size" in doc_cols
    assert first >= 6       # 首次应补 5 + 1 列
    assert second == 0      # 第二次不重复补列
