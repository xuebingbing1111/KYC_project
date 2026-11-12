<!--
views/review/ReviewHistory.vue
审核历史（13 页之 10）：已完成任务的追加式记录。

为什么用 `status=COMPLETED` 而不是另造一个接口：
审核任务表本身就是追加式（一个中断一个任务、决定只写一次），
已完成列表就是历史；需要看某笔申请的两次决定时，
进入该申请的审核详情（`review-detail` 里的 `review_history`）即可追溯。
-->
<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import PageState from '@/components/PageState.vue'
import StatusTag from '@/components/StatusTag.vue'
import { listPendingReviews } from '@/api/review'
import { DECISION_LABEL, REVIEW_STAGE_LABEL, labelOf } from '@/constants/status'
import type { ReviewTask } from '@/types/domain'

const router = useRouter()
const rows = ref<ReviewTask[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const loading = ref(false)
const error = ref<string | null>(null)

/** 拉取已完成任务（本角色范围内）。 */
async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const result = await listPendingReviews('COMPLETED', page.value, pageSize.value)
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>审核历史</h2>
        <p class="hint">已完成的审核任务；记录只追加不修改，可按申请编号追溯完整链路。</p>
      </div>
      <el-button @click="load">刷新</el-button>
    </div>

    <PageState :loading="loading" :error="error" :empty="rows.length === 0"
               empty-text="还没有已完成的审核记录" @retry="load">
      <div class="panel">
        <el-table :data="rows">
          <el-table-column label="申请编号" min-width="200">
            <template #default="{ row }">
              <el-button link type="primary" class="mono"
                         @click="router.push(`/applications/${row.application_id}/result`)">
                {{ row.application_id }}
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="阶段" width="140">
            <template #default="{ row }">{{ labelOf(REVIEW_STAGE_LABEL, row.stage) }}</template>
          </el-table-column>
          <el-table-column label="决定" width="140">
            <template #default="{ row }">
              <el-tag v-if="row.decision" size="small"
                      :type="row.decision === 'APPROVE' ? 'success'
                        : row.decision === 'ESCALATE' ? 'warning' : 'danger'">
                {{ labelOf(DECISION_LABEL, row.decision) }}
              </el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="任务状态" width="110">
            <template #default="{ row }">
              <StatusTag :code="row.task_status" kind="task" />
            </template>
          </el-table-column>
          <el-table-column label="创建时间" width="170">
            <template #default="{ row }"><span class="muted">{{ row.created_at || '—' }}</span></template>
          </el-table-column>
          <el-table-column label="完成时间" width="170">
            <template #default="{ row }"><span class="muted">{{ row.completed_at || '—' }}</span></template>
          </el-table-column>
        </el-table>

        <div class="row mt-16">
          <el-pagination layout="prev, pager, next" :total="total" :page-size="pageSize"
                         :current-page="page" @current-change="(next: number) => { page = next; load() }" />
          <span class="muted">共 {{ total }} 条</span>
        </div>
      </div>
    </PageState>
  </div>
</template>
