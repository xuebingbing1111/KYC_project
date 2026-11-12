'''
模拟开户服务测试（M4 微任务 9，对应 M4-T06；兼 KYC-013 前置）。

验证 application_id 幂等、开户失败/超时不产生第二个账户、故障开关可控。
「审批通过 ≠ 开户成功」：本模块只做模拟，账户结果由 M8 落 MySQL。
本文件先于实现编写（RED），用惰性导入让失败发生在用例内部。
'''
import importlib

import pytest


def _mock():
    """惰性导入开户 mock 模块，避免 RED 阶段在收集期就报 ImportError。"""
    return importlib.import_module("backend.integrations.mock_account_api")


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    """每个用例前后清空进程内账户表并还原故障开关，防止测试互相污染。"""
    from backend import config
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "NONE")
    module = _mock()
    module.reset()
    yield
    module.reset()


def test_open_account_is_idempotent():
    """验证同一 application_id 连续调用两次只产生一个账户、返回同一脱敏引用。"""
    module = _mock()
    first = module.open_account("APP-M4-IDEMPOTENT")
    second = module.open_account("APP-M4-IDEMPOTENT")
    assert first["status"] == "OPENED"
    assert second["status"] == "OPENED"
    assert first["account_ref_masked"] == second["account_ref_masked"]
    assert second["idempotent_hit"] is True
    assert module.account_count() == 1


def test_failure_does_not_create_account():
    """验证 OPEN_FAIL 注入返回 OPEN_FAILED 且不落账户（KYC-013 前置）。"""
    module = _mock()
    result = module.open_account("APP-M4-FAIL", fail_mode="OPEN_FAIL")
    assert result["status"] == "OPEN_FAILED"
    assert result["account_ref_masked"] is None
    assert module.account_count() == 0


def test_timeout_leaves_no_success_account():
    """验证超时返回 UNAVAILABLE，之后重试也只产生一个账户、不重复开户。"""
    module = _mock()
    timeout = module.open_account("APP-M4-TIMEOUT", fail_mode="TIMEOUT")
    assert timeout["status"] == "UNAVAILABLE"
    assert timeout["account_ref_masked"] is None
    assert module.account_count() == 0

    retry = module.open_account("APP-M4-TIMEOUT")
    assert retry["status"] == "OPENED"
    assert module.account_count() == 1


def test_different_applications_get_different_accounts():
    """验证幂等键是 application_id，不同申请之间互不串号。"""
    module = _mock()
    a = module.open_account("APP-M4-A")
    b = module.open_account("APP-M4-B")
    assert a["account_ref_masked"] != b["account_ref_masked"]
    assert module.account_count() == 2


def test_fail_mode_from_config(monkeypatch):
    """验证全局故障开关对开户 mock 同样生效，且还原后走正常路径。"""
    from backend import config
    module = _mock()
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "OPEN_FAIL")
    assert module.open_account("APP-M4-CFG")["status"] == "OPEN_FAILED"
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "NONE")
    assert module.open_account("APP-M4-CFG")["status"] == "OPENED"


def test_account_reference_is_masked():
    """验证返回的账户引用已脱敏，不暴露完整账号。"""
    result = _mock().open_account("APP-M4-MASK")
    ref = result["account_ref_masked"]
    assert ref and "*" in ref and len(ref) < 20
