<!--
views/review/ReviewWorkbench.vue
KYC 审核工作台（13 页之 8）：三栏「证据｜风险｜决定」。

三栏不是排版偏好，是审核纪律：
左看材料、中看规则给的风险因素、右做决定 —— 视线路径固定，
避免「先看分数再做决定」的锚定偏差。

决定区由 `DecisionPanel` 承担：按钮来自后端 `allowed_decisions`（这里 4 种，含升级），
意见必填。提交后工作流用同一 thread_id 恢复，页面跳回待办。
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
import { REVIEW_STAGE_LABEL, labelOf } from '@/constants/status'
import type { ReportDetail, ReviewTask } from '@/types/domain'

const route = useRoute()
const router = useRouter()
const taskId = route.params.taskId as string

const task = ref<ReviewTask | null>(null)
const report = ref<ReportDetail | null>(null)
const loading = ref(true)
const submitting = ref(false)
const error = ref<string | null>(null)

/** 任务已完成则禁用决定区（重复提交服务端也会拒，这里只是提前避免误点）。 */
const isCompleted = computed(() => task.value?.task_status === 'COMPLETED')

/** 加载任务 + 审核详情（详情走 review-detail，证据来自 MySQL）。 */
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

/** 提交决定：成功提示里带「下一阶段」，升级与通过的差异一眼可见。 */
async function handleSubmit(payload: { decision: string; opinion: string }): Promise<void> {
  submitting.value = true
  try {
    const result = await submitReview(taskId, payload.decision, payload.opinion)
    if (result.next_review_stage) {
      ElMessage.success(`已提交，工作流转入 ${labelOf(REVIEW_STAGE_LABEL, result.next_review_stage)}`)
    } else {
      ElMessage.success('已提交，工作流已恢复')
    }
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
        <h2>KYC 审核工作台</h2>
        <p class="hint">
          任务 <span class="mono">{{ taskId }}</span>
          <template v-if="task">
            · {{ labelOf(REVIEW_STAGE_LABEL, task.stage) }} ·
            <StatusTag :code="task.task_status" kind="task" />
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
      <div class="workbench">
        <div class="col">
          <EvidencePanel :report="report" />
        </div>
        <div class="col">
          <RiskPanel :risk="report?.risk" />
          <div class="panel">
            <h3 class="panel-title">审核提示</h3>
            <ul class="tips">
              <li>身份核验非 PASS 或结果不可用时，不要按「通过」处理。</li>
              <li>名单「疑似匹配」只代表需要核实，不构成拒绝理由。</li>
              <li>意见要写清依据，它会进入审核记录并随工作流审计留存。</li>
            </ul>
          </div>
        </div>
        <div class="col">
          <DecisionPanel :allowed="task?.allowed_decisions ?? []" :loading="submitting"
                         :disabled="isCompleted" @submit="handleSubmit" />
          <div v-if="isCompleted" class="panel">
            <p class="muted" style="margin: 0">该任务已完成，决定不可修改。</p>
          </div>
        </div>
      </div>
    </PageState>
  </div>
</template>

<style scoped>
.workbench {
  display: grid;
  grid-template-columns: minmax(300px, 1.1fr) minmax(300px, 1.3fr) minmax(280px, 0.9fr);
  gap: var(--kyc-gap);
  align-items: start;
}

@media (max-width: 1200px) {
  .workbench {
    grid-template-columns: 1fr;
  }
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
