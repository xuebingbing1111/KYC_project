'''
客户画像子图编译（M6 微任务 5，对应 M6-T07）

拓扑（照 06 详设 §5.3，直线）：

    START
      → extract_profile_features
      → analyze_account_purpose
      → identify_missing_information
      → generate_profile_result
      → END

不挂 checkpointer；对外只暴露 `run_profile_subgraph()`。
'''
from typing import Any

from langgraph.graph import END, START, StateGraph

from backend.workflow.subgraphs.profile import profile_nodes as n
from backend.workflow.subgraphs.profile.profile_state import ProfileSubState

# 子图注册的节点名（顺序即拓扑顺序）。
PROFILE_NODE_NAMES: tuple[str, ...] = (
    "extract_profile_features",
    "analyze_account_purpose",
    "identify_missing_information",
    "generate_profile_result",
)


def build_profile_graph():
    """构建画像子图（未编译），直线接线。"""
    builder = StateGraph(ProfileSubState)
    builder.add_node("extract_profile_features", n.extract_profile_features)
    builder.add_node("analyze_account_purpose", n.analyze_account_purpose)
    builder.add_node("identify_missing_information", n.identify_missing_information)
    builder.add_node("generate_profile_result", n.generate_profile_result)

    builder.add_edge(START, "extract_profile_features")
    builder.add_edge("extract_profile_features", "analyze_account_purpose")
    builder.add_edge("analyze_account_purpose", "identify_missing_information")
    builder.add_edge("identify_missing_information", "generate_profile_result")
    builder.add_edge("generate_profile_result", END)
    return builder


# 进程级编译产物（子图无状态，复用一份）。
PROFILE_GRAPH = build_profile_graph().compile()


def run_profile_subgraph(state: dict[str, Any]) -> dict[str, Any]:
    """
    执行画像子图，返回父图需要的结果键。

    输入取 `application_id` / `account_type` / `account_purpose` /
    `customer_info` / `extracted_information`；
    返回 `customer_profile_result`。缺失时给空画像并标 `degraded`，
    交给父图聚合节点判 NEEDS_MANUAL。
    """
    out = PROFILE_GRAPH.invoke({
        "application_id": state.get("application_id"),
        "account_type": state.get("account_type"),
        "account_purpose": state.get("account_purpose") or "",
        "customer_info": state.get("customer_info") or {},
        "extracted_information": state.get("extracted_information") or {},
    })
    profile = out.get("customer_profile_result")
    if not profile:
        profile = {"degraded": True, "completeness": {"complete": False, "missing_fields": []}}
    return {"customer_profile_result": profile}
