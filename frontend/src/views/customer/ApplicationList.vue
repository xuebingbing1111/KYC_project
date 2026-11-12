<!--
views/customer/ApplicationList.vue
我的开户申请（13 页之 2）。

关键要求（DESIGN §11）：**申请状态与账户状态必须分两列**。
原因：审批通过 ≠ 开户成功，把两者合成一列会让「已通过但开户失败」看起来像成功。

数据只来自 `GET /api/kyc/applications`（本人），不接受任何前端传入的客户 ID。
-->
<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import PageState from '@/components/PageState.vue'
import StatusTag from '@/components/StatusTag.vue'
import { listApplications } from '@/api/application'
import type { Application } from '@/types/domain'

const router = useRouter()
const rows = ref<Application[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const loading = ref(false)
const error = ref<string | null>(null)

/** 拉取本人申请列表；失败时把后端给的说明原样展示，不吞掉。 */
async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const result = await listApplications(page.value, pageSize.value)
    rows.value = result.items
    total.value = result.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

/** 翻页。 */
function changePage(next: number): void {
  page.value = next
  void load()
}

/** 该申请是否还能提交（草稿）。 */
function isDraft(row: Application): boolean {
  return row.status === 'DRAFT'
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>我的开户申请</h2>
        <p class="hint">申请状态与账户状态分列展示：审核通过不代表开户成功。</p>
      </div>
      <el-button type="primary" @click="router.push('/applications/new')">新建申请</el-button>
    </div>

    <PageState :loading="loading" :error="error" :empty="rows.length === 0"
               empty-text="还没有申请，先新建一笔吧" @retry="load">
      <div class="panel">
        <el-table :data="rows" size="default">
          <el-table-column label="申请编号" min-width="200">
            <template #default="{ row }">
              <span class="mono">{{ row.application_id }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="account_type" label="账户类型" width="110" />
          <el-table-column label="申请状态" width="130">
            <template #default="{ row }">
              <StatusTag :code="row.status" kind="application" />
            </template>
          </el-table-column>
          <el-table-column label="账户状态" width="170">
            <template #default="{ row }">
              <StatusTag :code="row.account_status" kind="account" />
            </template>
          </el-table-column>
          <el-table-column label="审核结论" width="120">
            <template #default="{ row }">
              <!-- 结论是 APPROVED/REJECTED/RETURNED 编码，用 decision 域映射（不是任务状态）。 -->
              <StatusTag v-if="row.final_decision" :code="row.final_decision" kind="decision" />
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="提交时间" width="170">
            <template #default="{ row }">
              <span class="muted">{{ row.submitted_at || '未提交' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="230" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="router.push(`/applications/${row.application_id}/documents`)">
                资料
              </el-button>
              <el-button link type="primary" @click="router.push(`/applications/${row.application_id}/progress`)">
                进度
              </el-button>
              <el-button link type="primary" @click="router.push(`/applications/${row.application_id}/result`)">
                结果
              </el-button>
              <!-- row 按插槽签名是宽松的 DefaultRow，这里显式收窄回领域类型。 -->
              <el-button v-if="isDraft(row as Application)" link type="warning"
                         @click="router.push(`/applications/${row.application_id}/edit`)">
                编辑
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <div class="row mt-16">
          <el-pagination layout="prev, pager, next" :total="total" :page-size="pageSize"
                         :current-page="page" @current-change="changePage" />
          <span class="muted">共 {{ total }} 条</span>
        </div>
      </div>
    </PageState>
  </div>
</template>
