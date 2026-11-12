/*
api/account.ts
模拟账户查询（仅管理员）。
*/
import { get } from './request'
import type { PageResult } from '@/types/api'
import type { AccountItem } from '@/types/domain'

/** 账户列表：可按状态过滤（NOT_OPENED / OPENING / OPENED / OPEN_FAILED）。 */
export function listAccounts(status?: string, page = 1,
                             pageSize = 10): Promise<PageResult<AccountItem>> {
  return get<PageResult<AccountItem>>('/kyc/accounts', {
    page,
    page_size: pageSize,
    status,
  })
}
