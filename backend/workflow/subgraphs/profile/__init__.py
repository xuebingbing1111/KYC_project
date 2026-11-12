'''
客户画像子图包（06 详设 §5.3）

对外只暴露 `run_profile_subgraph()` 与 `PROFILE_GRAPH`；
父图通过 `customer_profile_worker` 调用它。
'''
from backend.workflow.subgraphs.profile.profile_graph import (
    PROFILE_GRAPH,
    PROFILE_NODE_NAMES,
    build_profile_graph,
    run_profile_subgraph,
)

__all__ = ["PROFILE_GRAPH", "PROFILE_NODE_NAMES", "build_profile_graph", "run_profile_subgraph"]
