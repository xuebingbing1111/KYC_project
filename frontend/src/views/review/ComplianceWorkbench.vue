<!--
views/review/ComplianceWorkbench.vue
合规审核工作台（13 页之 9）。

与一级工作台的区别（必须体现出来，否则两级审批只是「点两次通过」）：
1. 顶部固定显示**升级原因**：一级的决定与意见；
2. 决定只有 3 种（没有 ESCALATE）——按钮列表仍来自后端 `allowed_decisions`，
   前端不硬编码，避免哪天策略变了页面不跟着变；
3. 复核证据仍是同一份 review-detail，但视角是「二次判断」。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import DecisionPanel from '@/components/DecisionPanel.vue'
import EvidencePanel from '@/components/EvidencePanel.vue'
import PageState from '@/components/PageState.vue'
import RiskPanel from '@/components/RiskPanel.vue'
import StatusTag from '@/components/StatusTag.vue'
import { getReviewDetail } from '@/api/application'
import { getReviewTask, submitReview } from '@/api/review'
import { DECISION_LABEL, labelOf } from '@/constants/status'
import type { ReportDetail, ReviewTask } from '@/types/domain'

const route = useRoute()
const router = useRouter()
const taskId = route.params.taskId as string

const task = ref<ReviewTask | null>(null)
const report = ref<ReportDetail | null>(null)
const loading = ref(true)
const submitting = ref(false)
const error = ref<string | null>(null)

const isCompleted = computed(() => task.value?.task_status === 'COMPLETED')

/** 一级升级过来的决定与意见。 */
const escalation = computed(() => task.value?.escalated_from ?? null)

/** 加载任务与详情。 */
async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const detail = await getReviewTask(taskId)
    task.value = detail
    report.value = await getReviewDetail(detail.application_id)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载待办失败'
  } finally {
    loading.value = false
  }
}

/** 提交合规决定；本阶段没有升级，提交后直接恢复工作流。 */
async function handleSubmit(payload: { decision: string; opinion: string }): Promise<void> {
  submitting.value = true
  try {
    await submitReview(taskId, payload.decision, payload.opinion)
    ElMessage.success('已提交，工作流已恢复')
    await router.push('/reviews')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '提交失败')
  } finally {
    submitting.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>合规审核工作台</h2>
        <p class="hint">
          任务 <span class="mono">{{ taskId }}</span>
          <template v-if="task">
            · <StatusTag :code="task.task_status" kind="task" />
          </template>
        </p>
      </div>
      <div class="row">
        <el-button @click="router.push('/reviews')">返回待办</el-button>
        <el-button v-if="task" @click="router.push(`/applications/${task.application_id}/progress`)">
          查看进度
        </el-button>
      </div>
    </div>

    <PageState :loading="loading" :error="error" @retry="load">
      <el-alert v-if="escalation" class="mb" type="warning" :closable="false" show-icon
                title="本单由一级审核升级而来">
        <template #default>
          <div class="mt-8">
            <div>
              一级决定：<el-tag size="small" type="warning" effect="plain">
                {{ labelOf(DECISION_LABEL, escalation.decision) }}
              </el-tag>
            </div>
            <div class="mt-8">一级意见：{{ escalation.opinion || '—' }}</div>
          </div>
        </template>
      </el-alert>

      <div class="workbench">
        <div class="col">
          <EvidencePanel :report="report" />
        </div>
        <div class="col">
          <RiskPanel :risk="report?.risk" />
          <div class="panel">
            <h3 class="panel-title">复核要点</h3>
            <ul class="tips">
              <li>合规阶段没有「继续升级」：本阶段必须给出最终处理方向。</li>
              <li>退回补件会让申请进入待补件状态，客户补件齐全后自动重跑。</li>
              <li>拒绝会让申请归档，账户状态显式为「未开户」。</li>
            </ul>
          </div>
        </div>
        <div class="col">
          <DecisionPanel :allowed="task?.allowed_decisions ?? []" :loading="submitting"
                         :disabled="isCompleted" @submit="handleSubmit" />
        </div>
      </div>
    </PageState>
  </div>
</template>

<style scoped>
.workbench {
  display: grid;
  grid-template-columns: minmax(300px, 1.1fr) minmax(300px, 1.2fr) minmax(280px, 0.9fr);
  gap: var(--kyc-gap);
  align-items: start;
}

@media (max-width: 1200px) {
  .workbench {
    grid-template-columns: 1fr;
  }
}

.mb {
  margin-bottom: var(--kyc-gap);
}

.tips {
  margin: 0;
  padding-left: 18px;
  color: var(--kyc-text-secondary);
}

.tips li {
  margin-bottom: 6px;
}
</style>
