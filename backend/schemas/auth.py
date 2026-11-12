'''
认证接口的请求 / 响应模型

V1.0.7 新增注册模型：只收用户名与两次密码，不接收 role / 任何真实身份信息。
`extra="ignore"` 显式声明「请求体里多塞的字段一律忽略」，配合
「角色由后端固定分配」共同守住硬约束 8（前端传值不可信）。
'''
from pydantic import BaseModel, ConfigDict, Field, model_validator


class LoginIn(BaseModel):
    """登录请求体：用户名与密码，长度做基础校验。"""
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class LoginOut(BaseModel):
    """登录响应数据：访问令牌、类型、服务端解析出的角色与用户 ID。"""
    access_token: str
    token_type: str = "bearer"
    role: str
    user_id: str


# 用户名只允许字母数字下划线：避免花式字符带来的展示/注入问题，
# 也不给「看起来像真实身份信息」的输入留入口（教学边界）。
_USERNAME_PATTERN = r"^[A-Za-z0-9_]+$"


class RegisterIn(BaseModel):
    """注册请求体：仅用户名 + 密码 + 确认密码；角色不来自请求体。"""
    model_config = ConfigDict(extra="ignore")

    username: str = Field(..., min_length=3, max_length=32, pattern=_USERNAME_PATTERN)
    password: str = Field(..., min_length=6, max_length=128)
    confirm_password: str = Field(..., min_length=6, max_length=128)

    @model_validator(mode="after")
    def check_passwords_match(self) -> "RegisterIn":
        """两次密码不一致在入参层直接 422，不进入业务层写库。"""
        if self.password != self.confirm_password:
            raise ValueError("两次输入的密码不一致")
        return self


class RegisterOut(BaseModel):
    """注册响应数据：不返回 Token、密码哈希或任何凭据。"""
    user_id: str
    username: str
    role: str = "CUSTOMER"
