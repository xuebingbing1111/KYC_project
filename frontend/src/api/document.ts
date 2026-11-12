/*
api/document.ts
资料接口：上传、清单、单份元数据、模拟提取。

前端的类型/大小校验只是**提前拦截**，服务端仍是最终判据（KYC-019/020），
不要把前端的 accept 当成安全措施。
*/
import { get, upload } from './request'
import type { DocumentList, DocumentMeta } from '@/types/domain'

/** 上传一份资料（草稿期使用）。 */
export function uploadDocument(applicationId: string, docType: string,
                               file: File): Promise<DocumentMeta> {
  const form = new FormData()
  form.append('application_id', applicationId)
  form.append('doc_type', docType)
  form.append('file', file)
  return upload<DocumentMeta>('/kyc/documents/upload', form)
}

/** 某申请的资料清单（含完整性判断与缺件列表）。 */
export function listDocuments(applicationId: string): Promise<DocumentList> {
  return get<DocumentList>(`/kyc/applications/${applicationId}/documents`)
}

/** 单份资料元数据。 */
export function getDocument(documentId: string): Promise<DocumentMeta> {
  return get<DocumentMeta>(`/kyc/documents/${documentId}`)
}

/** 模拟结构化提取：模型不可用时返回降级标记，不会伪造字段。 */
export function extractDocument(documentId: string): Promise<Record<string, unknown>> {
  return upload<Record<string, unknown>>(`/kyc/documents/${documentId}/extract`, new FormData())
}
