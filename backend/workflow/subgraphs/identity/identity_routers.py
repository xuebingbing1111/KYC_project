'''
身份子图结论路由（M6 微任务 3，对应 06 详设 §5.1 的状态枚举）

`decide_identity_status` 是纯函数，只做一件事：把「服务结论 + 本地三步规则」
合成为最终状态，且**只允许向保守方向修正**。

为什么单独成模块：状态判定是这张子图里唯一带策略性的地方，独立出来可以逐条单测
（服务不可用 / 字段缺失 / 过期 / 不一致 / 全部通过），也避免节点文件里混进策略。
'''
from typing import Any


def decide_identity_status(provider_status: str | None,
                           field_validation: dict[str, Any] | None = None,
                           expiration_status: dict[str, Any] | None = None,
                           consistency_result: dict[str, Any] | None = None) -> str:
    """
    合成身份核验最终状态。

    规则（严格按「不默认放行」原则）：
    1. 服务没给结论 → REVIEW（缺结论不能当通过）；
    2. 服务给 FAIL / UNAVAILABLE / REVIEW → 原样返回（不可用绝不映射成 PASS）；
    3. 服务给 PASS → 再看本地三步：字段不全 → REVIEW；证件过期 → FAIL；
       姓名不一致 → REVIEW；全部正常才 PASS；
    4. 任何未知取值 → REVIEW（脏值走人工，不抛异常也不放行）。
    """
    if not provider_status:
        return "REVIEW"
    if provider_status in ("FAIL", "UNAVAILABLE", "REVIEW"):
        return provider_status
    if provider_status != "PASS":
        return "REVIEW"

    validation = field_validation or {}
    expiration = expiration_status or {}
    consistency = consistency_result or {}

    if validation.get("complete") is not True:
        return "REVIEW"
    if expiration.get("expired") is True:
        return "FAIL"
    if consistency.get("name_consistent") is not True:
        return "REVIEW"
    return "PASS"
