'''
工作流路由（M5 微任务 7，对应 M5-T08；路由表照 06 详设 §7）

每个路由函数只做一件事：读 state 里的**结论字段**，返回下一个节点名。
设计约束：
- 返回的节点名必须是 `graph.NODE_NAMES` 里的常量，拼错会让图编译或运行报错；
- 必须有**兜底分支**：字段缺失、状态脏值一律走安全侧（补件 / 人工 / 异常），
  绝不因为「读不到状态」就当成功放行；
- 这里不做任何业务计算、不查库、不写库，纯读 state，便于逐分支单测。
'''
from langgraph.graph import END

from backend.workflow.state import KYCState

# 允许进入自动流程的申请状态：提交后待启动、补件完成、已在处理中（可重跑）。
RUNNABLE_APPLICATION_STATUS = ("SUBMITTED", "WAITING_CUSTOMER", "PROCESSING")

# 两级审批的决定 → 目标节点（06 详设 §7）。写成模块常量而不是 if 链，
# 是为了让「合规没有 ESCALATE」这件事在表里一眼可见，也方便单测逐条比对。
_MANUAL_ROUTES: dict[str, str] = {
    "APPROVE": "generate_report",
    "REJECT": "finalize_reject",
    "RETURN": "request_materials",
    "ESCALATE": "compliance_review",
}
_COMPLIANCE_ROUTES: dict[str, str] = {
    "APPROVE": "generate_report",
    "REJECT": "finalize_reject",
    "RETURN": "request_materials",
}


def route_after_validate(state: KYCState) -> str:
    """
    校验后的第一道岔路。

    只有 validate_application 把状态置为 PROCESSING 才继续；
    申请不存在、草稿、已归档等一律 END，并把原因留在 error_messages 里，
    避免「非法申请」继续走到核验与开户。
    """
    return "extract_documents" if state.get("workflow_status") == "PROCESSING" else END


def route_document_status(state: KYCState) -> str:
    """
    资料完整性路由：齐全进核验，其余（含字段缺失）一律去补件。

    用 `is True` 而不是真值判断：只有明确的布尔 True 才算齐全，
    防止 `None`、字符串 "false" 等脏值被当成齐全。
    """
    return "identity_subgraph" if state.get("document_complete") is True else "request_materials"


def route_risk_status(state: KYCState) -> str:
    """
    风险与核验结果路由：**只有**「低风险 + 身份 PASS + 名单 NO_MATCH」才自动继续。

    其余全部转人工（DESIGN §5.2、KYC-005/006）：
    - 身份 REVIEW / UNAVAILABLE / FAIL：服务不可用或结果不确定，必须人工；
    - 名单 POSSIBLE_MATCH / UNAVAILABLE：疑似匹配与不可用都不自动拒绝也不放行；
    - 聚合节点标记 NEEDS_MANUAL（有分支结果缺失）：不完整的结果不能用来定分；
    - 中高风险：人工审核；
    - 字段缺失（如本轮没跑核验）：兜底人工。
    """
    if state.get("workflow_status") == "NEEDS_MANUAL":
        return "manual_review"
    if state.get("identity_status") != "PASS":
        return "manual_review"
    if state.get("screening_status") != "NO_MATCH":
        return "manual_review"
    if state.get("risk_level") != "LOW":
        return "manual_review"
    return "generate_report"


def route_manual_review(state: KYCState) -> str:
    """
    一级人工审核路由（M7）：四种决定各自去向，非法值直接报错。

    映射照 06 详设 §7 路由表：
    - APPROVE  → 报告（再由报告节点写 APPROVED 并进入开户）
    - REJECT   → 拒绝归档
    - RETURN   → 退回补件
    - ESCALATE → 二级合规审核

    为什么非法值要抛错而不是兜底转人工：审批服务已先校验过枚举，能走到这里的
    只可能是绕过接口直接发 `Command(resume)` 的调用。静默兜底会让「非法决定」
    看起来像「正常转人工」，把调用方的 bug 藏起来；抛错会让图失败、申请停在
    待审状态，人工随时可以接管，也不会误放行。
    """
    decision = str(state.get("manual_review_decision") or "").upper()
    target = _MANUAL_ROUTES.get(decision)
    if target is None:
        raise ValueError(f"非法的一级审核决定：{decision or '<空>'}，拒绝继续执行")
    return target


def route_compliance_review(state: KYCState) -> str:
    """
    合规审核路由（M7）：只有三种决定，没有 ESCALATE。

    合规是最后一级，允许 ESCALATE 只会产生一个永远没人处理的任务，
    所以这里对 ESCALATE 与其他非法值一律抛错（同上：fail-loud，不静默放行）。
    """
    decision = str(state.get("compliance_review_decision") or "").upper()
    target = _COMPLIANCE_ROUTES.get(decision)
    if target is None:
        raise ValueError(f"非法的合规审核决定：{decision or '<空>'}，拒绝继续执行")
    return target


def route_account_result(state: KYCState) -> str:
    """
    开户结果路由：只有明确 OPENED 才归档为成功，其余进异常/对账分支。

    超时（UNAVAILABLE）、失败（OPEN_FAILED）、状态缺失都走 account_exception，
    申请同样归档为 COMPLETED，但账户状态保留 OPEN_FAILED，等待人工对账（M8）。
    """
    return "archive_result" if state.get("account_status") == "OPENED" else "account_exception"
