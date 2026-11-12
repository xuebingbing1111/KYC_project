/*
api/statistics.ts
管理端只读接口：统计聚合、审计日志、用户与角色。
*/
import { get } from './request'
import type { PageResult } from '@/types/api'
import type { AuditLogItem, Statistics, UserItem } from '@/types/domain'

/** 统计面板：三个总数 + 三组分布（实时聚合，数字与业务表一致）。 */
export function getStatistics(): Promise<Statistics> {
  return get<Statistics>('/kyc/statistics')
}

/** 审计日志（时间倒序，可按申请与动作过滤）。 */
export function listAuditLogs(params: {
  page?: number
  pageSize?: number
  applicationId?: string
  action?: string
} = {}): Promise<PageResult<AuditLogItem>> {
  return get<PageResult<AuditLogItem>>('/kyc/audit-logs', {
    page: params.page ?? 1,
    page_size: params.pageSize ?? 20,
    application_id: params.applicationId,
    action: params.action,
  })
}

/** 用户与角色（RBAC 矩阵数据源，不含任何凭据）。 */
export function listUsers(): Promise<{ total: number; items: UserItem[] }> {
  return get<{ total: number; items: UserItem[] }>('/kyc/users')
}
