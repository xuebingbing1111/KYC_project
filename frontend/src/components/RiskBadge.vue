<!--
components/RiskBadge.vue
风险分数 + 等级 + 因素数量。

分数的含义（LOW/ MEDIUM / HIGH 的区间）由后端规则模块决定，
前端只负责展示：**不在这里按分数推断等级**，否则两处阈值迟早不一致。
-->
<script setup lang="ts">
import StatusTag from './StatusTag.vue'

withDefaults(defineProps<{
  score?: number | null
  level?: string | null
  factorCount?: number
}>(), { score: null, level: null, factorCount: 0 })
</script>

<template>
  <div class="row">
    <span class="score">{{ score ?? '—' }}</span>
    <span class="unit muted">分</span>
    <StatusTag :code="level" kind="risk" />
    <span v-if="factorCount" class="muted">命中 {{ factorCount }} 项因素</span>
  </div>
</template>

<style scoped>
/* 分数主体：渐变描金大数字（等级颜色仍由 StatusTag 表达，这里只做装饰） */
.score {
  font-size: 22px;
  font-weight: 700;
  background: var(--kyc-brand-grad);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  -webkit-text-fill-color: transparent;
}

.unit {
  margin-left: -4px;
}
</style>
