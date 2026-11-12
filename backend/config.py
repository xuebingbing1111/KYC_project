'''
配置文件  全局配置
所有配置都优先从环境变量读取，环境变量没设置时再用下面的默认值。
真实口令只放在 backend/.env（已被 .gitignore 忽略），不写进代码。
'''
import os
from pathlib import Path
from dotenv import load_dotenv

# 显式指定 backend/.env，避免从不同工作目录启动时找不到配置。
# load_dotenv 默认不覆盖已存在的环境变量，pytest 的 conftest 可安全覆盖。
load_dotenv(Path(__file__).resolve().parent / ".env")


# ── 业务库：MySQL 8.x（客户与全部业务事实的唯一来源）──
# 14 张业务表都在这里：客户、申请、资料、核验、风险、审核、账户、事件、审计。
# 代码里不放任何明文口令；本机账号/密码请在 .env 的 DATABASE_URL 中提供。
# 默认值是无口令的本机 MySQL 连接，教学环境按 .env 覆盖即可。
# 测试时 conftest.py 会临时覆盖为 sqlite 测试库（仅测试夹具，不存客户数据）。
DATABASE_URL = os.getenv("DATABASE_URL", "mysql+pymysql://root@localhost:3306/kyc_project")

ACCESS_TOKEN_EXPIRE_HOUR = int(os.getenv("ACCESS_TOKEN_EXPIRE_HOUR", "2"))  # token 过期时间，单位小时
ALGORITHM = os.getenv("ALGORITHM", "HS256")  # 加密算法
SECRET_KEY = os.getenv("SECRET_KEY", "kyc-dev-only-change-me-please-set-a-real-secret")  # 教学占位值（>=32 字节），正式环境必须用环境变量覆盖

STORAGE_DIR = os.getenv("STORAGE_DIR", "./storage")  # 虚构资料与报告；元数据仍入 MySQL

# ── 工作流检查点：SQLite（只存中断与恢复快照）──
# 与上面的 MySQL 业务库物理分离，绝不存放客户数据或业务事实。
# LangGraph 按 thread_id = application_id 读写此文件（interrupt / Command(resume)）。
CHECKPOINT_DB = os.getenv("CHECKPOINT_DB", "./workflow_checkpoint.db")

# ── 教学模拟服务故障注入（M4）──
# 只在三个 mock 与 AI 提取器中读取；默认 NONE 保证正常路径不受影响。
# 合法值：NONE / TIMEOUT / UNAVAILABLE / OPEN_FAIL / AI_FAIL。
# 单测用 monkeypatch 覆盖，mock 每次调用都重新读取，避免状态串味。
MOCK_FAIL_MODE = os.getenv("MOCK_FAIL_MODE", "NONE").upper()

# ── 容错参数（M8，按 06 详设 §10 / DESIGN §8.7）──
# 外部调用时间预算（秒）：三个 mock、模型调用、账户查询都走它。
# 超时只代表「不再等待」，不代表对方没执行——所以开户超时只能记结果未知。
EXTERNAL_CALL_TIMEOUT_SECONDS = float(os.getenv("EXTERNAL_CALL_TIMEOUT_SECONDS", "3.0"))
# 调用级总尝试次数（含首次）：仅对幂等的读取调用开启，写操作不重试。
EXTERNAL_CALL_MAX_ATTEMPTS = int(os.getenv("EXTERNAL_CALL_MAX_ATTEMPTS", "2"))
# 节点级 RetryPolicy 总尝试次数：只用于数据库连接类瞬时错误（见 utils/resilience.retry_on_db_error）。
NODE_RETRY_MAX_ATTEMPTS = int(os.getenv("NODE_RETRY_MAX_ATTEMPTS", "2"))
# 节点级重试初始退避（秒），之后按 2 倍递增。
NODE_RETRY_INITIAL_INTERVAL = float(os.getenv("NODE_RETRY_INITIAL_INTERVAL", "0.2"))
# 教学模拟器的「人为延迟」（秒）：设成大于时间预算即可制造真实超时路径，
# 比直接返回 TIMEOUT 更接近现实（我们确实等过，只是等不到）。
MOCK_LATENCY_SECONDS = float(os.getenv("MOCK_LATENCY_SECONDS", "0.0"))
# 对账：账户悬在 OPENING 超过多少分钟算异常（结果未知太久，必须查外部收敛）。
RECONCILE_OPENING_TIMEOUT_MINUTES = int(os.getenv("RECONCILE_OPENING_TIMEOUT_MINUTES", "10"))

# ── 工作流启动方式（M9）──
# submit / 补件齐全后会启动图。background：交给 FastAPI BackgroundTasks，响应不等图执行完
# （前端体验好，uvicorn 下真正异步）；sync：同步执行后再返回（单测与 CLI 用，结果可立即断言）。
WORKFLOW_START_MODE = os.getenv("WORKFLOW_START_MODE", "background").lower()
