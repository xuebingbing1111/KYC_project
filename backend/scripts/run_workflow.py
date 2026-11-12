'''
工作流命令行工具（M5 微任务 10，对应 M5-T11）

用途：在没有前端的情况下验证父图、检查点与条件路由确实可跑。

用法（在 kyc_project 根目录执行）：
    python -m backend.scripts.run_workflow <application_id>            # 启动/重跑
    python -m backend.scripts.run_workflow <application_id> --status   # 只看快照
    python -m backend.scripts.run_workflow <application_id> --checkpoint ./demo_cp.db

边界说明：
- 业务事实仍写 MySQL（DATABASE_URL），检查点仍写 SQLite（CHECKPOINT_DB）；
  `--checkpoint` 只临时改检查点路径，便于演示隔离，不改变业务库。
- thread_id 恒等于 application_id，与 HTTP 入口将来使用的约定完全一致。
'''
import argparse
import json
import sys
from typing import Any

from backend import config
from backend.workflow import checkpointer, graph


def _print(payload: dict[str, Any]) -> None:
    """统一按可读 JSON 输出；中文不转义，时间/枚举按原样打印。"""
    print(json.dumps(payload, ensure_ascii=False, default=str, indent=2))


def _summary(values: dict[str, Any]) -> dict[str, Any]:
    """
    从图状态里挑出演示与排障需要的字段。

    只输出结论类信息（状态、分数、决定、账户），不打印姓名、证件号等原文，
    保证终端日志与截图可以安全地放进报告。
    """
    return {
        "application_id": values.get("application_id"),
        "workflow_status": values.get("workflow_status"),
        "current_step": values.get("current_step"),
        "document_complete": values.get("document_complete"),
        "missing_documents": values.get("missing_documents"),
        "identity_status": values.get("identity_status"),
        "screening_status": values.get("screening_status"),
        "risk": {
            "score": values.get("risk_score"),
            "level": values.get("risk_level"),
            "rule_version": values.get("rule_version"),
            "factor_codes": [item.get("code") for item in values.get("risk_factors") or []],
        },
        "final_decision": values.get("final_decision"),
        "account_status": values.get("account_status"),
        "decision_reason": values.get("decision_reason"),
        "error_messages": values.get("error_messages") or [],
    }


def main(argv: list[str] | None = None) -> int:
    """
    解析参数并执行；返回进程退出码（0 成功，1 执行异常）。

    `--status` 走只读路径（读 Checkpointer），不触发任何节点、不写业务表。
    """
    parser = argparse.ArgumentParser(description="KYC 工作流命令行（教学模拟）")
    parser.add_argument("application_id", help="申请 ID，同时作为 thread_id")
    parser.add_argument("--status", action="store_true", help="只读查看检查点快照，不执行图")
    parser.add_argument("--checkpoint", help="临时覆盖 CHECKPOINT_DB 路径（演示隔离用）")
    args = parser.parse_args(argv)

    if args.checkpoint:
        # 覆盖路径后必须重置已编译图与旧连接，否则仍会写到原检查点文件。
        config.CHECKPOINT_DB = args.checkpoint
        checkpointer.reset_checkpointer()
        graph.reset_graph()

    try:
        if args.status:
            snapshot = graph.get_workflow_state(args.application_id)
            _print({
                "thread_id": snapshot["thread_id"],
                "next": list(snapshot["next"]),
                "is_waiting": snapshot["is_waiting"],
                **_summary(snapshot["values"]),
            })
            return 0

        result = graph.run_workflow(args.application_id)
        _print({
            "thread_id": args.application_id,
            "checkpoint_db": config.CHECKPOINT_DB,
            **_summary(result),
            "processing_logs": result.get("processing_logs") or [],
        })
        return 0
    except Exception as exc:  # noqa: BLE001 —— CLI 要把异常翻译成可读信息与退出码
        print(f"工作流执行失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
