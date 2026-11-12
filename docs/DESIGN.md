# 基于 LangGraph 的金融 KYC 智能开户与合规审核系统
## 开发设计文档（Design Doc）

| 项 | 内容 |
|---|---|
| 版本 | V1.0 |
| 日期 | 2026-11-11 |
| 状态 | **已确认并冻结**（2026-11-11 09:45）；后续开发的唯一基线 |
| 适用工程 | `kyc_project/` |
| 关联原型 | `prototype/index.html`（低保真，13 页） |
| 方法论 | Superpowers：规格未确认不动手、计划没写清不派活、TDD 不可跳过 |

> **本仓库副本说明（打包时追加，不改变任何规格条款）**
> - 前端目录已扁平化：开发期的 `frontend/kyc/` 在本仓库为 `frontend/`，
>   下文 §6 目录树中的 `frontend/kyc/src/` 应理解为 `frontend/src/`。
> - 本仓库为**可运行精简版**：不含 `PLAN_M0~M11` 开发过程文档、课程提供的原始 docx、
>   低保真原型 `prototype/index.html` 与运行截图；另保留 `workflow_design.md`
>   （3 条测试用例读它校验节点名）。规格条款、接口契约与状态编码保持原样。
> - 业务数据、`.env`、工作流检查点均不入库，见根 `README.md` 与 `database/README.md`。


> 本文所有数据、名单、阈值、核验与开户服务均为**教学模拟**，不代表任何金融机构的实际规则。

---

## 0. 文档定位与基线裁决

### 0.1 定位

本文件是后续开发的**唯一规格依据**。模块实现、接口字段、状态编码、表结构、测试用例一律以本文为准；源文档之间出现分歧时不再逐份比对，按 §0.3 裁决表执行。任何规格变更必须先改本文并留修订记录，再同步实施计划，禁止在代码里"顺手"改规格。

### 0.2 源文档与权威范围

用户本轮指定的 6 份文档位于 `kyc_project/docs/`，内容与此前 `data/` 版本逐字一致。采用**按主题分权**而非整体优先级：

| 文档 | 权威范围 |
|---|---|
| 05 系统总体设计说明书 | 六层架构、14 张表、API 契约、状态域、ADR、安全与一致性 |
| 06 LangGraph 工作流详细设计 | KYCState、父图拓扑、3 子图、Send 并行、Reducer、interrupt/resume、Checkpointer、Retry/Fallback、事件字段 |
| 项目实施任务指导书 | 10 个任务分解、6 阶段、前端页面清单、评分标准、验收底线、演示场景 |
| SRS | FR-001~010 功能需求编号、非功能需求、安全边界、功能测试用例 |
| 02 学生项目任务书 | LangGraph 技术指标、KYC-001~018 用例编号、评分对照 |
| 03 学生项目任务指导书 | 推荐工程结构、State 规范、接口联调约定、测试门槛 |

主题未被覆盖时，按上表从上到下取用。**关键修正**：先前只认 05 + 实施指导书两份，但 05 完全不含图拓扑，仅凭两份无法写 M5–M8（占评分 40 分）。因此 06 提升为工作流章节的强制基线。

### 0.3 冲突裁决表

| # | 争议点 | 各文档说法 | 裁决 | 理由 |
|---|---|---|---|---|
| 1 | 需求基线 | 先前定 2 份；用户本轮给 6 份 | 按主题分权（§0.2） | 05 不含工作流拓扑，不能单独支撑核心 40 分 |
| 2 | 申请状态编码 | 05：7 个（DRAFT…FAILED）；SRS：11 个（含 RUNNING / WAITING_COMPLIANCE / APPROVED / OPENED） | **采用 05 的 7 个**：`DRAFT / SUBMITTED / PROCESSING / WAITING_CUSTOMER / WAITING_REVIEW / COMPLETED / FAILED` | 05 把审核结论与账户结果拆为独立状态域，语义更干净，避免把账户状态混进申请生命周期 |
| 3 | 合规阶段可辨识 | 05 无 WAITING_COMPLIANCE；演示场景要求「合规中断」可见 | **不加**申请状态值；用 `current_review_stage = KYC_MANUAL_REVIEW / COMPLIANCE_REVIEW` + 工作流事件区分 | 状态机保持最小；进度页读工作流字段即可展示阶段，DB 枚举不动 |
| 4 | 身份核验枚举 | 05：`PASS/FAIL/REVIEW/UNAVAILABLE`；SRS：`PASSED/FAILED/REVIEW_REQUIRED/UNAVAILABLE/INCOMPLETE` | **采用 05 的 4 个**；`INCOMPLETE` 归入资料状态域 | OCR 提取成功 ≠ 身份真实；资料缺失是资料域问题，不是核验结论 |
| 5 | 名单筛查结果 | 06：`NO_MATCH/POSSIBLE_MATCH/UNAVAILABLE`；SRS 另有 `MATCH_REVIEW_REQUIRED` | **采用 06 的 3 个**，疑似统一为 `POSSIBLE_MATCH` | 相似度分数不得直接触发自动拒绝；一种"疑似"状态足够进人工 |
| 6 | 统一响应 code | 05 审批契约示例 `code: 0`；SRS 示例 `code: 200` | **`0` = 成功**，非 0 为业务错误码；HTTP 状态码另行使用 | 与 05 契约示例一致；避免把 HTTP 状态与业务码混为一谈 |
| 7 | API 契约基线 | 02 自称「最终契约」12 条；05 列 15 条并声明简化演示接口不作最终契约；SRS 另有若干 | **以 05 的 15 条为核心 + SRS/实施指导书补充 7 条 = 22 条**（§7.2）；`/workflows/{id}/start`、`/resume` **不独立开放** | 启动由 submit 负责，恢复由审批接口负责；独立开放会造成重复启动与绕过审批 |
| 8 | 数据表数量 | 05/02：14 张；SRS：15 张（多 `kyc_workflow_event`） | **14 张**，`kyc_workflow_event` 的职责并入 `kyc_workflow_log`，字段按 06 §11 扩展 | 两表职责重叠，教学项目不额外增加对账复杂度 |
| 9 | 测试用例 | 02 的 18 条含「重启恢复/并发审批」；SRS/实施指导书 18 条含「非法文件/超大文件」 | **合并为 20 条**：前 18 条沿用 02 的 `KYC-001~018`，新增 `KYC-019` 非法文件类型、`KYC-020` 超大文件（§12） | 两边场景都不丢，且满足"至少 18 条执行记录" |
| 10 | 并行拓扑 | 06：identity 子图串行 + 3 个 Send worker；实施指导书 3.8.4：四类核验可并行 | **采用 06**：身份核验在前串行，随后 Send 分发名单 / 画像 / 异常 | 异常检查依赖身份核验摘要，存在数据依赖，不宜全部并行 |
| 11 | 补件恢复策略 | 06 §2 允许两种；本文此前暂定 | **业务接口保存补件 + 重启资料校验**；`thread_id` 仍等于 `application_id` | 客户补件是异步长等待，不适合挂起图执行；interrupt 前不得有不可幂等副作用；05 §6.3 禁止无条件重置 PENDING |
| 12 | 团队规模 | 02：4–7 人；实施指导书：5–7 人 | 记录为 4–7 人 | 不影响技术实现 |
| 13 | 评分构成 | 02 有独立「可靠性 10 分」；实施指导书把 10 分给「系统集成与界面」 | **以实施指导书 8.1–8.8 为评分基线**，可靠性作为跨模块验收项（M8）保留 | 实施指导书第八章是正式「项目验收标准」 |
| 14 | 事件表字段 | 05 仅列 `event_id/application_id/node_name/event_type/duration_ms/detail_json` | **按 06 §11 扩展**：增加 `thread_id / started_at / finished_at / attempt / status / reason_code / input_summary / output_summary / request_id` | 可观测性需支持耗时、重试次数与原因码 |

### 0.4 现有工程与规格的差距（M0 必须整改）

探查 `kyc_project/` 结论：后端 58 个 `.py` 共 790 行，实质代码仅 `ai/model_client.py` 与 `workflow/state.py`；其余为 37 处 `pass`、6 个 0 字节子图文件、7 个空 API、8 个空 ORM 模型、6 个空测试。前端为 Vite 默认欢迎页。开工前必须补齐：

| 缺口 | 整改动作 |
|---|---|
| 无 `requirements.txt` / `pyproject.toml` | 锁定 fastapi、uvicorn、pydantic、sqlalchemy、pymysql、langgraph、langchain-openai、python-dotenv、pytest、httpx 版本 |
| 各级目录无 `__init__.py` | 补齐包结构，改为相对/包内导入；修掉 `from kyc_project.backend...` 的失效绝对路径 |
| `backend/main.py` 无 `FastAPI()` | 装配应用、注册路由、`/health`、统一异常处理与 CORS |
| `config.py` 残留医药仓储常量 | 清除 `OUTBOUND_TYPE='FEFO'`、「药学部主任审批」等，配置全部走环境变量 |
| `database/connection.py` 硬编码 `root:123456` | 改为读 `DATABASE_URL`，失败快速报错 |
| `model_client.py` 导入时缺 Key 即抛 | 改懒加载/可选初始化，避免拖垮所有 import 链 |
| `.env` 有真实密钥，无 `.env.example`、无根 `.gitignore` | 补 `.env.example` 与忽略规则，确保密钥不入库；单人开发，不做分支/worktree 隔离 |
| 0 张表、无种子数据 | M1 建 14 张表 + 虚构种子（4 角色演示账号、模拟名单） |
| 前端未注册 Element Plus / 无 `src/api/` / 无业务路由 | M9 按 §11 接入；开工前先跑一次 `npm install && npm run build` 验证脚手架基线 |
| `docs/` 下 6 个 0 字节 `.md` 占位 | 本文件不覆盖它们；后续按交付清单分别填充 `SRS.md`、`architecture.md`、`database_design.md`、`workflow_design.md`、`test_report.md`、`task_guide.md` |

---

## 1. 目标与边界

**目标**：交付一个前后端联通、业务数据闭环、可现场演示的综合系统，而不是孤立的 LangGraph Demo。完整闭环为：
`客户申请 → 资料上传 → 资料检查 → KYC 自动审核 → 风险评估 → 人工审批 → 工作流恢复 → 模拟开户/拒绝/补件 → 结果查询与审计`。

**非目标**：真实资金交易、支付清算、银行卡发行、真实账户开通；任何真实客户信息、真实证件、真实名单、真实核验/开户服务。

**硬约束**（违反即视为不合格）：
1. 全部虚构数据与模拟接口，阈值/名单/核验响应标注「教学模拟」。
2. 大模型只做提取、分析、报告辅助，**不得决定风险分数或开户结论**。
3. 风险分数由独立规则模块确定性计算，记录 `rule_version`。
4. `thread_id = application_id`，稳定唯一。
5. 审批通过 ≠ 开户成功（`final_decision` 与 `account_status` 分离）。
6. 服务超时/不可用一律降级到人工核验，**绝不默认 PASS / NO_MATCH**。
7. 开户幂等（`kyc_account.application_id` UNIQUE），审批幂等且有申请级锁。
8. 对象级鉴权：客户只能访问本人申请；`reviewer_id` / `role` 由后端 Token 解析，前端传值不可信。
9. MySQL 业务库、SQLite Checkpointer、工作流事件/审计日志三者职责不可替代，需对账与人工恢复。

---

## 2. 技术栈与环境

| 层 | 选型 | 规范 |
|---|---|---|
| 前端 | Vue 3 + TypeScript + Element Plus + Pinia + Vue Router + Axios | API 集中 `src/api/`，路由权限，统一错误提示 |
| 后端 | Python 3.11+ / FastAPI / Pydantic | 路由、服务、仓储、Schema 分层 |
| ORM | SQLAlchemy 2.x | 模型在 `backend/models/`，迁移脚本入库 |
| 业务库 | MySQL 8.x | `DATABASE_URL` 环境变量，禁止硬编码口令 |
| Checkpointer | SQLite（教学单机） | `workflow_checkpoint.db`，`thread_id = application_id` |
| 工作流 | LangGraph 1.x | StateGraph、Send、interrupt、Command(resume) |
| 模型 | DeepSeek（OpenAI-compatible） | 统一 `ai/model_client.py`，Key 走环境变量，超时与错误映射 |
| 文件存储 | 本地 `storage/documents`、`storage/reports` | 随机存储名，元数据入库 |
| 测试 | pytest + FastAPI TestClient + 故障注入 | `conftest.py` 提供 DB/TestClient fixture |

前端 `package.json` 已声明 vue-router 5 / pinia 3-4 / TypeScript 6 等较新版本，M0 阶段必须先验证依赖可安装、可构建，再锁定版本。后端 `requirements.txt` 由 M0 创建并锁定。

---

## 3. 架构与目录

### 3.1 六层职责（05 §2.1）

| 层 | 职责 | 禁止承担 |
|---|---|---|
| 表现层 | 客户申请、上传、进度、审核工作台、风险展示 | 不得决定风险等级或伪造审批状态 |
| API 接入层 | 参数校验、认证授权、调用服务、统一响应 | 不堆放工作流节点逻辑 |
| 业务服务层 | 状态校验、事务边界、业务规则、幂等 | 不负责图拓扑编排 |
| AI 能力层 | 结构化提取、文本解释、报告草拟 | 不作开户最终决定 |
| 工作流层 | 流程调度、并行、风险分流、中断恢复 | 不替代业务数据库和权限系统 |
| 数据层 | MySQL / SQLite Checkpointer / 文件 | Checkpointer 不得当业务主库 |

组件调用原则：前端只调 API → API 通过业务服务校验权限与状态 → 工作流服务负责启动/查询/恢复 → 节点通过适配器访问模型或模拟服务 → 业务状态最终写 MySQL，检查点单独持久化。

### 3.2 现有目录映射

```
kyc_project/
├── backend/
│   ├── main.py                 # FastAPI 装配（M0）
│   ├── config.py               # 环境变量（M0 清理）
│   ├── api/                    # auth / application / document / review / workflow / account / statistics
│   ├── schemas/                # application / document / review / response
│   ├── models/                 # 14 张表 ORM
│   ├── services/               # 业务服务 + services/rules/risk_rules.py（新建）
│   ├── ai/                     # model_client（已有）/ document_extractor / report_generator
│   ├── workflow/               # state（已有）/ graph / nodes / routers / reducers / checkpointer
│   │   └── subgraphs/{identity,screening,profile}/
│   ├── integrations/           # mock_identity / mock_screening / mock_account
│   ├── database/               # connection / init_db / seed
│   ├── utils/                  # security / file_handler / logger
│   ├── tests/                  # pytest 用例
│   └── storage/{documents,reports}/
├── frontend/kyc/src/           # api / views / components / router / stores / types / utils
├── docs/                       # 6 份源文档 + DESIGN.md（本文件）+ 6 个待填 md
└── README.md
```

---

## 4. 角色与权限

| 角色编码 | 职责 | 允许决定 |
|---|---|---|
| `CUSTOMER` | 创建/编辑草稿、上传/补件、提交、查看本人进度与结果 | 无 |
| `KYC_REVIEWER` | 处理普通审核待办 | `APPROVE / REJECT / RETURN / ESCALATE` |
| `COMPLIANCE_OFFICER` | 处理升级复核待办 | `APPROVE / REJECT / RETURN`（无 ESCALATE） |
| `ADMIN` | 用户角色、规则配置、统计、审计查询 | 不得伪造审核结果 |

权限矩阵（对象级）：

| 能力 | 客户 | 审核员 | 合规 | 管理员 |
|---|---|---|---|---|
| 创建/提交申请 | 本人 | — | — | — |
| 查看申请详情 | 仅本人 | 授权任务 | 授权任务 | 全部 |
| 普通审核决定 | — | 允许 | — | — |
| 合规审核决定 | — | — | 允许 | — |
| 统计 / 审计 | — | — | — | 允许 |

实现要求：Bearer Token → 后端解析 `user_id / role`；所有申请详情接口执行对象级校验；审批接口校验任务状态、角色、决定枚举、意见长度、申请级并发锁；前端隐藏按钮不构成权限控制。

---

## 5. 状态机

### 5.1 六个状态域（05 §3.1）

| 域 | 取值 |
|---|---|
| 申请 | `DRAFT / SUBMITTED / PROCESSING / WAITING_CUSTOMER / WAITING_REVIEW / COMPLETED / FAILED` |
| 资料 | `PENDING / COMPLETE / NEEDS_SUPPLEMENT` |
| 核验 | `PASS / FAIL / REVIEW / UNAVAILABLE` |
| 审核任务 | `PENDING / PROCESSING / COMPLETED / CANCELLED` |
| 最终决定 | `APPROVED / REJECTED / RETURNED` |
| 账户 | `NOT_OPENED / OPENING / OPENED / OPEN_FAILED` |

### 5.2 申请状态迁移

```
DRAFT ──submit──> SUBMITTED ──工作流启动──> PROCESSING
PROCESSING ──资料缺失 / 审核 RETURN──> WAITING_CUSTOMER
WAITING_CUSTOMER ──补件重新校验──> PROCESSING
PROCESSING ──需人工──> WAITING_REVIEW
WAITING_REVIEW ──Command(resume)──> PROCESSING
PROCESSING ──归档（通过且开户/开户失败/拒绝）──> COMPLETED
任意 ──不可恢复异常──> FAILED（进入人工对账，不自动重置 PENDING）
```

账户状态独立迁移：`NOT_OPENED → OPENING → OPENED | OPEN_FAILED`。

### 5.3 阶段与结论的表达

- 合规等待不新增申请状态；用 `current_review_stage`（`KYC_MANUAL_REVIEW` / `COMPLIANCE_REVIEW`）与工作流事件区分。
- `final_decision` 与 `account_status` 必须分别落库、分别展示。允许出现 `APPROVED + OPEN_FAILED`。
- 审核记录追加式保存，更新待办状态不得覆盖历史决定。

### 5.4 补件恢复策略（裁决 11）

1. 资料缺失或审核 RETURN → 申请置 `WAITING_CUSTOMER`，写补件原因与缺失清单，生成客户待办。
2. 客户通过 `POST /api/kyc/applications/{id}/materials` 提交补件，业务服务校验状态后保存文件元数据。
3. 重新进入资料完整性校验；**不复用 interrupt 长等待**，`thread_id` 仍为 `application_id`。
4. 恢复前先检查 checkpoint 当前状态与已发生副作用，禁止无条件重置 `PENDING`。

---

## 6. 数据模型

### 6.1 表清单（14 张）

| 表 | 关键字段 | 约束 |
|---|---|---|
| `sys_user` | user_id, username, password_hash, status | PK；username UNIQUE |
| `sys_role` | role_id, role_code | PK；role_code UNIQUE |
| `sys_user_role` | user_id, role_id | 联合 UNIQUE |
| `kyc_customer` | customer_id, user_id, name_encrypted, phone_masked, created_at | PK；user_id UNIQUE |
| `kyc_application` | application_id, customer_id, status, account_type, purpose, **applicant_name, age, occupation, phone_masked, address**, submitted_at, version, **current_review_stage, review_lock_owner, review_lock_expires_at, final_decision, decision_reason, account_status** | PK；FK customer_id；索引 customer_id/status/created_at；新增 5 列见 V1.0.3，审批 3 列见 V1.0.4，结论 3 列见 V1.0.5 |
| `kyc_document` | document_id, application_id, doc_type, file_name, file_hash, storage_key, review_status, **file_size** | PK；索引 application_id/doc_type；新增列见 V1.0.3 |
| `kyc_verification` | verification_id, application_id, check_type, status, provider, evidence_json, created_at | PK；索引 application_id/check_type |
| `kyc_screening` | screening_id, application_id, candidate_ref, match_score, review_status, reviewer_id | PK；索引 application_id/review_status |
| `kyc_risk_assessment` | assessment_id, application_id, score, level, factors_json, rule_version | PK；索引 application_id/created_at |
| `kyc_review_task` | task_id, application_id, stage, reviewer_role, task_status, interrupt_payload, **decision, completed_at, resume_request_id** | PK（task_id = interrupt id）；索引 application_id/task_status/reviewer_role；新增 3 列见 V1.0.4 |
| `kyc_review_record` | record_id, task_id, application_id, reviewer_id, decision, opinion, created_at | PK；**追加式，禁止覆盖** |
| `kyc_account` | account_id, application_id, account_ref_masked, status, opened_at, **failure_reason, updated_at** | PK；**application_id UNIQUE**；补 2 列见 V1.0.5 |
| `kyc_workflow_log` | event_id, application_id, thread_id, node_name, event_type, duration_ms, attempt, status, reason_code, input_summary, output_summary, request_id, created_at | PK；索引 application_id/created_at |
| `kyc_audit_log` | audit_id, application_id, operator_id, action, result, request_id, created_at | PK；索引 application_id/operator_id/created_at |

### 6.2 规范

- 表名小写下划线；每表有主键、`created_at` / `updated_at`；时间统一 ISO 8601 或明确时区。
- 敏感字段加密存储或脱敏展示；日志不得记录完整证件号、完整手机号、密钥。
- JSON 字段仅用于可扩展证据/规则明细，核心查询字段必须结构化。
- `kyc_workflow_event` 不单独建表，节点事件写 `kyc_workflow_log.event_type`。

### 6.3 双存储职责边界与对账（用户 2026-11-11 12:19 明确）

**一句话**：客户与业务事实只进 MySQL；工作流的中断（interrupt）与恢复（Command(resume)）执行快照只进 SQLite Checkpointer。两者物理分离、配置项分离、职责不可替代。

| 存储 | 配置键 | 只存这些 | 绝不存这些 | 读写入口 |
|---|---|---|---|---|
| MySQL 8.x 业务库 | `DATABASE_URL` | 14 张业务表：客户、申请、资料、身份核验、名单筛查、风险评估、审核任务、审核记录、账户、工作流事件、审计日志，以及用户/角色 | 图执行快照、interrupt payload、resume 数据；客户明文证件号与完整手机号 | `backend/database/connection.py` 的 `get_engine()` / `get_db()`；业务 Service |
| SQLite Checkpointer | `CHECKPOINT_DB`（默认 `./workflow_checkpoint.db`） | 按 `thread_id = application_id` 保存的图状态快照、当前节点、待恢复 interrupt 对象的 id 与 payload、`Command(resume=...)` 恢复上下文、执行版本 | 客户档案、申请、风险分数、审核结论、账户等任何业务事实 | `backend/workflow/checkpointer.py` 的 `SqliteSaver`，仅 LangGraph 通过 `get_graph()` 访问 |
| 本地文件存储 | `STORAGE_DIR` | 虚构证件样例、上传资料、生成的报告 | 结构化业务事实（元数据必须入 MySQL） | `backend/utils/file_handler.py` |

**硬约束**：

1. `kyc_workflow_log`（节点事件）与 `kyc_audit_log`（操作审计）属于**业务可读记录，写 MySQL**，不是 Checkpointer 的一部分；Checkpointer 只保存图引擎自身的执行快照。
2. 前端与 API 查询申请状态、审核历史、审计记录一律读 MySQL；只有查询「当前停在哪、等待哪个 interrupt、能否 resume」时才读 Checkpointer（`get_state`）。
3. 两个存储**不共享事务**。业务操作必须有 `PROCESSING` 中间态；记录工作流执行版本、任务处理状态、恢复请求 ID 与对账结果；恢复异常时保留 `PROCESSING` 进入人工对账，不得盲目回滚或无条件重置 `PENDING`。
4. **测试例外**：pytest 用 `sqlite:///:memory:` / 独立测试库验证表结构与唯一约束，仅是测试夹具，不存客户数据、不替代 MySQL 业务库；`conftest.py` 通过覆盖 `DATABASE_URL` 实现隔离。
5. **配置分离**：`DATABASE_URL` 指向 MySQL，`CHECKPOINT_DB` 指向 SQLite；两者不得写成同一个值，也不得把 Checkpointer 当业务主库。代码与 `.env.example` 均不得出现明文口令。

### 6.4 种子数据

4 个角色演示账号（每角色至少 1 个）、虚构客户若干、版本化虚构名单 `mock-list-v1.0`、覆盖低/中/高风险与缺件/过期/姓名不一致/疑似匹配/服务超时的测试申请数据。全部标注「教学模拟」。

---

## 7. API 契约

### 7.1 统一约定

- 基础路径 `/api`；JSON，上传用 `multipart/form-data`；Bearer Token。
- 统一响应 `{ "code": 0, "message": "...", "data": {}, "request_id": "..." }`；`0` 为成功，非 0 为业务错误码。
- 分页参数 `page / page_size`，响应含 `total / items`；时间 ISO 8601；枚举大写稳定编码。
- 错误响应不得泄露堆栈、密钥、数据库连接信息；HTTP 状态码与业务码分离。

### 7.2 接口清单（24 条，V1.0.7 起）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/api/auth/register` | 公开 | **V1.0.7 新增**：注册演示客户账号；角色由后端固定为 `CUSTOMER`，请求体不接受 `role`，不采集真实身份信息，不返回 Token；同步创建虚构客户档案 |
| POST | `/api/auth/login` | 公开 | 演示 Token 登录（课堂环境） |
| POST | `/api/auth/logout` | 已登录 | 退出 |
| POST | `/api/kyc/applications` | CUSTOMER | 创建草稿；customer_id 由 Token 映射 |
| GET | `/api/kyc/applications` | CUSTOMER | 本人申请列表（分页） |
| GET | `/api/kyc/applications/{id}` | 所有者/授权审核角色 | 详情，对象级授权 |
| PUT | `/api/kyc/applications/{id}` | CUSTOMER（本人且 DRAFT） | 编辑草稿 |
| POST | `/api/kyc/applications/{id}/submit` | CUSTOMER（本人且 DRAFT） | 提交并启动工作流，幂等 |
| POST | `/api/kyc/documents/upload` | CUSTOMER（本人申请） | 上传；校验 MIME/扩展名/文件头/大小；**V1.0.7**：再经教学模拟证件检验服务按 SHA-256 识别内置虚构样张并校验 `doc_type` 匹配，未识别标记 `NEEDS_REVIEW`，不得自动放行 |
| GET | `/api/kyc/applications/{id}/documents` | 所有者/授权审核角色 | 材料清单 |
| GET | `/api/kyc/documents/{id}` | 所有者/授权审核角色 | 资料元数据 |
| POST | `/api/kyc/documents/{id}/extract` | 授权角色 | 模拟资料提取（结构化输出 + 校验） |
| GET | `/api/kyc/workflows/{id}/status` | 所有者/授权审核角色 | 状态、当前节点、等待原因 |
| GET | `/api/kyc/workflows/{id}/events` | 所有者/授权审核角色 | 分页查询脱敏节点事件 |
| GET | `/api/kyc/reviews/pending` | KYC_REVIEWER / COMPLIANCE_OFFICER | 按角色返回待办 |
| GET | `/api/kyc/reviews/{task_id}` | 任务授权角色 | 审核详情、证据摘要、历史 |
| POST | `/api/kyc/reviews/{task_id}/submit` | 任务授权角色 | 提交决定并恢复工作流 |
| POST | `/api/kyc/applications/{id}/materials` | CUSTOMER（本人） | 补件；校验等待补件状态后恢复 |
| GET | `/api/kyc/applications/{id}/review-detail` | 授权审核角色 | 完整结构化审核详情 |
| GET | `/api/kyc/applications/{id}/report` | 所有者/授权审核角色 | 最终报告 |
| GET | `/api/kyc/accounts` | ADMIN / 授权角色 | 模拟账户查询 |
| GET | `/api/kyc/statistics` | ADMIN | 统计聚合 |
| GET | `/api/kyc/audit-logs` | ADMIN | 审计查询，按权限脱敏 |
| GET | `/api/kyc/users` | ADMIN | 用户与角色（RBAC 展示），**不返回任何凭据**（V1.0.6 新增） |

**不开放**：`POST /api/kyc/workflows/{id}/start`（由 submit 负责）、`POST /api/kyc/workflows/{id}/resume`（由审批接口负责）。

### 7.3 审批接口契约

请求 `POST /api/kyc/reviews/{task_id}/submit`：

```json
{ "decision": "ESCALATE", "opinion": "名单候选存在疑似匹配，需要合规复核。" }
```

成功响应：

```json
{
  "code": 0,
  "message": "审核意见已提交，工作流已进入下一阶段",
  "data": {
    "task_id": "TASK-...",
    "task_status": "COMPLETED",
    "workflow_status": "WAITING_REVIEW",
    "next_review_stage": "COMPLIANCE_REVIEW"
  },
  "request_id": "REQ-..."
}
```

服务端校验：Token 角色、任务状态、`decision` 枚举、意见非空与长度、申请级并发锁；重复提交返回既有结果，不重复恢复。

---

## 8. LangGraph 工作流（06 为强制基线）

### 8.1 父图拓扑

```
START → validate_application → extract_documents → check_document_complete
  ├─ NEEDS_SUPPLEMENT → request_materials → 等待客户补件
  └─ COMPLETE → identity_subgraph → parallel_dispatch(Send)
        ├─ sanctions_screening_worker
        ├─ customer_profile_worker
        └─ anomaly_check_worker
      → aggregate_results → calculate_risk → route_by_risk_and_verification
        ├─ LOW 且必要核验 PASS → generate_report
        ├─ MEDIUM/HIGH/REVIEW/UNAVAILABLE → manual_review [interrupt]
        │     ├ APPROVE → generate_report
        │     ├ REJECT  → finalize_reject
        │     ├ RETURN  → request_materials
        │     └ ESCALATE → compliance_review [interrupt]
        │           ├ APPROVE → generate_report
        │           ├ REJECT  → finalize_reject
        │           └ RETURN  → request_materials
      → generate_report → mock_open_account
        ├ SUCCESS → archive_result → END
        └ FAILURE → account_exception → END
```

节点清单：`validate_application / extract_documents / check_document_complete / request_materials / identity_subgraph / parallel_dispatch / 3 个 worker / aggregate_results / calculate_risk / manual_review / compliance_review / generate_report / mock_open_account / archive_result / finalize_reject / account_exception`。

### 8.2 KYCState

沿用现有 `backend/workflow/state.py`（约 35 字段，TypedDict `total=False`）。追加字段分组（`review_history`、`processing_logs`、`error_messages`、`parallel_results`）使用 `Annotated[list, add]` reducer。

**并发写约束**：并行节点只写各自独立结果或追加型 reducer 字段；**禁止并发写** `risk_score / risk_level / final_decision / account_status / workflow_status`。聚合节点读 `parallel_results` 后统一计算与路由。

### 8.3 子图

| 子图 | 节点 | 输出 |
|---|---|---|
| Identity | normalize_identity → validate_id_fields → check_expiration → compare_application → mock_identity_verify → generate_identity_result | `identity_result / identity_status` |
| Screening | load_mock_list → normalize_candidate → match_candidates → analyze_match → generate_screening_result | `screening_result / screening_status` |
| Profile | extract_profile_features → analyze_account_purpose → identify_missing_information → generate_profile_result | `customer_profile_result` |

`UNAVAILABLE` 不得映射为 `PASS`；`POSSIBLE_MATCH` 只代表需人工核实，相似度不触发自动拒绝。

### 8.4 Send 并行

`parallel_dispatch` 用 `Send` 分发 3 个 worker（名单、画像、异常）。worker 输入 Schema 必须与父图 State 一致，目标节点名与图中注册名完全一致。要求：结果数量完整、单任务失败有明确状态、错误隔离、reducer 汇总可测。

### 8.5 人工审批与恢复

- 两级 interrupt：`manual_review`（4 决定）→ `compliance_review`（3 决定）。
- 恢复流程：interrupt → 服务端读取 interrupt id 与 payload → 创建 `kyc_review_task`（task_id 对应 interrupt id）→ 审核人提交 → 任务 `PENDING → PROCESSING` 原子更新 + 获取 `application_id` 级锁 → 用同一 `thread_id` 发 `Command(resume=review_data)` → 记录审核记录/审计/任务状态。
- 失败保留 `PROCESSING` 进入对账，不盲目回滚。
- **恢复时节点会从 interrupt 处重新执行**：interrupt 之前不得有不可幂等的外部写；开户、任务创建等写操作必须先幂等。

### 8.6 Checkpointer 与可观测性

- SQLite Checkpointer；`config = {"configurable": {"thread_id": application_id}}`，全链路复用同一 config。
- 测试必须覆盖进程重启后 `get_state`、pending interrupt 与恢复。
- 事件字段按 §0.3 裁决 14；`input_summary / output_summary` 脱敏，不记录敏感原文。

### 8.7 重试、超时与降级

| 故障 | 策略 | 业务结果 |
|---|---|---|
| DeepSeek 429 / 短暂网络错误 | 有限次数指数退避；超限可切换备用模型做文本辅助 | `AI_ANALYSIS_DEGRADED`，不影响权威核验结论 |
| 身份模拟服务超时 | 有限重试；超限标记 `UNAVAILABLE` | 进入人工核验，不得 PASS |
| 名单服务不可用 | 有限重试并记录服务版本 | 进入待核查，不得判定 NO_MATCH |
| 开户服务超时 | `application_id` 幂等键查询后重试 | `OPENING` 或 `OPEN_FAILED`，禁止重复开户 |
| 数据库短暂故障 | 事务重试需评估幂等性 | 不丢审核记录，失败进入对账 |

重试只用于可安全重复的操作；写操作先幂等再重试。

---

## 9. AI 能力与风险规则

### 9.1 模型边界

**可做**：证件信息结构化提取、开户用途文本分类、异常描述辅助分析、审核报告草拟。
**不可做**：计算风险分数、判定名单命中、决定开户结论、替代人工审批。
模型输出必须做 JSON Schema 与业务校验；失败时记录错误并降级，不得伪造成功结果。

### 9.2 风险规则模块

独立模块 `backend/services/rules/risk_rules.py`，确定性计算，不散落在节点或前端。教学示例规则（可按测试数据调整，但必须版本化并单测覆盖边界）：

| 因素 | 分值 |
|---|---|
| 身份核验 `FAIL` | +40 |
| 身份核验 `REVIEW` / `UNAVAILABLE` | +25（且强制人工） |
| 名单 `POSSIBLE_MATCH` | +30 |
| 申请姓名与证件姓名不一致 | +20 |
| 证件过期 | +25 |
| 开户用途描述不完整 | +18 |
| 信息明显矛盾 | +15 |
| 风险因素 ≥3 项叠加 | +30 |

分数封顶 100。等级：`LOW 0–29`（自动通过模拟处理）、`MEDIUM 30–69`（普通人工审核）、`HIGH 70–100`（普通人工审核，必要时升级合规）。规则版本 `risk-rules-v1.0` 随评估结果落库。风险因素必须可解释、可在审核详情页逐条展示。

---

## 10. 可靠性、安全与教学边界

**幂等清单**：提交申请、审批恢复、模拟开户、补件提交；分别用唯一约束 / 幂等键 / 条件更新实现。
**并发**：以 `application_id` 为粒度加锁或租约，同一 thread 同一时刻只允许一次 resume；`kyc_review_task` 条件更新防重复提交。
**双存储**：MySQL 与 Checkpointer 不共享事务；业务操作有 `PROCESSING` 状态、结果对账与人工修复策略。
**文件**：白名单类型（JPG/PNG/PDF）、校验扩展名/MIME/文件头/大小、服务端随机存储名、下载走授权接口、禁止公开静态访问。
**V1.0.7 内容校验（教学模拟）**：项目内置由脚本生成的虚构证件样张（含「教学模拟」标识，全部字段虚构、零 OCR、零真实证件、不新增依赖、不新增表/列）。上传时以 SHA-256 命中样张登记表且 `doc_type` 匹配才 `ACCEPTED`，并把该样张的虚构字段注入 `extracted_information`；未识别 / 服务异常一律 `NEEDS_REVIEW` 并转人工核验或退回补件，**绝不默认 PASS**。`review_status` 为 `NEEDS_REVIEW` 的资料不计入「资料齐全」；历史存量 `PENDING` 资料按「历史演示数据」保留既有推定口径，不推翻已完成的演示申请。**OCR 提取成功 ≠ 身份真实**（§0.3 裁决 4 与本节教学边界不变）：本校验是确定性样张识别，不是证件真伪鉴定，也不接任何真实核验服务。**大模型 / 识别模型不得决定风险分数或开户结论**（硬约束 2 不变）。
**隐私**：身份证号/手机号脱敏展示，日志不记完整值与密钥；审核记录追加式。
**教学边界**：所有虚构数据、模拟名单与阈值标注「教学模拟」；不接真实公安/制裁名单/开户系统；OCR 成功 ≠ 身份真实；姓名相似 ≠ 名单命中；生产环境不得使用演示 Token。

---

## 11. 前端页面（13 页，V1.0.7 起登录页含注册切换，不新增页面）

| 端 | 页面 | 关键内容 |
|---|---|---|
| 客户 | 登录 | 演示账号（2×2 等宽卡片）与角色；**V1.0.7**：同页「登录 / 注册」切换，注册只填用户名与密码，成功后自动登录 |
| 客户 | 我的申请列表 | 申请状态与账户状态**分两列** |
| 客户 | 开户申请表单 | 草稿保存、提交、关键字段锁定 |
| 客户 | 资料上传与补件 | 材料清单、完整性提示、类型/大小校验；**V1.0.7**：教学样张下载入口、`review_status` 展示与不合格原因提示 |
| 客户 | 申请进度 | 当前节点、等待原因、节点时间线、脱敏事件 |
| 客户 | 最终结果与账户 | 审核结论与账户结果分区展示 |
| 审核 | 审核待办 | 按角色过滤、风险等级、待审阶段 |
| 审核 | KYC 审核工作台 | **三栏**：证据｜风险｜决定；4 决定 + 意见必填 |
| 审核 | 合规审核工作台 | 升级原因、一审意见、复核证据；3 决定 |
| 审核 | 审核历史 | 追加式记录、按申请追溯 |
| 管理 | 统计面板 | 风险分布、结果统计 |
| 管理 | 审计日志 | 操作人/动作/结果/request_id |
| 管理 | 用户与角色 | RBAC 矩阵 |

原型见 `prototype/index.html`。实现要求：Vue3 Composition API + TypeScript、API 集中 `src/api/`、路由权限、页面处理加载/成功/失败/空状态、重要操作二次确认、不得在前端决定风险等级或伪造审批结果。

---

## 12. 测试用例（23 条，V1.0.7 起；执行记录另见测试报告）

| 编号 | 场景 | 预期结果 |
|---|---|---|
| KYC-001 | 正常低风险申请 | 自动规则路径完成模拟开户 |
| KYC-002 | 缺少身份证反面 | 进入补件等待，不得开户 |
| KYC-003 | 证件过期 | 核验失败或人工复核 |
| KYC-004 | 申请姓名与证件姓名不一致 | 形成异常因素并进入人工处理 |
| KYC-005 | 身份核验接口超时 | 重试后降级为待人工核验，不得 PASS |
| KYC-006 | 名单疑似匹配 | 不自动认定命中，进入人工复核 |
| KYC-007 | 多个风险因素叠加 | 风险分数与因素正确汇总 |
| KYC-008 | DeepSeek 调用失败 | 可重试/降级，不伪造成功结果 |
| KYC-009 | 审核员退回补件 | 客户可补件并继续流程 |
| KYC-010 | 审核员拒绝 | 申请拒绝并保留意见 |
| KYC-011 | 审核员升级合规 | 生成合规待办并中断 |
| KYC-012 | 合规专员通过 | 恢复后进入模拟开户 |
| KYC-013 | 模拟开户超时 | 记录 `OPEN_FAILED`/待处理，不重复开户 |
| KYC-014 | 重复提交审批 | 幂等控制，不重复恢复 |
| KYC-015 | 客户访问他人申请 | 返回 403 |
| KYC-016 | 普通审核员提交合规任务 | 返回 403 |
| KYC-017 | 服务重启后恢复 | 按 `thread_id` 恢复正确检查点 |
| KYC-018 | 同一申请并发审批 | 申请级锁/租约阻止并发恢复 |
| KYC-019 | 上传不允许的文件类型 | 拒绝上传 |
| KYC-020 | 上传超大文件 | 拒绝上传 |
| KYC-021 | **V1.0.7**：上传格式合法但内容非教学证件样张的文件 | 标记 `NEEDS_REVIEW`，资料不齐 → 退回补件 / 人工核验，**不得自动开户**（补上「内容真实性」缺口） |
| KYC-022 | **V1.0.7**：上传匹配的教学样张（含证件过期 / 姓名不一致变体） | 字段由样张注入 `extracted_information`，按原规则分别走 FAIL / REVIEW / PASS，结论可复现 |
| KYC-023 | **V1.0.7**：注册演示账号 | 只创建 `CUSTOMER`、伪造 `role` 无效、重名拒绝、注册后能建申请且只能看本人申请 |

测试纪律：工作流测试必须使用新的 `application_id/thread_id`，避免旧 checkpoint 污染；故障测试覆盖模型失败、身份超时、名单不可用、开户超时、重复恢复；每条记录含环境、依赖版本、测试数据、预期与实际结果、截图或日志，不得只写「测试通过」。

---

## 13. 开发顺序（一次一个模块）

| # | 模块 | 主要交付 | 完成验证 |
|---|---|---|---|
| M0 | 工程底座 | requirements、包结构、`main.py` 装配 `/health`、pytest + conftest、`.env.example`、`.gitignore`、`git init`、清理 `config.py` 残留、修导入与懒加载 | `pytest` 空跑通过、服务可起、`GET /health` 200 |
| M1 | 数据层 | 14 张 ORM 表、建表脚本、虚构种子数据 | 建库建表成功；唯一约束生效 |
| M2 | 横切基础 | 统一响应、Token 鉴权与对象级授权、文件处理、日志、`auth.py` | KYC-015 / KYC-016 单测通过 |
| M3 | 申请与资料 | 草稿 CRUD、提交幂等、上传、完整性、补件 + API | KYC-002 / 019 / 020、重复提交防护 |
| M4 | 模拟服务与规则 | 3 个 mock（可注入故障）、资料提取、独立风险规则模块 | 边界 29/30、69/70 单测、KYC-007 / 008 |
| M5 | 父图骨架 | 编译 StateGraph、SQLite Checkpointer、条件边、直线流程 | CLI 用新 thread_id 跑通低风险与缺件路径，checkpoint 落库 |
| M6 | 子图与 Send | 3 子图填实、3 个并行 worker、reducer 汇总 | 结果数量、错误隔离、KYC-006 / 005 |
| M7 | 审批与恢复 | 两级 interrupt + Command(resume)、任务状态机、锁与幂等 | KYC-009~012、014、017、018 |
| M8 | 容错横切 | Retry/Timeout/降级、开户幂等、双存储对账 | KYC-013、服务不可用不默认放行 |
| M9 | 前端接入 | Element Plus、`src/api/`、路由权限、13 页 | 端到端三场景可演示 |
| M10 | 测试与交付 | 20 条执行记录、测试报告、部署 README、答辩材料 | `pytest` 全绿 + 前端 build 通过 + 现场演示 |

**TDD 纪律**：每个模块先写会失败的测试并看见它红，再写最少实现让它绿，最后重构；测试前写的业务代码一律删除。每模块结束必须能独立跑通并留下验证证据；计划变更先改计划再改代码。M5–M8 占评分 40 分，优先于前端视觉。

---

## 14. 验收与评分映射

| 评分项 | 分值 | 主要证据 |
|---|---|---|
| 需求分析与系统设计 | 10 | 本设计文档、架构图、ER 图、API 清单 |
| 基础业务功能 | 15 | M1–M3 可操作、数据持久化 |
| AI 应用能力 | 10 | 结构化提取、错误处理、辅助解释 |
| LangGraph 工作流 | 25 | M5–M6：父图、子图、并行、Reducer、持久化 |
| 人工审批与恢复 | 15 | M7：interrupt、Command(resume)、两级审批 |
| 系统集成与界面 | 10 | M9：前后端联通、进度可视化 |
| 测试与文档 | 10 | 20 条执行记录、测试报告、部署说明 |
| 项目答辩 | 5 | 现场演示与技术解释 |

**验收底线（10 条，不可用其他得分抵消）**：能创建申请；能上传并检查资料；能启动工作流；至少 2 个独立业务子图；至少 3 个可独立执行的审核任务；实现人工审批中断；实现 Command(resume) 恢复；实现 Checkpointer；实现两级审批；能展示最终审核结果。

**必须现场演示的 3 个场景**：① 低风险正常开户；② 高风险升级审核（ESCALATE → 合规 APPROVE → 开户）；③ 异常服务处理（身份核验超时 → 重试 → 降级人工，证明未直接放行）。

---

## 15. 变更记录与开放问题

| 版本 | 日期 | 变更 |
|---|---|---|
| V1.0 | 2026-11-11 | 初始版本：合并 6 份源文档、裁决 14 处冲突、固化状态/接口/表/用例/开发顺序 |
| V1.0（冻结） | 2026-11-11 09:45 | 用户逐项确认三项待决事项，本文件冻结为开发基线，不再随实现讨论漂移 |
| V1.0.1（流程） | 2026-11-11 09:57 | 用户确认单人开发，取消第 2 步 git 分支/worktree 隔离；规格内容不变，仅调整工程流程表述 |
| V1.0.2（澄清） | 2026-11-11 12:19 | 用户明确双存储边界：客户与业务事实只进 MySQL，interrupt / resume 快照只进 SQLite Checkpointer。§6.3 重写为职责边界表；`config.py` 默认业务库由 SQLite 纠偏为 MySQL（无明文口令）。规格原则不变，属实现纠偏与表述强化 |
| V1.0.3（补列） | 2026-11-11 15:2x | **用户裁决补齐 M3 的两处表结构缺口**：`kyc_application` 增 `applicant_name / age / occupation / phone_masked / address`（申请级表单快照，满足 SRS FR-001-03），`kyc_document` 增 `file_size`（满足 FR-002-07）。表数仍为 14、状态编码/接口契约/裁决 14 条**全部不变**；影响范围：§6.1 字段清单、`database_design.md`、ORM 模型、建表脚本（幂等补列）、`ApplicationOut` / `DocumentOut`、M3 service、`docs/SRS.md` FR 对照。敏感字段仍只存教学编码 / 脱敏值，不存完整手机号 |
| V1.0.4（补列） | 2026-11-11 17:1x | **M7 两级审批所需字段落地**：`kyc_application` 增 `current_review_stage`（§5.3 早已要求用它区分一级/合规等待，此前表结构漏列）、`review_lock_owner` / `review_lock_expires_at`（`application_id` 级租约锁，§14 并发要求）；`kyc_review_task` 增 `decision` / `completed_at` / `resume_request_id`（06 详设 §8.4 的恢复请求 ID）。共 6 列，走 `database/init_db.py` 的幂等 ALTER。**不变项**：表数仍 14、7 个申请状态不变（合规等待复用 `WAITING_REVIEW`）、两级决定枚举不变、接口路径不变。影响范围：本节表结构、`database_design.md`、ORM 模型、`docs/workflow_design.md` §13 |
| V1.0.7（体验修复 + 内容校验） | 2026-11-12 | **用户实测反馈 4 个问题的规格修订**（详见 `docs/PLAN_M11.md`）：① §7.2 接口 23 → **24 条**，新增 `POST /api/auth/register`（只建 `CUSTOMER`、角色后端固定、不采集真实 PII、不返回 Token、同步创建虚构 `kyc_customer` 档案）；② §10 新增**教学模拟证件内容校验**：内置虚构样张按 SHA-256 确定性识别 + `doc_type` 匹配，`ACCEPTED` 才把样张字段注入 `extracted_information`，未识别 `NEEDS_REVIEW` 转人工 / 退回补件，绝不默认 PASS；`check_completeness` 增加 `review_status` 门禁，历史 `PENDING` 资料按「历史演示数据」保留推定口径；③ §12 用例 20 → **23 条**（KYC-021 内容非证件、KYC-022 样张识别、KYC-023 注册）；④ §11 登录页内增注册切换与 2×2 演示账号卡片，**仍为 13 页**。**不变项（硬约束全部保留）**：14 张表、不新增表/列、不新增依赖、7 个申请状态、两级审批枚举、双存储边界、大模型不决定风险分数/开户结论、全部虚构数据、不接真实证件与真实核验/OCR 服务、OCR 成功 ≠ 身份真实。影响范围：§7.2 / §10 / §11 / §12 / 本节、`docs/workflow_design.md` §11、`docs/PLAN_M11.md`、`README.md`、后端 `api/auth.py` / `services/document_service.py` / `workflow/nodes.py` / `integrations/`、前端 `Login.vue` / `api/auth.ts` / 资料上传页、相关测试夹具（约 10 个文件） |

| V1.0.6（接口补口 + 落地澄清） | 2026-11-11 18:2x | **M9 前端联调所需的接口补齐与两个启动点接线**：§7.2 接口 22 → 23 条（新增 `GET /users`，为「用户与角色」页提供真实 RBAC 数据，避免前端写死矩阵伪造权限信息）；`workflows/status`、`workflows/events`、`review-detail`、`accounts`、`statistics`、`audit-logs` 由空壳/501 转为真实实现；`/reviews/pending` 补齐为契约路径（与 `/reviews` 同一处理函数）；`/report` 从 501 占位转为实现（未完成时 `phase=IN_PROGRESS` 且 `decision=null`，**不伪造结论**）；`ApplicationOut` 暴露 M8 已落库的结论字段（列表页「申请状态/账户状态分两列」的数据来源）；**启动接线**：`submit`（本次真的从 DRAFT 迁移才启动）与 `materials`（补件后刚好齐全才重跑）经 `services/workflow_service.start_after` 启动工作流，响应新增 `workflow_start` 字段（STARTED/SKIPPED/FAILED，启动失败不抛 500、由对账兜底）。**不变项**：14 张表、7 个申请状态、账户 4 态、两级决定枚举与既有路径语义不变。影响范围：本节接口清单、`docs/frontend_integration.md`、前端 `src/api/*`、`docs/PLAN_M9.md`

| V1.0.5（补列 + 落地澄清） | 2026-11-11 17:5x | **M8 容错与对账所需字段落地，并补齐 M5~M7 的结论落库缺口**：`kyc_application` 增 `final_decision` / `decision_reason` / `account_status`（§5.3 早已要求"结论落库、分别展示"，此前只写进图状态，业务库无法自证，双存储对账因此没有判据）；`kyc_account` 增 `failure_reason` / `updated_at`（`OPENING` 悬空判定要看最后一次状态变化）。共 5 列，走 `database/init_db.py` 幂等 ALTER。同时明确账户状态四态全部启用（`NOT_OPENED → OPENING → OPENED | OPEN_FAILED`），`OPENING` 表示"请求已发出、结果未知"，是开户超时后"先查外部再决定是否重发"的唯一判据。**不变项**：表数仍 14、7 个申请状态不变、两级决定枚举与接口路径不变。影响范围：本节表结构、`database_design.md`、ORM 模型、`docs/workflow_design.md` §14、`docs/PLAN_M8.md`

**确认结果（用户已逐项确认）**：
1. §0.2 主题分权基线**认可**，包括把 06 提升为工作流章节的强制基线。
2. §0.3 的 **14 条裁决全部保留**，重点四项均确认：不加 `WAITING_COMPLIANCE`、补件走业务接口重启校验、测试用例扩到 20 条、采用 14 张表。
3. 格式**仅保留仓库内 Markdown**，不另出 Word 版。

**冻结后的规则**：实现与本文件不一致时，以实现为准的错误处理方式是「改实现」，不得改规格；确需改规格，先在本文件新增版本行并说明影响范围，再同步 `docs/PLAN_M0.md` 及后续实施计划。

**尚未确定、不阻塞 M0–M4**：风险因素具体分值的最终标定、DeepSeek 备用模型策略、Mock 服务故障注入开关的暴露方式。以上在对应模块开工前由该模块计划明确。
