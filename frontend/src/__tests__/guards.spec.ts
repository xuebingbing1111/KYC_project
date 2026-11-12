/*
__tests__/guards.spec.ts
路由守卫测试：未登录、角色不符、已登录访问登录页、正常放行。

守卫只做「体验分流」，但分流错了同样致命：
客户点进统计页看到白屏、或登录后又被踢回登录页，演示会直接翻车。
*/
import { describe, expect, it } from 'vitest'

import { resolveNavigation } from '@/router/guards'

describe('router/guards', () => {
  it('未登录访问业务页 → 跳登录并带上 redirect', () => {
    expect(resolveNavigation('/applications', ['CUSTOMER'], null, null))
      .toBe('/login?redirect=%2Fapplications')
  })

  it('角色不符 → 去 403，不发请求也不白屏', () => {
    expect(resolveNavigation('/statistics', ['ADMIN'], 'token', 'CUSTOMER')).toBe('/403')
  })

  it('已登录访问登录页 → 回本人落地页', () => {
    expect(resolveNavigation('/login', undefined, 'token', 'KYC_REVIEWER')).toBe('/reviews')
    expect(resolveNavigation('/login', undefined, 'token', 'ADMIN')).toBe('/statistics')
  })

  it('角色匹配 → 放行', () => {
    expect(resolveNavigation('/statistics', ['ADMIN'], 'token', 'ADMIN')).toBe(true)
  })

  it('未声明角色的页面（如基线说明）任意登录用户可进', () => {
    expect(resolveNavigation('/baseline', undefined, 'token', 'CUSTOMER')).toBe(true)
  })
})
