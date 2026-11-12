<!--
views/system/Forbidden.vue
403 / 404 共用页。

为什么需要它：路由守卫拦下越权访问后如果无处可去，用户只会看到空白页。
这里明确说明「这是前端分流的结果，服务端也会拒绝」，避免误以为系统坏了。
404 复用同一个组件，用路由 meta.notFound 区分文案。
-->
<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { landingPath } from '@/stores/user'
import { getRole } from '@/utils/session'

const route = useRoute()
const router = useRouter()

/** 是 404 还是 403：由路由 meta 决定。 */
const notFound = computed(() => Boolean(route.meta.notFound))
const title = computed(() => (notFound.value ? '页面不存在' : '无权访问'))
const hint = computed(() => (notFound.value
  ? '链接可能已失效，或该页面从未存在。'
  : '当前角色没有这个页面的权限。即使绕过前端，服务端仍会拒绝（403）。'))

/** 回自己的首页。 */
function goHome(): void {
  void router.push(landingPath(getRole()))
}
</script>

<template>
  <div class="page">
    <div class="panel center">
      <el-result :icon="notFound ? 'warning' : 'error'" :title="title" :sub-title="hint">
        <template #extra>
          <el-button type="primary" @click="goHome">回到首页</el-button>
          <el-button @click="router.back()">返回上一页</el-button>
        </template>
      </el-result>
    </div>
  </div>
</template>

<style scoped>
.center {
  padding: 40px 20px;
}
</style>
