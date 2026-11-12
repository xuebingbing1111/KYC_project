/*
types/api.ts
后端统一响应信封与分页结构。

依据 DESIGN §7.1：`{ code, message, data, request_id }`，`code=0` 为成功。
注意 HTTP 状态码与业务码分离：401/403/409 也会带信封结构，
所以拦截器既要判 `code`，也要判 HTTP 状态。
*/

/** 统一响应信封。`data` 的具体形状由各接口决定，调用方用泛型标注。 */
export interface ApiEnvelope<T> {
  code: number
  message: string
  data: T
  request_id?: string
}

/** 分页响应体（列表类接口统一用它，避免每页自己拼 total）。 */
export interface PageResult<T> {
  page: number
  page_size: number
  total: number
  items: T[]
}

/** 业务异常：`code` 是后端业务码，`message` 已可直接展示给用户。 */
export class ApiError extends Error {
  code: number
  requestId?: string

  constructor(message: string, code: number, requestId?: string) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.requestId = requestId
  }
}
