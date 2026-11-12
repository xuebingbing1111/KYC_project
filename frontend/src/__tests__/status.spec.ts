/*
__tests__/status.spec.ts
状态映射测试：7 + 4 + 3 + 3 全部有中文，未知编码走兜底。

为什么值得测：这些映射是「界面上唯一的中文口径」。
少一个状态，页面就会显示 `未知(WAITING_CUSTOMER)`，演示时会很尴尬；
更危险的是如果有人写 `?? { label: '通过' }` 这种默认值，
未识别的状态就会被误读成「已通过」。
*/
import { describe, expect, it } from 'vitest'

import {
  ACCOUNT_STATUS,
  APPLICATION_STATUS,
  RISK_LEVEL,
  TASK_STATUS,
  labelOf,
  statusOf,
} from '@/constants/status'

describe('constants/status', () => {
  it('四张映射表覆盖全部编码', () => {
    expect(Object.keys(APPLICATION_STATUS).sort()).toEqual(
      ['COMPLETED', 'DRAFT', 'FAILED', 'PROCESSING', 'SUBMITTED', 'WAITING_CUSTOMER', 'WAITING_REVIEW'])
    // 注意 sort() 按字典序：OPEN_FAILED 排在 OPENED 之后（'_' 的码位高于字母）。
    expect(Object.keys(ACCOUNT_STATUS).sort()).toEqual(
      ['NOT_OPENED', 'OPENED', 'OPENING', 'OPEN_FAILED'])
    expect(Object.keys(RISK_LEVEL).sort()).toEqual(['HIGH', 'LOW', 'MEDIUM'])
    expect(Object.keys(TASK_STATUS).sort()).toEqual(['COMPLETED', 'PENDING', 'PROCESSING'])
    // 每个编码都必须有中文标签，不许留空。
    for (const map of [APPLICATION_STATUS, ACCOUNT_STATUS, RISK_LEVEL, TASK_STATUS]) {
      for (const meta of Object.values(map)) expect(meta.label.length).toBeGreaterThan(0)
    }
  })

  it('未知编码走兜底：显示「未知(CODE)」且颜色为灰，不猜成通过', () => {
    expect(statusOf(APPLICATION_STATUS, 'WHATEVER')).toEqual({
      label: '未知(WHATEVER)', type: 'info',
    })
    expect(statusOf(APPLICATION_STATUS, null)).toEqual({ label: '—', type: 'info' })
    expect(labelOf({ APPROVE: '通过' }, 'NOPE')).toBe('未知(NOPE)')
  })
})
