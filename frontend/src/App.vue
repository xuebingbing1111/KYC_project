<!--
App.vue
根组件：ConfigProvider（中文语言包）+ RouterView。

布局拆分放在路由层：/login 用独立外壳，其余页面挂在 AppLayout 下（侧栏 + 顶栏）。
这样页面组件里不用关心「我有没有侧栏」，也不会出现登录页带侧栏这种错位。

语言包走 ConfigProvider 是按需引入后的标准做法：分页/消息框等内置文案
（如「共 x 条」）不再由 app.use(ElementPlus, { locale }) 注入，必须包在 provider 里。
-->
<script setup lang="ts">
import { RouterView } from 'vue-router'
// 中文语言包：分页总数、消息框按钮等 Element Plus 内置文案的中文化。
import zhCn from 'element-plus/es/locale/lang/zh-cn'
</script>

<template>
  <el-config-provider :locale="zhCn">
    <RouterView />
  </el-config-provider>
</template>
