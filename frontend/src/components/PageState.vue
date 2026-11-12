<!--
components/PageState.vue
页面四态的统一容器：加载中 / 出错 / 空数据 / 正常内容。

为什么统一：每页各写一遍「v-if loading ... v-else-if error ...」，
必然有页面漏掉空态，演示时点进去就是一块白板。这里一次写清，
页面只需要传 `loading / error / empty` 三个开关。

错误态提供「重试」按钮（抛 retry 事件），而不是让用户刷新整页。
-->
<script setup lang="ts">
withDefaults(defineProps<{
  loading?: boolean
  error?: string | null
  empty?: boolean
  emptyText?: string
  loadingText?: string
}>(), {
  loading: false,
  error: null,
  empty: false,
  emptyText: '暂无数据',
  loadingText: '加载中…',
})

defineEmits<{ (event: 'retry'): void }>()
</script>

<template>
  <div v-if="loading" class="state">
    <el-skeleton :rows="4" animated />
    <div class="muted mt-8">{{ loadingText }}</div>
  </div>

  <div v-else-if="error" class="state">
    <el-alert type="error" :closable="false" show-icon :title="error" />
    <el-button class="mt-8" size="small" @click="$emit('retry')">重试</el-button>
  </div>

  <el-empty v-else-if="empty" :description="emptyText" />

  <slot v-else />
</template>

<style scoped>
.state {
  padding: 8px 0;
}
</style>
