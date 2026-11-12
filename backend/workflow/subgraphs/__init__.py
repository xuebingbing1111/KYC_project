'''
子图包（M6 微任务 3，对应 PLAN_M6.md 微任务 3~5）

三个子图各自独立目录，每个目录固定四件套：
- `*_state.py`   子图私有 State（TypedDict），只放子图内部流转的中间字段；
- `*_nodes.py`   节点实现，纯函数，不读库、不写库；
- `*_routers.py` 结论判定（身份/名单用得到；画像为直线，不需要）；
- `*_graph.py`   编译子图 + 对外 `run_*_subgraph()` 便捷入口。

约定：子图**只产出结论与脱敏证据**，落库（`kyc_verification` / `kyc_screening`）
由父图节点与 worker 负责；子图不依赖 `SESSION_FACTORY`，因此可以脱离数据库单测。
'''
