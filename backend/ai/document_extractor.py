'''
文档提取器
（M4 微任务 14 / 15，对应 M4-T08、T09；KYC-008）

职责：把虚构证件文本交给模型做结构化提取，输出经 Pydantic Schema 校验。
边界（DESIGN.md §9.1）：模型只做提取/分析，绝不计算风险分数、判定名单命中
或决定开户结论；调用或校验失败一律返回 AI_ANALYSIS_DEGRADED，
**不重试成成功、不伪造字段**，由 M5 决定降级到人工核验。
'''
from backend import config
from backend.ai import model_client
from backend.schemas.extraction import ExtractedIdentity
from backend.utils.logger import mask_sensitive

DEGRADED = "AI_ANALYSIS_DEGRADED"
SYSTEM_PROMPT = (
    "你是教学项目中的资料提取助手。请从用户提供的虚构证件文本中提取 "
    "name（姓名）、id_number_masked（脱敏证件号）、doc_expiry（有效期）、"
    "issuer（签发机关），只返回 JSON 对象，不要输出解释文字。"
)


def _degraded(reason: str) -> dict:
    """构造统一的降级结果；fields 恒为空，绝不夹带可能被误读为成功的值。"""
    return {"status": DEGRADED, "fields": {}, "error": reason}


def extract_identity(raw_text: str, client=None) -> dict:
    """
    从证件文本提取身份字段，返回成功结构或降级结果。

    client 是可注入的「invoke_json 风格」可调用对象（接收 messages、返回 dict），
    便于单测用 fake 替换，不连真实 DeepSeek；默认走统一的 model_client.invoke_json。
    错误信息经 M2 的 mask_sensitive 脱敏后再返回，避免日志泄露密钥或证件号。
    """
    # 故障开关优先：AI_FAIL 时根本不调用模型，直接降级（M4-T07）。
    if (getattr(config, "MOCK_FAIL_MODE", "NONE") or "NONE").upper() == "AI_FAIL":
        return _degraded("教学模拟：模型服务故障注入开关已打开，未调用模型")

    invoke = client or model_client.invoke_json
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": raw_text},
    ]

    try:
        raw = invoke(messages)
        # Schema 校验放在 Python 端：模型输出不可信，非对象/缺字段都会抛错。
        parsed = ExtractedIdentity.model_validate(raw)
    except Exception as exc:
        # 捕获所有调用与校验异常；绝不把异常包装成「成功」或补造字段。
        return _degraded(mask_sensitive(str(exc)))

    return {"status": "OK", "fields": parsed.model_dump(), "error": None}
