'''
M4 风险规则模块测试（微任务 1 / 3 / 4，对应 PLAN_M4.md M4-T01~T03）。

验证 DESIGN.md §9.2 的教学分值表、分数封顶、等级边界 29/30 与 69/70、
多因素叠加、规则版本、因素可解释，以及规则模块的纯度（不得依赖图/模型/ORM）。
本文件先于实现编写（RED）：模块尚不存在，用惰性导入让失败发生在用例内部。
'''
import ast
import importlib
from pathlib import Path

import pytest

RULE_FILE = Path(__file__).resolve().parents[1] / "services" / "rules" / "risk_rules.py"


def _rules():
    """惰性导入规则模块，使 RED 阶段的失败原因是功能缺失而非收集错误。"""
    return importlib.import_module("backend.services.rules.risk_rules")


def test_classify_boundaries():
    """验证 29/30 与 69/70 四个等级边界，以及 0 / 100 两端。"""
    classify = _rules().classify
    assert classify(0) == "LOW"
    assert classify(29) == "LOW"
    assert classify(30) == "MEDIUM"
    assert classify(69) == "MEDIUM"
    assert classify(70) == "HIGH"
    assert classify(100) == "HIGH"


def test_single_factor_scores_follow_design_table():
    """验证身份 FAIL +40、身份 REVIEW/UNAVAILABLE +25 且强制人工。"""
    rules = _rules()
    fail = rules.assess({"IDENTITY_FAIL": True})
    assert fail.score == 40
    assert fail.level == "MEDIUM"

    review = rules.assess({"IDENTITY_REVIEW_OR_UNAVAILABLE": True})
    assert review.score == 25
    assert any(item["code"] == "IDENTITY_REVIEW_OR_UNAVAILABLE" and item["force_manual"]
               for item in review.factors_detail)


def test_three_factors_add_stack_bonus():
    """验证 ≥3 项风险因素叠加额外 +30（KYC-007）：18+15+20+30 = 83。"""
    result = _rules().assess({
        "PURPOSE_INCOMPLETE": True,
        "INFO_CONTRADICTION": True,
        "NAME_MISMATCH": True,
    })
    assert result.score == 83
    assert result.level == "HIGH"
    assert any(item["code"] == "STACK_BONUS_3_PLUS" and item["score"] == 30
               for item in result.factors_detail)


def test_score_capped_at_100():
    """验证所有因素同时出现时分数封顶 100，不溢出等级区间。"""
    result = _rules().assess({code: True for code in _rules().FACTOR_SCORES})
    assert result.score == 100
    assert result.level == "HIGH"


def test_rule_version_and_explainable_factors():
    """验证规则版本随结果返回，且每条因素含 code / score / reason / force_manual。"""
    result = _rules().assess({"SCREENING_POSSIBLE_MATCH": True})
    assert result.rule_version == "risk-rules-v1.0"
    assert len(result.factors_detail) == 1
    item = result.factors_detail[0]
    assert set(item) >= {"code", "score", "reason", "force_manual"}
    assert item["score"] == 30


def test_unknown_factor_is_not_silently_ignored():
    """验证未知因素被显式记录且强制人工，而不是静默丢弃或当成 0 风险。"""
    result = _rules().assess({"SOMETHING_NEW": True})
    assert any(item["code"] == "UNKNOWN_FACTOR" and item["force_manual"]
               for item in result.factors_detail)
    assert result.score == 0  # 未知因素不擅自计分


def test_false_factors_do_not_score():
    """验证显式置 False 的因素不参与计分，也不触发叠加奖励。"""
    result = _rules().assess({"IDENTITY_FAIL": False, "DOC_EXPIRED": False})
    assert result.score == 0
    assert result.factors_detail == []


def test_assess_is_deterministic():
    """验证同输入必同输出，规则模块不含随机性与外部状态。"""
    rules = _rules()
    factors = {"IDENTITY_FAIL": True, "DOC_EXPIRED": True}
    assert rules.assess(factors) == rules.assess(factors)


def test_rule_module_imports_only_stdlib():
    """AST 静态检查：规则模块不得依赖 LangGraph / 模型 / ORM / Web 框架或环境变量。"""
    tree = ast.parse(RULE_FILE.read_text(encoding="utf-8"))
    forbidden = ("langgraph", "langchain", "model_client", "sqlalchemy",
                 "fastapi", "requests", "httpx")
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    bad = [name for name in imported if any(key in name for key in forbidden)]
    assert bad == [], f"规则模块出现禁用依赖：{bad}"
    assert "os.environ" not in RULE_FILE.read_text(encoding="utf-8")
