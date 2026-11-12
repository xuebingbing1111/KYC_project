'''
名单筛查子图节点（M6 微任务 4，对应 06 详设 §5.2 与 M6-T04）

五个节点把 M4 适配器拆开用，避免子图与适配器维护两份相似度逻辑：
加载名单 → 标准化 → 候选匹配 → 证据分析 → 汇总结论。

边界：
- 不读库不写库（落库由 worker 写 `kyc_screening`）；
- **POSSIBLE_MATCH 只代表需人工核实的候选，不代表真实命中**；
  相似度分数不得直接触发自动拒绝（KYC-006）；
- 姓名为空、服务不可用一律 UNAVAILABLE，绝不 NO_MATCH。
'''
from typing import Any

from backend import config
from backend.integrations import mock_screening_api
from backend.utils import resilience
from backend.workflow.subgraphs.screening.screening_routers import (
    build_match_analysis,
    decide_screening_status,
)
from backend.workflow.subgraphs.screening.screening_state import ScreeningSubState

# 展示用：候选明细只保留可解释字段，不带名单原文的其他属性。
CANDIDATE_FIELDS = ("candidate_ref", "candidate_name", "similarity", "reason")


def load_mock_list(state: ScreeningSubState) -> dict:
    """
    ① 加载虚构名单节点。

    处理逻辑：读取版本化虚构名单（文件缺失直接报错，不静默当无匹配）；
    输出：`candidate_pool` 与 `list_version`。
    """
    data = mock_screening_api.load_list()
    return {
        "candidate_pool": data.get("candidates") or [],
        "list_version": data.get("version"),
        "processing_logs": [f"虚构名单已加载，候选 {len(data.get('candidates') or [])} 条"],
    }


def normalize_candidate(state: ScreeningSubState) -> dict:
    """
    ② 标准化候选节点。

    处理逻辑：把待查姓名与候选姓名都做同一套标准化（去空白标点、统一小写）；
    输出：`normalized_name` 与 `normalized_candidates`。
    """
    name = state.get("full_name") or ""
    pool = state.get("candidate_pool") or []
    normalized_candidates = [
        {
            "candidate_ref": row.get("candidate_ref"),
            "candidate_name": row.get("candidate_name"),
            "normalized": mock_screening_api.normalize_name(row.get("candidate_name") or ""),
        }
        for row in pool
    ]
    return {
        "normalized_name": mock_screening_api.normalize_name(name),
        "normalized_candidates": normalized_candidates,
        "processing_logs": ["姓名与候选已标准化"],
    }


def match_candidates(state: ScreeningSubState) -> dict:
    """
    ③ 匹配候选节点。

    处理逻辑：复用适配器的 `match_candidates`（阈值、排序、截断规则唯一）；
    输出：`candidate_matches`（含相似度与「教学模拟」声明）。
    """
    matches = mock_screening_api.match_candidates(
        state.get("normalized_name") or "",
        state.get("candidate_pool") or [],
    )
    return {
        "candidate_matches": matches,
        "processing_logs": [f"候选匹配完成，命中 {len(matches)} 条（阈值以上）"],
    }


def analyze_match(state: ScreeningSubState) -> dict:
    """
    ④ 分析匹配结果节点。

    处理逻辑：汇总阈值、候选数、最高相似度作为可解释证据；
    输出：`match_analysis`。**不给结论**，结论在 ⑤ 统一判定。
    """
    matches = state.get("candidate_matches") or []
    analysis = build_match_analysis(matches, mock_screening_api.SIMILARITY_THRESHOLD)
    return {
        "match_analysis": analysis,
        "processing_logs": [f"匹配证据：{analysis['candidate_count']} 条候选"],
    }


def generate_screening_result(state: ScreeningSubState) -> dict:
    """
    ⑤ 生成最终筛查结果节点。

    处理逻辑：姓名为空 → UNAVAILABLE；否则以 `screen_name()` 的结论为基准，
    结合本地候选与 `decide_screening_status` 合成状态；
    输出：`screening_result`（状态 / 候选 / 版本 / 原因 / 证据）与 `screening_status`。
    """
    name = state.get("full_name") or ""
    matches = state.get("candidate_matches") or []

    if not name:
        # 没有姓名就没有筛查依据：按不可用处理并强制人工，绝不 NO_MATCH。
        result: dict[str, Any] = {
            "status": "UNAVAILABLE",
            "provider": mock_screening_api.PROVIDER,
            "list_version": state.get("list_version"),
            "candidates": [],
            "reason": "缺少姓名，无法完成名单筛查，转人工",
            "force_manual": True,
            "conclusion": "NEEDS_MANUAL_REVIEW",
        }
    else:
        # 外部调用必须带时间预算（M8）：读名单是幂等操作，允许有限重试；
        # 重试耗尽或超时返回 UNAVAILABLE，绝不当成 NO_MATCH。
        retries = max(0, int(getattr(config, "EXTERNAL_CALL_MAX_ATTEMPTS", 2)) - 1)
        try:
            provider = resilience.call_with_timeout(
                lambda: mock_screening_api.screen_name(
                    name, latency_seconds=config.MOCK_LATENCY_SECONDS),
                label="screening", retries=retries)
        except resilience.ExternalCallError as exc:
            provider = {
                "status": "UNAVAILABLE",
                "provider": mock_screening_api.PROVIDER,
                "list_version": state.get("list_version"),
                "candidates": [],
                "reason": f"名单服务不可用：{exc}",
            }
        status = decide_screening_status(
            provider_status=provider.get("status"),
            has_name=True,
            candidate_count=len(matches),
        )
        result = {
            **provider,
            "status": status,
            # PASS 之外都强制人工：POSSIBLE_MATCH 与 UNAVAILABLE 都是「不确定」。
            "force_manual": status != "NO_MATCH",
            "conclusion": ("NO_MATCH" if status == "NO_MATCH" else "NEEDS_MANUAL_REVIEW"),
            "candidates": [{key: item.get(key) for key in CANDIDATE_FIELDS} for item in matches],
            "evidence": {
                "list_version": provider.get("list_version"),
                "threshold": mock_screening_api.SIMILARITY_THRESHOLD,
                "candidate_count": len(matches),
                "top_similarity": (state.get("match_analysis") or {}).get("top_similarity"),
            },
        }

    return {
        "screening_result": result,
        "screening_status": result["status"],
        "processing_logs": [f"名单筛查结论 {result['status']}（{result.get('list_version')}）"],
    }
