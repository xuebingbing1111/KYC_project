<!--
components/DecisionPanel.vue
审批决定区（KYC 三栏工作台的右栏，合规工作台复用）。

两条硬约束：
1. **按钮由后端 `allowed_decisions` 决定**：一级 4 种（含 ESCALATE），
   合规 3 种（没有 ESCALATE）。前端不自己判断「这个阶段能不能升级」，
   否则合规页会出现一个后端必然拒绝的按钮。
2. **意见必填且不少于 5 字**：审核记录要能解释判断依据，
   空意见等于「无理由放行/拒绝」。前端先拦一道，服务端仍会再校验。

组件不发请求：只把 `{decision, opinion}` 抛给页面，
由页面决定调用哪个接口、成功后怎么刷新（这样同一个组件能服务两级审批）。
-->
<script setup lang="ts">
import { computed, ref } from 'vue'

import { DECISION_LABEL, labelOf } from '@/constants/status'

const props = withDefaults(defineProps<{
  allowed: string[]
  loading?: boolean
  /** 额外禁用（例如任务已完成），与内部校验取或。 */
  disabled?: boolean
}>(), { loading: false, disabled: false })

const emit = defineEmits<{
  (event: 'submit', payload: { decision: string; opinion: string }): void
}>()

const decision = ref('')
const opinion = ref('')

/** 意见最少字数：与后端 review_service 的校验口径保持一致。 */
const MIN_OPINION = 5

/** 是否满足提交条件：选了决定 + 意见够长 + 不在提交中 + 未被外部禁用。 */
const canSubmit = computed(() => Boolean(
  decision.value
  && opinion.value.trim().length >= MIN_OPINION
  && !props.loading
  && !props.disabled,
))

/** 按钮配色：拒绝/退回用危险色，升级用警告色，通过用成功色。 */
function buttonType(value: string): 'success' | 'danger' | 'warning' | 'primary' {
  if (value === 'APPROVE') return 'success'
  if (value === 'REJECT' || value === 'RETURN') return 'danger'
  if (value === 'ESCALATE') return 'warning'
  return 'primary'
}

/** 提交前再兜一层校验，避免回车等路径绕过按钮禁用。 */
function handleSubmit(): void {
  if (!canSubmit.value) return
  emit('submit', { decision: decision.value, opinion: opinion.value.trim() })
}
</script>

<template>
  <div class="panel">
    <h3 class="panel-title">审核决定</h3>

    <el-radio-group v-model="decision" class="decisions">
      <el-radio v-for="item in allowed" :key="item" :value="item" border>
        {{ labelOf(DECISION_LABEL, item) }}
      </el-radio>
    </el-radio-group>

    <p v-if="allowed.length === 0" class="muted">当前任务没有可用的决定（可能已完成）。</p>

    <el-input v-model="opinion" class="mt-16" type="textarea" :rows="4" maxlength="500"
              show-word-limit placeholder="请填写判断依据（必填，不少于 5 字）" />

    <div class="row mt-16">
      <el-button :type="decision ? buttonType(decision) : 'primary'" :disabled="!canSubmit"
                 :loading="loading" data-test="submit-decision" @click="handleSubmit">
        提交决定
      </el-button>
      <span class="muted">决定提交后工作流会用同一 thread_id 恢复</span>
    </div>
  </div>
</template>

<style scoped>
.decisions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.decisions :deep(.el-radio) {
  margin-right: 0;
}
</style>
