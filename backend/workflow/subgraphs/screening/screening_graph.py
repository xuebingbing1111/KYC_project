'''
名单筛查子图编译（M6 微任务 4，对应 M6-T05）

拓扑（照 06 详设 §5.2，直线）：

    START
      → load_mock_list
      → normalize_candidate
      → match_candidates
      → analyze_match
      → generate_screening_result
      → END

与身份子图一致：不挂 checkpointer，编译一次复用；
对外只暴露 `run_screening_subgraph()`，返回 `screening_result` / `screening_status`。
'''
from typing import Any

from langgraph.graph import END, START, StateGraph

from backend.workflow.subgraphs.screening import screening_nodes as n
from backend.workflow.subgraphs.screening.screening_state import ScreeningSubState

# 子图注册的节点名（顺序即拓扑顺序）。
SCREENING_NODE_NAMES: tuple[str, ...] = (
    "load_mock_list",
    "normalize_candidate",
    "match_candidates",
    "analyze_match",
    "generate_screening_result",
)


def build_screening_graph():
    """构建名单子图（未编译），直线接线。"""
    builder = StateGraph(ScreeningSubState)
    builder.add_node("load_mock_list", n.load_mock_list)
    builder.add_node("normalize_candidate", n.normalize_candidate)
    builder.add_node("match_candidates", n.match_candidates)
    builder.add_node("analyze_match", n.analyze_match)
    builder.add_node("generate_screening_result", n.generate_screening_result)

    builder.add_edge(START, "load_mock_list")
    builder.add_edge("load_mock_list", "normalize_candidate")
    builder.add_edge("normalize_candidate", "match_candidates")
    builder.add_edge("match_candidates", "analyze_match")
    builder.add_edge("analyze_match", "generate_screening_result")
    builder.add_edge("generate_screening_result", END)
    return builder


# 进程级编译产物（子图无状态，复用一份）。
SCREENING_GRAPH = build_screening_graph().compile()


def run_screening_subgraph(state: dict[str, Any]) -> dict[str, Any]:
    """
    执行名单子图，返回父图需要的结果键。

    输入取 `application_id` / `full_name` / `customer_info`；
    返回 `screening_result` / `screening_status`。
    子图跑不出结果时按 UNAVAILABLE 兜底（缺结论一律人工，绝不 NO_MATCH）。
    """
    out = SCREENING_GRAPH.invoke({
        "application_id": state.get("application_id"),
        "full_name": state.get("full_name") or "",
        "customer_info": state.get("customer_info") or {},
    })
    return {
        "screening_result": out.get("screening_result") or {
            "status": "UNAVAILABLE",
            "reason": "名单子图未产出结果，转人工",
            "force_manual": True,
        },
        "screening_status": out.get("screening_status") or "UNAVAILABLE",
    }
