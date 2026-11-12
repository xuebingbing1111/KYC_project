/*
__tests__/Result.spec.ts
结果页反例测试：`APPROVED + OPEN_FAILED` 必须同屏。

这是整份需求里最容易写错的展示逻辑（ADR-005 / DESIGN §5.3）：
如果页面把「结论 + 账户」合成一个状态，那么「审核通过但开户失败」
就会被渲染成成功，客户会以为账户已经能用。

测试用 mock 掉 `@/api/application` 与 `vue-router`，
只验证渲染结果，不关心请求过程。
*/
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

// 结果页依赖的两个外部模块：路由只用来取 application_id 与按钮跳转。
vi.mock('vue-router', () => ({
  useRoute: () => ({ params: { id: 'APP-TEST' } }),
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('@/api/application', () => ({
  getReport: vi.fn().mockResolvedValue({
    application: {
      application_id: 'APP-TEST', customer_id: 'C-1', status: 'COMPLETED',
      account_type: 'Ⅰ类账户', version: 5,
      final_decision: 'APPROVED', account_status: 'OPEN_FAILED',
    },
    phase: 'COMPLETED',
    decision: 'APPROVED',
    decision_reason: '自动审核通过：低风险 + 核验通过 + 名单无匹配',
    account_status: 'OPEN_FAILED',
    risk: { score: 12, level: 'LOW', rule_version: 'risk-rules-v1.0', factors: [] },
    verification: { check_type: 'IDENTITY', status: 'PASS', provider: 'mock-identity' },
    screening: { status: 'NO_MATCH', data_version: 'list-v1', candidates: [] },
    account: {
      status: 'OPEN_FAILED', account_ref_masked: null, opened_at: null,
      failure_reason: '模拟开户超时',
    },
  }),
}))

import Result from '@/views/customer/Result.vue'

describe('views/customer/Result', () => {
  it('审核通过 + 开户失败 两块同时显示，不合并成一个「成功」', async () => {
    const wrapper = mount(Result, { global: { plugins: [ElementPlus] } })
    await flushPromises()
    const text = wrapper.text()

    // 审核结论区：通过 + 理由
    expect(text).toContain('审核结论')
    expect(text).toContain('自动审核通过')
    // 账户结果区：失败 + 原因（两块都在，谁也没被覆盖）
    expect(text).toContain('账户结果')
    expect(text).toContain('开户未成功')
    expect(text).toContain('模拟开户超时')
    // 审批通过 ≠ 开户成功 的说明必须存在
    expect(text).toContain('审批通过不代表开户成功')
  })
})
