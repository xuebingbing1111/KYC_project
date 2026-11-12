'''
检查点工具（M5 微任务 2，对应 M5-T02、DESIGN.md §6.3）

职责**只有一件**：给 LangGraph 提供 SQLite Checkpointer，按
`thread_id = application_id` 保存「图执行到哪、下一步是谁、待恢复的 interrupt」
这类**执行快照**。

双存储边界（不可混淆）：
- 本模块写的是 `CHECKPOINT_DB` 指向的 SQLite 文件，**绝不写 MySQL**；
- 客户、申请、资料、风险分数、审核结论、账户等业务事实只写 MySQL（DATABASE_URL），
  由业务服务与工作流节点通过 `backend/database/connection.py` 访问；
- 两者不共享事务：图写检查点成功不代表业务表已提交，M8 负责对账。

为什么用 sqlite3 连接 + 单例：
- `SqliteSaver.from_conn_string()` 是上下文管理器，出了 with 就关闭连接，
  不适合长期存活的 FastAPI 进程与多次 CLI 调用；
- 因此自己持有连接，`check_same_thread=False` 允许 uvicorn 线程池访问；
- 按「数据库绝对路径」缓存，同一路径复用同一 saver，不同路径互不影响
  （测试用 tmp_path，天然隔离，不会污染项目根目录的检查点文件）。
'''
import os
import sqlite3

from langgraph.checkpoint.sqlite import SqliteSaver

from backend import config

# 路径 → (saver, 连接) 的进程级缓存；key 用绝对路径，避免相对路径在不同
# 工作目录下指向同一文件却建立两条连接。
_savers: dict[str, SqliteSaver] = {}
_connections: dict[str, sqlite3.Connection] = {}


def _resolve_path(db_path: str | None = None) -> str:
    """解析检查点文件路径：显式入参优先，否则取 config.CHECKPOINT_DB。"""
    return os.path.abspath(db_path or config.CHECKPOINT_DB)


def get_checkpointer(db_path: str | None = None) -> SqliteSaver:
    """
    返回该路径对应的 SqliteSaver 单例，首次调用时建表。

    `saver.setup()` 创建 LangGraph 自己的 checkpoint / writes 表，
    这只影响 SQLite 文件，不触碰任何业务表。重复调用复用同一连接，
    避免每次 invoke 都新建连接导致文件句柄泄漏。
    """
    path = _resolve_path(db_path)
    saver = _savers.get(path)
    if saver is not None:
        return saver

    # 目录不存在时先创建，否则 sqlite3.connect 会直接报 unable to open database。
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    conn = sqlite3.connect(path, check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    _savers[path] = saver
    _connections[path] = conn
    return saver


def reset_checkpointer() -> None:
    """
    关闭并清空全部检查点连接。

    只用于测试隔离与 CLI 切换库路径；**不删除** SQLite 文件本身，
    因此不会销毁任何执行快照（测试文件在 tmp_path 里由系统清理）。
    """
    for conn in _connections.values():
        try:
            conn.close()
        except sqlite3.Error:
            # 连接已关闭或文件被删除时不阻塞测试收尾，忽略即可。
            pass
    _savers.clear()
    _connections.clear()
