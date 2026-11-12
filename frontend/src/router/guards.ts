/*
router/guards.ts
路由守卫的**纯函数**部分。

为什么把判断抽成 `resolveNavigation`：单测可以直接喂参数验证三条规则，
不必启动整个 router；路由文件只负责把结果落地成 next()/next(path)。
*/
import type { RoleCode } from '@/types/domain'
import { landingPath } from '@/stores/user'

/** 守卫决策：`true` 放行，字符串表示要跳转到的路径。 */
export type NavigationDecision = true | string

/** 不需要登录就能访问的路由（只有登录页）。 */
const PUBLIC_PATHS = ['/login']

/**
 * 决定这次导航放行还是跳转。
 *
 * 参数：
 *   path：目标路径。
 *   roles：目标路由允许的角色（meta.roles），空表示任意登录用户可访问。
 *   token：当前 Token，null 表示未登录。
 *   role：当前角色。
 *
 * 规则（顺序不能换）：
 *   1. 公开路径直接放行（否则登录页会把自己拦掉）；
 *   2. 未登录 → 去登录页，并带上 redirect 以便登录后回到原处；
 *   3. 已登录访问登录页 → 回自己的落地页（避免重复登录的困惑）；
 *   4. 角色不符 → 去 /403（**只是体验**，真正的拦截在后端）。
 */
export function resolveNavigation(path: string, roles: RoleCode[] | undefined,
                                  token: string | null,
                                  role: RoleCode | null): NavigationDecision {
  if (PUBLIC_PATHS.includes(path)) {
    if (token && role) return landingPath(role)
    return true
  }
  if (!token) return `/login?redirect=${encodeURIComponent(path)}`
  if (roles && roles.length > 0 && (!role || !roles.includes(role))) return '/403'
  return true
}
