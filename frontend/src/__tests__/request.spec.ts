/*
__tests__/request.spec.ts
接口层契约测试：拆信封、Token 注入、401 清理登录态。

这三件事错了，全站页面都会错（要么拿不到数据，要么登录过期后无限弹错），
所以优先给它们写测试，而不是先测页面长什么样。
*/
import { describe, expect, it } from 'vitest'

import { authHeaders, handleUnauthorized, unwrap } from '@/api/request'
import { ApiError } from '@/types/api'
import { getToken, saveSession } from '@/utils/session'

describe('api/request', () => {
  it('code=0 时直接返回 data，页面不必再拆一层', () => {
    const data = unwrap({ code: 0, message: 'ok', data: { application_id: 'APP-1' } })
    expect(data).toEqual({ application_id: 'APP-1' })
  })

  it('code!=0 时抛 ApiError，带上业务码与提示语', () => {
    expect(() => unwrap({ code: 409, message: '已提交', data: {} }))
      .toThrowError(ApiError)
    try {
      unwrap({ code: 409, message: '已提交', data: {} })
    } catch (error) {
      expect((error as ApiError).code).toBe(409)
      expect((error as ApiError).message).toBe('已提交')
    }
  })

  it('有 Token 才注入 Authorization，未登录不带空 Bearer', () => {
    expect(authHeaders('abc')).toEqual({ Authorization: 'Bearer abc' })
    expect(authHeaders(null)).toEqual({})
  })

  it('401 会清空本地登录态，避免拿过期 Token 继续请求', () => {
    saveSession('token-1', 'CUSTOMER', 'U-1')
    expect(getToken()).toBe('token-1')

    const error = handleUnauthorized()

    expect(error.code).toBe(401)
    expect(getToken()).toBeNull()
  })
})
