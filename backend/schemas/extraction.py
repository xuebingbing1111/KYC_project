'''
资料结构化提取的 Schema（M4 微任务 14，对应 M4-T08）。

DESIGN.md §9.1 要求：模型输出必须经 Python 端 Schema 与业务校验，
字段缺失或格式错误一律降级，不允许把模型原文直接当业务事实使用。
本模块只描述「提取结果长什么样」，不调用模型、不落库。
'''
from pydantic import BaseModel, ConfigDict, Field


class ExtractedIdentity(BaseModel):
    """
    从虚构证件材料中抽取的身份字段。

    name / id_number_masked 为必需字段；证件号只允许脱敏值，
    有效期与签发机关可选，缺失不阻断后续人工核验但会体现在结果里。
    """

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=2, max_length=50, description="证件姓名（虚构）")
    id_number_masked: str = Field(min_length=4, max_length=32,
                                  description="脱敏证件号，禁止完整号码")
    doc_expiry: str | None = Field(default=None, description="证件有效期，ISO 日期字符串")
    issuer: str | None = Field(default=None, description="签发机关（虚构）")
