'''
services/workflow_service.py
工作流启动服务（M9）：把「业务事件 → 启动图执行」的接线集中到一处。

为什么单独抽一个服务而不是在 API 里直接 `graph.run_workflow`：
1. **只有一个入口才谈得上幂等**：提交与补件两个触发点走同一段逻辑，
   以后新增触发点也不会各自发明一套「要不要启动」的判断；
2. **异常不能外泄**：图执行失败（数据库持续故障、外部服务异常）
   属于「申请卡住、等对账」而不是「用户操作失败」，必须在这里拦住，
   否则前端会看到 500，用户会以为提交没成功而重复提交；
3. 启动结果要能被接口返回（`workflow_start.status`），
   前端才能提示「已提交但工作流未启动，将进入对账」。

与 DESIGN §7.2 的关系：契约里「不开放 workflows/start 接口」的裁决不变 ——
本服务只被 `submit` / `materials` 两类业务动作内部调用，不对外暴露路由。
'''
from typing import Any

from backend import config
from backend.utils.logger import get_logger

log = get_logger(__name__)

# 启动结果的三种状态，前端按此提示，不猜测。
STARTED = "STARTED"     # 已执行（可能跑完，也可能停在人工审核）
SKIPPED = "SKIPPED"     # 本次不需要启动（重复提交 / 状态不允许）
FAILED = "FAILED"       # 启动了但执行失败，申请留给对账


def start(application_id: str) -> dict[str, Any]:
    """
    启动（或重跑）某申请的工作流，返回启动结果摘要。

    参数：
        application_id：申请编号，同时用作 LangGraph 的 `thread_id`。

    返回：
        `{"status": STARTED|FAILED, "workflow_status": ..., "reason": ...}`。
        成功时 `workflow_status` 取图跑完后的状态（`COMPLETED` / `WAITING_REVIEW` 等），
        失败时给 `reason`，**不抛异常**。

    为什么不在这里判断「状态是否允许启动」：那是 `validate_application` 的职责，
    图自己会以 FAILED 结束并写事件。服务层再判一次就会出现两套判定、两个真相。
    """
    from backend.workflow import graph  # 惰性导入：避免 api ↔ workflow 的循环引用

    try:
        graph.run_workflow(application_id)
    except Exception as exc:  # noqa: BLE001 —— 启动失败必须在这里止住，交给对账
        log.warning("工作流启动失败，申请留在当前状态等待对账 app=%s err=%s: %s",
                    application_id, type(exc).__name__, exc)
        return {"status": FAILED,
                "workflow_status": None,
                "reason": f"{type(exc).__name__}: {exc}"}

    return {"status": STARTED,
            "workflow_status": _settled_status(application_id),
            "reason": None}


def _settled_status(application_id: str) -> str | None:
    """
    读图跑完后的状态，用于响应里告诉前端「跑完了还是停在人工」。

    读失败只返回 None：状态摘要属于**展示信息**，不能因为它读不到
    就把一次成功的执行报成失败（可观测性不该反向影响业务结果）。
    """
    from backend.workflow import graph  # noqa: PLC0415 —— 同上，惰性导入

    try:
        snapshot = graph.get_workflow_state(application_id)
    except Exception as exc:  # noqa: BLE001 —— 只影响摘要，不影响结果
        log.warning("读取工作流快照失败 app=%s err=%s", application_id, type(exc).__name__)
        return None
    values = snapshot.get("values") or {}
    if snapshot.get("is_waiting"):
        return "WAITING_REVIEW"
    return values.get("workflow_status")


def start_after(application_id: str, when: bool, reason: str,
                background_tasks=None) -> dict[str, Any]:
    """
    按「是否该启动」决定启动或跳过，供 API 层调用。

    参数：
        application_id：申请编号。
        when：本次业务动作是否真的发生了状态迁移（提交真的从 DRAFT 走、补件后真的齐全）；
              只有 True 才启动，这是**幂等的唯一判据**——不看客户端传参。
        reason：跳过时给前端的说明。
        background_tasks：FastAPI 的 BackgroundTasks；为 None 或配置为 sync 时同步执行。

    返回：
        同 `start()`，另外多一个 `SKIPPED` 分支。
    """
    if not when:
        return {"status": SKIPPED, "workflow_status": None, "reason": reason}

    mode = (getattr(config, "WORKFLOW_START_MODE", "background") or "background").lower()
    if mode == "sync" or background_tasks is None:
        # 同步：测试与 CLI 用这条路径，执行完再返回，便于断言结果。
        return start(application_id)

    # 异步：把执行交给响应之后的后台任务，避免用户等 1~3 秒的图执行。
    background_tasks.add_task(start, application_id)
    return {"status": STARTED, "workflow_status": "SCHEDULED",
            "reason": "已在后台启动工作流，进度见申请进度页"}
