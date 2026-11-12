'''
申请模型
- 要做的：ApplicationCreate（姓名/年龄/职业/联系电话/地址/账户类型/开户用途，
必填与长度校验）、ApplicationUpdate（仅草稿可改字段）、
ApplicationOut（含 application_id/status/created_at）；
不含 customer_id。

（M3 微任务 3）请求/响应模型。依据 DESIGN.md §7.2：customer_id 由 Token 映射，
因此请求体里绝不出现该字段；即使客户端伪造也会被 Pydantic 忽略。
账户类型沿用 M1 种子数据的教学编码「Ⅰ类账户 / Ⅱ类账户」。
'''
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# 教学用账户类型编码，与 seed.py 中 6 笔虚构申请保持一致。
ACCOUNT_TYPES = ("Ⅰ类账户", "Ⅱ类账户")


class ApplicationCreate(BaseModel):
    """
    创建申请草稿的请求体。

    字段覆盖客户自填的开户资料；服务端只信任 Token 解析出的 user_id，
    customer_id 不在本模型中，extra 一律忽略，防止前端伪造归属。
    """

    model_config = ConfigDict(extra="ignore")

    full_name: str = Field(min_length=2, max_length=50, description="客户姓名（虚构）")
    age: int = Field(ge=18, le=120, description="年龄，教学规则要求成年人")
    occupation: str = Field(min_length=1, max_length=50, description="职业")
    phone: str = Field(pattern=r"^1\d{10}$", description="11 位手机号（虚构）")
    address: str = Field(min_length=2, max_length=200, description="联系地址")
    account_type: Literal["Ⅰ类账户", "Ⅱ类账户"] = Field(description="账户类型编码")
    purpose: str = Field(min_length=2, max_length=500, description="开户用途")


class ApplicationUpdate(BaseModel):
    """
    编辑草稿的请求体，字段全部可选。

    仅 DRAFT 状态允许编辑（DESIGN.md §5.2）；服务端用 version 做乐观并发，
    不引入行锁，避免 M7 之前的复杂度。extra 忽略同样是为了防止伪造归属。
    """

    model_config = ConfigDict(extra="ignore")

    full_name: str | None = Field(default=None, min_length=2, max_length=50)
    age: int | None = Field(default=None, ge=18, le=120)
    occupation: str | None = Field(default=None, min_length=1, max_length=50)
    phone: str | None = Field(default=None, pattern=r"^1\d{10}$")
    address: str | None = Field(default=None, min_length=2, max_length=200)
    account_type: Literal["Ⅰ类账户", "Ⅱ类账户"] | None = None
    purpose: str | None = Field(default=None, min_length=2, max_length=500)


class ApplicationOut(BaseModel):
    """
    申请详情/列表的统一响应模型。

    submitted_at 有值表示已提交；status 用 DESIGN.md §5.1 的 7 个大写编码。
    full_name / phone_masked 来自客户档案的脱敏字段，不返回完整证件号。
    """

    model_config = ConfigDict(from_attributes=True)

    application_id: str
    customer_id: str
    status: str
    account_type: str
    purpose: str | None = None
    submitted_at: datetime | None = None
    version: int = 1
    created_at: datetime | None = None
    updated_at: datetime | None = None
    full_name: str | None = None
    phone_masked: str | None = None
    # V1.0.3：申请级表单快照，M4 画像分析直接读取这些结构化字段。
    age: int | None = None
    occupation: str | None = None
    address: str | None = None
    # V1.0.6（M9）：把 M8 已落库的结论字段暴露出来。
    # 列表页要「申请状态 / 账户状态分两列」，结果页要理由，都读这里，不必再查 Checkpointer。
    final_decision: str | None = None
    decision_reason: str | None = None
    account_status: str | None = None
    current_review_stage: str | None = None
