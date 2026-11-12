/*
api/auth.ts
认证接口：注册、登录与退出（V1.0.7 起新增注册）。

角色一律由服务端按 user_id 查库给出，前端不可指定；注册接口同样不接收 role，
响应也不含 Token —— 注册成功后必须再调一次 login 才算登录。
*/
import { post } from './request'
import type { LoginResult, RegisterResult } from '@/types/domain'

/** 登录：返回 Token 与角色，角色由服务端按 user_id 查库给出，前端不可指定。 */
export function login(username: string, password: string): Promise<LoginResult> {
  return post<LoginResult>('/auth/login', { username, password })
}

/** 注册演示客户账号：只提交用户名与两次密码，不提交角色或任何真实身份信息。 */
export function register(username: string, password: string,
                         confirmPassword: string): Promise<RegisterResult> {
  return post<RegisterResult>('/auth/register', {
    username, password, confirm_password: confirmPassword,
  })
}

/** 退出：教学环境 Token 无服务端黑名单，服务端只返回确认，客户端丢弃即可。 */
export function logout(): Promise<{ message: string }> {
  return post<{ message: string }>('/auth/logout')
}
