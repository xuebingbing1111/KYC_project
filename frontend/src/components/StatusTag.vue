<!--
components/StatusTag.vue
状态编码 → 中文标签（颜色随语义）。

所有页面都必须用它渲染状态，不要各写 if/else ——
否则同一个状态在列表页叫「处理中」、在详情页叫「审核中」，演示时会自相矛盾。
未知编码会显示 `未知(CODE)`，便于一眼发现后端新增了状态。
-->
<script setup lang="ts">
import { computed } from 'vue'

import {
  ACCOUNT_STATUS,
  APPLICATION_STATUS,
  FINAL_DECISION,
  RISK_LEVEL,
  SCREENING_STATUS,
  TASK_STATUS,
  VERIFICATION_STATUS,
  statusOf,
} from '@/constants/status'

const props = withDefaults(defineProps<{
  code?: string | null
  /** 状态域：申请 / 账户 / 风险 / 任务 / 最终决定 / 核验 / 筛查，决定用哪张映射表。 */
  kind?: 'application' | 'account' | 'risk' | 'task' | 'decision' | 'verify' | 'screen'
}>(), { code: null, kind: 'application' })

/** 取对应映射表里的展示信息；未知编码由 statusOf 兜底。 */
const meta = computed(() => {
  const map = {
    application: APPLICATION_STATUS,
    account: ACCOUNT_STATUS,
    risk: RISK_LEVEL,
    task: TASK_STATUS,
    decision: FINAL_DECISION,
    verify: VERIFICATION_STATUS,
    screen: SCREENING_STATUS,
  }[props.kind]
  return statusOf(map, props.code)
})
</script>

<template>
  <el-tag :type="meta.type" effect="light" size="small">{{ meta.label }}</el-tag>
</template>
