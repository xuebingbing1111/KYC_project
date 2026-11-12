'''
身份子图 State（M6 微任务 3，对应 06 详设 §5.1 的六节点）

字段分三类：
1. 输入：`application_id`、`extracted_information`（父图传下来的提取字段）；
2. 中间：`normalized_identity` / `field_validation` / `expiration_status` /
   `consistency_result` / `provider_result` —— **只存在于子图内部**，不写回父图，
   避免父状态与 checkpoint 快照被中间字段撑大（PLAN_M6 边界 6）；
3. 输出：`identity_result` / `identity_status`，父图只消费这两个。

`processing_logs` 用追加 reducer：六个节点各自记一句，便于出问题看是哪一步断的。
'''
from typing import Annotated, Any, TypedDict

from backend.workflow.reducers import append_list


class IdentitySubState(TypedDict, total=False):
    """身份子图状态；`total=False` 因为入口只保证传 `extracted_information`。"""

    # ── 输入 ──
    application_id: str                 # 父图线程标识（事件与排障用）
    extracted_information: dict[str, Any]   # 表单快照：姓名 / 证件姓名 / 掩码证件号 / 是否过期

    # ── 中间结果（子图私有）──
    normalized_identity: dict[str, Any]     # 规范化后的主体信息
    field_validation: dict[str, Any]        # 必需字段校验
    expiration_status: dict[str, Any]       # 证件有效期判断
    consistency_result: dict[str, Any]      # 申请信息与证件信息一致性
    provider_result: dict[str, Any]         # 模拟身份服务的原始结论

    # ── 输出 ──
    identity_result: dict[str, Any]         # 结论 + 脱敏证据（父图落库/路由用）
    identity_status: str                    # PASS / FAIL / REVIEW / UNAVAILABLE

    # ── 过程日志（追加）──
    processing_logs: Annotated[list[str], append_list]
