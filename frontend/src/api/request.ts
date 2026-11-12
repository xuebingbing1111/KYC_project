/*
api/request.ts
Axios 实例与统一响应处理（DESIGN §7.1）。

三件事：
1. **注入 Token**：从 session 读，Authorization: Bearer <token>；
2. **拆信封**：`code=0` 时把 `data` 直接返回给调用方，页面里不再写 `.data.data`；
3. **错误归一**：业务码非 0 抛 `ApiError(message, code)`；401 清登录态。

为什么把纯逻辑（`unwrap` / `authHeaders` / `handleUnauthorized`）单独导出：
它们可以在单测里直接验证，不必起网络。axios 拦截器只是把它们串起来。
*/
import axios, { type AxiosInstance, type AxiosRequestConfig } from 'axios'

import { ApiError, type ApiEnvelope } from '@/types/api'
import { clearSession, getToken } from '@/utils/session'

/**
 * 拆信封：成功返回 data，失败抛 ApiError。
 *
 * 参数：后端原始响应体。
 * 返回：`data` 字段（调用方拿到的就是业务数据）。
 * 抛出：`code !== 0` 时抛 ApiError —— 页面统一 catch，不各自解读错误码。
 */
export function unwrap<T>(envelope: ApiEnvelope<T>): T {
  if (envelope.code !== 0) {
    throw new ApiError(envelope.message || '请求失败', envelope.code, envelope.request_id)
  }
  return envelope.data
}

/**
 * 构造请求头：有 Token 才带 Authorization。
 *
 * 为什么允许不传 Token：登录接口本身是公开的，多带一个空 Bearer 会被后端判为非法。
 */
export function authHeaders(token: string | null): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {}
}

/**
 * 401 处理：清本地登录态并返回可展示的提示。
 *
 * 不在这里做路由跳转：拦截器拿不到 router（会形成初始化环），
 * 跳转交给页面/守卫；这里只保证「不留着过期 Token 继续请求」。
 */
export function handleUnauthorized(): ApiError {
  clearSession()
  return new ApiError('登录已过期，请重新登录', 401)
}

/** axios 实例：baseURL 用相对路径，开发期由 vite 代理转发到后端。 */
export const http: AxiosInstance = axios.create({
  baseURL: '/api',
  timeout: 15000,
})

http.interceptors.request.use((config) => {
  // 每个请求现读一次 Token：登录/退出后不需要重建实例。
  const headers = authHeaders(getToken())
  Object.assign(config.headers, headers)
  return config
})

http.interceptors.response.use(
  (response) => {
    // 业务成功与否看信封里的 code，HTTP 200 不代表业务成功。
    response.data = unwrap(response.data as ApiEnvelope<unknown>)
    return response
  },
  (error) => {
    const status = error?.response?.status as number | undefined
    if (status === 401) {
      return Promise.reject(handleUnauthorized())
    }
    const body = error?.response?.data as ApiEnvelope<unknown> | undefined
    if (body && typeof body.code === 'number') {
      return Promise.reject(new ApiError(body.message || '请求失败', body.code, body.request_id))
    }
    // 网络错误/超时：给一句人话，不把 axios 原文抛到界面上。
    return Promise.reject(new ApiError(status ? `请求失败（HTTP ${status}）` : '网络异常，请稍后重试',
      status ?? -1))
  },
)

/** GET：`data` 已拆包，直接是业务对象。 */
export async function get<T>(url: string, params?: Record<string, unknown>): Promise<T> {
  const response = await http.get<unknown, { data: T }>(url, { params })
  return response.data
}

/** POST（JSON）：`data` 已拆包。 */
export async function post<T>(url: string, body?: unknown,
                              config?: AxiosRequestConfig): Promise<T> {
  const response = await http.post<unknown, { data: T }>(url, body, config)
  return response.data
}

/** PUT（JSON）：`data` 已拆包。 */
export async function put<T>(url: string, body?: unknown): Promise<T> {
  const response = await http.put<unknown, { data: T }>(url, body)
  return response.data
}

/** 表单上传（multipart）：`data` 已拆包。 */
export async function upload<T>(url: string, form: FormData): Promise<T> {
  const response = await http.post<unknown, { data: T }>(url, form)
  return response.data
}
