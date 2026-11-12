<!--
views/system/AuditLogs.vue
审计日志（13 页之 12）。

审计只读：接口没有写/删，页面也不提供任何编辑入口。
展示操作人、动作、结果、`request_id` —— request_id 是前后端与日志串联的关键，
出问题时要能拿它去查服务端日志。

脱敏口径：这里没有客户姓名/证件号，只有 operator_id 与申请编号。
-->
<script setup lang="ts">
import { onMounted, ref } from 'vue'

import PageState from '@/components/PageState.vue'
import { listAuditLogs } from '@/api/statistics'
import type { AuditLogItem } from '@/types/domain'

const rows = ref<AuditLogItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const filterApplication = ref('')
const filterAction = ref('')
const loading = ref(false)
const error = ref<string | null>(null)

/** 拉取审计日志；过滤条件交给后端（不要把全量拉到前端再筛）。 */
async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const result = await listAuditLogs({
      page: page.value,
      pageSize: pageSize.value,
      applicationId: filterApplication.value || undefined,
      action: filterAction.value || undefined,
    })
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

/** 应用过滤条件（回到第一页）。 */
function search(): void {
  page.value = 1
  void load()
}

/** 翻页。 */
function changePage(next: number): void {
  page.value = next
  void load()
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>审计日志</h2>
        <p class="hint">追加式记录，只读；按申请编号或动作可追溯一次操作的全链路（含 request_id）。</p>
      </div>
      <el-button @click="load">刷新</el-button>
    </div>

    <div class="panel">
      <div class="row">
        <el-input v-model="filterApplication" placeholder="申请编号（可选）" style="width: 260px"
                  clearable />
        <el-input v-model="filterAction" placeholder="动作编码，如 REVIEW_SUBMIT" style="width: 240px"
                  clearable />
        <el-button type="primary" @click="search">查询</el-button>
        <span class="muted">共 {{ total }} 条</span>
      </div>
    </div>

    <PageState :loading="loading" :error="error" :empty="rows.length === 0"
               empty-text="没有匹配的审计记录" @retry="load">
      <div class="panel">
        <el-table :data="rows" size="small">
          <el-table-column label="时间" width="170">
            <template #default="{ row }"><span class="muted">{{ row.created_at || '—' }}</span></template>
          </el-table-column>
          <el-table-column prop="operator_id" label="操作人" width="150" />
          <el-table-column prop="action" label="动作" width="170">
            <template #default="{ row }"><span class="mono">{{ row.action }}</span></template>
          </el-table-column>
          <el-table-column label="结果" width="110">
            <template #default="{ row }">
              <el-tag size="small" :type="row.result === 'SUCCESS' ? 'success' : 'danger'" effect="plain">
                {{ row.result }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="申请编号" min-width="200">
            <template #default="{ row }">
              <span class="mono">{{ row.application_id || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="request_id" width="150">
            <template #default="{ row }">
              <span class="mono muted">{{ row.request_id || '—' }}</span>
            </template>
          </el-table-column>
        </el-table>

        <div class="row mt-16">
          <el-pagination layout="prev, pager, next" :total="total" :page-size="pageSize"
                         :current-page="page" @current-change="changePage" />
        </div>
      </div>
    </PageState>
  </div>
</template>
