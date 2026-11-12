'''
测试筛查服务
（M4 微任务 7 / 12 / 16，对应 M4-T05、T10、T11）虚构名单筛查与不可用降级。

DESIGN.md §5.1：NO_MATCH / POSSIBLE_MATCH / UNAVAILABLE。
KYC-006：疑似匹配不自动认定命中，必须进人工复核；名单不可用绝不降级成 NO_MATCH。
本文件先于实现编写（RED），用惰性导入让失败发生在用例内部。
'''
import importlib
import json
from pathlib import Path

LIST_FILE = (Path(__file__).resolve().parents[1]
             / "integrations" / "data" / "mock_list_v1.json")


def _mock():
    """惰性导入名单 mock 模块，避免 RED 阶段在收集期就报 ImportError。"""
    return importlib.import_module("backend.integrations.mock_screening_api")


def test_unrelated_name_returns_no_match():
    """验证与全部虚构候选都不相似的姓名返回 NO_MATCH。"""
    result = _mock().screen_name("完全不相干的姓名样本")
    assert result["status"] == "NO_MATCH"
    assert result["force_manual"] is False


def test_similar_name_returns_possible_match():
    """验证姓名带空白变体命中候选时只返回 POSSIBLE_MATCH，并给出相似度。"""
    result = _mock().screen_name("虚构测试人物A ")
    assert result["status"] == "POSSIBLE_MATCH"
    assert result["candidates"]
    assert result["candidates"][0]["similarity"] >= 0.6


def test_possible_match_never_auto_confirms_hit():
    """验证 KYC-006：状态不会是 MATCH / 命中结论，且强制人工复核。"""
    result = _mock().screen_name("虚构测试人物")
    assert result["status"] != "MATCH"
    assert result["status"] != "MATCH_REVIEW_REQUIRED"
    assert result.get("conclusion") != "MATCH"
    assert result["force_manual"] is True


def test_candidates_are_explainable():
    """验证候选明细逐条可解释：编号、姓名、相似度、原因齐全。"""
    result = _mock().screen_name("虚构测试人物B")
    for candidate in result["candidates"]:
        assert {"candidate_ref", "candidate_name", "similarity", "reason"} <= set(candidate)
        assert 0 <= candidate["similarity"] <= 1


def test_list_version_is_returned_with_every_result():
    """验证每次筛查结果都带名单数据版本，供 M7 审核页展示（M4-T10）。"""
    version = json.loads(LIST_FILE.read_text(encoding="utf-8"))["version"]
    for name in ("完全不相干的姓名样本", "虚构测试人物A"):
        result = _mock().screen_name(name)
        assert result["list_version"] == version == "mock-list-v1.0"


def test_timeout_returns_unavailable_not_no_match():
    """验证 TIMEOUT 注入返回 UNAVAILABLE，绝不降级成 NO_MATCH。"""
    result = _mock().screen_name("虚构测试人物A", fail_mode="TIMEOUT")
    assert result["status"] == "UNAVAILABLE"
    assert result["status"] != "NO_MATCH"
    assert result["force_manual"] is True
    assert result["candidates"] == []


def test_unavailable_from_config(monkeypatch):
    """验证故障开关由 config 注入时行为一致，且还原后回到正常路径。"""
    from backend import config
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "UNAVAILABLE")
    assert _mock().screen_name("完全不相干的姓名样本")["status"] == "UNAVAILABLE"
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "NONE")
    assert _mock().screen_name("完全不相干的姓名样本")["status"] == "NO_MATCH"


def test_explicit_fail_mode_overrides_config(monkeypatch):
    """验证显式入参优先于全局故障开关。"""
    from backend import config
    monkeypatch.setattr(config, "MOCK_FAIL_MODE", "TIMEOUT")
    assert _mock().screen_name("完全不相干的姓名样本", fail_mode="NONE")["status"] == "NO_MATCH"


def test_mock_list_is_clearly_marked_as_teaching_data():
    """验证名单文件带教学模拟声明，不含真实名单语义。"""
    data = json.loads(LIST_FILE.read_text(encoding="utf-8"))
    assert "教学模拟" in data["disclaimer"]
    assert len(data["candidates"]) >= 1
