<!--
views/review/ReviewQueue.vue
审核待办（13 页之 7）。

按角色过滤是**后端做的**（`reviewer_role` 来自 Token）：
一级审核员看不到合规的单子，反之亦然。前端只负责展示与跳转，
不带任何「我是谁」的参数，防止越权查看别人待办。

跳转目标按角色分：KYC_REVIEWER → /reviews/:id，COMPLIANCE_OFFICER → /compliance/:id。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import PageState from '@/components/PageState.vue'
import RiskBadge from '@/components/RiskBadge.vue'
import StatusTag from '@/components/StatusTag.vue'
import { listPendingReviews } from '@/api/review'
import { REVIEW_STAGE_LABEL, labelOf } from '@/constants/status'
import { useUserStore } from '@/stores/user'
import type { ReviewTask } from '@/types/domain'

const router = useRouter()
const user = useUserStore()

const rows = ref<ReviewTask[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const loading = ref(false)
const error = ref<string | null>(null)

/** 只看待处理：已完成的历史记录在「审核历史」页。 */
const taskStatus = ref('PENDING')

/** 当前角色的工作台前缀。 */
const workbenchPath = computed(() => (user.role === 'COMPLIANCE_OFFICER' ? '/compliance' : '/reviews'))

/** 拉取待办。 */
async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const result = await listPendingReviews(taskStatus.value, page.value, pageSize.value)
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

/** 进入工作台。 */
function open(task: ReviewTask): void {
  void router.push(`${workbenchPath.value}/${task.task_id}`)
}

/** 切换「待处理 / 全部」。 */
function changeStatus(value: string): void {
  taskStatus.value = value
  page.value = 1
  void load()
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>审核待办</h2>
        <p class="hint">
          当前角色 {{ user.roleLabel }} · 只显示本阶段的单子（由服务端按 Token 过滤）
        </p>
      </div>
      <el-radio-group :model-value="taskStatus"
                      @change="(value: string | number | boolean | undefined) => changeStatus(String(value))">
        <el-radio-button value="PENDING">待处理</el-radio-button>
        <el-radio-button value="">全部</el-radio-button>
      </el-radio-group>
    </div>

    <PageState :loading="loading" :error="error" :empty="rows.length === 0"
               empty-text="当前没有待处理的审核任务" @retry="load">
      <div class="panel">
        <el-table :data="rows" @row-click="open">
          <el-table-column label="申请编号" min-width="200">
            <template #default="{ row }">
              <span class="mono">{{ row.application_id }}</span>
            </template>
          </el-table-column>
          <el-table-column label="审核阶段" width="150">
            <template #default="{ row }">{{ labelOf(REVIEW_STAGE_LABEL, row.stage) }}</template>
          </el-table-column>
          <el-table-column label="风险" min-width="180">
            <template #default="{ row }">
              <RiskBadge :score="row.risk_score" :level="row.risk_level"
                         :factor-count="row.factor_codes.length" />
            </template>
          </el-table-column>
          <el-table-column label="身份 / 名单" width="220">
            <template #default="{ row }">
              <div class="row">
                <StatusTag :code="row.identity_status" kind="verify" />
                <StatusTag :code="row.screening_status" kind="screen" />
              </div>
            </template>
          </el-table-column>
          <el-table-column label="任务状态" width="120">
            <template #default="{ row }">
              <StatusTag :code="row.task_status" kind="task" />
            </template>
          </el-table-column>
          <el-table-column label="创建时间" width="170">
            <template #default="{ row }">
              <span class="muted">{{ row.created_at || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <!-- row 按插槽签名是宽松的 DefaultRow，调用前显式收窄回 ReviewTask。 -->
              <el-button link type="primary" @click.stop="open(row as ReviewTask)">进入工作台</el-button>
            </template>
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
