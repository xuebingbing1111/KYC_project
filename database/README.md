# 数据库文件说明

本目录提供项目运行所需的**数据库结构**，不包含任何业务数据、演示账号数据或工作流快照。

## 文件

| 文件 | 内容 |
|---|---|
| `schema.sql` | MySQL 8.x 业务库 DDL：`CREATE DATABASE kyc_project` + **14 张表**（由 `backend/models` 的 SQLAlchemy 元数据自动生成，按外键依赖排序） |
| `README.md` | 本说明 |

## 为什么没有「一个可直接打开的数据库文件」

项目采用**双存储**，两类数据职责不同、物理分离：

| 存储 | 内容 | 形态 | 是否入库 |
|---|---|---|---|
| MySQL 8.x（`DATABASE_URL`） | 客户、申请、资料、核验、筛查、风险、审核、账户、事件、审计、用户角色等 14 张业务表 | 服务端数据库，没有单文件 | 只上传 `schema.sql` 结构 |
| SQLite（`CHECKPOINT_DB`） | LangGraph `interrupt` 中断 payload、检查点状态快照、`Command(resume)` 恢复上下文 | 运行时自动生成 `workflow_checkpoint.db` | **不上传**（含运行状态，且属数据） |

## 从零初始化（三选一）

```bash
# 方式 A：直接用 SQL 建库建表
mysql -u root -p < database/schema.sql

# 方式 B：用项目脚本（幂等，含补列逻辑，推荐）
python -m backend.database.init_db

# 方式 C：不手动建表，seed 之前先跑 init_db
python -m backend.database.init_db
python -m backend.database.seed
```

`seed.py` 会生成 4 个虚构演示账号（密码统一 `123456`）、虚构客户与申请、教学模拟名单；
全部为虚构数据，可重复执行且不会覆盖你自己注册的账号。

## 安全约定

- `.env` 中的数据库口令与 `DEEPSEEK_API_KEY` **绝不入库**，只提供 `.env.example` 占位模板。
- `storage/` 下的上传资料与报告是运行时产物，只保留 `.gitkeep` 占位。
- 本项目为教学模拟，**禁止接入真实客户信息、真实证件或真实核验 / 开户服务**。
