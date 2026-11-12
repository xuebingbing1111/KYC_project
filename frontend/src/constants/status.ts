/*
constants/status.ts
状态编码 → 中文标签 + 颜色 的**唯一映射源**。

为什么前端要有一份：后端只给稳定编码（`DESIGN §5.1`），中文与配色属于展示层。
为什么只能在这里映射：如果每个页面各写一套 if/else，同一状态在列表页是「处理中」、
在详情页是「审核中」，演示时会自相矛盾。

硬约束：
1. 前端**不判断**状态含义（例如「能不能审批」由后端 `allowed_decisions` 给）；
2. 未知编码一律渲染 `未知(CODE)` + info 灰，**不猜、不默认通过**。
*/
import type { TagType } from './types'

/** 单个状态的展示定义。 */
export interface StatusMeta {
  label: string
  type: TagType
}

/** 申请状态（7 态，DESIGN §5.2）。 */
export const APPLICATION_STATUS: Record<string, StatusMeta> = {
  DRAFT: { label: '草稿', type: 'info' },
  SUBMITTED: { label: '已提交', type: 'primary' },
  PROCESSING: { label: '处理中', type: 'primary' },
  WAITING_CUSTOMER: { label: '待补件', type: 'warning' },
  WAITING_REVIEW: { label: '待人工审核', type: 'warning' },
  COMPLETED: { label: '已完成', type: 'success' },
  FAILED: { label: '已终止', type: 'danger' },
}

/** 账户状态（4 态，DESIGN §5.1）。`OPENING` 表示「请求已发出、结果未知」。 */
export const ACCOUNT_STATUS: Record<string, StatusMeta> = {
  NOT_OPENED: { label: '未开户', type: 'info' },
  OPENING: { label: '开户中（结果待确认）', type: 'warning' },
  OPENED: { label: '已开户', type: 'success' },
  OPEN_FAILED: { label: '开户失败', type: 'danger' },
}

/** 风险等级（3 级，规则模块给出，前端只展示）。 */
export const RISK_LEVEL: Record<string, StatusMeta> = {
  LOW: { label: '低风险', type: 'success' },
  MEDIUM: { label: '中风险', type: 'warning' },
  HIGH: { label: '高风险', type: 'danger' },
}

/** 审核任务状态（3 态）。 */
export const TASK_STATUS: Record<string, StatusMeta> = {
  PENDING: { label: '待处理', type: 'warning' },
  PROCESSING: { label: '处理中', type: 'primary' },
  COMPLETED: { label: '已完成', type: 'success' },
}

/**
 * 最终决定（落库编码，M8 起随申请返回）。
 *
 * 注意与「审核动作」是两套编码：动作是 APPROVE/REJECT/RETURN/ESCALATE（见 DECISION_LABEL），
 * 结论是 APPROVED/REJECTED/RETURNED —— 前者是「做了什么」，后者是「结果是什么」。
 */
export const FINAL_DECISION: Record<string, StatusMeta> = {
  APPROVED: { label: '审核通过', type: 'success' },
  REJECTED: { label: '已拒绝', type: 'danger' },
  RETURNED: { label: '已退回补件', type: 'warning' },
}

/** 身份核验状态（4 态，DESIGN §5.1）。UNAVAILABLE 表示服务不可用，一律转人工。 */
export const VERIFICATION_STATUS: Record<string, StatusMeta> = {
  PASS: { label: '核验通过', type: 'success' },
  FAIL: { label: '核验失败', type: 'danger' },
  REVIEW: { label: '需复核', type: 'warning' },
  UNAVAILABLE: { label: '服务不可用', type: 'danger' },
}

/** 名单筛查状态。POSSIBLE_MATCH / PENDING / UNAVAILABLE 都需要人工介入。 */
export const SCREENING_STATUS: Record<string, StatusMeta> = {
  NO_MATCH: { label: '无匹配', type: 'success' },
  PENDING: { label: '待核查', type: 'warning' },
  POSSIBLE_MATCH: { label: '疑似匹配', type: 'warning' },
  UNAVAILABLE: { label: '服务不可用', type: 'danger' },
}

/** 审核决定（4 种；合规阶段没有 ESCALATE，由后端 allowed_decisions 决定可选项）。 */
export const DECISION_LABEL: Record<string, string> = {
  APPROVE: '通过',
  REJECT: '拒绝',
  RETURN: '退回补件',
  ESCALATE: '升级合规复核',
}

/** 审核阶段编码 → 中文。 */
export const REVIEW_STAGE_LABEL: Record<string, string> = {
  KYC_MANUAL_REVIEW: 'KYC 人工审核',
  KYC_COMPLIANCE_REVIEW: '合规复核',
}

/** 资料类型编码 → 中文。 */
export const DOC_TYPE_LABEL: Record<string, string> = {
  ID_FRONT: '身份证正面',
  ID_BACK: '身份证反面',
  ADDRESS_PROOF: '地址证明',
}

/** 工作流事件类型 → 中文（时间线用）。 */
export const EVENT_TYPE_LABEL: Record<string, string> = {
  STARTED: '开始',
  SUCCEEDED: '成功',
  FAILED: '失败',
  INTERRUPTED: '暂停待审',
  RESUMED: '已恢复',
}

/**
 * 从映射表取展示信息；未知编码返回 `未知(CODE)` + info。
 *
 * 参数：
 *   map：状态映射表（APPLICATION_STATUS 等）。
 *   code：后端返回的编码，可能为 null/undefined（例如还没结论）。
 *
 * 返回：
 *   命中则原样返回；未命中给兜底值 —— 绝不返回「通过」这类有语义的默认值。
 */
export function statusOf(map: Record<string, StatusMeta>, code?: string | null): StatusMeta {
  if (!code) return { label: '—', type: 'info' }
  return map[code] ?? { label: `未知(${code})`, type: 'info' }
}

/**
 * 取中文标签；未命中返回 `未知(CODE)`，便于在界面上一眼发现「后端多了新编码」。
 */
export function labelOf(map: Record<string, string>, code?: string | null): string {
  if (!code) return '—'
  return map[code] ?? `未知(${code})`
}
