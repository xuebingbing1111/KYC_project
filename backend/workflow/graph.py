'''
父图 KYCGraph（M5 微任务 8；M6 微任务 9 改为真实子图 + Send 并行；M7 微任务 6 加两级审批）

拓扑（M7 版，节点名与 06 详设 §2 对齐）：

    START
      → validate_application      # 非法申请直接 END(FAILED)
      → extract_documents
      → check_document_complete   # 缺件 → request_materials → END
      → identity_subgraph         # 真实身份子图（6 节点）+ 落库 kyc_verification
      → parallel_dispatch         # 只写事件/步骤，不返回 Send
          ├──Send──> sanctions_screening_worker   # 名单子图（5 节点）
          ├──Send──> customer_profile_worker      # 画像子图（4 节点）
          └──Send──> anomaly_check_worker         # 异常规则（内联纯规则）
      → aggregate_results         # 等三路全部完成后执行一次
      → calculate_risk
      → route_risk_status         # LOW+PASS+NO_MATCH → 报告；其余 → 人工
      → manual_review             # ★ interrupt #1（一级人工）
          route_manual_review: APPROVE→报告 / REJECT→拒绝 / RETURN→补件 / ESCALATE→合规
      → compliance_review         # ★ interrupt #2（合规）
          route_compliance_review: APPROVE→报告 / REJECT→拒绝 / RETURN→补件
      → generate_report → mock_open_account
      → route_account_result      # OPENED → archive_result；否则 account_exception
      → END

五条不可违背的约定：
1. `thread_id = application_id`：每次 invoke / resume / get_state 都用它，永不复用别的 id，
   否则会读到别的申请的快照（checkpoint 污染）；
2. Checkpointer 只由 LangGraph 通过 `get_checkpointer()` 访问，节点不碰 SQLite；
3. 图对象按检查点路径缓存：测试换路径即换图，不会串到上一个用例的状态；
4. **`Send` 只能由条件边路由函数返回**（这里是 `nodes.fan_out_parallel`），
   节点返回 Send 会抛 `InvalidUpdateError`（已实测）；
5. **恢复必须用 `Command(resume=...)` 且仍是同一个 thread_id**：换 id 等于另起一条
   新流程，原来挂起的任务会永远等下去（M7 的审批服务只调 `resume_workflow`，不自己拼配置）。
'''
import os
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, RetryPolicy

from backend import config
from backend.utils.resilience import retry_on_db_error
from backend.workflow import checkpointer, nodes, routers
from backend.workflow.state import KYCState

# 图上真实注册的节点名（顺序即拓扑顺序）。文档一致性测试会拿它比对
# docs/workflow_design.md，节点改名必须同步文档。
NODE_NAMES: tuple[str, ...] = (
    "validate_application",
    "extract_documents",
    "check_document_complete",
    "request_materials",
    "identity_subgraph",
    "parallel_dispatch",
    "sanctions_screening_worker",
    "customer_profile_worker",
    "anomaly_check_worker",
    "aggregate_results",
    "calculate_risk",
    "generate_report",
    "mock_open_account",
    "archive_result",
    "account_exception",
    "manual_review",
    "compliance_review",
    "finalize_reject",
)

# 节点级重试策略（M8）：**只认数据库连接类瞬时错误**。
# 为什么不用默认 retry_on：LangGraph 默认只重试网络类异常，不认 SQLAlchemy 的
# OperationalError，等于摆设（M8 探针实测）。判定函数见 utils/resilience.retry_on_db_error。
DB_RETRY = RetryPolicy(
    max_attempts=config.NODE_RETRY_MAX_ATTEMPTS,
    initial_interval=config.NODE_RETRY_INITIAL_INTERVAL,
    backoff_factor=2.0,
    jitter=False,
    retry_on=retry_on_db_error,
)

# 明确不挂节点级重试的两类节点：
# 1) 三个 worker —— 错误隔离优先，一个 worker 崩了不能拖垮另外两个（M6 语义）；
# 2) 两个中断节点 —— 中断语义不允许被重试包装，避免将来放宽 retry_on 时把「暂停」当失败重试。
NO_DB_RETRY_NODES = frozenset(nodes.PARALLEL_TASKS) | {"manual_review", "compliance_review"}

# 检查点绝对路径 → 已编译图。路径不同即不同图，测试用 tmp_path 天然隔离。
_compiled: dict[str, Any] = {}


def _add(builder, name: str, fn) -> None:
    """
    注册节点，并按 §五 的原则决定是否挂 `DB_RETRY`。

    统一走这个函数而不是逐行 `add_node(..., retry_policy=...)`：
    以后新增节点时不会漏挂，也不会误挂到中断节点或 worker 上。
    """
    if name in NO_DB_RETRY_NODES:
        builder.add_node(name, fn)
    else:
        builder.add_node(name, fn, retry_policy=DB_RETRY)


def build_graph(checkpointer_instance=None):
    """
    构建并编译父图；`checkpointer_instance` 为空时编译成无持久化图（仅供调试）。

    条件边都显式给出 `path_map`：路由函数的返回值必须精确命中其中一个键，
    写错会立刻在图构建阶段报错，而不是运行时悄悄走错分支。
    """
    builder = StateGraph(KYCState)

    # ── 注册节点：函数签名统一为 (state) -> dict ──
    _add(builder, "validate_application", nodes.validate_application)
    _add(builder, "extract_documents", nodes.extract_documents)
    _add(builder, "check_document_complete", nodes.check_document_complete)
    _add(builder, "request_materials", nodes.request_materials)
    _add(builder, "identity_subgraph", nodes.identity_subgraph)
    _add(builder, "parallel_dispatch", nodes.parallel_dispatch)
    _add(builder, "sanctions_screening_worker", nodes.sanctions_screening_worker)
    _add(builder, "customer_profile_worker", nodes.customer_profile_worker)
    _add(builder, "anomaly_check_worker", nodes.anomaly_check_worker)
    _add(builder, "aggregate_results", nodes.aggregate_results)
    _add(builder, "calculate_risk", nodes.calculate_risk)
    _add(builder, "generate_report", nodes.generate_report)
    _add(builder, "mock_open_account", nodes.mock_open_account)
    _add(builder, "archive_result", nodes.archive_result)
    _add(builder, "account_exception", nodes.account_exception)
    _add(builder, "manual_review", nodes.manual_review)
    _add(builder, "compliance_review", nodes.compliance_review)
    # M5 就实现了 finalize_reject，但当时没有人工入口（不可达）。M7 接上 REJECT 分支后
    # 必须真正注册，否则条件边指向未注册节点会在构建期直接报错。
    _add(builder, "finalize_reject", nodes.finalize_reject)

    # ── 前段直线 ──
    builder.add_edge(START, "validate_application")
    builder.add_conditional_edges(
        "validate_application", routers.route_after_validate,
        {"extract_documents": "extract_documents", END: END},
    )
    builder.add_edge("extract_documents", "check_document_complete")
    builder.add_conditional_edges(
        "check_document_complete", routers.route_document_status,
        {"identity_subgraph": "identity_subgraph", "request_materials": "request_materials"},
    )
    builder.add_edge("request_materials", END)

    # ── 并行核验：身份子图串行在前，再由 fan_out_parallel 分发三路 Send ──
    builder.add_edge("identity_subgraph", "parallel_dispatch")
    # 条件边函数返回 Send 列表；path_map 显式列出三个目标，写错名字会立刻在构建期报错。
    builder.add_conditional_edges(
        "parallel_dispatch", nodes.fan_out_parallel,
        {name: name for name in nodes.PARALLEL_TASKS},
    )
    # 三条边都指向同一个汇聚节点：LangGraph 等三路全部完成才执行一次 aggregate。
    for worker in nodes.PARALLEL_TASKS:
        builder.add_edge(worker, "aggregate_results")

    # ── 风险与分流 ──
    builder.add_edge("aggregate_results", "calculate_risk")
    builder.add_conditional_edges(
        "calculate_risk", routers.route_risk_status,
        {"generate_report": "generate_report", "manual_review": "manual_review"},
    )

    # ── 两级人工审批（M7）：两个 interrupt 节点各挂一条条件边 ──
    # path_map 显式列出全部目标：路由函数返回未登记的名字会在构建期就报错，
    # 而不是等到审核员提交时才在运行时炸掉。
    builder.add_conditional_edges(
        "manual_review", routers.route_manual_review,
        {
            "generate_report": "generate_report",
            "finalize_reject": "finalize_reject",
            "request_materials": "request_materials",
            "compliance_review": "compliance_review",
        },
    )
    builder.add_conditional_edges(
        "compliance_review", routers.route_compliance_review,
        {
            "generate_report": "generate_report",
            "finalize_reject": "finalize_reject",
            "request_materials": "request_materials",
        },
    )

    # 拒绝结论同样要归档（COMPLETED + REJECTED），不能悬空。
    builder.add_edge("finalize_reject", END)

    # ── 报告 → 开户 → 归档 ──
    builder.add_edge("generate_report", "mock_open_account")
    builder.add_conditional_edges(
        "mock_open_account", routers.route_account_result,
        {"archive_result": "archive_result", "account_exception": "account_exception"},
    )
    builder.add_edge("archive_result", END)
    builder.add_edge("account_exception", END)

    return builder.compile(checkpointer=checkpointer_instance)


def get_graph():
    """
    返回进程级已编译图（带 SQLite Checkpointer 单例）。

    缓存键用检查点的绝对路径：路径不变就复用图与连接，路径变了就重新编译，
    避免测试之间共享同一个 saver 造成状态串味。
    """
    key = os.path.abspath(config.CHECKPOINT_DB)
    compiled = _compiled.get(key)
    if compiled is None:
        compiled = build_graph(checkpointer.get_checkpointer())
        _compiled[key] = compiled
    return compiled


def reset_graph() -> None:
    """
    清空已编译图缓存，供测试或 CLI 切换检查点路径后重新编译。

    必须与 `checkpointer.reset_checkpointer()` 成对调用：旧图仍持有旧连接，
    只关连接不重置图会在下一次 invoke 时用到已关闭的连接。
    """
    _compiled.clear()


def _config(application_id: str, recursion_limit: int = 50) -> dict:
    """构造运行配置：thread_id 固定为 application_id（06 详设 §8.4）。"""
    return {
        "configurable": {"thread_id": application_id},
        # 15 个节点 + 条件边的正常路径远小于 50，超限说明出现环，直接报错更好排障。
        "recursion_limit": recursion_limit,
    }


def run_workflow(application_id: str) -> dict:
    """
    从 SUBMITTED / WAITING_CUSTOMER / PROCESSING 状态启动或重跑一条申请的工作流。

    返回图执行结束时的状态字典（含风险、决定、账户状态与流程日志）。
    已 COMPLETED 的申请会被 validate_application 拒绝执行，避免重复开户。
    若流程停在人工审批，返回值里会带 `__interrupt__`，同时把待办任务同步到业务库。
    """
    state = get_graph().invoke({"application_id": application_id},
                               _config(application_id))
    _sync_review_task(application_id)
    return state


def resume_workflow(application_id: str, resume_data: dict) -> dict:
    """
    用**同一个 thread_id** 发 `Command(resume=resume_data)`，让挂起的审批节点继续执行。

    为什么必须走这个函数、而不是让调用方自己拼 `invoke`：
    - thread_id 一旦写错，等于另起一条新流程，原任务会永远等下去；
    - 恢复前要读出「暂停在哪个节点」，好在事件表里补一条 RESUMED（谁恢复了什么）；
    - 恢复后可能产生下一级 interrupt（ESCALATE → 合规），任务同步集中在一处做。

    `resume_data` 的最小字段：decision、opinion、reviewer_id、task_id；
    这些数据由审批服务从 Token 里取，前端传什么就废弃什么。
    """
    # 恢复前先记住暂停点：恢复之后就变成「没有 pending interrupt」或换成二级中断了。
    pending = get_pending_interrupt(application_id)

    state = get_graph().invoke(Command(resume=resume_data), _config(application_id))

    if pending is not None:
        nodes.write_resumed_event(application_id, pending["node"], resume_data)

    _sync_review_task(application_id)
    return state


def get_pending_interrupt(application_id: str) -> dict | None:
    """
    读当前挂起的中断：返回 {node, interrupt_id, payload}，没有挂起则 None。

    `interrupt_id` 在同一暂停点上稳定（实测多次读取一致、进程重启后仍一致），
    所以可以直接当 `kyc_review_task.task_id` 用 —— 一个待办对应一个 ID，不需要自己编号。
    """
    snapshot = get_graph().get_state({"configurable": {"thread_id": application_id}})
    for task in snapshot.tasks or ():
        for item in (task.interrupts or ()):
            return {
                "node": task.name,
                "interrupt_id": item.id,
                "payload": dict(item.value or {}),
            }
    return None


def _sync_review_task(application_id: str) -> None:
    """
    图暂停后把待办同步到 `kyc_review_task`（幂等）。

    为什么放在这里而不是节点里：节点内的写会被「恢复时从头重跑」影响，
    而任务创建属于 INSERT，不能出现在 interrupt 之前（M7-T04）。
    函数内惰性导入是为了避免 `graph → review_service → graph` 的循环依赖。
    """
    from backend.services import review_service  # noqa: PLC0415 —— 惰性导入打破循环依赖

    review_service.sync_review_task(application_id)


def get_workflow_state(application_id: str) -> dict:
    """
    读某个申请的执行快照（只读 Checkpointer，不碰业务表）。

    返回 thread_id、values（当前状态）、next（下一步节点名）、is_waiting。
    M7 的审批页会用同样的方式判断「当前停在哪个 interrupt」。
    """
    snapshot = get_graph().get_state({"configurable": {"thread_id": application_id}})
    next_nodes = tuple(snapshot.next or ())
    return {
        "thread_id": application_id,
        "values": dict(snapshot.values or {}),
        "next": next_nodes,
        "is_waiting": bool(next_nodes),
    }
