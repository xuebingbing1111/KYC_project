'''
审批接口的数据模型（M7 微任务 9，对应 M7-T06）

设计取舍：这里只做**类型**校验，不做枚举与长度校验。
理由：决定枚举来自「本次中断的 allowed_decisions」（合规阶段没有 ESCALATE），
这个信息只有 Service 读得到；如果 Schema 也写一份枚举，两处规则会漂移，
而且超长意见会先在 Schema 变成 422、再由 Service 变成 400，错误码不统一。
所以枚举与长度全部交给 `review_service`，统一返回 400。
'''
from pydantic import BaseModel


class ReviewSubmitRequest(BaseModel):
    """审批提交请求：只放决定与意见，操作人身份一律来自 Token。"""

    decision: str
    opinion: str | None = None
