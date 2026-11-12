<!--
components/EvidencePanel.vue
审核工作台左栏：申请摘要 + 身份核验 + 名单筛查。

数据来自 `GET /applications/{id}/review-detail`（MySQL 组装），
不读检查点 —— 检查点丢了也要能审核。

脱敏口径：这里只有一个客户姓名与脱敏手机号（来自申请快照），
没有任何证件号原文；名单候选只给编号与相似度，且明确标注「需人工核实」。
-->
<script setup lang="ts">
import StatusTag from './StatusTag.vue'
import { DOC_TYPE_LABEL, labelOf } from '@/constants/status'
import type { ReportDetail } from '@/types/domain'

defineProps<{
  report: ReportDetail | null
}>()

/** 相似度百分比：后端给 0~1 的浮点，空值显示 —。 */
function percent(value?: number | null): string {
  return value === null || value === undefined ? '—' : `${Math.round(value * 100)}%`
}
</script>

<template>
  <div class="panel">
    <h3 class="panel-title">申请与证据</h3>

    <template v-if="report">
      <el-descriptions :column="1" size="small" border>
        <el-descriptions-item label="申请编号">
          <span class="mono">{{ report.application.application_id }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="申请人">
          {{ report.application.full_name || '—' }}（{{ report.application.age ?? '—' }} 岁 ·
          {{ report.application.occupation || '—' }}）
        </el-descriptions-item>
        <el-descriptions-item label="联系方式">
          <span class="mono">{{ report.application.phone_masked || '—' }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="账户类型">
          {{ report.application.account_type }}
        </el-descriptions-item>
        <el-descriptions-item label="开户用途">
          {{ report.application.purpose || '—' }}
        </el-descriptions-item>
        <el-descriptions-item label="申请状态">
          <StatusTag :code="report.application.status" kind="application" />
        </el-descriptions-item>
      </el-descriptions>

      <h4 class="sub">身份核验</h4>
      <div v-if="report.verification" class="row">
        <!-- 核验状态是 PASS/FAIL/REVIEW/UNAVAILABLE，用 verify 域映射。 -->
        <StatusTag :code="report.verification.status" kind="verify" />
        <span class="muted">提供方 {{ report.verification.provider || '—' }}</span>
        <span v-if="report.verification.status !== 'PASS'" class="muted">
          · 非 PASS 一律转人工，不默认放行
        </span>
      </div>
      <p v-else class="muted">暂无核验记录。</p>

      <h4 class="sub">名单筛查</h4>
      <div v-if="report.screening" class="row">
        <!-- 筛查状态是 NO_MATCH/PENDING/POSSIBLE_MATCH/UNAVAILABLE，用 screen 域映射。 -->
        <StatusTag :code="report.screening.status" kind="screen" />
        <span class="muted">数据版本 {{ report.screening.data_version || '—' }}</span>
      </div>
      <p v-else class="muted">暂无筛查记录。</p>

      <el-table v-if="report.screening && report.screening.candidates.length"
                :data="report.screening.candidates" size="small" class="mt-8">
        <el-table-column prop="candidate_ref" label="候选编号" width="140">
          <template #default="{ row }">
            <span class="mono">{{ row.candidate_ref || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="相似度" width="100">
          <template #default="{ row }">{{ percent(row.match_score) }}</template>
        </el-table-column>
        <el-table-column label="说明">
          <template #default>
            <el-tag size="small" type="warning" effect="plain">需人工核实</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <p v-else class="muted">尚未加载到证据。</p>
  </div>
</template>

<style scoped>
.sub {
  margin: 18px 0 8px;
  font-size: 14px;
  font-weight: 600;
}
</style>
