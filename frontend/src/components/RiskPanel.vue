<!--
components/RiskPanel.vue
审核工作台中栏：分数、等级、规则版本、**逐条因素**。

为什么要逐条因素：只给一个 42 分，审核员无法判断「该不该通过」；
给出「用途描述过于简单 +6，原因：……」才有可复核性。
因素的编码、分值、原因全部由后端规则模块给出，前端原样展示。
-->
<script setup lang="ts">
import RiskBadge from './RiskBadge.vue'
import type { RiskBlock } from '@/types/domain'

defineProps<{
  risk?: RiskBlock | null
}>()
</script>

<template>
  <div class="panel">
    <h3 class="panel-title">风险评估</h3>

    <template v-if="risk">
      <RiskBadge :score="risk.score" :level="risk.level" :factor-count="risk.factors.length" />
      <p class="muted mt-8">
        规则版本 <span class="mono">{{ risk.rule_version }}</span>
        · 分数由独立规则模块确定性计算，模型不参与定分
      </p>

      <el-table v-if="risk.factors.length" :data="risk.factors" size="small" class="mt-16">
        <el-table-column prop="code" label="因素编码" width="190">
          <template #default="{ row }">
            <span class="mono">{{ row.code }}</span>
          </template>
        </el-table-column>
        <el-table-column label="分值" width="70">
          <template #default="{ row }">+{{ row.score ?? 0 }}</template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" />
        <el-table-column label="强制人工" width="100">
          <template #default="{ row }">
            <el-tag v-if="row.force_manual" size="small" type="danger" effect="plain">是</el-tag>
            <span v-else class="muted">否</span>
          </template>
        </el-table-column>
      </el-table>
      <p v-else class="muted mt-8">未命中任何风险因素。</p>
    </template>

    <p v-else class="muted">尚未生成风险评估。</p>
  </div>
</template>
