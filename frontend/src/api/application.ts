/*
api/application.ts
申请类接口：创建、列表、详情、编辑、提交、补件、报告、审核详情。

路径与 DESIGN §7.2 一致；提交与补件的响应里带 `workflow_start`，
前端据此提示「已提交但工作流未启动」这类真实状态，而不是假装成功。
*/
import { get, post, put, upload } from './request'
import type { PageResult } from '@/types/api'
import type {
  Application,
  ReportDetail,
  SubmitResult,
  SupplementResult,
} from '@/types/domain'

/** 创建申请的表单体（customer_id 不在其中：由 Token 映射，前端传了也会被忽略）。 */
export interface ApplicationForm {
  full_name: string
  age: number
  occupation: string
  phone: string
  address: string
  account_type: 'Ⅰ类账户' | 'Ⅱ类账户'
  purpose: string
}

/** 创建草稿。 */
export function createApplication(body: ApplicationForm): Promise<Application> {
  return post<Application>('/kyc/applications', body)
}

/** 本人申请列表（分页）。 */
export function listApplications(page = 1, pageSize = 10): Promise<PageResult<Application>> {
  return get<PageResult<Application>>('/kyc/applications', { page, page_size: pageSize })
}

/** 申请详情（对象级授权：本人或授权审核角色）。 */
export function getApplication(applicationId: string): Promise<Application> {
  return get<Application>(`/kyc/applications/${applicationId}`)
}

/** 编辑草稿（仅 DRAFT）。 */
export function updateApplication(applicationId: string,
                                  body: Partial<ApplicationForm>): Promise<Application> {
  return put<Application>(`/kyc/applications/${applicationId}`, body)
}

/** 提交申请：会启动工作流，响应带 `workflow_start`。 */
export function submitApplication(applicationId: string): Promise<SubmitResult> {
  return post<SubmitResult>(`/kyc/applications/${applicationId}/submit`)
}

/** 补件：资料齐全时会自动重跑工作流。 */
export function supplementMaterial(applicationId: string, docType: string,
                                   file: File): Promise<SupplementResult> {
  const form = new FormData()
  form.append('doc_type', docType)
  form.append('file', file)
  return upload<SupplementResult>(`/kyc/applications/${applicationId}/materials`, form)
}

/** 最终报告：结论与账户结果分区返回，未完成时 phase=IN_PROGRESS。 */
export function getReport(applicationId: string): Promise<ReportDetail> {
  return get<ReportDetail>(`/kyc/applications/${applicationId}/report`)
}

/** 审核详情（仅审核角色）：证据、逐条风险因素、历史审核任务。 */
export function getReviewDetail(applicationId: string): Promise<ReportDetail> {
  return get<ReportDetail>(`/kyc/applications/${applicationId}/review-detail`)
}
