/*
utils/session.ts
登录态的本地存储读写（唯一入口）。

为什么单独抽出来：
1. `api/request.ts` 需要读 Token，`stores/user.ts` 需要写 Token，
   两者互相 import 会成环；中间放一个只操作 localStorage 的小模块即可解环；
2. 单测可以直接断言「401 后本地登录态被清空」，不必去构造 Pinia 实例。

存储内容：Token、角色编码、用户 ID。
- 角色只用于**路由分流**（体验），真正的权限判定在服务端（KYC-015/016）；
- 教学环境用 localStorage，不涉及敏感凭据；正式环境应改 HttpOnly Cookie。
*/
import type { RoleCode } from '@/types/domain'

const TOKEN_KEY = 'kyc_token'
const ROLE_KEY = 'kyc_role'
const USER_KEY = 'kyc_user_id'

/** 读取 Token；未登录返回 null。 */
export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

/** 读取角色编码；未登录返回 null。 */
export function getRole(): RoleCode | null {
  return localStorage.getItem(ROLE_KEY) as RoleCode | null
}

/** 读取用户 ID；未登录返回 null。 */
export function getUserId(): string | null {
  return localStorage.getItem(USER_KEY)
}

/** 写入登录态（登录成功后调用）。 */
export function saveSession(token: string, role: RoleCode, userId: string): void {
  localStorage.setItem(TOKEN_KEY, token)
  localStorage.setItem(ROLE_KEY, role)
  localStorage.setItem(USER_KEY, userId)
}

/** 清空登录态（退出登录、或收到 401 时调用）。 */
export function clearSession(): void {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(ROLE_KEY)
  localStorage.removeItem(USER_KEY)
}
