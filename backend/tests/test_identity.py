'''
测试身份服务
（M4 微任务 5 / 11 / 12，对应 M4-T04、T07、T11）模拟身份核验的四种状态与故障降级。

核验状态按 DESIGN.md §5.1：PASS / FAIL / REVIEW / UNAVAILABLE。
KYC-005：服务超时必须降级为待人工核验，**绝不返回 PASS**。
本文件先于实现编写（RED），用惰性导入让失败发生在用例内部。
'''
import importlib

VALID_SUBJECT = {
    "name": "虚构客户A",
    "doc_name": "虚构客户A",
    "id_number_masked": "110101********1234",
    "doc_expired": False,
}


def _mock():
    """惰性导入身份 mock 模块，避免 RED 阶段在收集期就报 ImportError。"""
    return importlib.import_module("backend.integrations.mock_identity_api")


def test_valid_subject_returns_pass():
    """验证信息一致、证件有效、字段齐全的虚构主体返回 PASS。"""
    result = _mock().verify_identity(dict(VALID_SUBJECT))
    assert result["status"] == "PASS"
    assert result["force_manual"] is False
    assert result["provider"]


def test_expired_document_returns_fail():
    """验证证件过期返回 FAIL，且带可解释原因（KYC-003 相关）。"""
    result = _mock().verify_identity(dict(VALID_SUBJECT, doc_expired=True))
    assert result["status"] == "FAIL"
    assert result["reason"]


def test_name_mismatch_returns_review():
    """验证申请姓名与证件姓名不一致时进入人工复核，不自动判定通过（KYC-004）。"""
    result = _mock().verify_identity(dict(VALID_SUBJECT, doc_name="虚构客户B"))
    assert result["status"] == "REVIEW"
    assert result["force_manual"] is True


def test_missing_required_field_returns_review():
    """验证身份资料不完整时返回 REVIEW，绝不默认 PASS。"""
    subject = dict(VALID_SUBJECT)
    subject.pop("id_number_masked")
    result = _mock().verify_identity(subject)
    assert result["status"] == "REVIEW"
    assert result["status"] != "PASS"


def test_timeout_returns_unavailable_never_pass():
    """验证 TIMEOUT 注入返回 UNAVAILABLE 且强制人工（KYC-005）。"""
    result = _mock().verify_identity(dict(VALID_SUBJECT), fail_mode="TIMEOUT")
    assert result["status"] == "UNAVAILABLE"
    assert result["status"] != "PASS"
    assert result["force_manual"] is True
    assert "超时" in result["reason"] or "timeout" in result["reason"].lower()


def test_unavailable_never_mapped_to_pass():
    """验证 UNAVAILABLE 注入不会被映射成 PASS，且不含任何通过结论。"""
    result = _mock().verify_identity(dict(VALID_SUBJECT), fail_mode="UNAVAILABLE")
    assert result["status"] == "UNAVAILABLE"
    assert result.get("conclusion") != "PASS"


def test_fail_mode_can_come_from_config(monkeypatch):
    """验证故障开关可由 config.MOCK_FAIL_MODE 注入，mock 每次调用都重新读取。"""
    from backend import config
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "TIMEOUT")
    assert _mock().verify_identity(dict(VALID_SUBJECT))["status"] == "UNAVAILABLE"
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "NONE")
    assert _mock().verify_identity(dict(VALID_SUBJECT))["status"] == "PASS"


def test_explicit_fail_mode_overrides_config(monkeypatch):
    """验证显式入参优先于全局开关，便于单测精确构造场景。"""
    from backend import config
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "TIMEOUT")
    result = _mock().verify_identity(dict(VALID_SUBJECT), fail_mode="NONE")
    assert result["status"] == "PASS"
