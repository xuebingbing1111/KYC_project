/*
__tests__/DecisionPanel.spec.ts
审批决定区测试：意见为空不能提交；填好后抛出正确的决定与意见。

这是审批页最关键的交互约束（「意见必填」）：
没有它，审核记录里会出现一堆没有理由的「通过」，评审时无法解释判断依据。
*/
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

import DecisionPanel from '@/components/DecisionPanel.vue'

/** 挂载组件并带上 Element Plus（组件内部用了 el-radio / el-input）。 */
function mountPanel(allowed: string[] = ['APPROVE', 'REJECT', 'RETURN', 'ESCALATE']) {
  return mount(DecisionPanel, {
    props: { allowed },
    global: { plugins: [ElementPlus] },
  })
}

describe('components/DecisionPanel', () => {
  it('四个决定都按后端给的可选项渲染，合规阶段不会出现升级按钮', () => {
    const full = mountPanel()
    expect(full.text()).toContain('通过')
    expect(full.text()).toContain('升级合规复核')

    const compliance = mountPanel(['APPROVE', 'REJECT', 'RETURN'])
    expect(compliance.text()).toContain('通过')
    expect(compliance.text()).not.toContain('升级合规复核')
  })

  it('意见为空时提交按钮禁用，且不会抛出 submit 事件', async () => {
    const wrapper = mountPanel()
    const button = wrapper.get('[data-test="submit-decision"]')
    expect(button.attributes('disabled')).toBeDefined()

    await button.trigger('click')
    expect(wrapper.emitted('submit')).toBeUndefined()
  })

  it('选了决定且意见 ≥5 字后可以提交，payload 带上去空格的意见', async () => {
    const wrapper = mountPanel()
    const radios = wrapper.findAll('input[type="radio"]')
    await radios[0]!.setValue(true)
    await wrapper.find('textarea').setValue('  材料齐全，风险因素可解释  ')
    await wrapper.vm.$nextTick()

    const button = wrapper.get('[data-test="submit-decision"]')
    expect(button.attributes('disabled')).toBeUndefined()

    await button.trigger('click')
    const events = wrapper.emitted('submit')
    expect(events).toHaveLength(1)
    expect(events![0]![0]).toEqual({ decision: 'APPROVE', opinion: '材料齐全，风险因素可解释' })
  })
})
