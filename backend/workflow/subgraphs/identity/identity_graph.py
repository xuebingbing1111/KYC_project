'''
身份子图编译（M6 微任务 3，对应 M6-T03）

拓扑（照 06 详设 §5.1，直线无分支）：

    START
      → normalize_identity
      → validate_id_fields
      → check_expiration
      → compare_application
      → mock_identity_verify
      → generate_identity_result
      → END

两个约定：
1. **编译时不挂 checkpointer**：子图由父图节点在进程内直接调用，
   持久化只发生在父图的 SQLite Checkpointer 上（双存储边界，DESIGN §6.3）；
2. 对外只暴露 `run_identity_subgraph()`，返回父图需要的两个键，
   中间字段留在子图内部，不污染父状态。
'''
from typing import Any

from langgraph.graph import END, START, StateGraph

from backend.workflow.subgraphs.identity import identity_nodes as n
from backend.workflow.subgraphs.identity.identity_state import IdentitySubState

# 子图注册的节点名（顺序即拓扑顺序）；测试与文档按它比对 06 详设。
IDENTITY_NODE_NAMES: tuple[str, ...] = (
    "normalize_identity",
    "validate_id_fields",
    "check_expiration",
    "compare_application",
    "mock_identity_verify",
    "generate_identity_result",
)


def build_identity_graph():
    """构建身份子图（未编译），直线接线；返回 StateGraph 便于测试逐节点检查。"""
    builder = StateGraph(IdentitySubState)
    builder.add_node("normalize_identity", n.normalize_identity)
    builder.add_node("validate_id_fields", n.validate_id_fields)
    builder.add_node("check_expiration", n.check_expiration)
    builder.add_node("compare_application", n.compare_application)
    builder.add_node("mock_identity_verify", n.mock_identity_verify)
    builder.add_node("generate_identity_result", n.generate_identity_result)

    builder.add_edge(START, "normalize_identity")
    builder.add_edge("normalize_identity", "validate_id_fields")
    builder.add_edge("validate_id_fields", "check_expiration")
    builder.add_edge("check_expiration", "compare_application")
    builder.add_edge("compare_application", "mock_identity_verify")
    builder.add_edge("mock_identity_verify", "generate_identity_result")
    builder.add_edge("generate_identity_result", END)
    return builder


# 进程级编译产物：子图无状态（不挂 checkpointer），复用一份即可。
IDENTITY_GRAPH = build_identity_graph().compile()


def run_identity_subgraph(state: dict[str, Any]) -> dict[str, Any]:
    """
    执行身份子图，返回父图需要的结果键。

    输入只取 `application_id` 与 `extracted_information`；
    返回 `identity_result` / `identity_status`。
    子图跑不出结果时按 REVIEW 兜底（缺结论一律人工，绝不当通过）。
    """
    out = IDENTITY_GRAPH.invoke({
        "application_id": state.get("application_id"),
        "extracted_information": state.get("extracted_information") or {},
    })
    return {
        "identity_result": out.get("identity_result") or {},
        "identity_status": out.get("identity_status") or "REVIEW",
    }
