'''
名单筛查子图 State（M6 微任务 4，对应 06 详设 §5.2 的五节点）

与身份子图同样的分层：输入 → 中间（候选池 / 标准化 / 匹配 / 证据分析）→ 输出。
中间字段**不出子图**，父图只消费 `screening_result` / `screening_status`。
'''
from typing import Annotated, Any, TypedDict

from backend.workflow.reducers import append_list


class ScreeningSubState(TypedDict, total=False):
    """名单筛查子图状态；入口只保证有 `full_name` 与 `application_id`。"""

    # ── 输入 ──
    application_id: str                 # 父图线程标识（事件与排障用）
    full_name: str                      # 待筛查姓名（父图从提取结果或客户信息取）
    customer_info: dict[str, Any]       # 最小化客户上下文（不在本子图落库）

    # ── 中间结果（子图私有）──
    candidate_pool: list[dict[str, Any]]        # 虚构名单候选池
    list_version: str                           # 名单数据版本（可追溯）
    normalized_name: str                        # 标准化后的待查姓名
    normalized_candidates: list[dict[str, Any]] # 标准化后的候选（保留候选引用）
    candidate_matches: list[dict[str, Any]]     # 达到阈值的候选及相似度
    match_analysis: dict[str, Any]              # 匹配证据说明

    # ── 输出 ──
    screening_result: dict[str, Any]    # 状态 + 候选 + 版本 + 说明
    screening_status: str               # NO_MATCH / POSSIBLE_MATCH / UNAVAILABLE

    # ── 过程日志（追加）──
    processing_logs: Annotated[list[str], append_list]
