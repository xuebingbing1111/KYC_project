# 工作流设计（M5 父图骨架 + M6 子图与并行 + M7 两级审批）

> 教学模拟项目：全部客户、证件、名单与核验/开户服务均为虚构，风险阈值与名单仅用于演示。
> 本文与 `backend/workflow/` 代码一一对应；节点名取自 `graph.NODE_NAMES`，改名必须同步本文。

## 1. 范围

- **M5 交付**：可编译的父图骨架、SQLite Checkpointer（`thread_id = application_id`）、
  条件路由、前段/风险/收尾节点、事件记录与 CLI。
- **M6 交付**：三个真实子图（身份 6 节点 / 名单 5 节点 / 画像 4 节点）、
  `parallel_dispatch` + `fan_out_parallel`（3 个 `Send`）+ 三个并行 worker、
  失败隔离与降级、核验/筛查明细幂等落库。
- **M7 交付**：两级人工审批（`manual_review` / `compliance_review` 两个 `interrupt` 节点）、
  `Command(resume)` 恢复、审核任务幂等、申请级租约锁、`INTERRUPTED/RESUMED` 事件、
  审批审计与检查点查看工具（见 §13）。
- **不含**：`kyc_account` 落库与对账（M8）、RetryPolicy / 超时重试（M8）、前端联调（M9）。
  `anomaly_check_worker` 按 06 详设做**worker 内联纯规则**，不单独建子图。

## 2. 父图拓扑（M7）

```
START
  │
  ▼
validate_application ──── 申请不存在 / 状态不允许 ────> END（workflow_status=FAILED）
  │ 合法（SUBMITTED / WAITING_CUSTOMER / PROCESSING）→ 置 PROCESSING
  ▼
extract_documents                结构化组装（无 OCR）
  ▼
check_document_complete          复用 document_service.check_completeness
  ├── 缺件 ──> request_materials ──> END（申请置 WAITING_CUSTOMER）
  ▼ 齐全
identity_subgraph                真实身份子图（6 节点）→ 幂等写 kyc_verification
  ▼
parallel_dispatch                只写步骤与事件（**不返回 Send**）
  │  条件边 fan_out_parallel 返回 3 个 Send
  ├──> sanctions_screening_worker   名单子图（5 节点）→ 幂等写 kyc_screening
  ├──> customer_profile_worker      画像子图（4 节点）
  └──> anomaly_check_worker         异常/矛盾内联规则
  ▼（三条边同指汇聚点，三路全部完成后只执行一次）
aggregate_results                四类结果 + 三路任务数 + 降级标记的完整性校验
  ▼
calculate_risk                   risk_rules.assess + 写 kyc_risk_assessment
  ▼
route_risk_status
  ├── LOW + 身份 PASS + 名单 NO_MATCH ──> generate_report
  └── 其余 ──> manual_review  ★ interrupt #1（一级人工）
                 │  route_manual_review
                 ├── APPROVE  ──> generate_report
                 ├── REJECT   ──> finalize_reject ──> END
                 ├── RETURN   ──> request_materials ──> END
                 └── ESCALATE ──> compliance_review  ★ interrupt #2（合规）
                                    │  route_compliance_review
                                    ├── APPROVE ──> generate_report
                                    ├── REJECT  ──> finalize_reject ──> END
                                    └── RETURN  ──> request_materials ──> END
  ▼
generate_report ──> mock_open_account
                      ├── OPENED ──> archive_result ──> END
                      └── 失败/超时 ──> account_exception ──> END
```

**为什么 `Send` 不在节点里返回**：LangGraph 要求节点返回值是状态字典，
把 `Send` 列表当节点返回值会抛 `InvalidUpdateError: Expected dict, got [Send(...)]`（已实测）。
所以拆成两步：`parallel_dispatch` 是普通节点（写步骤/事件），
`fan_out_parallel` 是**条件边路由函数**（返回 `Send`），`add_conditional_edges` 用它分发。

## 3. 节点职责

| 节点 | 前置 | 处理 | 输出 |
|---|---|---|---|
| `validate_application` | 入口只有 application_id | 校验存在与状态，条件更新置 `PROCESSING`，装载最小化客户上下文 | `customer_* / account_type / workflow_status` |
| `extract_documents` | 校验通过 | 读资料元数据 + 申请表单快照，生成结构化字段（无 OCR） | `uploaded_documents / extracted_information` |
| `check_document_complete` | 提取完成 | 调 `document_service.check_completeness` | `document_complete / missing_documents` |
| `request_materials` | 缺件或审核退回 | `PROCESSING → WAITING_CUSTOMER`，写缺失清单 | `workflow_status / decision_reason` |
| `identity_subgraph` | 资料齐全 | 调身份子图（6 节点），幂等写 `kyc_verification` | `identity_result / identity_status` |
| `parallel_dispatch` | 身份核验完成 | 只记录「已派发三路」，**不返回 Send** | `current_step / processing_logs` |
| `sanctions_screening_worker` | 由 Send 派发 | 调名单子图（5 节点），幂等写 `kyc_screening` | `screening_result / screening_status` |
| `customer_profile_worker` | 由 Send 派发 | 调画像子图（4 节点） | `customer_profile_result` |
| `anomaly_check_worker` | 由 Send 派发 | 内联确定性规则：字段缺失 / 年龄区间 / 身份 FAIL / 姓名不一致 | `anomaly_result` |
| `aggregate_results` | 三路全部结束 | 校验四类结果、三路任务数、`degraded` 标记，任一不满足标 `NEEDS_MANUAL` | `parallel_results / error_messages` |
| `calculate_risk` | 汇总完成 | 因素编码 → `risk_rules.assess` → 落 `kyc_risk_assessment` | `risk_score / risk_level / risk_factors / rule_version` |
| `generate_report` | 自动通过路径 | 组装报告摘要，`final_decision=APPROVED` | `final_report / decision_reason` |
| `mock_open_account` | 已有批准结论 | `mock_account_api.open_account`（application_id 幂等） | `account_status / account_reference` |
| `archive_result` | 开户 OPENED | 申请置 `COMPLETED`（`kyc_account` 落库留 M8） | `workflow_status=COMPLETED` |
| `account_exception` | 开户失败/超时 | 申请同样 `COMPLETED`，保留 `OPEN_FAILED`，标注需对账 | `workflow_status / decision_reason` |
| `manual_review` | 需人工 | 幂等置 `WAITING_REVIEW` + `current_review_stage` → `interrupt(payload)` 暂停 | `manual_review_decision / review_history` |
| `compliance_review` | 一级 `ESCALATE` | 同上，但 `allowed_decisions` 只有三种（无 `ESCALATE`），payload 带一级意见 | `compliance_review_decision / review_history` |
| `finalize_reject` | 任一级 `REJECT` | 归档 `COMPLETED` + `final_decision=REJECTED` + `account_status=NOT_OPENED`，**不调用开户** | `final_decision / workflow_status` |

**`finalize_reject` 的接线变化**：M5 就实现了它但图上没有边（当时没有人工入口，接上就是不可达节点）。
M7 接上 `REJECT` 分支后它才真正可达，所以同批注册进图并写进 `NODE_NAMES`。

## 4. 条件路由（含兜底）

| 路由函数 | 条件 | 目标 |
|---|---|---|
| `route_after_validate` | `workflow_status == PROCESSING` | `extract_documents` |
| `route_after_validate` | 其余（含字段缺失） | `END` |
| `route_document_status` | `document_complete is True` | `identity_subgraph` |
| `route_document_status` | 其余 | `request_materials` |
| `fan_out_parallel` | 恒返回 3 个 `Send`（payload 见 §6.3） | 三个 worker |
| `route_risk_status` | 标记 `NEEDS_MANUAL` | `manual_review` |
| `route_risk_status` | 身份非 `PASS` | `manual_review` |
| `route_risk_status` | 名单非 `NO_MATCH` | `manual_review` |
| `route_risk_status` | 等级非 `LOW` | `manual_review` |
| `route_risk_status` | 以上都不命中 | `generate_report` |
| `route_account_result` | `account_status == OPENED` | `archive_result` |
| `route_account_result` | 其余（失败/超时/缺失） | `account_exception` |
| `route_manual_review` | `manual_review_decision == APPROVE` | `generate_report` |
| `route_manual_review` | `REJECT` | `finalize_reject` |
| `route_manual_review` | `RETURN` | `request_materials` |
| `route_manual_review` | `ESCALATE` | `compliance_review` |
| `route_manual_review` | 空值 / 非法值 | **抛 `ValueError`**（fail-loud，不静默放行） |
| `route_compliance_review` | `compliance_review_decision == APPROVE` | `generate_report` |
| `route_compliance_review` | `REJECT` | `finalize_reject` |
| `route_compliance_review` | `RETURN` | `request_materials` |
| `route_compliance_review` | 空值 / 非法值 / `ESCALATE` | **抛 `ValueError`**（合规是最后一级） |

设计原则：**只有明确的好结果才继续自动流程**。缺字段、服务不可用、疑似匹配、
结果不完整、分支降级全部走安全侧，宁可多一次人工，也不自动放行。

审批路由为什么「非法就抛错」而不是兜底转人工：审批服务已经先按
`allowed_decisions` 校验过一遍，能走到路由的非法值只可能来自绕过接口直接
`Command(resume)` 的调用。静默兜底会把调用方的 bug 伪装成「正常转人工」；
抛错会让图失败、申请停在待审状态，人工仍可接管，也不会误放行。

## 5. KYCState 字段与写入责任

| 字段组 | 字段 | 写入节点 |
|---|---|---|
| 标识 | `application_id`（同时是 thread_id）、`customer_id` | 入口 / `validate_application` |
| 客户上下文 | `customer_name`、`customer_info`（年龄/职业/脱敏手机号/用途长度/资料数）、`account_type`、`account_purpose` | `validate_application` |
| 资料 | `uploaded_documents`、`extracted_information`、`document_complete`、`missing_documents` | `extract_documents`、`check_document_complete` |
| 身份 | `identity_result/status` | `identity_subgraph` |
| 名单 | `screening_result/status` | `sanctions_screening_worker` |
| 画像 | `customer_profile_result` | `customer_profile_worker` |
| 异常 | `anomaly_result` | `anomaly_check_worker` |
| 并行汇总 | `parallel_results`（reducer 追加） | 三个 worker 各一条任务记录 + `aggregate_results` 的完整性摘要 |
| 风险 | `risk_score`、`risk_level`、`risk_factors`、`rule_version` | **只有** `calculate_risk` |
| 审核 | `current_review_stage`、`current_review_payload` | `manual_review` / `compliance_review`（暂停时写入） |
| 审批结论 | `manual_review_decision`、`compliance_review_decision` | 对应审批节点（恢复后写入，只写自己那一级） |
| 审批历史 | `review_history`（reducer 追加） | 两级审批节点，每次恢复追加一条 |
| 流程 | `current_step`、`workflow_status`、`processing_logs`、`error_messages` | 顺序节点；**并行 worker 不写 `current_step`** |
| 轮次 | `run_token`（每轮 `validate_application` 重新生成） | `validate_application`；worker 把它随任务记录写回 |
| 结果 | `final_decision`、`decision_reason`、`account_status`、`account_reference`、`final_report` | 报告 / 开户 / 归档节点 |

列表字段统一用 `reducers.append_list`（即 `operator.add`）合并，单值字段只允许一个节点写。

**并行冲突的实测教训**：三个 worker 同时写 `current_step` 会抛
`InvalidUpdateError: At key 'current_step': Can receive only one value per step`。
所以 worker 只写自己的结果键 + `parallel_results` + `error_messages`（后两个是 reducer 字段），
`current_step` 由顺序节点与 `aggregate_results` 写；`test_workers_do_not_write_decision_fields`
用 AST 静态扫描守住 `risk_score / risk_level / final_decision / account_status` 不被 worker 触碰。

**重跑的轮次隔离**：`parallel_results` 是追加 reducer，同一 `thread_id` 重跑时旧记录仍在状态里。
若聚合节点不区分轮次，上一轮的一条 `degraded` 记录会让这条申请**永远**走人工。
因此 `validate_application` 每轮生成新的 `run_token`，worker 把它写进任务记录，
`aggregate_results` 只统计与当前 `run_token` 相同的条目（`test_stale_degraded_entry_is_ignored` 守）。

## 6. 子图设计（M6）

三张子图都在 `backend/workflow/subgraphs/<name>/` 下，四件套：
`*_state.py`（私有 State）、`*_nodes.py`（节点）、`*_routers.py`（结论判定）、
`*_graph.py`（编译 + `run_*_subgraph()`）。
**编译时不挂 checkpointer**：子图由父图节点/worker 在进程内直接调用，
持久化只发生在父图的 SQLite Checkpointer 上（双存储边界，DESIGN §6.3）。
子图全部是**纯函数**，不读库不写库，因此可脱离数据库单测。

### 6.1 身份子图（06 详设 §5.1）

| 节点 | 处理 | 输出 |
|---|---|---|
| `normalize_identity` | 去空白、布尔化「是否过期」 | `normalized_identity` |
| `validate_id_fields` | 姓名 / 证件姓名 / 掩码证件号是否齐全 | `field_validation` |
| `check_expiration` | 证件有效期 vs 业务日期（教学推定值） | `expiration_status` |
| `compare_application` | 申请姓名与证件姓名是否一致 | `consistency_result` |
| `mock_identity_verify` | 调 `mock_identity_api.verify_identity` | `provider_result` |
| `generate_identity_result` | 汇总为可解释状态 | `identity_result / identity_status` |

结论合成（`identity_routers.decide_identity_status`）**只允许向保守方向修正**：
服务给 `FAIL / REVIEW / UNAVAILABLE` 一律照抄；服务给 `PASS` 但字段不全 → `REVIEW`、
证件过期 → `FAIL`、姓名不一致 → `REVIEW`；未知值 → `REVIEW`。**永不升级为 PASS**。

### 6.2 名单子图（06 详设 §5.2）

| 节点 | 处理 | 输出 |
|---|---|---|
| `load_mock_list` | 读版本化虚构名单（缺失直接报错，不当无匹配） | `candidate_pool / list_version` |
| `normalize_candidate` | 待查姓名与候选姓名同一套标准化 | `normalized_name / normalized_candidates` |
| `match_candidates` | 复用 `mock_screening_api.match_candidates`（阈值 0.6、降序、最多 3 条） | `candidate_matches` |
| `analyze_match` | 汇总阈值 / 候选数 / 最高相似度作为证据 | `match_analysis` |
| `generate_screening_result` | 以 `screen_name()` 结论为基准合成三态 | `screening_result / screening_status` |

`POSSIBLE_MATCH` 只代表**需人工核实的候选**，不代表真实命中；相似度不得直接触发自动拒绝。
姓名为空或服务不可用 → `UNAVAILABLE`（**绝不 `NO_MATCH`**）。

### 6.3 画像子图（06 详设 §5.3）

| 节点 | 处理 | 输出 |
|---|---|---|
| `extract_profile_features` | 年龄 / 职业 / 账户类型 / 资料数 | `profile_features` |
| `analyze_account_purpose` | 用途长度 vs `PURPOSE_MIN_LENGTH`（与父图同一常量） | `purpose_analysis` |
| `identify_missing_information` | 缺失字段清单（含用途过短） | `missing_information` |
| `generate_profile_result` | 结构化画像（含 `purpose_length`） | `customer_profile_result` |

### 6.4 子图 State 映射（父图 ↔ 子图）

| 子图 | 父图传入 | 子图返回（写回父图） | 留在子图内部（不写回） |
|---|---|---|---|
| identity | `application_id`、`extracted_information` | `identity_result`、`identity_status` | `normalized_identity`、`field_validation`、`expiration_status`、`consistency_result`、`provider_result` |
| screening | `application_id`、`full_name`、`customer_info` | `screening_result`、`screening_status` | `candidate_pool`、`list_version`、`normalized_name`、`normalized_candidates`、`candidate_matches`、`match_analysis` |
| profile | `application_id`、`account_type`、`account_purpose`、`customer_info`、`extracted_information` | `customer_profile_result` | `profile_features`、`purpose_analysis`、`missing_information` |

中间字段不写回父图的理由：父状态会被 Checkpointer 序列化，字段越多快照越大；
且这些字段没有业务读方（审核页需要的是三路结论与证据摘要）。

### 6.5 Send payload 映射（`fan_out_parallel`）

| worker | payload 字段 | 说明 |
|---|---|---|
| `sanctions_screening_worker` | `application_id`、`full_name`、`customer_info` | 姓名仅因名单比对需要而传；证件号不传 |
| `customer_profile_worker` | `application_id`、`account_type`、`account_purpose`、`customer_info`、`extracted_information` | 画像需要用途原文与账户类型 |
| `anomaly_check_worker` | `application_id`、`extracted_information`、`customer_info`、`identity_status`、`identity_evidence` | `identity_evidence` 只含 `name_consistent / doc_expired` 两个布尔 |

**`Send` 的 payload 就是 worker 的全部输入**，worker 读不到父状态其他字段（已实测），
所以每个任务要用的字段必须在这里显式带全。

### 6.6 失败隔离与降级方向

| 分支 | 正常结果 | 异常时降级为 | 是否放行 |
|---|---|---|---|
| `sanctions_screening_worker` | `NO_MATCH` / `POSSIBLE_MATCH` / `UNAVAILABLE` | `UNAVAILABLE` + `force_manual` | **否** |
| `customer_profile_worker` | 结构化画像 | 空画像 + `purpose_length=0` + `degraded=True` | **否** |
| `anomaly_check_worker` | `contradiction` 布尔 | `contradiction=True` + `degraded=True` | **否** |

三个 worker 都在函数内部 `try/except` 捕获异常（**不向图抛**），并写
`error_messages` 与 `parallel_results[{task, status:"FAILED", degraded:true}]`；
`aggregate_results` 发现任一路缺失或降级 → `workflow_status=NEEDS_MANUAL` → 路由转人工。
降级方向只有「更保守」一个方向，**不存在降级成 PASS / NO_MATCH 的路径**。

## 7. 明细落库与幂等

| 表 | 谁写 | 幂等方式 |
|---|---|---|
| `kyc_verification` | `identity_subgraph` 节点 | 按 `(application_id, 'IDENTITY')` **先删后插**，重跑仍 1 行 |
| `kyc_screening` | `sanctions_screening_worker` | 按 `application_id` 先删后插；每个候选一行，`NO_MATCH/UNAVAILABLE` 写 1 行摘要行 |
| `kyc_risk_assessment` | `calculate_risk` | 每次评估追加一行（评估是历史事实，保留多条更合理） |
| `kyc_workflow_log` | 节点装饰器 | 每次执行追加事件（时间线需要保留全部尝试） |

工作流允许重跑（补件后重新提交、故障恢复），所以「明细唯一、事件留痕」是刻意区分的两套策略。

## 8. Checkpointer 与 thread_id

- 实现：`backend/workflow/checkpointer.py`，`sqlite3.connect(path, check_same_thread=False)`
  + `SqliteSaver`，首次访问时 `setup()` 建表；按**绝对路径**缓存单例。
- 路径：`CHECKPOINT_DB`（默认 `./workflow_checkpoint.db`），目录不存在会自动创建。
- **`thread_id = application_id`**：`run_workflow` / `get_workflow_state` 都用它；
  同一申请的重跑复用同一线程，不同申请天然隔离。
- 读快照：`get_workflow_state(application_id)` 返回 `values / next / is_waiting`，
  只读 Checkpointer，不碰业务表。
- 测试：每个用例用独立 `tmp_path` 检查点文件 + 新建 `application_id`，
  并在前后调用 `reset_checkpointer()` / `reset_graph()`，避免跨用例状态污染。

## 9. 双存储边界（DESIGN §6.3）

| 存储 | 内容 | 谁写 |
|---|---|---|
| MySQL（`DATABASE_URL`） | 申请状态、资料元数据、核验/筛查明细、风险评估、工作流事件、审计日志 | 业务服务 + 工作流节点/worker（经 `SESSION_FACTORY`） |
| SQLite（`CHECKPOINT_DB`） | 图状态快照、当前节点、M7 的 interrupt payload 与 resume 上下文 | 只有 LangGraph 通过 `get_checkpointer()` |
| 本地文件（`STORAGE_DIR`） | 上传资料、报告 | 文件工具 |

两者**不共享事务**；节点写事件失败不影响业务（装饰器内 `try/except`）；
`kyc_workflow_log` 属于业务可读记录，写在 MySQL，不是 Checkpointer 的一部分。

## 10. 补件恢复策略（不占用 interrupt）

1. 缺件 → `request_materials` 置 `WAITING_CUSTOMER`，写缺失清单；
2. 客户通过 `POST /api/kyc/applications/{id}/materials` 上传（M3 已实现）；
3. 业务服务重新校验，齐全后置 `PROCESSING`；
4. 再次 `run_workflow(application_id)` 从 `validate_application` 重跑，
   `thread_id` 不变，`validate_application` 接受 `WAITING_CUSTOMER/PROCESSING` 重入。

## 11. 已知边界与教学占位

- **无 OCR、无真实证件（V1.0.7 口径更新）**：`extract_documents` 不解析图片正文，
  也不接任何真实 OCR / 核验服务（`DESIGN.md` §10）。字段来源按资料状态分三路：
  1. `review_status=ACCEPTED` 且 `file_hash` 命中教学样张登记表 → 用该样张的
     **虚构字段**（姓名 / 证件号掩码 / 是否过期 / 姓名是否一致）注入
     `extracted_information`，`input_source=M11_TEACHING_SAMPLE`；
  2. 历史 `PENDING` 资料 → 保留 M5 的**教学推定输入**（由 application_id 派生的掩码、
     `doc_expired=False`、`input_source=M5_TEACHING_PLACEHOLDER`），不推翻已有演示数据；
  3. `NEEDS_REVIEW` 资料 → 在 `check_document_complete` 即被拦下，根本不进入本节点。
  由此 KYC-003/004 改为「上传哪张样张决定走哪条分支」，结论仍是**确定性**的；
  身份子图的 `check_expiration` 沿用同一标记说明「有效期来自教学模拟样张」。
  **OCR 成功 ≠ 身份真实**（`DESIGN.md` §0.3 裁决 4）依旧成立：样张识别是教学模拟，
  不是证件真伪鉴定；大模型 / 识别模型始终不决定风险分数与开户结论。
- **资料门禁（V1.0.7）**：`check_completeness` 除 `doc_type` 标签外，还要求
  `review_status != NEEDS_REVIEW`，否则 `document_complete=False` 并带出不合格原因，
  经 `route_document_status` 走 `request_materials` 退回补件；检验服务异常一律
  `NEEDS_REVIEW` → 人工核验，**绝不默认 PASS**（硬约束 6 延伸到内容域）。
- 审批的 `interrupt` payload 与 `resume` 数据都不含姓名、证件号、手机号原文，
  但**检查点文件本身会存图状态**（含 `customer_name` 等流程内部字段），
  所以 `CHECKPOINT_DB` 与业务库一样按敏感数据处理，不入版本库（`.gitignore` 已忽略）。
- `kyc_account` 由 M8 落库与对账；M5~M7 只把账户状态写进图状态与申请归档。
- `submit` 仍只置 `SUBMITTED`，HTTP 入口自动启动工作流在 M9 联调时接入，
  接口契约（`POST /applications/{id}/submit`）不变。
- 并行 worker 的超时与重试策略留给 M8（当前 `Send` 同步执行、mock 服务毫秒级返回）。
- 测试环境用内存 SQLite + `StaticPool`（单连接），三个并行 worker 同时写事件会出现
  `InterfaceError` / `FlushError`，`_write_event` 会记一条 WARNING 后跳过 ——
  这只发生在测试夹具里，生产用 MySQL 连接池不受影响；M7 的事件断言只依赖顺序节点的事件。

## 12. CLI 与验证

```bash
cd kyc_project
python -m backend.scripts.run_workflow APP-FICTION-002            # 缺件路径，停 WAITING_CUSTOMER
python -m backend.scripts.run_workflow APP-FICTION-002 --status   # 只读快照
python -m backend.scripts.run_workflow APP-FICTION-001 --checkpoint ./demo_cp.db
python -m backend.scripts.inspect_checkpoint APP-xxxxx            # 审批阶段排障：停在哪个中断、允许哪些决定
```

已验证场景：

| 场景 | 结果 |
|---|---|
| 资料齐全 + 低风险（M5 串行版） | `COMPLETED / APPROVED / OPENED`，风险 `0/LOW`（`risk-rules-v1.0`） |
| 缺 ID_BACK | `WAITING_CUSTOMER`，缺失清单含 `ID_BACK`，无风险记录、无账户 |
| 草稿直接跑图 | `FAILED` + 错误信息，申请仍为 `DRAFT` |
| 身份服务不可用 | 身份 `UNAVAILABLE` → 停在 `manual_review` 中断，不产生账户 |
| 名单疑似匹配 | `POSSIBLE_MATCH` → 停在 `manual_review` 中断，不自动拒绝 |
| 开户失败注入 | `APPROVED + OPEN_FAILED`，申请 `COMPLETED`，理由含「对账」 |
| 同一申请重复开户 | 返回同一脱敏引用，账户数不增长 |
| 检查点 | 文件生成，`get_state` 按 `thread_id` 读回状态 |
| 并行三路（M6） | `parallel_results` 3 条任务记录，低风险仍 `0/LOW → OPENED` |
| 单路崩溃（M6） | 名单降级 `UNAVAILABLE`，另两路正常，停人工中断、无账户 |
| 核验/筛查明细（M6） | 同一申请跑两次：`kyc_verification` 1 行、`kyc_screening` 行数不变 |
| 一级 APPROVE（M7） | 报告 → 开户 → `COMPLETED / APPROVED / OPENED`，任务 `COMPLETED`、锁已释放 |
| 一级 REJECT（M7） | `COMPLETED / REJECTED / NOT_OPENED`，开户接口调用次数为 0 |
| 一级 RETURN（M7） | `WAITING_CUSTOMER`，补件理由含审核意见 |
| 一级 ESCALATE（M7） | 生成 `KYC_COMPLIANCE_REVIEW` 任务（新 interrupt id），申请仍 `WAITING_REVIEW` |
| 合规 APPROVE（M7） | 报告 → 开户 → `OPENED`，两级记录都在 `kyc_review_record` |
| 重复提交（M7） | 409，审核记录仍 1 条 |
| 他人持锁（M7） | 409；租约过期后可被接管 |
| 进程重启（M7） | 关闭 SQLite 连接重开后 pending interrupt 的 id 不变，可正常 resume |

## 13. 两级人工审批与恢复（M7）

### 13.1 两级规则（06 详设 §8.1）

| 阶段 | 处理角色 | 允许决定 | 后继 |
|---|---|---|---|
| `KYC_MANUAL_REVIEW` | `KYC_REVIEWER` | `APPROVE / REJECT / RETURN / ESCALATE` | 报告 / 拒绝归档 / 补件 / 合规审核 |
| `KYC_COMPLIANCE_REVIEW` | `COMPLIANCE_OFFICER` | `APPROVE / REJECT / RETURN` | 报告 / 拒绝归档 / 补件 |

**ADMIN 不参与审批**：评分点考的就是两级职责分离，给管理员一个万能口子等于把这个点抹掉。
阶段与角色强匹配，另一级的人来批一律 403。

### 13.2 中断 payload（写进 Checkpointer 的待审批摘要）

| 字段 | 说明 |
|---|---|
| `application_id` | 申请号，同时是 thread_id |
| `review_type` | `KYC_MANUAL_REVIEW` / `KYC_COMPLIANCE_REVIEW` |
| `risk_score` / `risk_level` / `rule_version` | 风险结论与规则版本 |
| `factor_codes` | 命中因素编码（如 `PURPOSE_INCOMPLETE`） |
| `identity_status` / `screening_status` | 两路核验状态码 |
| `allowed_decisions` | **本次**允许的决定；合规阶段只有三个 |
| `escalated_from` | 仅合规阶段：一级的阶段、决定与意见摘要 |

payload 里**没有**姓名、证件号、手机号与用途原文 —— 检查点会长期保存这份数据，
脱敏必须在源头完成，不能指望展示层再过滤。

### 13.3 resume 数据（`Command(resume=...)` 的内容）

| 字段 | 来源 |
|---|---|
| `task_id` | 审核任务号（= interrupt id） |
| `decision` | 审核人提交的决定 |
| `opinion` | 审核意见（拒绝/退回必填，≤500 字；写进历史时截断 200 字） |
| `reviewer_id` / `reviewer_role` | **只来自 Token** |
| `decided_at` / `request_id` | 服务端时间与请求号，便于对账 |

### 13.4 提交决定的执行顺序（`review_service.submit_decision`）

```
① 读任务                         → 不存在 404
② 阶段 ↔ 角色匹配（ADMIN 不豁免）  → 403
③ 决定 ∈ allowed_decisions        → 400
④ 任务已完成？                    → 409（幂等提示，不重复写记录）
⑤ 抢申请级租约锁（MySQL 条件 UPDATE）→ 0 行则 409「他人处理中」
⑥ 任务 PENDING → PROCESSING        → 0 行则释放锁 + 409
⑦ 追加 kyc_review_record + 写审计   → **先提交**
⑧ Command(resume) 恢复图
⑨ 收尾：有新中断 → 二级任务已由 graph 同步；无中断 → 任务 COMPLETED + 释放锁
```

- **为什么先落库再恢复**：图恢复成功但进程随后崩溃时，业务侧已经有「谁批了什么」的事实，
  不至于出现「图跑完了但没人知道是谁批的」。
- **恢复失败**：任务保持 `PROCESSING`、锁保留到租约（`LOCK_TTL_SECONDS = 300`）过期，
  审计写一条 `result=FAILED`。租约过期后下一个人可以接管重试 ——
  重试时 `Command(resume)` 对已结束的 thread 是 no-op（实测），所以不会重复执行。
- **为什么锁在 MySQL**：它是业务事实（谁在处理、何时到期），要能被业务查询与对账；
  SQLite 只存图快照，不承担并发控制。

### 13.5 恢复的两条实测事实（M7 探针）

1. **恢复会从被中断节点的第一行重新执行**。所以 `interrupt()` 之前只能放幂等写：
   `mark_waiting_review` 用「状态白名单 + `current_review_stage` 不相等」做条件更新，
   第二次执行命中 0 行，`status` 与 `version` 都不会被重复推进
   （`test_waiting_review_marker_is_idempotent` 守住）。
   任何 `INSERT`（任务、记录、审计）都在图暂停之后由服务层做。
2. **pending interrupt 的 id 稳定**：同一暂停点多次读取一致，进程重启（关连接重开）后不变，
   所以可以直接当 `task_id`；升级到合规时 LangGraph 给新 id，自动得到一条新任务。

### 13.6 事件与审计

| 事件 | 谁写 | 说明 |
|---|---|---|
| `STARTED` / `SUCCEEDED` | 节点装饰器 | 常规节点执行 |
| `INTERRUPTED` | 节点装饰器（识别 `GraphInterrupt`） | **不是 FAILED**：`interrupt()` 靠抛异常实现，不单独识别会把正常暂停记成失败 |
| `RESUMED` | `graph.resume_workflow` | 记录恢复的节点与决定 |
| `FAILED` | 节点装饰器 | 真异常 |

一次「暂停 → 恢复」的事件序列：
`manual_review STARTED → INTERRUPTED`，`manual_review RESUMED → manual_review STARTED → SUCCEEDED`。
节点重进两次是真实执行轨迹，不是重复记录。

审批审计写 `kyc_audit_log`：`action=REVIEW_SUBMIT`、`result` 为决定值（失败时为 `FAILED`）、
`operator_id` 来自 Token，`request_id` 与 HTTP 请求一致。

### 13.7 排障步骤

```bash
python -m backend.scripts.inspect_checkpoint APP-xxxxx
```

输出含 `thread_id / next / pending_interrupt（节点、interrupt id、review_type、
allowed_decisions）/ 关键状态字段 / event_count`。

| 现象 | 判断 | 处理 |
|---|---|---|
| `pending_interrupt` 有值但 `kyc_review_task` 没有行 | `sync_review_task` 没跑到（进程在暂停后立刻退出） | 重新调一次 `run_workflow` 或直接调 `sync_review_task`，幂等不会重复建 |
| 任务 `PROCESSING`、`pending_interrupt` 为空 | 上次恢复成功但收尾没写完 | 等锁过期后重新提交同一决定；`Command(resume)` 是 no-op，收尾会补上 |
| 任务 `PROCESSING`、锁未过期 | 真有人正在处理 | 让持锁人先完成，不要抢 |
| 申请 `PROCESSING`、图无 pending interrupt、无任务 | 图跑完但归档节点失败 | 查 `kyc_workflow_log` 最后一条事件，重跑 `run_workflow` 处理 |

---

## 14. 容错、降级与对账（M8）

### 14.1 两层重试，职责互斥

| 层 | 实现 | 触发条件 | 耗尽后的结果 | 为什么在这一层 |
|---|---|---|---|---|
| 调用级 | `utils/resilience.call_with_timeout` | 外部调用超时 / 异常（身份、名单、模型、账户查询与开户） | 抛 `ExternalCallTimeout`，由调用节点**降级** | 业务语义：服务不可用要转人工，不能把图打挂 |
| 节点级 | LangGraph `RetryPolicy`（`graph.DB_RETRY`） | 仅数据库连接类瞬时错误（`OperationalError` / `InterfaceError` / 连接失效） | 图失败 → 申请停 `PROCESSING` → 进对账 | 技术语义：数据库抖一下重跑整个节点是安全的 |

两层 `retry_on` 集合**无交集**，从机制上避免「2×2=4 次外部调用」的放大。

**M8 探针实测的三条事实**（写进代码注释，也写在这里）：
1. `default_retry_on` 只重试 `ConnectionError` 与 httpx/requests 的 5xx，**不认** `ValueError` /
   `RuntimeError` / `OperationalError`。不显式写 `retry_on`，`RetryPolicy` 在本项目等于摆设。
2. `max_attempts=N` 是**总调用次数**（含首次），不是"重试 N 次"。
3. 重试耗尽后图**不写任何终态**（快照 `next` 停在失败节点、`values` 为空），
   业务表里的申请就停在 `PROCESSING` —— 这正是对账 A 类问题的来源。

### 14.2 故障 → 策略 → 业务结果

| 故障 | 注入方式 | 策略 | 业务结果 | 绝不允许 |
|---|---|---|---|---|
| 模型 429 / 调用失败 | `MOCK_FAIL_MODE=AI_FAIL` | 不重试，直接降级 | `AI_ANALYSIS_DEGRADED`，字段为空 | 伪造提取字段 |
| 身份服务真实超时 | `MOCK_LATENCY_SECONDS=1.0` + 预算 `0.05` | 调用级重试 1 次 | `UNAVAILABLE` → `manual_review` | `PASS` |
| 身份服务明确不可用 | `fail_mode=UNAVAILABLE` | 不重试（对方已说不行） | `UNAVAILABLE` → `manual_review` | `PASS` |
| 名单服务不可用 | `fail_mode=UNAVAILABLE` | 调用级重试 | `UNAVAILABLE` → 待核查 | `NO_MATCH` |
| 名单文件缺失 | 移走 `mock_list_v1.json` | 不重试（配置事故） | `UNAVAILABLE` + 错误 | `NO_MATCH` |
| 数据库瞬时错误 | 注入 `OperationalError` | 节点级重试 1 次 | 流程继续，事件 `attempt=2` | 静默吞掉 |
| 数据库持续故障 | 一直抛 | 节点级耗尽 | 图失败，申请停 `PROCESSING` | 自动置 `FAILED` |
| 开户服务超时 | `latency` + 预算 | **不重试**，先查外部 | `OPENING` / `OPEN_FAILED` | 重复开户 |

超时用 `ThreadPoolExecutor` + `future.result(timeout)` 实现。Python 无法中断运行中的线程，
所以超时语义是「不再等待」，**不是「取消执行」**——这正是开户超时只能记 `OPENING` 的原因。

### 14.3 开户幂等决策表

| 本地 `kyc_account` | 外部 `query_account` | 动作 | 落库 | 调开户接口 |
|---|---|---|---|---|
| 无 | `NOT_FOUND` | 发一次 | `OPENED` / `OPEN_FAILED` | 是，1 次 |
| 无 | `FOUND` | 直接补记 | `OPENED` | 否 |
| 无 | `UNAVAILABLE` | 不创建 | `OPENING` | 否 |
| `OPENED` | 不查 | 幂等返回 | `OPENED` | 否 |
| `OPENING` | `FOUND` | 收敛 | `OPENED` | 否 |
| `OPENING` | `NOT_FOUND` | 重发一次 | `OPENED` / `OPEN_FAILED` | 是，1 次 |
| `OPENING` | `UNAVAILABLE` | 保持 | `OPENING` | 否 |
| `OPEN_FAILED` | 不查 | 重发一次 | `OPENED` / `OPEN_FAILED` | 是，1 次 |

三条不变式：`kyc_account` 对该申请**恒为 1 行**；`OPENED` 行的引用与外部一致；
`UNAVAILABLE` **从不**产出 `OPENED`。所有「本地无记录」的路径都**先写 `OPENING`** 再查外部，
这样进程崩溃后对账能凭 `OPENING` 找到它。

### 14.4 对账五类问题与三个修复动作

| code | 判定 | 建议动作 | 可自动 |
|---|---|---|---|
| `WORKFLOW_STALLED` | 申请 `PROCESSING`/`WAITING_REVIEW` 且无 pending interrupt | `RERUN_WORKFLOW` | 是 |
| `STALE_REVIEW_TASK` | 任务 `PROCESSING` 且（锁为空 或 租约过期） | `RELEASE_LOCK` | 是 |
| `APPROVED_WITHOUT_ACCOUNT` | 结论 `APPROVED` 但账户行缺失或 `NOT_OPENED` | `SYNC_ACCOUNT` | 是 |
| `ACCOUNT_WITHOUT_APPROVAL` | 账户 `OPENED` 但结论不是 `APPROVED` | — | **否（越权开户）** |
| `OPENING_TOO_LONG` | 账户 `OPENING` 且 `updated_at` 超阈值（默认 10 分钟） | `SYNC_ACCOUNT` | 是 |

`RELEASE_LOCK` 不只是清锁，还会把该申请 `PROCESSING` 的任务**回退到 `PENDING`**——
只清锁的话任务既不能被接管也不会消失，`scan` 会一直报同一条异常。

`RERUN_WORKFLOW` 有两条边界（2026-11-11 清理真实存量时补齐）：
- 申请停在 `WAITING_REVIEW` 且检查点已丢时，修复动作会先**条件更新** `WAITING_REVIEW → PROCESSING`
  再按同一 `thread_id` 重跑（此刻在途图执行已不存在，条件更新抢不到就交给 `validate_application` 再拦一次）；
- 申请仍有 pending interrupt（审批在途）时**拒绝执行**——在途审批的正确出路是 `Command(resume)`
  走审批接口，重跑会把在途审批作废。

### 14.5 对账 CLI

```bash
python -m backend.scripts.reconcile                        # dry-run，只打印清单
python -m backend.scripts.reconcile --code WORKFLOW_STALLED
python -m backend.scripts.reconcile --fix STALE_REVIEW_TASK --app APP-xxx --operator USER-ADMIN
```

默认 dry-run 是刻意的：对账的第一价值是「看见」，不是「自动修好」。
`--fix` 必须同时指定 `--app`，避免一次修一片；动作与问题类型不匹配直接拒绝；
每次修复写一行 `kyc_audit_log`（`action=RECONCILE_FIX`），失败也写 `result=FAILED`。

### 14.6 结论落库（M8 补齐的缺口）

M5~M7 只把 `final_decision` / `account_status` 写在图状态里，业务库无法自证结论。
M8 起四个落库点（全部条件 UPDATE，重复执行结果一致）：

| 节点 | 写入 | 条件 |
|---|---|---|
| `generate_report` | `final_decision=APPROVED` + 理由 | `status IN (PROCESSING, WAITING_REVIEW)` |
| `finalize_reject` | `final_decision=REJECTED` + 理由，`account_status=NOT_OPENED` | 同上 |
| `request_materials` | `final_decision=RETURNED` + 补件理由（与状态迁移同一条 UPDATE） | 同上 |
| `mock_open_account` | `account_status` 镜像（事实仍在 `kyc_account`） | 同上 |

`RETURNED` 不是终局：客户补件重跑后会被新的 `APPROVED`/`REJECTED` 覆盖。
申请归档 `COMPLETED` 之后结论只读，重跑不会改写历史。
