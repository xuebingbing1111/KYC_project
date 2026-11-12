<!--
views/system/Statistics.vue
统计面板（13 页之 11）。

三组分布分别来自不同的表（申请结论 / 风险评估 / 账户），**不互相推导**：
用「结论」反推「风险」在数学上就不成立，只是看起来整齐。
数字全部实时聚合（后端 GROUP BY），页面上不做二次加工，
所以「页面上的数字」与「业务表里的行数」永远一致。

账户列表（`GET /accounts`）并入本页作为一个区块：
契约里有这个接口，但没有独立的第 14 个页面，运维视角看它就应该在统计页。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import PageState from '@/components/PageState.vue'
import StatusTag from '@/components/StatusTag.vue'
import { listAccounts } from '@/api/account'
import { getStatistics } from '@/api/statistics'
import { ACCOUNT_STATUS, FINAL_DECISION, RISK_LEVEL, labelOf } from '@/constants/status'
import type { AccountItem, DistributionItem, Statistics } from '@/types/domain'

const stats = ref<Statistics | null>(null)
const accounts = ref<AccountItem[]>([])
const accountTotal = ref(0)
const loading = ref(true)
const error = ref<string | null>(null)
const accountStatus = ref<string | undefined>(undefined)

/** 风险等级中文标签（从 constants 里取，避免重复定义）。 */
const RISK_LEVEL_LABELS: Record<string, string> = {
  LOW: RISK_LEVEL.LOW?.label ?? 'LOW',
  MEDIUM: RISK_LEVEL.MEDIUM?.label ?? 'MEDIUM',
  HIGH: RISK_LEVEL.HIGH?.label ?? 'HIGH',
}

/**
 * 决策分布的中文标签：key 是落库结论编码（APPROVED/REJECTED/RETURNED），
 * 不是审核动作（APPROVE…），两者不能混用。
 */
const DECISION_LABELS: Record<string, string> = {
  APPROVED: FINAL_DECISION.APPROVED?.label ?? 'APPROVED',
  REJECTED: FINAL_DECISION.REJECTED?.label ?? 'REJECTED',
  RETURNED: FINAL_DECISION.RETURNED?.label ?? 'RETURNED',
}

/** 账户状态中文标签（同上）。 */
const ACCOUNT_LABEL: Record<string, string> = {
  NOT_OPENED: ACCOUNT_STATUS.NOT_OPENED?.label ?? 'NOT_OPENED',
  OPENING: ACCOUNT_STATUS.OPENING?.label ?? 'OPENING',
  OPENED: ACCOUNT_STATUS.OPENED?.label ?? 'OPENED',
  OPEN_FAILED: ACCOUNT_STATUS.OPEN_FAILED?.label ?? 'OPEN_FAILED',
}

/** 决策分布：编码转中文（未知编码走兜底，暴露后端新增值）。 */
const decisionRows = computed(() => decorate(stats.value?.decision_distribution ?? [], DECISION_LABELS))
/** 风险分布。 */
const riskRows = computed(() => decorate(stats.value?.risk_distribution ?? [], RISK_LEVEL_LABELS))
/** 账户分布。 */
const accountRows = computed(() => decorate(stats.value?.account_distribution ?? [], ACCOUNT_LABEL))

/** 给分布项补中文标签与占比（占比用于条形长度）。 */
function decorate(items: DistributionItem[], labels: Record<string, string>) {
  const sum = items.reduce((acc, item) => acc + item.count, 0) || 1
  return items.map((item) => ({
    ...item,
    label: labelOf(labels, item.key),
    percent: Math.round((item.count / sum) * 100),
  }))
}

/** 加载统计与账户列表。 */
async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const [summary, accountPage] = await Promise.all([
      getStatistics(),
      listAccounts(accountStatus.value, 1, 10),
    ])
    stats.value = summary
    accounts.value = accountPage.items
    accountTotal.value = accountPage.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

/** 账户状态筛选。 */
async function filterAccounts(value: string | undefined): Promise<void> {
  accountStatus.value = value
  try {
    const page = await listAccounts(value, 1, 10)
    accounts.value = page.items
    accountTotal.value = page.total
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载账户失败'
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>统计面板</h2>
        <p class="hint">全部为实时聚合：数字与业务表行数一致，不做快照缓存。</p>
      </div>
      <el-button @click="load">刷新</el-button>
    </div>

    <PageState :loading="loading" :error="error" @retry="load">
      <div class="grid-3">
        <div class="panel">
          <div class="stat-value">{{ stats?.total_applications ?? 0 }}</div>
          <div class="stat-label">申请总数</div>
        </div>
        <div class="panel">
          <div class="stat-value">{{ stats?.pending_reviews ?? 0 }}</div>
          <div class="stat-label">待处理审核任务</div>
        </div>
        <div class="panel">
          <div class="stat-value">{{ stats?.opened_accounts ?? 0 }}</div>
          <div class="stat-label">已开户数</div>
        </div>
      </div>

      <div class="grid-3">
        <div class="panel">
          <h3 class="panel-title">审核结论分布</h3>
          <div v-for="item in decisionRows" :key="item.key" class="bar-row">
            <span class="bar-label">{{ item.label }}</span>
            <el-progress :percentage="item.percent" :show-text="false" class="bar" />
            <span class="muted">{{ item.count }}</span>
          </div>
          <p v-if="!decisionRows.length" class="muted">还没有结论数据。</p>
        </div>

        <div class="panel">
          <h3 class="panel-title">风险等级分布</h3>
          <div v-for="item in riskRows" :key="item.key" class="bar-row">
            <span class="bar-label">{{ item.label }}</span>
            <el-progress :percentage="item.percent" :show-text="false" class="bar" />
            <span class="muted">{{ item.count }}</span>
          </div>
          <p v-if="!riskRows.length" class="muted">还没有风险评估数据。</p>
        </div>

        <div class="panel">
          <h3 class="panel-title">账户状态分布</h3>
          <div v-for="item in accountRows" :key="item.key" class="bar-row">
            <span class="bar-label">{{ item.label }}</span>
            <el-progress :percentage="item.percent" :show-text="false" class="bar" />
            <span class="muted">{{ item.count }}</span>
          </div>
          <p v-if="!accountRows.length" class="muted">还没有账户数据。</p>
        </div>
      </div>

      <div class="panel">
        <div class="page-head" style="margin-bottom: 8px">
          <h3 class="panel-title" style="margin: 0">账户开立情况（运维视角）</h3>
          <el-select :model-value="accountStatus" placeholder="全部状态" clearable style="width: 180px"
                     @change="(value: unknown) => filterAccounts(value ? String(value) : undefined)">
            <el-option label="未开户" value="NOT_OPENED" />
            <el-option label="开户中" value="OPENING" />
            <el-option label="已开户" value="OPENED" />
            <el-option label="开户失败" value="OPEN_FAILED" />
          </el-select>
        </div>

        <el-table :data="accounts" size="small">
          <el-table-column label="申请编号" min-width="200">
            <template #default="{ row }"><span class="mono">{{ row.application_id }}</span></template>
          </el-table-column>
          <el-table-column label="账户号" width="160">
            <template #default="{ row }">
              <span class="mono">{{ row.account_ref_masked || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="150">
            <template #default="{ row }"><StatusTag :code="row.status" kind="account" /></template>
          </el-table-column>
          <el-table-column label="失败原因" min-width="200">
            <template #default="{ row }">
              <span class="muted">{{ row.failure_reason || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="开户时间" width="170">
            <template #default="{ row }"><span class="muted">{{ row.opened_at || '—' }}</span></template>
          </el-table-column>
        </el-table>
        <p class="muted mt-8">共 {{ accountTotal }} 条（最多显示前 10 条）</p>
      </div>
    </PageState>
  </div>
</template>

<style scoped>
.bar-row {
  display: grid;
  grid-template-columns: 84px 1fr 32px;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 13px;
}

.bar-label {
  color: var(--kyc-text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
