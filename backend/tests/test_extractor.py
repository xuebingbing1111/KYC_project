'''
AI 结构化提取器测试（M4 微任务 13 / 15，对应 M4-T08、T09；KYC-008）。

DESIGN.md §9.1：模型只做提取/分析，输出必须经 Python 端 Schema 与业务校验；
失败时降级为 AI_ANALYSIS_DEGRADED，绝不伪造成功结果。
测试用注入的 fake client，不连真实 DeepSeek；本文件先于实现编写（RED）。
'''
import importlib

import pytest

VALID_OUTPUT = {
    "name": "虚构客户A",
    "id_number_masked": "110101********1234",
    "doc_expiry": "2030-12-31",
    "issuer": "虚构发证机关",
}


def _extractor():
    """惰性导入提取器模块，避免 RED 阶段在收集期就报 ImportError。"""
    return importlib.import_module("backend.ai.document_extractor")


def _client(payload):
    """构造一个返回固定内容的 fake 模型客户端，签名与 invoke_json 一致。"""
    def _invoke(messages):
        """忽略提示词，直接返回测试预设内容。"""
        return payload
    return _invoke


def test_valid_json_returns_structured_fields():
    """验证合法 JSON 经 Schema 校验后返回结构化字段与成功状态。"""
    result = _extractor().extract_identity("证件原文（虚构）", client=_client(VALID_OUTPUT))
    assert result["status"] == "OK"
    assert result["fields"]["name"] == "虚构客户A"
    assert result["fields"]["id_number_masked"] == "110101********1234"


def test_prompt_receives_raw_text():
    """验证原始证件文本确实被放进模型消息，而不是凭空生成结果。"""
    seen = {}

    def _capture(messages):
        """记录传入的消息并返回合法输出。"""
        seen["messages"] = messages
        return VALID_OUTPUT

    _extractor().extract_identity("证件编号 XYZ（虚构）", client=_capture)
    assert "证件编号 XYZ（虚构）" in str(seen["messages"])


def test_missing_required_field_degrades():
    """验证缺必需字段时降级，不补造字段、不返回成功。"""
    payload = dict(VALID_OUTPUT)
    payload.pop("name")
    result = _extractor().extract_identity("证件原文", client=_client(payload))
    assert result["status"] == "AI_ANALYSIS_DEGRADED"
    assert result["fields"] == {}


def test_non_dict_response_degrades():
    """验证模型返回非对象 JSON 时降级。"""
    result = _extractor().extract_identity("证件原文", client=_client(["不是对象"]))
    assert result["status"] == "AI_ANALYSIS_DEGRADED"
    assert result["fields"] == {}


def test_client_exception_degrades_and_masks_error():
    """验证调用异常时降级，且错误信息经过脱敏，不泄露密钥（KYC-008）。"""
    def _boom(messages):
        """模拟模型服务抛出异常，异常里夹带一个虚构密钥。"""
        raise ValueError("调用失败 sk-abcdefgh12345678")

    result = _extractor().extract_identity("证件原文", client=_boom)
    assert result["status"] == "AI_ANALYSIS_DEGRADED"
    assert "sk-abcdefgh12345678" not in result["error"]
    assert "***密钥***" in result["error"]


def test_degraded_result_never_fakes_success():
    """验证降级结果不含任何可被误读为成功的字段值。"""
    result = _extractor().extract_identity("证件原文", client=_client({}))
    assert result["status"] != "OK"
    assert result["status"] != "SUCCESS"
    assert result["fields"] == {}
    assert result["error"]


def test_default_client_is_model_client_invoke_json(monkeypatch):
    """验证不注入 client 时走统一的 model_client.invoke_json，不另建连接。"""
    from backend.ai import model_client
    called = {"n": 0}

    def _fake(messages):
        """记录调用次数并返回合法输出。"""
        called["n"] += 1
        return VALID_OUTPUT

    monkeypatch.setattr(model_client, "invoke_json", _fake)
    result = _extractor().extract_identity("证件原文")
    assert called["n"] == 1
    assert result["status"] == "OK"


def test_ai_fail_switch_forces_degradation(monkeypatch):
    """验证全局 AI_FAIL 开关生效时不调用模型，直接降级。"""
    from backend import config
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "AI_FAIL")
    result = _extractor().extract_identity("证件原文", client=_client(VALID_OUTPUT))
    assert result["status"] == "AI_ANALYSIS_DEGRADED"
