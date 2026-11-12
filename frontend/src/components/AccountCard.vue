<!--
components/AccountCard.vue
账户结果卡片（结果页专用）。

核心约束（DESIGN §5.3 / ADR-005）：
**审批通过 ≠ 开户成功**。所以账户结果必须与审核结论**分开显示**，
并且要能显示 `OPENED` 之外的三态，包括 `OPENING`（结果未知）与 `OPEN_FAILED`（失败原因）。
-->
<script setup lang="ts">
import StatusTag from './StatusTag.vue'
import type { AccountBlock } from '@/types/domain'

withDefaults(defineProps<{
  account?: AccountBlock | null
  /** 申请级账户状态镜像：没有账户行时用它兜底展示（例如未获批准）。 */
  fallbackStatus?: string | null
}>(), { account: null, fallbackStatus: null })
</script>

<template>
  <div class="panel">
    <h3 class="panel-title">账户结果</h3>

    <div class="row">
      <StatusTag :code="account?.status ?? fallbackStatus" kind="account" />
      <span v-if="account?.account_ref_masked" class="mono">
        账户号 {{ account.account_ref_masked }}
      </span>
    </div>

    <p v-if="account?.opened_at" class="muted mt-8">开户时间：{{ account.opened_at }}</p>

    <el-alert v-if="account?.status === 'OPENING'" class="mt-16" type="warning" :closable="false"
              show-icon title="开户请求已发出，结果尚未确认"
              description="此时不允许重复开户，需先向外部服务查询结果（对账的 SYNC_ACCOUNT 动作）。" />

    <el-alert v-if="account?.status === 'OPEN_FAILED'" class="mt-16" type="error" :closable="false"
              show-icon title="开户未成功"
              :description="account.failure_reason || '外部服务未返回明确结果，需人工对账'" />

    <p v-if="!account && !fallbackStatus" class="muted mt-8">暂无账户记录。</p>
  </div>
</template>
