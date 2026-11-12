/*
api/review.ts
审批接口：待办、详情、提交决定。

`allowed_decisions` 由后端给（一级 4 种、合规 3 种），前端**按它渲染按钮**，
不自己判断「这个阶段能不能升级」——否则合规阶段会出现一个后端必拒的 ESCALATE 按钮。
*/
import { get, post } from './request'
import type { PageResult } from '@/types/api'
import type { ReviewSubmitResult, ReviewTask } from '@/types/domain'

/** 当前角色的待办（角色来自 Token）。走契约路径 /reviews/pending。 */
export function listPendingReviews(taskStatus?: string, page = 1,
                                   pageSize = 10): Promise<PageResult<ReviewTask>> {
  return get<PageResult<ReviewTask>>('/kyc/reviews/pending', {
    page,
    page_size: pageSize,
    status: taskStatus,
  })
}

/** 待办详情（含 allowed_decisions 与升级来源）。 */
export function getReviewTask(taskId: string): Promise<ReviewTask> {
  return get<ReviewTask>(`/kyc/reviews/${taskId}`)
}

/** 提交决定：意见必填（服务端也校验，前端只是提前拦）。 */
export function submitReview(taskId: string, decision: string,
                             opinion: string): Promise<ReviewSubmitResult> {
  return post<ReviewSubmitResult>(`/kyc/reviews/${taskId}/submit`, { decision, opinion })
}
