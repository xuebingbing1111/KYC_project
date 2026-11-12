'''
名单筛查路由（M6 微任务 4，对应 06 详设 §5.2 的状态枚举）

唯一策略点：把「模拟服务结论 + 本地候选」合成为最终状态。
安全侧默认与 M4 一致——不确定就 UNAVAILABLE，绝不 NO_MATCH。
'''
from typing import Any


def decide_screening_status(provider_status: str | None, has_name: bool,
                            candidate_count: int = 0) -> str:
    """
    合成名单筛查最终状态。

    规则：
    1. **没有姓名就无法筛查** → UNAVAILABLE（不能给 NO_MATCH，那是默认放行）；
    2. 本地算出候选但服务给 NO_MATCH → 按 POSSIBLE_MATCH 处理（保守升级，交人工）；
    3. 服务给三态之一 → 照抄；
    4. 其它脏值 → UNAVAILABLE。
    """
    if not has_name:
        return "UNAVAILABLE"
    if candidate_count > 0 and provider_status == "NO_MATCH":
        return "POSSIBLE_MATCH"
    if provider_status in ("NO_MATCH", "POSSIBLE_MATCH", "UNAVAILABLE"):
        return provider_status
    return "UNAVAILABLE"


def build_match_analysis(candidate_matches: list[dict[str, Any]],
                         threshold: float) -> dict[str, Any]:
    """
    生成可解释的匹配证据（`analyze_match` 节点使用）。

    只描述「有几个候选、最高相似度多少、阈值是多少」，
    不产出任何「命中/拒绝」结论——相似度不得直接触发自动拒绝（KYC-006）。
    """
    top = max((item.get("similarity") or 0.0 for item in candidate_matches), default=0.0)
    return {
        "threshold": threshold,
        "candidate_count": len(candidate_matches),
        "top_similarity": round(top, 4),
        "reason": ("存在达到教学阈值的候选，需人工复核" if candidate_matches
                   else "无候选达到教学阈值"),
    }
