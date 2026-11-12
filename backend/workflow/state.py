'''
状态类 KYCState 详细设计（M5 微任务 3 同步改造 reducer 引用）

KYCState 是父图与三个子图共享的状态字典，字段分组与写入责任严格照
06_KYC_LangGraph 工作流详细设计 §3.1 与 DESIGN.md §5。

写状态的两条硬规则：
1. **列表字段**（parallel_results / review_history / processing_logs / error_messages）
   声明 `append_list` reducer，多节点/并行 worker 追加时不互相覆盖；
2. **单值字段**（risk_score / risk_level / final_decision / account_status 等）
   只能由一个节点写：评分只由 calculate_risk 写，结论只由审批/归档节点写，
   并行 worker 一律不准碰（M6 的 Send 分支）。
'''
from typing import TypedDict, Any, Annotated, Literal
from backend.workflow.reducers import append_list


# 一级人工审核允许的决定；合规审核只能用其中三个（无 ESCALATE）。
ReviewDecision = Literal['APPROVE', 'REJECT', 'RETURN', 'ESCALATE']
ComplianceDecision = Literal['APPROVE', 'REJECT', 'RETURN']


class KYCState(TypedDict, total=False):
    """KYC 工作流状态。total=False：入口只传 application_id，其余节点逐步补齐。"""

    # ── 标识：入口/业务服务写入，全流程只读 ──
    application_id: str                  # 申请 ID，同时是 Checkpointer 的 thread_id
    customer_id: str                     # 客户 ID

    # ── 客户上下文：validate_application 装载 ──
    customer_name: str                   # 展示用姓名（仅流程内部比对，事件日志不记录）
    customer_info: dict[str, Any]        # 最小化字段：年龄/职业/脱敏手机号/用途长度/资料数
    account_type: str                    # 账户类型，决定资料清单
    account_purpose: str                 # 开户用途原文（用于判断描述是否完整）

    # ── 资料：extract_documents / check_document_complete 写入 ──
    uploaded_documents: list[dict[str, Any]]   # 资料元数据摘要，不含文件正文
    extracted_information: dict[str, Any]      # 结构化字段（M5 为表单快照，非 OCR）
    document_complete: bool                    # 是否齐全
    missing_documents: list[str]               # 缺失资料类型清单

    # ── 身份核验：identity_subgraph 写入 ──
    identity_result: dict[str, Any]      # 含 status / provider / evidence
    identity_status: str                 # PASS / FAIL / REVIEW / UNAVAILABLE

    # ── 名单筛查：sanctions_screening_worker（M6 并行分支 1）写入 ──
    screening_result: dict[str, Any]     # 含 status / candidates / list_version
    screening_status: str                # NO_MATCH / POSSIBLE_MATCH / UNAVAILABLE

    # ── 画像与异常：customer_profile_worker / anomaly_check_worker（并行分支 2、3）写入 ──
    customer_profile_result: dict[str, Any]    # 结构化画像摘要
    anomaly_result: dict[str, Any]             # 信息矛盾/缺失字段检查结果

    # ── 并行汇总：M6 的 worker 追加，聚合节点读取 ──
    parallel_results: Annotated[list[dict[str, Any]], append_list]

    # ── 风险：只由 calculate_risk 写入 ──
    risk_score: int                      # 0-100，来自 risk_rules.assess
    risk_level: str                      # LOW / MEDIUM / HIGH
    risk_factors: list[dict[str, Any]]   # 因素明细（可逐条解释）
    rule_version: str                    # 规则版本，随结果落库

    # ── 审核：M7 的 interrupt 节点写入 ──
    current_review_stage: str                 # KYC_MANUAL_REVIEW / COMPLIANCE_REVIEW
    current_review_payload: dict[str, Any]    # 待审批摘要（只放脱敏信息）
    manual_review_decision: ReviewDecision
    compliance_review_decision: ComplianceDecision

    # ── 历史：审批节点追加，不覆盖 ──
    review_history: Annotated[list[dict[str, Any]], append_list]

    # ── 流程：各节点写入 ──
    current_step: str                    # 当前步骤名，便于排障与进度展示
    workflow_status: str                 # PROCESSING / WAITING_CUSTOMER / WAITING_REVIEW / COMPLETED / FAILED
    run_token: str                       # 本轮执行令牌：区分「本次运行的并行任务」与历史轮次
    processing_logs: Annotated[list[str], append_list]
    error_messages: Annotated[list[str], append_list]

    # ── 结果：generate_report / mock_open_account / 归档节点写入 ──
    final_decision: str                  # APPROVED / REJECTED / RETURNED，与账户状态分离
    decision_reason: str                 # 可读的结论理由，不含敏感原文
    account_status: str                  # NOT_OPENED / OPENING / OPENED / OPEN_FAILED
    account_reference: str               # 脱敏账户引用
    final_report: dict[str, Any]         # 报告摘要（决定/等级/分数/规则版本/证据）
