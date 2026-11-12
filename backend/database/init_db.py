'''
数据库初始化：按 DATABASE_URL 建立 14 张业务表，并幂等补齐历史表缺失的列。

业务库是 MySQL（客户与业务事实的唯一来源）；
SQLite Checkpointer 不在这里创建，它由 workflow/checkpointer.py 单独管理。
create_all 只建新表，不会给已存在的表加列；V1.0.3 新增的 6 列由 ensure_columns 补上。

教学项目用轻量补列脚本代替完整迁移框架；重复执行安全（先 inspect 再 ALTER）。
运行：cd kyc_project && python -m backend.database.init_db
'''
from sqlalchemy import inspect, text

from backend.database.connection import Base, get_engine
import backend.models  # noqa: F401  确保 14 张表全部注册

# V1.0.3 / V1.0.4 新增列的 DDL 类型：VARCHAR / INTEGER / TEXT / DATETIME 在 MySQL 8.x 与 SQLite 都可用。
# 表在 M1 已建过，真实 MySQL 上必须靠这份清单升级，不能只依赖 create_all。
_LEGACY_COLUMNS = {
    "kyc_application": [
        ("applicant_name", "VARCHAR(255)"),
        ("age", "INTEGER"),
        ("occupation", "VARCHAR(100)"),
        ("phone_masked", "VARCHAR(32)"),
        ("address", "TEXT"),
        # V1.0.4：人工审批阶段 + 申请级租约锁（M7）。
        ("current_review_stage", "VARCHAR(32)"),
        ("review_lock_owner", "VARCHAR(64)"),
        ("review_lock_expires_at", "DATETIME"),
        # V1.0.5：结论落库（M8）。M5~M7 把结论只写进图状态，
        # 业务库无法自证「通过了没有、开户了没有」，双存储对账就失去判据。
        ("final_decision", "VARCHAR(32)"),
        ("decision_reason", "VARCHAR(500)"),
        ("account_status", "VARCHAR(32)"),
    ],
    "kyc_document": [
        ("file_size", "INTEGER"),
    ],
    "kyc_review_task": [
        # V1.0.4：任务收尾信息（M7），供审批列表与对账使用。
        ("decision", "VARCHAR(32)"),
        ("completed_at", "DATETIME"),
        ("resume_request_id", "VARCHAR(64)"),
    ],
    "kyc_account": [
        # V1.0.5：失败原因与最后更新时间（M8）。
        # updated_at 是 OPENING 悬空判定的依据：只看 created_at 会把
        # 「刚重发过、但这条记录创建很早」的行误报成超时。
        ("failure_reason", "VARCHAR(255)"),
        ("updated_at", "DATETIME"),
    ],
}


def ensure_columns(engine) -> int:
    """
    检查并补齐历史表缺失的列，返回新增列数量。

    先按表名与列名做 inspect，只 ALTER 真正缺失的列，因此可重复执行；
    反引号标识符在 MySQL 与 SQLite 均被接受，避免方言分支。
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    pending = []
    for table, columns in _LEGACY_COLUMNS.items():
        if table not in existing_tables:
            # 新库里 create_all 已建好完整表，不需要补列。
            continue
        present = {c["name"] for c in inspector.get_columns(table)}
        for name, ddl_type in columns:
            if name not in present:
                pending.append((table, name, ddl_type))

    if pending:
        with engine.begin() as conn:
            for table, name, ddl_type in pending:
                conn.execute(text(f"ALTER TABLE `{table}` ADD COLUMN `{name}` {ddl_type}"))
    return len(pending)


def init_db():
    """按 DATABASE_URL 建立 14 张表并补齐历史列；create_all 与补列都幂等。"""
    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    added = ensure_columns(engine)
    print(f"created/verified {len(Base.metadata.tables)} tables; legacy columns added: {added}")


if __name__ == "__main__":
    init_db()
