<!--
views/customer/Result.vue
最终结果与账户（13 页之 6）。

**这是「审批通过 ≠ 开户成功」的展示位**：
左卡片放审核结论，右卡片放账户结果，两块独立、互不覆盖。
因此 `APPROVED + OPEN_FAILED`、`APPROVED + OPENING` 都能同屏显示 ——
把两者合成一个「成功/失败」标签是最容易犯的表达错误。

数据来自 `GET /applications/{id}/report`（MySQL 组装）；
未出结论时 `phase=IN_PROGRESS`，页面显示「审核中」，不显示假结论。
-->
<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import AccountCard from '@/components/AccountCard.vue'
import PageState from '@/components/PageState.vue'
import RiskPanel from '@/components/RiskPanel.vue'
import StatusTag from '@/components/StatusTag.vue'
import { getReport } from '@/api/application'
import { FINAL_DECISION, statusOf } from '@/constants/status'
import type { ReportDetail } from '@/types/domain'

const route = useRoute()
const router = useRouter()
const applicationId = route.params.id as string

const report = ref<ReportDetail | null>(null)
const loading = ref(true)
const error = ref<string | null>(null)

/** 加载报告；失败时保留错误文案供 PageState 展示。 */
async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    report.value = await getReport(applicationId)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载报告失败'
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
        <h2>最终结果与账户</h2>
        <p class="hint">审核结论与账户结果分区展示：审批通过不代表开户成功。</p>
      </div>
      <div class="row">
        <el-button @click="router.push('/applications')">返回列表</el-button>
        <el-button @click="router.push(`/applications/${applicationId}/progress`)">查看进度</el-button>
        <el-button @click="load">刷新</el-button>
      </div>
    </div>

    <PageState :loading="loading" :error="error" @retry="load">
      <template v-if="report">
        <div class="panel">
          <h3 class="panel-title">申请概览</h3>
          <div class="row">
            <StatusTag :code="report.application.status" kind="application" />
            <span class="mono muted">{{ report.application.application_id }}</span>
            <span class="muted">· {{ report.application.account_type }}</span>
          </div>
        </div>

        <el-alert v-if="report.phase === 'IN_PROGRESS'" type="info" :closable="false" show-icon
                  title="审核尚未结束" description="结论产生后会在本页展示；账户结果同样在开户完成后更新。" />

        <div class="grid-2 mt-16">
          <!-- 卡片一：审核结论 -->
          <div class="panel">
            <h3 class="panel-title">审核结论</h3>
            <template v-if="report.decision">
              <div class="row">
                <el-tag size="large" :type="report.decision === 'APPROVED' ? 'success' : 'danger'">
                  {{ statusOf(FINAL_DECISION, report.decision).label }}
                </el-tag>
                <span class="mono muted">{{ report.decision }}</span>
              </div>
              <p class="mt-8">{{ report.decision_reason || '—' }}</p>
            </template>
            <p v-else class="muted">尚未产生结论。</p>
          </div>

          <!-- 卡片二：账户结果（独立组件，不读审核结论） -->
          <AccountCard :account="report.account" :fallback-status="report.account_status" />
        </div>

        <div class="grid-2">
          <RiskPanel :risk="report.risk" />

          <div class="panel">
            <h3 class="panel-title">核验与筛查</h3>
            <el-descriptions :column="1" size="small" border>
              <el-descriptions-item label="身份核验">
                <StatusTag v-if="report.verification" :code="report.verification.status" kind="verify" />
                <span v-else class="muted">—</span>
              </el-descriptions-item>
              <el-descriptions-item label="名单筛查">
                <StatusTag v-if="report.screening" :code="report.screening.status" kind="screen" />
                <span v-else class="muted">—</span>
              </el-descriptions-item>
              <el-descriptions-item label="名单版本">
                {{ report.screening?.data_version || '—' }}
              </el-descriptions-item>
            </el-descriptions>
            <p class="muted mt-8">疑似匹配只代表「需要人工核实」，不会自动拒绝。</p>
          </div>
        </div>
      </template>
    </PageState>
  </div>
</template>
