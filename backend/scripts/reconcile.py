'''
双存储对账命令行（M8 微任务 10，对应 PLAN_M8.md §三）

用途：把 MySQL 业务事实与 SQLite 检查点对一遍，列出不一致；
默认**只读**，加 `--fix` 才写数据，且每次修复都会写审计。

用法（在 kyc_project 根目录执行）：
    python -m backend.scripts.reconcile                       # dry-run，只打印清单
    python -m backend.scripts.reconcile --code WORKFLOW_STALLED
    python -m backend.scripts.reconcile --fix WORKFLOW_STALLED --app APP-xxx --operator USER-ADMIN

边界：
- 默认 dry-run 是刻意的：对账的第一价值是"看见"，不是"自动修好"；
- `--operator` 只供运维/演示机使用——本地脚本没有 HTTP Token，
  与 M2「reviewer_id 必须由 Token 解析」不冲突（那条规则约束对外接口）。
'''
import argparse
import json
from typing import Any

from backend.services import reconcile


def _session():
    """
    打开业务库会话。

    复用工作流层的 `session_scope`：它背后只有一个注入点 `nodes.SESSION_FACTORY`，
    测试替换一次即可让 CLI 也跑在内存库上，不必再加第二个会话入口。
    """
    from backend.workflow import nodes  # noqa: PLC0415 —— 惰性导入打破循环依赖

    return nodes.session_scope()


def _print_report(report: dict[str, Any]) -> None:
    """按人可读的表格打印问题清单；没有问题时也明确说"未发现"，不留空白。"""
    issues = report["issues"]
    print(f"扫描对象：{report['scanned']} 条，发现不一致：{len(issues)} 条")
    if not issues:
        print("未发现不一致（MySQL 业务事实与检查点一致）")
        return
    print(f"{'问题类型':<28}{'申请号':<40}{'建议动作':<16}说明")
    for item in issues:
        action = item["suggested_action"] or "人工处理"
        print(f"{item['code']:<28}{item['application_id']:<40}{action:<16}{item['detail']}")


def main(argv: list[str] | None = None) -> dict[str, Any]:
    """
    入口：解析参数 → 扫描 →（可选）逐条修复，返回统计字典便于脚本断言。

    返回 `{"issues": n, "fixed": m, "failed": k}`：
    - `issues` 是本次扫描发现的问题数（不是修复数）；
    - `fixed` / `failed` 只在带 `--fix` 时可能非零。
    """
    parser = argparse.ArgumentParser(description="KYC 双存储对账（默认只读）")
    parser.add_argument("--code", help="只看某类问题，例如 WORKFLOW_STALLED")
    parser.add_argument("--app", help="只处理某个申请号")
    parser.add_argument("--fix", help="修复动作：RERUN_WORKFLOW / RELEASE_LOCK / SYNC_ACCOUNT")
    parser.add_argument("--operator", default="USER-ADMIN", help="审计里记录的操作人（本地脚本）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出，便于自动化比对")
    args = parser.parse_args(argv)

    summary = {"issues": 0, "fixed": 0, "failed": 0}

    with _session() as db:
        report = reconcile.scan(db)
        issues = report["issues"]
        if args.code:
            issues = [item for item in issues if item["code"] == args.code]
        if args.app:
            issues = [item for item in issues if item["application_id"] == args.app]
        report = {"scanned": report["scanned"], "issues": issues}

        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            _print_report(report)
        summary["issues"] = len(issues)

        if args.fix:
            if not args.app:
                parser.error("--fix 必须同时指定 --app，避免一次修一片")
            target = next((item for item in issues if item["application_id"] == args.app), None)
            if target is None:
                parser.error(f"申请 {args.app} 当前没有可修复的问题")
            try:
                result = reconcile.fix(db, target["code"], args.app, args.fix, args.operator)
                print(f"已修复：{result['code']} / {result['action']} / {result['detail']}")
                summary["fixed"] = 1
            except ValueError as exc:
                print(f"修复被拒绝：{exc}")
                summary["failed"] = 1

    return summary


if __name__ == "__main__":
    main()
