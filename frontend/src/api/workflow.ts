/*
api/workflow.ts
工作流可观测接口：进度与事件时间线。

注意：这里**没有** start / resume —— 启动由 submit / 补件触发，
恢复由审批接口触发（DESIGN §7.2「不开放」）。
*/
import { get } from './request'
import type { PageResult } from '@/types/api'
import type { WorkflowEvent, WorkflowStatus } from '@/types/domain'

/** 进度摘要：业务状态永远有值；`checkpoint_available=false` 时页面要降级展示。 */
export function getWorkflowStatus(applicationId: string): Promise<WorkflowStatus> {
  return get<WorkflowStatus>(`/kyc/workflows/${applicationId}/status`)
}

/** 节点事件（时间正序，已脱敏）。 */
export function listWorkflowEvents(applicationId: string, page = 1,
                                   pageSize = 100): Promise<PageResult<WorkflowEvent>> {
  return get<PageResult<WorkflowEvent>>(`/kyc/workflows/${applicationId}/events`,
    { page, page_size: pageSize })
}
