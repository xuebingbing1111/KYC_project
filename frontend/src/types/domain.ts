/*
types/domain.ts
业务域对象（与后端响应字段一一对应）。

原则：**只做类型声明，不做判定**。
状态编码到中文/颜色的映射集中在 constants/status.ts，
风险等级与审批结论由后端给出，前端不推导、不猜默认值。
*/

/** 登录响应（POST /api/auth/login）。 */
export interface LoginResult {
  access_token: string
  token_type: string
  role: RoleCode
  user_id: string
}

/** 系统角色编码，与后端 sys_role.role_code 一致。 */
export type RoleCode = 'CUSTOMER' | 'KYC_REVIEWER' | 'COMPLIANCE_OFFICER' | 'ADMIN'

/** 注册响应（POST /api/auth/register）：只回标识，不回 Token 或任何凭据。 */
export interface RegisterResult {
  user_id: string
  username: string
  role: RoleCode
}

/** 工作流启动结果（submit / materials 响应附带）。 */
export interface WorkflowStart {
  status: 'STARTED' | 'SKIPPED' | 'FAILED'
  workflow_status?: string | null
  reason?: string | null
}

/** 申请（列表与详情通用）。结论与账户状态由后端落库后给出，可能为空。 */
export interface Application {
  application_id: string
  customer_id: string
  status: string
  account_type: string
  purpose?: string | null
  submitted_at?: string | null
  version: number
  created_at?: string | null
  updated_at?: string | null
  full_name?: string | null
  phone_masked?: string | null
  age?: number | null
  occupation?: string | null
  address?: string | null
  final_decision?: string | null
  decision_reason?: string | null
  account_status?: string | null
  current_review_stage?: string | null
}

/** 提交申请的响应：申请本体 + 完整性清单 + 工作流启动结果。 */
export interface SubmitResult extends Application {
  document_complete: boolean
  missing_documents: string[]
  workflow_start: WorkflowStart
}

/** 补件响应。 */
export interface SupplementResult {
  document_id: string
  status: string
  document_complete: boolean
  missing_documents: string[]
  workflow_start: WorkflowStart
}

/** 资料元数据。 */
export interface DocumentMeta {
  document_id: string
  application_id: string
  doc_type: string
  file_name: string
  file_size?: number | null
  review_status?: string | null
  created_at?: string | null
}

/** 资料完整性（GET /applications/{id}/documents 一并返回）。 */
export interface DocumentList {
  document_complete: boolean
  missing_documents: string[]
  items: DocumentMeta[]
}

/** 工作流进度摘要（GET /workflows/{id}/status）。 */
export interface WorkflowStatus {
  thread_id: string
  application_id: string
  application_status: string
  final_decision?: string | null
  account_status?: string | null
  current_review_stage?: string | null
  checkpoint_available: boolean
  workflow_status?: string | null
  current_step?: string | null
  is_waiting: boolean
  waiting_reason?: string | null
  last_event_at?: string | null
}

/** 工作流节点事件（脱敏，不含摘要原文）。 */
export interface WorkflowEvent {
  event_id: string
  node_name: string
  event_type: string
  status?: string | null
  duration_ms?: number | null
  attempt?: number | null
  reason_code?: string | null
  started_at?: string | null
  finished_at?: string | null
}

/** 报告里的风险区块。 */
export interface RiskBlock {
  score: number
  level: string
  rule_version: string
  factors: RiskFactor[]
  assessed_at?: string | null
}

/** 单条风险因素：编码 + 分值 + 中文原因 + 是否强制人工。 */
export interface RiskFactor {
  code: string
  score?: number | null
  reason?: string | null
  force_manual: boolean
}

/** 身份核验区块。 */
export interface VerificationBlock {
  check_type: string
  status: string
  provider?: string | null
  evidence?: Record<string, unknown>
  checked_at?: string | null
}

/** 名单筛查区块。 */
export interface ScreeningBlock {
  status: string
  data_version?: string | null
  candidates: ScreeningCandidate[]
}

/** 名单候选：相似度只作参考，必须人工核实。 */
export interface ScreeningCandidate {
  candidate_ref?: string | null
  match_score?: number | null
  review_status?: string | null
}

/** 账户区块（四态）。 */
export interface AccountBlock {
  status: string
  account_ref_masked?: string | null
  opened_at?: string | null
  failure_reason?: string | null
}

/** 报告 / 审核详情共用结构。 */
export interface ReportDetail {
  application: Application
  phase: 'COMPLETED' | 'IN_PROGRESS'
  decision?: string | null
  decision_reason?: string | null
  account_status?: string | null
  risk?: RiskBlock | null
  verification?: VerificationBlock | null
  screening?: ScreeningBlock | null
  account?: AccountBlock | null
  review_history?: ReviewHistoryItem[]
}

/** 历史审核任务（追加式，按申请追溯）。 */
export interface ReviewHistoryItem {
  task_id: string
  stage: string
  task_status: string
  decision?: string | null
  created_at?: string | null
  completed_at?: string | null
}

/** 审核待办 / 详情。 */
export interface ReviewTask {
  task_id: string
  application_id: string
  stage: string
  reviewer_role: RoleCode
  task_status: string
  decision?: string | null
  created_at?: string | null
  completed_at?: string | null
  allowed_decisions: string[]
  risk_score?: number | null
  risk_level?: string | null
  factor_codes: string[]
  identity_status?: string | null
  screening_status?: string | null
  escalated_from?: EscalatedFrom | null
}

/** 一级审核升级给合规的意见摘要。 */
export interface EscalatedFrom {
  stage?: string | null
  decision?: string | null
  opinion?: string | null
}

/** 提交审批决定的响应。 */
export interface ReviewSubmitResult {
  task_id: string
  task_status: string
  workflow_status?: string | null
  next_review_stage?: string | null
}

/** 账户列表项（管理员）。 */
export interface AccountItem {
  account_id: string
  application_id: string
  account_ref_masked?: string | null
  status: string
  failure_reason?: string | null
  opened_at?: string | null
  created_at?: string | null
}

/** 统计面板。 */
export interface Statistics {
  total_applications: number
  pending_reviews: number
  opened_accounts: number
  decision_distribution: DistributionItem[]
  risk_distribution: DistributionItem[]
  account_distribution: DistributionItem[]
}

/** 分布项：key 是原始编码，count 是数量。 */
export interface DistributionItem {
  key: string
  count: number
}

/** 审计日志条目。 */
export interface AuditLogItem {
  audit_id: string
  application_id?: string | null
  operator_id: string
  action: string
  result: string
  request_id?: string | null
  created_at?: string | null
}

/** 用户与角色（RBAC 矩阵数据源，不含任何凭据）。 */
export interface UserItem {
  user_id: string
  username: string
  status: string
  role_code: RoleCode
  role_name: string
}
