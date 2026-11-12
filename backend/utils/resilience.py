'''
外部调用守门人（M8 微任务 2，对应 PLAN_M8.md §二.1 的「调用级」重试）

职责：给「外部服务调用」加**时间预算**与**有限次数重试**，并且只做这两件事。
边界（07 详设 §10 / DESIGN §8.7）：
- 超时或重试耗尽后抛 `ExternalCallTimeout` / `ExternalCallError`，由**调用方**决定降级方向；
  本模块绝不自己把失败翻译成 PASS / NO_MATCH / OPENED；
- `retries` 只允许对**幂等**调用开启（读名单、查身份、查账户状态）；
  开户、写库这类写操作必须由调用方先实现幂等，再考虑重试（顺序不能反）。

为什么不是「全项目统一重试」：节点级重试交给 LangGraph 的 `RetryPolicy`（见 `graph.DB_RETRY`），
两者的 `retry_on` 集合互斥——这里只认外部调用异常，那边只认数据库连接类瞬时错误，
从机制上避免「2×2=4 次调用」的放大。
'''
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from typing import Any, Callable

from sqlalchemy.exc import DBAPIError, IntegrityError, InterfaceError, OperationalError

from backend import config

# 重试退避：0.2s → 0.4s → 0.8s …，封顶 2s。
# 教学项目的外部服务都是本地 mock，退避只为演示"指数退避"这一行为，不追求真实网络参数。
RETRY_BASE_INTERVAL_SECONDS = 0.2
RETRY_MAX_INTERVAL_SECONDS = 2.0


class ExternalCallError(Exception):
    """外部调用失败的基类；message 里带 label，便于在事件与日志里定位是哪个服务。"""

    def __init__(self, message: str, cause: Exception | None = None):
        """保存失败原因；`cause` 保留原始异常，便于排障时看到根因。"""
        super().__init__(message)
        self.cause = cause


class ExternalCallTimeout(ExternalCallError):
    """调用超过时间预算。

    注意语义：它只代表「我们不再等待」，**不代表对方没有执行**。
    所以开户超时只能记 `OPENING`（结果未知），绝不能当成失败去重复开户。
    """


def _resolve_timeout(timeout: float | None) -> float:
    """解析时间预算：显式入参优先，否则读配置；下限 1ms，避免 0 导致必然超时。"""
    if timeout is None:
        timeout = getattr(config, "EXTERNAL_CALL_TIMEOUT_SECONDS", 3.0)
    return max(0.001, float(timeout))


def call_with_timeout(fn: Callable[[], Any], *, timeout: float | None = None,
                      label: str = "external", retries: int = 0) -> Any:
    """
    在时间预算内执行 `fn`，失败按 `retries` 做有限次数重试。

    参数：
    - `fn`：无参可调用对象（调用方用闭包把实参绑好，避免本模块猜参数）；
    - `timeout`：单次调用的时间预算（秒），缺省读 `EXTERNAL_CALL_TIMEOUT_SECONDS`；
    - `label`：服务标识，只用于异常消息与日志，不参与任何业务判断；
    - `retries`：**额外**尝试次数（总尝试 = retries + 1）；仅幂等调用可开启。

    返回：`fn` 的返回值。失败：抛 `ExternalCallTimeout` 或 `ExternalCallError`。

    实现说明（必须知道的限制）：Python 无法中断正在运行的线程，超时后线程会被
    `shutdown(wait=False)` 放走并**自然结束**。所以这里的超时是"不再等待"，不是"取消执行"。
    这也是为什么开户超时只能记「结果未知」而不能重试——对方可能真的开了户。
    """
    attempts = max(1, int(retries) + 1)
    budget = _resolve_timeout(timeout)
    last_error: ExternalCallError | None = None

    for index in range(attempts):
        # 每次尝试都新建单线程池：不复用可以保证「被遗弃的慢调用」不会污染下一次尝试。
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(fn)
            return future.result(timeout=budget)
        except FuturesTimeout:
            last_error = ExternalCallTimeout(
                f"{label} 调用超时（>{budget:.2f}s，第 {index + 1}/{attempts} 次尝试）")
        except ExternalCallError:
            # 已经是本模块的异常，直接向上抛，避免被二次包装成看不清根因的消息。
            raise
        except Exception as exc:  # noqa: BLE001 —— 外部服务的异常类型不可控，统一包装
            last_error = ExternalCallError(
                f"{label} 调用失败：{type(exc).__name__}（第 {index + 1}/{attempts} 次尝试）",
                cause=exc)
        finally:
            executor.shutdown(wait=False)

        if index + 1 < attempts:
            time.sleep(min(RETRY_MAX_INTERVAL_SECONDS,
                           RETRY_BASE_INTERVAL_SECONDS * (2 ** index)))

    # 循环里必然至少赋过一次值；这里兜底只为满足类型检查，不改变行为。
    raise last_error or ExternalCallError(f"{label} 调用失败")


def retry_on_db_error(exc: Exception) -> bool:
    """
    LangGraph `RetryPolicy` 的 `retry_on` 判定：只认**数据库连接类瞬时错误**。

    为什么必须自己写（M8 探针事实 1）：`default_retry_on` 只重试网络类异常，
    不认 SQLAlchemy 的 `OperationalError`；不写这个函数，节点级重试等于摆设。

    为什么排除 `IntegrityError`：它是 `DBAPIError` 的子类，但语义是"违反唯一约束"，
    属于**业务结果**（例如并发插入同一 application_id），重试不会变好，只会掩盖幂等设计。
    """
    if isinstance(exc, IntegrityError):
        return False
    if isinstance(exc, (OperationalError, InterfaceError)):
        return True
    if isinstance(exc, DBAPIError):
        # 连接失效类错误（连接被服务端断开）重试整个节点是安全的，其余不重试。
        return bool(getattr(exc, "connection_invalidated", False))
    return False
