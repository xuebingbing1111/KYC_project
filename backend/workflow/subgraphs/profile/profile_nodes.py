'''
客户画像子图节点（M6 微任务 5，对应 06 详设 §5.3 与 M6-T06）

四个节点：提取特征 → 分析用途 → 识别缺失信息 → 生成结构化画像。

边界：
- 不读库不写库，纯函数；
- **不做风险打分**：`purpose_length` 只是把事实整理出来，
  真正加减分在 `calculate_risk` 节点调 `risk_rules.assess`；
- 用途是否完整的阈值统一取 `workflow/constants.PURPOSE_MIN_LENGTH`，
  与父图 `_build_factor_flags` 用同一个常量，避免两处口径漂移。
'''
from typing import Any

from backend.workflow.constants import PURPOSE_MIN_LENGTH
from backend.workflow.subgraphs.profile.profile_state import ProfileSubState


def _first_present(*values: Any) -> Any:
    """按顺序取第一个非空值；用于「用量化字段兜底表单快照」。"""
    for value in values:
        if value not in (None, "", []):
            return value
    return None


def extract_profile_features(state: ProfileSubState) -> dict:
    """
    ① 提取客户画像特征节点。

    处理逻辑：把年龄、职业、账户类型、资料数整理成结构化特征（缺失留空，不猜值）；
    输出：`profile_features`。
    """
    info = state.get("extracted_information") or {}
    customer = state.get("customer_info") or {}
    features = {
        "age": _first_present(customer.get("age"), info.get("age")),
        "occupation": _first_present(customer.get("occupation"), info.get("occupation")),
        "account_type": state.get("account_type"),
        # 资料数优先取父图统计值，缺失时按 0 计（不臆造）。
        "doc_count": customer.get("document_count") or 0,
        "purpose_text": state.get("account_purpose") or "",
    }
    return {
        "profile_features": features,
        "processing_logs": ["画像特征已提取"],
    }


def analyze_account_purpose(state: ProfileSubState) -> dict:
    """
    ② 分析开户目的节点。

    处理逻辑：按长度阈值判断用途描述是否完整（阈值与父图风险因素同一常量）；
    输出：`purpose_analysis`（长度 / 是否完整 / 阈值）。不做主观语义判断。
    """
    features = state.get("profile_features") or {}
    purpose = (features.get("purpose_text") or "").strip()
    analysis = {
        "purpose_length": len(purpose),
        "complete": len(purpose) >= PURPOSE_MIN_LENGTH,
        "threshold": PURPOSE_MIN_LENGTH,
    }
    return {
        "purpose_analysis": analysis,
        "processing_logs": [f"用途描述长度 {analysis['purpose_length']}（阈值 {PURPOSE_MIN_LENGTH}）"],
    }


def identify_missing_information(state: ProfileSubState) -> dict:
    """
    ③ 识别缺失信息节点。

    处理逻辑：找出需要进一步说明的信息（年龄 / 职业缺失、用途过短）；
    输出：`missing_information`（字段名清单，供画像与审核页展示）。
    """
    features = state.get("profile_features") or {}
    analysis = state.get("purpose_analysis") or {}
    missing = [key for key in ("age", "occupation") if not features.get(key)]
    if not analysis.get("complete"):
        missing.append("purpose")
    return {
        "missing_information": missing,
        "processing_logs": [f"缺失信息 {len(missing)} 项"],
    }


def generate_profile_result(state: ProfileSubState) -> dict:
    """
    ④ 生成客户画像结果节点。

    处理逻辑：把特征、用途分析与缺失清单合成结构化画像；
    输出：`customer_profile_result`，必须含 `purpose_length`
    （父图风险因素 `PURPOSE_INCOMPLETE` 依赖它）。
    """
    features = state.get("profile_features") or {}
    analysis = state.get("purpose_analysis") or {}
    missing = state.get("missing_information") or []

    profile = {
        "age": features.get("age"),
        "occupation": features.get("occupation"),
        "account_type": features.get("account_type"),
        "purpose_length": analysis.get("purpose_length") or 0,
        "doc_count": features.get("doc_count") or 0,
        "completeness": {
            "complete": not missing,
            "missing_fields": missing,
        },
    }
    return {
        "customer_profile_result": profile,
        "processing_logs": [f"画像生成完成（缺失 {len(missing)} 项）"],
    }
