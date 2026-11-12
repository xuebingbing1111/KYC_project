'''
测试教学模拟证件内容校验（M11 / DESIGN V1.0.7，RED 先行）

对应 KYC-021（合法格式但内容非证件样张不得自动通过）、
KYC-022（教学样张识别通过且字段可复现注入）与 §10 文件安全新条款。

本文件刻意先于实现编写：首次运行应因 `backend.integrations.mock_document_inspector`
不存在而整片 RED，随后按 GREEN 补齐样张库、检验服务与服务层门禁。

教学边界：所有样张与字段均为虚构数据，不接真实证件 / OCR / 核验服务。
'''
import hashlib

import pytest
from sqlalchemy.orm import Session

import backend.models as m
from backend.integrations import mock_document_inspector as inspector
from backend.services import document_service

BASE = "/api/kyc/applications"
DOC_BASE = "/api/kyc/documents"

# 与既有 test_document.py 相同的伪字节：合法 PNG 头，但内容不是任何教学样张。
FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-body"
FAKE_JPG = b"\xff\xd8\xff" + b"fake-jpg-body"


def _draft(env):
    """创建一份客户 A 的草稿申请，返回 application_id。"""
    body = {
        "full_name": "李娜（虚构）", "age": 28, "occupation": "设计师",
        "phone": "13900000000", "address": "虚构市虚构路 2 号",
        "account_type": "Ⅰ类账户", "purpose": "日常储蓄",
    }
    r = env["client"].post(BASE, json=body, headers=env["headers"])
    assert r.status_code == 200, r.text
    return r.json()["data"]["application_id"]


def _upload(env, app_id, doc_type, filename, content, mime="image/png"):
    """以客户 A 身份上传一份资料，返回响应对象。"""
    return env["client"].post(
        f"{DOC_BASE}/upload",
        data={"application_id": app_id, "doc_type": doc_type},
        files={"file": (filename, content, mime)},
        headers=env["headers"],
    )


def _sample(sample_id):
    """按 sample_id 取登记表条目及其 PNG 字节，供用例直接构造上传内容。"""
    row = next((s for s in inspector.list_samples() if s["sample_id"] == sample_id), None)
    assert row is not None, f"登记表缺少样张 {sample_id}"
    data = (inspector.SAMPLE_DIR / row["file"]).read_bytes()
    # 登记表里的哈希必须与磁盘字节一致，否则说明生成脚本没同步。
    assert hashlib.sha256(data).hexdigest() == row["sha256"]
    return row, data


# ---------- 检验服务单元行为 ----------

def test_fake_file_is_not_accepted_by_inspector():
    """KYC-021：格式合法的任意字节不得被识别为教学证件样张。"""
    result = inspector.inspect_upload(FAKE_PNG, "ID_FRONT")
    assert result["status"] == "NEEDS_REVIEW"
    assert result["force_manual"] is True
    assert result["sample_id"] is None


def test_registered_sample_is_accepted_when_doc_type_matches():
    """KYC-022：登记在册的样张且类型匹配时识别通过，结论确定可复现。"""
    row, data = _sample("SAMPLE-ID-FRONT-01")
    result = inspector.inspect_upload(data, "ID_FRONT")
    assert result["status"] == "ACCEPTED"
    assert result["sample_id"] == row["sample_id"]
    assert result["force_manual"] is False
    # 同一份字节重复检验结果必须一致（确定性是本项目教学价值的核心）。
    assert inspector.inspect_upload(data, "ID_FRONT") == result


def test_doc_type_mismatch_is_not_accepted():
    """把身份证正面样张声明成反面，必须拒绝，堵住「随便贴标签」。"""
    _, data = _sample("SAMPLE-ID-FRONT-01")
    result = inspector.inspect_upload(data, "ID_BACK")
    assert result["status"] == "NEEDS_REVIEW"
    assert "类型" in result["reason"]


def test_inspector_never_defaults_to_pass_on_registry_error(monkeypatch):
    """登记表读取失败属于服务异常：降级到人工核验，绝不默认 PASS。"""
    def _broken():
        """模拟登记表损坏 / IO 故障。"""
        raise OSError("registry unavailable")
    monkeypatch.setattr(inspector, "load_registry", _broken)
    result = inspector.inspect_upload(FAKE_PNG, "ID_FRONT")
    assert result["status"] == "NEEDS_REVIEW"
    assert result["force_manual"] is True


def test_all_samples_are_teaching_mock_without_real_id_numbers():
    """教学边界：每张样张都标注教学模拟，且证件号只能是掩码，不得含完整号码。"""
    samples = inspector.list_samples()
    assert len(samples) >= 4
    for row in samples:
        assert row["teaching_mock"] is True
        assert "教学模拟" in row["label"]
        masked = row["fields"]["id_number_masked"]
        assert "*" in masked and len(masked) < 24


def test_demo_branch_samples_exist():
    """过期样张与姓名不一致样张必须在册，供 KYC-003/004 按上传内容演示。"""
    expired = next(s for s in inspector.list_samples()
                   if s["sample_id"] == "SAMPLE-ID-FRONT-EXPIRED")
    mismatch = next(s for s in inspector.list_samples()
                    if s["sample_id"] == "SAMPLE-ID-FRONT-NAME-MISMATCH")
    assert expired["fields"]["doc_expired"] is True
    assert mismatch["fields"]["doc_name_mode"] == "OVERRIDE"
    assert mismatch["fields"]["doc_name_override"]


# ---------- 服务层与 HTTP 集成 ----------

def test_upload_fake_file_marks_needs_review_and_blocks_completeness(kyc_env):
    """KYC-021 主链路：随便传两张图，资料不得算齐全，也不能自动进审核。"""
    app_id = _draft(kyc_env)
    for doc_type, content, mime in [("ID_FRONT", FAKE_PNG, "image/png"),
                                    ("ID_BACK", FAKE_JPG, "image/jpeg")]:
        r = _upload(kyc_env, app_id, doc_type,
                    "whatever.png" if mime == "image/png" else "whatever.jpg", content, mime)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["review_status"] == "NEEDS_REVIEW"

    result = kyc_env["client"].get(f"{BASE}/{app_id}/documents",
                                   headers=kyc_env["headers"]).json()["data"]
    assert result["document_complete"] is False
    assert set(result["missing_documents"]) == {"ID_FRONT", "ID_BACK"}


def test_upload_matching_samples_makes_documents_complete(kyc_env):
    """KYC-022 主链路：上传配套正反面样张后资料才算齐全。"""
    app_id = _draft(kyc_env)
    for sample_id, doc_type in [("SAMPLE-ID-FRONT-01", "ID_FRONT"),
                                ("SAMPLE-ID-BACK-01", "ID_BACK")]:
        row, data = _sample(sample_id)
        r = _upload(kyc_env, app_id, doc_type, row["file"], data)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["review_status"] == "ACCEPTED"

    result = kyc_env["client"].get(f"{BASE}/{app_id}/documents",
                                   headers=kyc_env["headers"]).json()["data"]
    assert result["document_complete"] is True
    assert result["missing_documents"] == []


def test_historical_pending_documents_remain_complete(kyc_env):
    """存量兼容：历史直插的 PENDING 资料不因新校验被推翻（决策点 8）。"""
    app_id = _draft(kyc_env)
    with Session(kyc_env["engine"]) as s:
        for i, doc_type in enumerate(("ID_FRONT", "ID_BACK")):
            s.add(m.KycDocument(
                document_id=f"HIST-{i}", application_id=app_id, doc_type=doc_type,
                file_name="history.png", file_hash="0" * 64, file_size=1024,
                storage_key=f"mock/{app_id}/{i}.png", review_status="PENDING",
            ))
        s.commit()
    with Session(kyc_env["engine"]) as s:
        result = document_service.check_completeness(s, app_id, "Ⅰ类账户")
        assert result.document_complete is True


def test_sample_fields_are_exposed_for_workflow(kyc_env):
    """工作流节点应能按 file_hash 取到样张字段，替换教学推定输入。"""
    app_id = _draft(kyc_env)
    row, data = _sample("SAMPLE-ID-FRONT-EXPIRED")
    r = _upload(kyc_env, app_id, "ID_FRONT", row["file"], data)
    assert r.status_code == 200, r.text

    with Session(kyc_env["engine"]) as s:
        fields = document_service.sample_fields_for(s, app_id)
    assert fields is not None
    assert fields["doc_expired"] is True
    assert fields["input_source"] == "M11_TEACHING_SAMPLE"


# ---------- 工作流字段注入（纯函数，避免依赖真实图执行） ----------

def test_build_extracted_uses_sample_fields():
    """KYC-022：命中样张时，证件号 / 有效期 / 姓名来源都来自样张，而非教学推定值。"""
    from backend.workflow.nodes import build_extracted_information
    fields = inspector.fields_for_hash(
        _sample("SAMPLE-ID-FRONT-01")[0]["sha256"])
    result = build_extracted_information("李娜（虚构）", "APP-X", fields,
                                        age=28, occupation="设计师", purpose="日常储蓄")
    assert result["input_source"] == "M11_TEACHING_SAMPLE"
    assert result["doc_name"] == "李娜（虚构）"       # FROM_APPLICATION
    assert result["id_number_masked"] == "110101********1234"
    assert result["doc_expired"] is False


def test_build_extracted_expired_and_name_mismatch_variants():
    """上传不同样张决定 KYC-003 / KYC-004 分支，结论确定可复现。"""
    from backend.workflow.nodes import build_extracted_information
    expired = inspector.fields_for_hash(
        _sample("SAMPLE-ID-FRONT-EXPIRED")[0]["sha256"])
    mismatch = inspector.fields_for_hash(
        _sample("SAMPLE-ID-FRONT-NAME-MISMATCH")[0]["sha256"])
    r1 = build_extracted_information("李娜（虚构）", "APP-X", expired, None, None, "")
    r2 = build_extracted_information("李娜（虚构）", "APP-X", mismatch, None, None, "")
    assert r1["doc_expired"] is True
    assert r2["doc_name"] != r2["full_name"]


def test_build_extracted_falls_back_to_teaching_placeholder():
    """历史 PENDING 资料没有样张字段时，回退 M5 推定输入，不推翻既有演示。"""
    from backend.workflow.nodes import build_extracted_information
    result = build_extracted_information("李娜（虚构）", "APP-X", None, None, None, "")
    assert result["input_source"] != "M11_TEACHING_SAMPLE"
    assert result["doc_name"] == "李娜（虚构）"
    assert result["doc_expired"] is False
    assert result["id_number_masked"].startswith("****")
