'''
模拟账户接口
（M4 微任务 10 / 11，对应 M4-T06、T07；M8 微任务 3 补幂等键查询与真实延迟）

教学模拟：用进程内字典按 application_id 做幂等开户，不调用任何真实开户服务，
账户事实由 `services/account_service.py` 落 MySQL `kyc_account`。
审批通过 ≠ 开户成功：本模块只模拟接口返回，不代替 M7 的审批结论。

M8 新增两项能力（既有行为完全不变，M4 的 40 条测试原样通过作回归证据）：
1. `query_account`：按幂等键查询"这个申请到底开没开"——开户超时后必须先查再决定，
   否则「重试」会变成「重复开户」；
2. `latency_seconds`：制造真实慢响应，让上层的时间预算真正生效（不是靠 fail_mode 假装超时）。
'''
import time

from backend import config

PROVIDER = "mock-account-v1.0"
_ACCOUNTS: dict[str, str] = {}
# 外部「开户接口」被真实调用的次数。它不是业务数据，只用于演示与测试断言
# 「已有账户时不再打外部接口」——这是幂等设计最容易漏掉的一半。
_OPEN_CALLS = 0


def _mode(fail_mode: str | None) -> str:
    """解析故障模式：显式入参优先，否则读全局开关（每次调用重新读取）。"""
    return (fail_mode or getattr(config, "MOCK_FAIL_MODE", "NONE") or "NONE").upper()


def reset() -> None:
    """清空进程内账户表与调用计数；仅供教学演示与单测隔离使用，不影响任何业务库。"""
    global _OPEN_CALLS
    _ACCOUNTS.clear()
    _OPEN_CALLS = 0


def account_count() -> int:
    """返回当前已成功开户的申请数，供幂等测试与演示计数。"""
    return len(_ACCOUNTS)


def open_call_count() -> int:
    """返回外部开户接口被调用的次数（含失败与超时），用于验证"不重复开户"。"""
    return _OPEN_CALLS


def query_account(application_id: str, fail_mode: str | None = None,
                  latency_seconds: float = 0.0) -> dict:
    """
    按幂等键查询该申请在外部是否已有账户。

    返回三种状态（M8 开户决策表的判据）：
    - `FOUND`：外部确实有账户，返回脱敏引用，上层直接补记，**不得再开户**；
    - `NOT_FOUND`：外部明确没有，可以安全地发起一次开户；
    - `UNAVAILABLE`：查询本身不可用，结果未知，上层只能保持 `OPENING` 等对账。
    """
    if latency_seconds > 0:
        time.sleep(latency_seconds)

    mode = _mode(fail_mode)
    if mode in ("TIMEOUT", "UNAVAILABLE"):
        return {
            "status": "UNAVAILABLE",
            "provider": PROVIDER,
            "application_id": application_id,
            "account_ref_masked": None,
            "reason": "模拟账户查询不可用（教学注入），结果未知",
        }

    if application_id in _ACCOUNTS:
        return {
            "status": "FOUND",
            "provider": PROVIDER,
            "application_id": application_id,
            "account_ref_masked": _ACCOUNTS[application_id],
            "reason": "外部已存在该申请的账户（幂等键命中）",
        }

    return {
        "status": "NOT_FOUND",
        "provider": PROVIDER,
        "application_id": application_id,
        "account_ref_masked": None,
        "reason": "外部没有该申请的账户，可以安全发起开户",
    }


def open_account(application_id: str, fail_mode: str | None = None,
                 latency_seconds: float = 0.0) -> dict:
    """
    按 application_id 幂等模拟开户，返回状态与脱敏账户引用。

    同一 application_id 重复调用返回同一引用且 `idempotent_hit=True`；
    TIMEOUT / OPEN_FAIL 注入时不写入成功账户，避免后续重试产生第二个账户。
    `latency_seconds` 用于制造真实慢响应（M8），让上层超时控制有可测路径。
    """
    global _OPEN_CALLS
    _OPEN_CALLS += 1

    if latency_seconds > 0:
        time.sleep(latency_seconds)

    mode = _mode(fail_mode)

    if mode == "TIMEOUT":
        return {
            "status": "UNAVAILABLE",
            "provider": PROVIDER,
            "application_id": application_id,
            "account_ref_masked": None,
            "idempotent_hit": False,
            "reason": "模拟开户接口超时（教学注入），需人工对账",
        }

    if mode == "OPEN_FAIL":
        return {
            "status": "OPEN_FAILED",
            "provider": PROVIDER,
            "application_id": application_id,
            "account_ref_masked": None,
            "idempotent_hit": False,
            "reason": "模拟开户失败（教学注入）",
        }

    if application_id in _ACCOUNTS:
        # 幂等命中：不生成新账户、不重复产生任何副作用。
        return {
            "status": "OPENED",
            "provider": PROVIDER,
            "application_id": application_id,
            "account_ref_masked": _ACCOUNTS[application_id],
            "idempotent_hit": True,
            "reason": "该申请已有账户，返回既有结果",
        }

    # 用确定性递增序号生成脱敏引用，避免随机碰撞干扰测试。
    masked_ref = f"****{len(_ACCOUNTS) + 1:04d}"
    _ACCOUNTS[application_id] = masked_ref
    return {
        "status": "OPENED",
        "provider": PROVIDER,
        "application_id": application_id,
        "account_ref_masked": masked_ref,
        "idempotent_hit": False,
        "reason": "模拟开户成功（教学数据）",
    }
