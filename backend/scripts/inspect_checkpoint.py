'''
检查点查看工具（M7 微任务 10，对应 M7-T11）

用途：答辩现场直接投屏「这条申请到底停在哪、在等谁审、恢复数据长什么样」。
用法（在 kyc_project 根目录）：
    python -m backend.scripts.inspect_checkpoint APP-xxxxx

它只读 SQLite Checkpointer 与 MySQL 事件表，不写任何东西，也不做恢复。
'''
import json
import sys

from sqlalchemy import func, select

import backend.models as m
from backend.workflow import graph as wf_graph
from backend.workflow import nodes as wf_nodes

# 打印时保留的状态字段：都是状态码、分数与 ID，没有姓名/证件号原文。
_STATE_KEYS = (
    "workflow_status", "current_step", "current_review_stage",
    "risk_score", "risk_level", "rule_version",
    "identity_status", "screening_status",
    "manual_review_decision", "compliance_review_decision",
    "final_decision", "account_status",
)


def collect_snapshot(application_id: str) -> dict:
    """
    汇总一条申请的执行快照，返回可直接打印/序列化的字典。

    - `next` 是「下一步要执行的节点」：非空且 `pending_interrupt` 有值 = 正在等审批；
    - `pending_interrupt` 的 id 就是审核任务的 task_id，报障时可直接对上任务表；
    - `event_count` 取 MySQL 事件表行数，用来判断「图跑过几轮」。
    """
    snapshot = wf_graph.get_workflow_state(application_id)
    pending = wf_graph.get_pending_interrupt(application_id)

    with wf_nodes.session_scope() as db:
        event_count = db.scalar(
            select(func.count()).select_from(m.KycWorkflowLog)
            .where(m.KycWorkflowLog.application_id == application_id)
        ) or 0

    values = snapshot.get("values") or {}
    return {
        "thread_id": snapshot["thread_id"],
        "next": list(snapshot["next"]),
        "is_waiting": snapshot["is_waiting"],
        "pending_interrupt": {
            "node": pending["node"],
            "interrupt_id": pending["interrupt_id"],
            "review_type": (pending["payload"] or {}).get("review_type"),
            "allowed_decisions": list((pending["payload"] or {}).get("allowed_decisions") or []),
            "risk_level": (pending["payload"] or {}).get("risk_level"),
            "risk_score": (pending["payload"] or {}).get("risk_score"),
            "factor_codes": list((pending["payload"] or {}).get("factor_codes") or []),
        } if pending else None,
        "state": {key: values.get(key) for key in _STATE_KEYS if values.get(key) is not None},
        "event_count": event_count,
    }


def main(argv: list[str] | None = None) -> int:
    """
    命令行入口：打印快照并返回进程退出码（0 正常、2 参数缺失）。

    参数只接受一个 application_id；不做模糊匹配，避免答辩时看错单子。
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("用法：python -m backend.scripts.inspect_checkpoint <application_id>")
        return 2

    snapshot = collect_snapshot(args[0])
    print(json.dumps(snapshot, ensure_ascii=False, indent=2))

    pending = snapshot["pending_interrupt"]
    if pending:
        print(f"\n等待审核：{pending['review_type']}（任务 {pending['interrupt_id']}）")
        print(f"允许的决定：{', '.join(pending['allowed_decisions'])}")
    elif snapshot["next"]:
        print(f"\n下一步节点：{', '.join(snapshot['next'])}")
    else:
        print("\n流程已结束（没有待执行节点）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
