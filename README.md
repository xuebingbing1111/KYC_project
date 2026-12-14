# 基于 LangGraph 的金融 KYC 智能开户与合规审核系统

[![Python 3.13](https://img.shields.io/badge/Python-3.13-blue)](https://www.python.org/) [![FastAPI](https://img.shields.io/badge/FastAPI-0.162-green)](https://fastapi.tiangolo.com/) [![Vue 3](https://img.shields.io/badge/Vue-3-brightgreen)](https://vuejs.org/) [![LangGraph](https://img.shields.io/badge/LangGraph-1.2-purple)](https://github.com/langchain-ai/langgraph) [![License: MIT](https://img.shields.io/badge/License-MIT-yellow)](LICENSE)

> **语言 / Language**：[中文](README.md) · [English](README.en.md)

教学实训项目：客户提交开户申请与资料，系统执行身份核验、名单筛查、画像异常与风险评估，
需要人工判断的申请进入**两级审批**（KYC 审核员 → 合规主管，基于 LangGraph 的
`interrupt` / `Command(resume)` 实现），审批通过后调用模拟开户接口并归档。
前后端完整联通，业务数据有真实闭环。

> **⚠️ 教学模拟声明**：本项目全部使用虚构客户、模拟证件、虚构名单与模拟核验 / 开户服务。
> 风险阈值与名单仅用于教学演示，不代表任何金融机构的实际规则，
> **不得用于真实客户准入决策**，也请勿接入任何真实证件、真实核验或真实开户服务。

---

## 🎬 演示截图

以下截图来自**本地实际运行**（虚构演示数据，无真实个人信息），由 [`frontend/scripts/capture_screenshots.mjs`](frontend/scripts/capture_screenshots.mjs) 自动生成，数据均来自真实后端接口而非 mock。按角色与业务流程分组：

### 公开门户与登录

| 产品门户（未登录） | 登录页 |
|:---:|:---:|
| <img src="docs/screenshots/00-portal.png" alt="产品门户" width="420"> | <img src="docs/screenshots/01-login.png" alt="登录页" width="420"> |

### 客户端：申请 → 资料 → 进度 → 结果

| 申请列表 | 新建申请 |
|:---:|:---:|
| <img src="docs/screenshots/02-customer-list.png" alt="申请列表" width="420"> | <img src="docs/screenshots/03-customer-form.png" alt="新建申请" width="420"> |

| 资料上传 | 办理进度 | 审核结果 |
|:---:|:---:|:---:|
| <img src="docs/screenshots/04-customer-documents.png" alt="资料上传" width="300"> | <img src="docs/screenshots/05-customer-progress.png" alt="办理进度" width="300"> | <img src="docs/screenshots/06-customer-result.png" alt="审核结果" width="300"> |

### 审核端：待办 → 工作台 → 历史

| 审核待办队列 | 审核工作台 | 审核历史 |
|:---:|:---:|:---:|
| <img src="docs/screenshots/07-review-queue.png" alt="审核待办" width="300"> | <img src="docs/screenshots/08-review-workbench.png" alt="审核工作台" width="300"> | <img src="docs/screenshots/09-review-history.png" alt="审核历史" width="300"> |

### 管理端：统计 → 审计 → 用户 → 基线

| 统计面板 | 审计日志 |
|:---:|:---:|
| <img src="docs/screenshots/10-admin-statistics.png" alt="统计面板" width="420"> | <img src="docs/screenshots/11-admin-audit.png" alt="审计日志" width="420"> |

| 用户与角色 | 状态模型与基线说明 |
|:---:|:---:|
| <img src="docs/screenshots/12-admin-users.png" alt="用户与角色" width="420"> | <img src="docs/screenshots/13-baseline.png" alt="基线说明" width="420"> |

### 个人中心（M12 新增）

| 个人信息 / 头像 |
|:---:|
| <img src="docs/screenshots/14-profile.png" alt="个人中心" width="680"> |

---

## 目录结构

```
kyc_project_github/
├── backend/                    # FastAPI + LangGraph 后端
│   ├── main.py                 # 应用装配（路由 / 中间件 / 统一异常）
│   ├── config.py               # 配置（从环境变量读取，读 backend/.env）
│   ├── api/                    # 24 个 HTTP 接口
│   ├── schemas/  models/       # Pydantic 模型 / 14 张 ORM 表
│   ├── services/               # 申请、资料、审批、账户、报告、对账、注册
│   │   └── rules/risk_rules.py # 独立确定性风险规则模块
│   ├── workflow/               # 父图 + 身份/名单/画像 3 个子图 + SQLite Checkpointer
│   ├── integrations/           # 教学模拟服务：身份 / 名单 / 开户 / 证件样张检验
│   │   └── data/               # 5 张虚构证件样张 PNG + 登记表（教学模拟）
│   ├── database/               # init_db（幂等建表）/ seed（虚构演示数据）
│   ├── scripts/                # CLI：工作流 / 检查点 / 对账 / 重新生成样张
│   ├── tests/                  # pytest 252 条
│   └── utils/                  # JWT+bcrypt / 容错重试 / 日志脱敏
├── frontend/                   # Vue 3 + TypeScript 前端（已扁平化，无中间层）
│   ├── src/{api,views,components,router,stores,constants,styles}
│   │   # M12 新增：Portal.vue / Profile.vue / UserAvatar.vue / api/me.ts
│   ├── public/teaching-samples/  # 资料上传页可下载的 5 张教学样张
│   ├── package.json / package-lock.json
│   └── scripts/                # 可选：13 页截图脚本
├── database/
│   ├── schema.sql              # MySQL 8.x：14 张表 DDL（无业务数据）
│   └── README.md               # 双存储说明与初始化方式
├── docs/DESIGN.md              # 开发设计文档（V1.0.9，规格基线）
├── storage/{documents,reports}/# 运行时上传件目录（仅 .gitkeep，不入库）
├── .env.example                # 环境变量模板（占位值，无密钥）
├── .gitignore                  # 排除数据 / 密钥 / 运行时产物
├── LICENSE                     # MIT
├── README.md / README.en.md    # 本文档（中文 / 英文）
├── docs/screenshots/           # README 演示截图（15 张，真实运行）
└── .capture_sessions.json      # 截图用登录态（临时文件，不提交）
```

---

## 快速开始

### 环境要求

| 依赖 | 版本 |
|---|---|
| Python | 3.13（建议用 `venv` 或 conda 建独立环境） |
| Node.js | 22+ |
| MySQL | 8.x |
| DeepSeek API Key | 可选；仅资料提取与报告生成使用，缺失时自动降级 |

### 1. 建库

MySQL 业务库**没有单文件**，用随仓库提供的 DDL 或脚本建表：

```bash
mysql -u root -p < database/schema.sql     # 方式 A：直接建库 + 14 张表
# 或
python -m backend.database.init_db         # 方式 B：ORM 幂等建表 + 补列（推荐）
```

库名统一为 **`kyc_project`**（与 `config.py` 默认值、`.env.example` 一致）。

### 2. 配置环境变量

```bash
# Linux / macOS
cp .env.example backend/.env
# Windows（CMD）
copy .env.example backend\.env
```

`config.py` 固定从 `backend/.env` 读取。**`.env` 已被 `.gitignore` 忽略，请勿提交真实口令或 API Key。**

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | `mysql+pymysql://<user>:<password>@<host>:3306/kyc_project` |
| `SECRET_KEY` | JWT 签名密钥，正式环境必须换成随机值 |
| `DEEPSEEK_API_KEY` | 可选，只从环境变量读取 |
| `CHECKPOINT_DB` | SQLite 检查点路径，默认 `./workflow_checkpoint.db`（运行时自动生成） |
| `STORAGE_DIR` | 上传件目录，默认 `./storage` |
| `MOCK_FAIL_MODE` | 教学故障注入：`NONE / TIMEOUT / UNAVAILABLE / OPEN_FAIL / AI_FAIL` |

### 3. 安装依赖并生成演示数据

```bash
python -m pip install -r backend/requirements.txt
python -m backend.database.seed        # 4 个虚构演示账号 + 虚构申请 + 教学模拟名单（幂等）

cd frontend
npm install
cd ..
```

### 4. 启动（两个终端）

```bash
# 终端 1：后端（项目根目录执行）
python -m uvicorn backend.main:app --reload --port 8000
curl http://127.0.0.1:8000/health        # 应返回 {"code":0, ...}
```

```bash
# 终端 2：前端
cd frontend
npm run dev
```

浏览器打开 **http://localhost:5173**（Vite 会把 `/api` 代理到后端 8000）。

**未登录**会先看到公开产品门户 `/portal`（能力介绍 + 静态控制台预览，不展示业务数据）；右上角与页面中部都有登录入口。登录后访问根路径按角色自动跳各自工作台，右上角变成 hover 自动展开的用户下拉。

---

## 使用指南

### 演示账号（密码统一 `123456`）

| 账号 | 角色 | 用途 |
|---|---|---|
| `cust_demo` | CUSTOMER | 创建/提交申请、上传资料、补件 |
| `reviewer_demo` | KYC_REVIEWER | 一级审批（APPROVE / REJECT / RETURN / ESCALATE） |
| `officer_demo` | COMPLIANCE_OFFICER | 二级合规复核 |
| `admin_demo` | ADMIN | 统计面板、审计日志、用户管理 |

登录页可点 **「注册」** 创建自己的演示账号：只创建 `CUSTOMER` 角色、不采集真实身份信息，
注册成功后自动登录。审核与管理角色请使用上方演示账号。

**右上角用户中心**：鼠标悬停展开「个人信息 / 我的工作台 / 基线说明 / 退出登录」。个人信息页 `/me` 可查看本人申请概览；头像支持 8 个教学模拟预设，或**上传自定义图片**（仅 JPG/PNG、≤1MB；系统不做图片内容审核，请勿上传真实人脸照片或含个人敏感信息的图片），自定义优先、可移除回退。

### ⚠️ 上传资料必须使用教学模拟样张

随便上传一张图片**不会**被当作身份证。系统内置 5 张由脚本生成的虚构证件样张，
在「资料上传」页可直接下载，按对应类型上传：

| 样张 | 效果 |
|---|---|
| 身份证正面 / 反面 / 地址证明（正常） | 走完自动流程 |
| 身份证正面（证件过期） | 转人工审核（KYC-003） |
| 身份证正面（姓名不一致） | 转人工审核（KYC-004） |

上传时按 SHA-256 确定性识别并校验资料类型是否匹配，命中才把样张里的虚构字段注入核验输入；
未识别一律 `NEEDS_REVIEW` → 退回补件 / 人工核验，**绝不默认 PASS**。
这是确定性样张识别，**不是 OCR、不是证件真伪鉴定，也不接任何真实核验服务**。
样张已随仓库分发；如需重新生成：`python -m backend.scripts.gen_teaching_samples`（零新增依赖）。

### 典型场景

| 场景 | 操作 | 预期 |
|---|---|---|
| 低风险正常开户 | 用正常样张，用途充足、信息一致 | 自动评分 LOW → 模拟开户 → `COMPLETED` |
| 高风险升级审核 | 短用途 / 年龄职业缺失 | 一级 ESCALATE → 二级中断 → 合规复核 |
| 服务降级 | `.env` 设 `MOCK_FAIL_MODE=TIMEOUT` | 重试超限 → `UNAVAILABLE` → 转人工，不放行 |
| 随便传一张非证件图 | 上传任意合法 JPG/PNG 声明为身份证 | `NEEDS_REVIEW` → 资料不齐 → 退回补件 |
| 换张样张切分支 | 上传「过期」或「姓名不一致」样张 | 字段由样张注入 → 转人工审核 |

### 测试

```bash
python -m pytest backend/tests -q        # 后端 252 条
cd frontend && npm run test:run          # 前端 26 条
cd frontend && npm run build             # 类型检查 + 生产构建
```

---

## 技术架构与工作原理

- **Vue 3 + TypeScript + Element Plus + Pinia + Axios** ／ **FastAPI + Pydantic + SQLAlchemy**
- **MySQL 8.x** 存业务事实（14 张表），**SQLite Checkpointer** 存工作流中断与快照，两者物理分离、不共享事务
- **LangGraph 1.x**：父图 + 3 个子图，`Send` 派发 3 个并行任务；`thread_id = application_id`
- **DeepSeek**（OpenAI-compatible）只做提取与报告辅助，**不决定风险分数或开户结论**；分数由独立规则模块确定性计算并记版本

```
提交申请 + 资料
  → 教学样张内容校验（未识别 → 退回补件 / 人工）
  → 提取（样张虚构字段 + 表单快照，无 OCR）
  → 完整性检查 → 并行：身份子图 / 名单子图 / 画像子图
  → 确定性规则评分（LOW 0-29 / MEDIUM 30-69 / HIGH 70-100）
  → LOW 自动开户；其余 interrupt 等一级审批 → 可升级二级复核
  → 幂等模拟开户 → 落结论 → 归档 COMPLETED，全程事件与审计可查
```

更完整的规格、状态编码、接口契约、测试用例与关键设计决策见 [`docs/DESIGN.md`](docs/DESIGN.md)。

---

## 本仓库不包含什么（安全与体积）

为适合上传到 GitHub，以下内容**按设计不入库**，克隆后按上面步骤重建即可：

| 不入库 | 原因 / 重建方式 |
|---|---|
| `backend/.env` | 含数据库口令与 API Key；复制 `.env.example` 填写 |
| MySQL 业务数据、演示账号数据 | `python -m backend.database.seed` 重建（全部虚构） |
| `workflow_checkpoint.db*`（含 WAL/SHM） | 运行时工作流快照，程序启动自动创建 |
| `storage/` 下的上传件与报告 | 运行时产物，仅保留 `.gitkeep` |
| `node_modules/`、`dist/`、`__pycache__/`、`.pytest_cache/` | 依赖与构建缓存，`npm install` / `pip install` 重建 |
| 课程原始 docx、`PLAN_M0~M11` 开发过程文档、运行截图 | 精简版只保留 `DESIGN.md` 与测试依赖的 `workflow_design.md` |

另外：`docs/DESIGN.md` 中提到的低保真原型 `prototype/index.html` 未随本精简仓库分发。

---

## 注意事项

- 全部数据虚构，名单与阈值均标注「教学模拟」；**禁止接入真实核验 / 开户服务**
- 密钥只放 `.env`；演示 Token 仅限课堂环境，生产环境不得使用
- `MOCK_FAIL_MODE` 演示完记得改回 `NONE`
- 常用排障：审批卡住看 `python -m backend.scripts.inspect_checkpoint <app_id>`；
  数据与图不一致看 `python -m backend.scripts.reconcile`

## 文档索引

| 文档 | 内容 |
|---|---|
| [`README.md`](README.md) | 本文件：安装、启动、使用、安全约定 |
| [`docs/DESIGN.md`](docs/DESIGN.md) | 冻结规格 V1.0.9：状态编码、29 条接口、14 张表、23 条用例、设计决策 |
| [`docs/workflow_design.md`](docs/workflow_design.md) | 工作流节点与容错设计（3 条测试用例读它做节点名一致性校验，故随仓库保留） |
| [`docs/workflow_design.md`](docs/workflow_design.md) | 工作流节点与容错设计（3 条测试用例读它做节点名一致性校验，故随仓库保留） |
| [`database/README.md`](database/README.md) | 双存储边界、建库方式、为什么没有单文件数据库 |
| [`frontend/README.md`](frontend/README.md) | 前端目录速览与常用命令 |

## License

[MIT](LICENSE) © 2026 KYC Teaching Project Contributors（如需署名，请自行替换版权人）
