'''
客户画像子图 State（M6 微任务 5，对应 06 详设 §5.3 的四节点）

分层与另两个子图一致：输入 → 中间（特征 / 用途分析 / 缺失信息）→ 输出。
父图只消费 `customer_profile_result`；`anomaly_result` 由父图的
`anomaly_check_worker` 独立产出，两者互不覆盖（职责分离）。
'''
from typing import Annotated, Any, TypedDict

from backend.workflow.reducers import append_list


class ProfileSubState(TypedDict, total=False):
    """客户画像子图状态；入口只保证有 `application_id` 与用途/账户类型。"""

    # ── 输入 ──
    application_id: str                 # 父图线程标识（事件与排障用）
    account_type: str                   # 账户类型
    account_purpose: str                # 开户用途原文（用于判断描述是否完整）
    customer_info: dict[str, Any]       # 最小化客户上下文（年龄 / 职业 / 资料数）
    extracted_information: dict[str, Any]   # 表单快照（兜底取年龄/职业）

    # ── 中间结果（子图私有）──
    profile_features: dict[str, Any]    # 结构化特征
    purpose_analysis: dict[str, Any]    # 用途完整性分析
    missing_information: list[str]      # 需进一步说明的信息

    # ── 输出 ──
    customer_profile_result: dict[str, Any]  # 结构化画像摘要

    # ── 过程日志（追加）──
    processing_logs: Annotated[list[str], append_list]
