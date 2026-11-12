<!--
layouts/AppLayout.vue
登录后的主布局：左侧菜单（按角色过滤）+ 顶栏（角色/退出）+ 内容区。

菜单来源就是路由表：`meta.roles` 含当前角色、且没标 `hidden` 的才显示，
所以「加一个页面」只需要改路由文件，不用回来改这里。
-->
<script setup lang="ts">
import { computed, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
// 菜单图标显式导入（此前是 main.ts 全局注册整套图标包，按需引入后改为只打包这 9 个）。
// 路由 meta.icon 存的是图标名字符串，这里用映射表把字符串换回组件。
import {
  Clock, DataAnalysis, Document, EditPen,
  FolderOpened, InfoFilled, Notebook, Tickets, UserFilled,
} from '@element-plus/icons-vue'

import { useUserStore } from '@/stores/user'
import { clearSession } from '@/utils/session'
import { logout } from '@/api/auth'

const route = useRoute()
const router = useRouter()
const user = useUserStore()

/** 图标名 → 组件映射；新增菜单用了新图标时，在这里补一行 import 与映射即可。 */
const iconMap: Record<string, Component> = {
  Clock, DataAnalysis, Document, EditPen,
  FolderOpened, InfoFilled, Notebook, Tickets, UserFilled,
}

/** 从路由表推导当前角色可见的业务菜单。 */
const menus = computed(() => {
  const root = router.getRoutes().find((item) => item.path === '/')
  const children = root?.children ?? []
  return children
    .filter((item) => !item.meta?.hidden)
    .filter((item) => {
      const roles = item.meta?.roles as string[] | undefined
      if (!roles || roles.length === 0) return true
      return user.role ? roles.includes(user.role) : false
    })
    .map((item) => ({
      path: `/${String(item.path).replace(/^\//, '')}`,
      title: String(item.meta?.title ?? ''),
      // 找不到映射时兜底成 Document，避免 <component :is="undefined"> 渲染报错。
      icon: iconMap[String(item.meta?.icon ?? 'Document')] ?? Document,
    }))
})

/** 当前高亮项：用路径前缀匹配，详情页也能高亮到父级菜单。 */
function isActive(path: string): boolean {
  return route.path === path || route.path.startsWith(`${path}/`)
}

/** 退出：先告知服务端（教学环境只是确认），再清本地登录态。 */
async function handleLogout(): Promise<void> {
  try {
    await logout()
  } catch {
    // 服务端不可用也要能退出，否则用户被卡在一个坏掉的会话里。
  }
  user.clear()
  clearSession()
  await router.push('/login')
}
</script>

<template>
  <el-container class="shell">
    <el-aside width="216px" class="side">
      <div class="brand">
        <!-- 渐变 Logo 块：纯装饰，文字仍是普通 DOM 保证可复制/可读 -->
        <div class="brand-line">
          <span class="brand-mark">KYC</span>
          <span class="brand-badge">v1.0</span>
        </div>
        <span class="brand-text">智能开户与合规审核</span>
      </div>
      <el-menu :default-active="route.path" router class="side-menu">
        <el-menu-item v-for="item in menus" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.title }}</span>
        </el-menu-item>
      </el-menu>
      <div class="side-foot muted">教学模拟数据 · 不接入真实客户信息</div>
    </el-aside>

    <el-container>
      <el-header class="top">
        <div class="top-title">
          <span class="top-bar" />
          {{ route.meta.title }}
        </div>
        <div class="row">
          <el-tag type="info" effect="plain">{{ user.roleLabel }}</el-tag>
          <span class="muted mono">{{ user.userId }}</span>
          <el-button text @click="router.push('/baseline')">基线说明</el-button>
          <el-button text type="danger" @click="handleLogout">退出</el-button>
        </div>
      </el-header>
      <el-main class="main">
        <!-- 路由过渡动画：进入上浮淡入、离场快速淡出（样式在 layout.css） -->
        <RouterView v-slot="{ Component }">
          <Transition name="page-fade" mode="out-in">
            <component :is="Component" :key="route.fullPath" />
          </Transition>
        </RouterView>
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.shell {
  height: 100vh;
}

/* ---------- 侧边栏：深空蓝渐变 + 底部青色微光 ---------- */

.side {
  /* 三层渐变：纵向深蓝 → 更深，再叠一层底部青色辉光 */
  background:
    linear-gradient(180deg, rgba(6, 182, 212, 0.10), transparent 30%),
    linear-gradient(160deg, #0e1729 0%, #131f38 55%, #0c1526 100%);
  color: #dbe3f0;
  display: flex;
  flex-direction: column;
}

.brand {
  padding: 18px 16px 14px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.brand-line {
  display: flex;
  align-items: center;
  gap: 8px;
}

.brand-mark {
  display: inline-block;
  font-size: 20px;
  font-weight: 800;
  letter-spacing: 3px;
  /* 渐变文字 + 青色投影：Logo 的「霓虹」效果 */
  background: linear-gradient(135deg, #7dd3fc 0%, #38bdf8 45%, #22d3ee 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  -webkit-text-fill-color: transparent;
  text-shadow: none;
  filter: drop-shadow(0 0 10px rgba(34, 211, 238, 0.35));
}

.brand-badge {
  /* 版本小徽标：青色描边胶囊 */
  font-size: 10px;
  line-height: 1;
  padding: 3px 7px;
  border-radius: 999px;
  color: #7dd3fc;
  border: 1px solid rgba(125, 211, 252, 0.45);
  background: rgba(14, 165, 233, 0.12);
}

.brand-text {
  font-size: 12px;
  color: #93a4c1;
}

.side-menu {
  flex: 1;
  border-right: none;
  background: transparent;
  --el-menu-bg-color: transparent;
  --el-menu-text-color: #c6d1e3;
  --el-menu-hover-bg-color: rgba(255, 255, 255, 0.06);
  --el-menu-active-color: #ffffff;
}

/* 激活项：品牌色渐变底 + 左侧霓虹竖条 + 外发光 */
.side-menu :deep(.el-menu-item.is-active) {
  position: relative;
  background: linear-gradient(90deg, rgba(37, 99, 235, 0.55), rgba(6, 182, 212, 0.25));
  box-shadow: inset 0 0 0 1px rgba(125, 211, 252, 0.18), 0 4px 14px rgba(6, 182, 212, 0.25);
}

.side-menu :deep(.el-menu-item.is-active)::before {
  content: '';
  position: absolute;
  left: 0;
  top: 20%;
  bottom: 20%;
  width: 3px;
  border-radius: 2px;
  background: #22d3ee;
  box-shadow: 0 0 8px rgba(34, 211, 238, 0.8);
}

.side-menu :deep(.el-menu-item) {
  transition: all var(--kyc-dur-fast) ease;
}

.side-foot {
  padding: 12px 16px;
  font-size: 11px;
  color: #6f80a0;
}

/* ---------- 顶栏：白底毛玻璃 + 渐变标题竖条 ---------- */

.top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: rgba(255, 255, 255, 0.82);
  /* 毛玻璃：内容区滚动到顶栏下时有通透感 */
  backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--kyc-border);
  height: 56px;
  position: relative;
  z-index: 5;
}

.top-title {
  display: flex;
  align-items: center;
  gap: 10px;
  font-weight: 600;
}

.top-bar {
  width: 4px;
  height: 18px;
  border-radius: 2px;
  background: var(--kyc-brand-grad);
  box-shadow: 0 0 8px rgba(6, 182, 212, 0.45);
}

.main {
  padding: 0;
  background: transparent;
  overflow-y: auto;
}
</style>
