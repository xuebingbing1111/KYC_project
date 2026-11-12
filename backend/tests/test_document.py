'''
测试文档服务
- 要做的：写测试——上传合法文件后可查询元数据；
非法扩展名/超大文件被拒；
缺 ID_BACK 时 missing_documents 明确；
补件后状态回到 PROCESSING。

（M3 微任务 2，RED 先行）用 multipart 打真实上传接口，校验复用 M2 的 file_handler；
文件写入 pytest 临时目录，元数据进 SQLite 内存库夹具，不碰 MySQL 业务库与 STORAGE_DIR。
对应 DESIGN.md §5.4 补件策略、§7.2 接口清单、§12 用例 KYC-002 / 019 / 020。
'''

from sqlalchemy.orm import Session

import backend.models as m
from backend.integrations import mock_document_inspector as _inspector

BASE = "/api/kyc/applications"
DOC_BASE = "/api/kyc/documents"

# 三类「格式合法但不是教学样张」的最小可识别字节：文件头 + 教学用占位内容。
# V1.0.7 起它们上传会返回 200 但 review_status=NEEDS_REVIEW，
# 只用于非法格式校验（KYC-019/020）与「内容不合格」场景，不再用于期望资料齐全的用例。
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"fake-png-body"
JPG_BYTES = b"\xff\xd8\xff" + b"fake-jpg-body"
PDF_BYTES = b"%PDF-1.4\n" + b"fake-pdf-body"

# 走 HTTP 且期望「资料齐全」的用例，必须上传登记在册的教学模拟样张真字节。
_SAMPLE_ROWS = {s["sample_id"]: s for s in _inspector.list_samples()}
_SAMPLE_FRONT = "SAMPLE-ID-FRONT-01"
_SAMPLE_BACK = "SAMPLE-ID-BACK-01"


def _sample_bytes(sample_id):
    """读取指定教学样张的真实 PNG 字节，使上传能命中 V1.0.7 内容校验。"""
    return (_inspector.SAMPLE_DIR / _SAMPLE_ROWS[sample_id]["file"]).read_bytes()


def _upload_sample(env, app_id, sample_id, doc_type):
    """上传一张配套教学样张（文件名与 MIME 都按 PNG 填），返回响应对象。"""
    return _upload(env, app_id, doc_type, _SAMPLE_ROWS[sample_id]["file"],
                   _sample_bytes(sample_id), "image/png")


def _draft(env):
    """为客户 A 创建一份草稿，返回 application_id。"""
    body = {
        "full_name": "李娜（虚构）", "age": 28, "occupation": "设计师",
        "phone": "13900000000", "address": "虚构市虚构路 2 号",
        "account_type": "Ⅰ类账户", "purpose": "日常储蓄",
    }
    r = env["client"].post(BASE, json=body, headers=env["headers"])
    assert r.status_code == 200, r.text
    return r.json()["data"]["application_id"]


def _upload(env, app_id, doc_type="ID_FRONT", filename="front.png",
            content=PNG_BYTES, mime="image/png", headers=None):
    """以指定身份上传一份资料，返回响应对象。"""
    return env["client"].post(
        f"{DOC_BASE}/upload",
        data={"application_id": app_id, "doc_type": doc_type},
        files={"file": (filename, content, mime)},
        headers=headers or env["headers"],
    )


def _set_status(env, app_id, status):
    """直接改测试库里的申请状态，用于构造 WAITING_CUSTOMER 等前置场景。"""
    with Session(env["engine"]) as s:
        row = s.get(m.KycApplication, app_id)
        assert row is not None
        row.status = status
        s.commit()


def test_upload_valid_files_then_query_metadata(kyc_env):
    """验证三张教学样张上传后可查询清单与单份元数据，且存储名不含原始文件名。

    V1.0.7：格式四件套仍兼容 JPG/PNG/PDF（由 test_utils.py 覆盖），
    但「内容校验通过」必须用登记在册的样张；本用例因此改用真实样张字节。
    """
    app_id = _draft(kyc_env)
    cases = [
        ("ID_FRONT", _SAMPLE_FRONT),
        ("ID_BACK", _SAMPLE_BACK),
        ("ADDRESS_PROOF", "SAMPLE-ADDRESS-01"),
    ]
    ids = []
    for doc_type, sample_id in cases:
        filename = _SAMPLE_ROWS[sample_id]["file"]
        r = _upload(kyc_env, app_id, doc_type, filename,
                    _sample_bytes(sample_id), "image/png")
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["doc_type"] == doc_type
        assert data["file_name"] == filename
        assert filename not in data["storage_key"]
        # V1.0.7：命中样张的资料才能被内容校验放行。
        assert data["review_status"] == "ACCEPTED"
        ids.append(data["document_id"])

    listing = kyc_env["client"].get(f"{BASE}/{app_id}/documents", headers=kyc_env["headers"])
    assert listing.status_code == 200
    body = listing.json()["data"]
    assert len(body["items"]) == 3
    assert body["document_complete"] is True
    assert body["missing_documents"] == []

    detail = kyc_env["client"].get(f"{DOC_BASE}/{ids[0]}", headers=kyc_env["headers"])
    assert detail.status_code == 200
    assert detail.json()["data"]["document_id"] == ids[0]
    assert detail.json()["data"]["file_hash"]


def test_reject_unknown_extension(kyc_env):
    """验证不允许的扩展名被拒（KYC-019），且不落任何元数据。"""
    app_id = _draft(kyc_env)
    r = _upload(kyc_env, app_id, "ID_FRONT", "virus.exe", b"MZ-fake", "application/octet-stream")
    assert r.status_code == 400
    assert r.json()["code"] != 0
    listing = kyc_env["client"].get(f"{BASE}/{app_id}/documents", headers=kyc_env["headers"])
    assert listing.json()["data"]["items"] == []


def test_reject_wrong_magic_bytes(kyc_env):
    """验证扩展名伪造但文件头不符时被拒。"""
    app_id = _draft(kyc_env)
    r = _upload(kyc_env, app_id, "ID_FRONT", "fake.png", b"this-is-not-a-png", "image/png")
    assert r.status_code == 400


def test_reject_wrong_mime(kyc_env):
    """验证声明的非白名单 MIME 类型被拒。"""
    app_id = _draft(kyc_env)
    r = _upload(kyc_env, app_id, "ID_FRONT", "front.png", PNG_BYTES, "text/plain")
    assert r.status_code == 400


def test_reject_oversize_file(kyc_env):
    """验证超过 5MB 的文件被拒（KYC-020）。"""
    app_id = _draft(kyc_env)
    oversize = b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024 + 1)
    r = _upload(kyc_env, app_id, "ID_FRONT", "big.png", oversize, "image/png")
    assert r.status_code == 400


def test_completeness_lists_missing_id_back(kyc_env):
    """验证只上传身份证正面时，缺件清单明确列出 ID_BACK（KYC-002）。

    V1.0.7：正面必须是能命中内容校验的教学样张，否则会连 ID_FRONT 一起缺。
    """
    app_id = _draft(kyc_env)
    assert _upload_sample(kyc_env, app_id, _SAMPLE_FRONT, "ID_FRONT").status_code == 200
    body = kyc_env["client"].get(
        f"{BASE}/{app_id}/documents", headers=kyc_env["headers"]
    ).json()["data"]
    assert body["document_complete"] is False
    assert body["missing_documents"] == ["ID_BACK"]
    # 资料不齐时不会自动进入审核：M3 不启动工作流，申请状态仍为 DRAFT。
    detail = kyc_env["client"].get(f"{BASE}/{app_id}", headers=kyc_env["headers"])
    assert detail.json()["data"]["status"] == "DRAFT"


def test_supplement_requires_waiting_customer(kyc_env):
    """验证非 WAITING_CUSTOMER 状态不能补件（DESIGN.md §5.4）。"""
    app_id = _draft(kyc_env)
    r = kyc_env["client"].post(
        f"{BASE}/{app_id}/materials",
        data={"doc_type": "ID_BACK"},
        files={"file": ("back.jpg", JPG_BYTES, "image/jpeg")},
        headers=kyc_env["headers"],
    )
    assert r.status_code in (400, 409)


def test_supplement_restores_processing_when_complete(kyc_env):
    """验证等待补件状态下补齐资料后，完整性通过并回到 PROCESSING。

    V1.0.7：两次上传都用真实教学样张，否则内容校验会把资料判为 NEEDS_REVIEW，
    完整性永远为 False —— 这正是 KYC-021 要挡住的行为。
    """
    app_id = _draft(kyc_env)
    assert _upload_sample(kyc_env, app_id, _SAMPLE_FRONT, "ID_FRONT").status_code == 200
    _set_status(kyc_env, app_id, "WAITING_CUSTOMER")

    r = kyc_env["client"].post(
        f"{BASE}/{app_id}/materials",
        data={"doc_type": "ID_BACK"},
        files={"file": (_SAMPLE_ROWS[_SAMPLE_BACK]["file"],
                        _sample_bytes(_SAMPLE_BACK), "image/png")},
        headers=kyc_env["headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()["data"]
    assert body["status"] == "PROCESSING"
    assert body["document_complete"] is True
    assert body["missing_documents"] == []


def test_upload_to_others_application_forbidden(kyc_env):
    """验证客户 A 向客户 B 的申请上传资料返回 403（KYC-015）。"""
    r = _upload(kyc_env, kyc_env["other_application_id"])
    assert r.status_code == 403


def test_materials_reject_unknown_doc_type(kyc_env):
    """验证补件接口拒绝不在枚举内的资料类型，避免写入脏编码。"""
    app_id = _draft(kyc_env)
    _set_status(kyc_env, app_id, "WAITING_CUSTOMER")
    r = kyc_env["client"].post(
        f"{BASE}/{app_id}/materials",
        data={"doc_type": "UNKNOWN"},
        files={"file": ("back.jpg", JPG_BYTES, "image/jpeg")},
        headers=kyc_env["headers"],
    )
    assert r.status_code in (400, 422)


def test_extract_placeholder_is_not_faked_as_success(kyc_env):
    """验证资料提取接口在 M4 实现前明确返回未实现，不伪造结构化结果。"""
    app_id = _draft(kyc_env)
    uploaded = _upload(kyc_env, app_id)
    assert uploaded.status_code == 200
    doc_id = uploaded.json()["data"]["document_id"]
    r = kyc_env["client"].post(f"{DOC_BASE}/{doc_id}/extract", headers=kyc_env["headers"])
    assert r.status_code == 501
    assert r.json()["code"] != 0
