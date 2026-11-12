'''
模拟身份接口
（M4 微任务 6 / 11 / 12，对应 M4-T04、T07、T11）

教学模拟：不调用任何真实身份核验服务，全部按虚构输入确定性返回结果。
状态按 DESIGN.md §5.1：PASS / FAIL / REVIEW / UNAVAILABLE。
KYC-005：服务超时或不可用时一律 UNAVAILABLE + 强制人工，绝不默认 PASS。
'''
import time

from backend import config

PROVIDER = "mock-identity-v1.0"
_REQUIRED_FIELDS = ("name", "doc_name", "id_number_masked")


def _mode(fail_mode: str | None) -> str:
    """
    解析故障模式：显式入参优先，否则读全局开关。

    每次调用都重新读取 config，保证 monkeypatch 注入的场景不会串味（M4-T07）。
    """
    return (fail_mode or getattr(config, "MOCK_FAIL_MODE", "NONE") or "NONE").upper()


def verify_identity(subject: dict, fail_mode: str | None = None,
                    latency_seconds: float = 0.0) -> dict:
    """
    按虚构主体信息返回身份核验结果。

    subject 含 name / doc_name / id_number_masked / doc_expired；
    返回 status、provider、reason、force_manual 与脱敏 evidence。
    优先级：服务不可用 > 字段缺失 > 证件过期 > 姓名不一致 > 通过，
    保证任何异常都走人工而不是被当成成功。

    `latency_seconds`（M8 新增，默认 0）用于制造**真实**的慢响应：
    调用方（身份子图节点）会把时间预算设得比它小，从而走真正的超时控制路径，
    而不是靠 `fail_mode=TIMEOUT` 假装超时——后者测不到"我们等了多久"。
    """
    if latency_seconds > 0:
        time.sleep(latency_seconds)

    mode = _mode(fail_mode)
    if mode in ("TIMEOUT", "UNAVAILABLE"):
        reason = ("模拟身份服务超时（教学注入）" if mode == "TIMEOUT"
                  else "模拟身份服务不可用（教学注入）")
        return {
            "status": "UNAVAILABLE",
            "provider": PROVIDER,
            "reason": reason,
            "force_manual": True,
            "evidence": {"fail_mode": mode},
        }

    fields_complete = all(subject.get(key) for key in _REQUIRED_FIELDS)
    doc_expired = bool(subject.get("doc_expired"))
    name_mismatch = (fields_complete and
                     str(subject.get("name")) != str(subject.get("doc_name")))

    # evidence 只放布尔判断与脱敏字段，不回显完整证件号。
    evidence = {
        "fields_complete": fields_complete,
        "doc_expired": doc_expired,
        "name_consistent": fields_complete and not name_mismatch,
        "id_number_masked": subject.get("id_number_masked"),
    }

    if not fields_complete:
        status, reason = "REVIEW", "身份资料字段不完整，需人工核验"
    elif doc_expired:
        status, reason = "FAIL", "证件已过期"
    elif name_mismatch:
        status, reason = "REVIEW", "申请姓名与证件姓名不一致，需人工复核"
    else:
        status, reason = "PASS", "身份信息一致且证件有效"

    return {
        "status": status,
        "provider": PROVIDER,
        "reason": reason,
        # PASS 之外的所有结果都必须经人工确认，不允许自动放行。
        "force_manual": status != "PASS",
        "evidence": evidence,
    }
