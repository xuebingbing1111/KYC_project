/*
stores/user.ts
登录态与角色（Pinia）。

职责边界：
- 这里只保存「我是谁、我是什么角色」，用于**界面分流**（菜单、路由、按钮显示）；
- 任何「能不能做」的判定都在服务端：前端即使把角色改成 ADMIN，
  越权请求依然会被后端 403（KYC-015/016）。这一点在演示时要能说清楚。
*/
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import type { LoginResult, RoleCode } from '@/types/domain'
import { clearSession, getRole, getToken, getUserId, saveSession } from '@/utils/session'

export const useUserStore = defineStore('user', () => {
  // 初值直接来自 localStorage：刷新页面不掉登录态。
  const token = ref<string | null>(getToken())
  const role = ref<RoleCode | null>(getRole())
  const userId = ref<string | null>(getUserId())

  /** 是否已登录（只看有没有 Token，有效性由后端 401 判定）。 */
  const isLoggedIn = computed(() => Boolean(token.value))

  /** 登录成功后写入内存与本地存储。 */
  function applyLogin(result: LoginResult): void {
    token.value = result.access_token
    role.value = result.role
    userId.value = result.user_id
    saveSession(result.access_token, result.role, result.user_id)
  }

  /** 清空登录态（退出登录或收到 401）。 */
  function clear(): void {
    token.value = null
    role.value = null
    userId.value = null
    clearSession()
  }

  /** 角色的中文名（用于顶栏显示，不在页面里各写一份）。 */
  const roleLabel = computed(() => {
    const map: Record<RoleCode, string> = {
      CUSTOMER: '客户',
      KYC_REVIEWER: 'KYC 审核员',
      COMPLIANCE_OFFICER: '合规主管',
      ADMIN: '系统管理员',
    }
    return role.value ? map[role.value] : '未登录'
  })

  return { token, role, userId, isLoggedIn, roleLabel, applyLogin, clear }
})

/** 角色 → 登录后的落地页（三端各进各的首页）。 */
export function landingPath(role: RoleCode | null): string {
  if (role === 'KYC_REVIEWER' || role === 'COMPLIANCE_OFFICER') return '/reviews'
  if (role === 'ADMIN') return '/statistics'
  return '/applications'
}
