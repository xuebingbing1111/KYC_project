/*
router/index.ts
路由表（13 个业务页 + 登录 + 403）。

结构：
- `/login` 独立于布局；
- 其余页面挂在 `AppLayout` 下（有侧栏与顶栏）；
- 每条路由的 `meta.roles` 声明「这页给谁看」，守卫据此分流。

再次强调：`meta.roles` 只影响**能不能点开这个页面**，
数据权限由后端按 Token 校验，前端不参与判定。
*/
import { createRouter, createWebHistory } from 'vue-router'

import AppLayout from '@/layouts/AppLayout.vue'
import { resolveNavigation } from './guards'
import { getRole, getToken } from '@/utils/session'
import type { RoleCode } from '@/types/domain'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/system/Login.vue'),
      meta: { title: '登录' },
    },
    {
      path: '/',
      component: AppLayout,
      redirect: '/applications',
      children: [
        // ── 客户端 5 页 ──
        {
          path: 'applications',
          name: 'application-list',
          component: () => import('@/views/customer/ApplicationList.vue'),
          meta: { title: '我的开户申请', roles: ['CUSTOMER'], icon: 'Document' },
        },
        {
          path: 'applications/new',
          name: 'application-new',
          component: () => import('@/views/customer/ApplicationForm.vue'),
          meta: { title: '开户申请表单', roles: ['CUSTOMER'], icon: 'EditPen' },
        },
        {
          path: 'applications/:id/edit',
          name: 'application-edit',
          component: () => import('@/views/customer/ApplicationForm.vue'),
          meta: { title: '编辑申请草稿', roles: ['CUSTOMER'], hidden: true },
        },
        {
          path: 'applications/:id/documents',
          name: 'application-documents',
          component: () => import('@/views/customer/Documents.vue'),
          meta: { title: '资料上传与完整性', roles: ['CUSTOMER'], icon: 'FolderOpened' },
        },
        {
          path: 'applications/:id/progress',
          name: 'application-progress',
          component: () => import('@/views/customer/Progress.vue'),
          meta: {
            title: '申请进度与工作流事件',
            roles: ['CUSTOMER', 'KYC_REVIEWER', 'COMPLIANCE_OFFICER', 'ADMIN'],
            hidden: true,
          },
        },
        {
          path: 'applications/:id/result',
          name: 'application-result',
          component: () => import('@/views/customer/Result.vue'),
          meta: {
            title: '最终结果与账户',
            roles: ['CUSTOMER', 'KYC_REVIEWER', 'COMPLIANCE_OFFICER', 'ADMIN'],
            hidden: true,
          },
        },
        // ── 审核端 4 页 ──
        {
          path: 'reviews',
          name: 'review-queue',
          component: () => import('@/views/review/ReviewQueue.vue'),
          meta: { title: '审核待办', roles: ['KYC_REVIEWER', 'COMPLIANCE_OFFICER'], icon: 'Tickets' },
        },
        {
          path: 'reviews/history',
          name: 'review-history',
          component: () => import('@/views/review/ReviewHistory.vue'),
          meta: { title: '审核历史', roles: ['KYC_REVIEWER', 'COMPLIANCE_OFFICER'], icon: 'Clock' },
        },
        {
          path: 'reviews/:taskId',
          name: 'review-workbench',
          component: () => import('@/views/review/ReviewWorkbench.vue'),
          meta: { title: 'KYC 审核工作台', roles: ['KYC_REVIEWER'], hidden: true },
        },
        {
          path: 'compliance/:taskId',
          name: 'compliance-workbench',
          component: () => import('@/views/review/ComplianceWorkbench.vue'),
          meta: { title: '合规审核工作台', roles: ['COMPLIANCE_OFFICER'], hidden: true },
        },
        // ── 管理端 3 页 + 基线说明 ──
        {
          path: 'statistics',
          name: 'statistics',
          component: () => import('@/views/system/Statistics.vue'),
          meta: { title: '统计面板', roles: ['ADMIN'], icon: 'DataAnalysis' },
        },
        {
          path: 'audit-logs',
          name: 'audit-logs',
          component: () => import('@/views/system/AuditLogs.vue'),
          meta: { title: '审计日志', roles: ['ADMIN'], icon: 'Notebook' },
        },
        {
          path: 'users',
          name: 'users',
          component: () => import('@/views/system/Users.vue'),
          meta: { title: '用户与角色', roles: ['ADMIN'], icon: 'UserFilled' },
        },
        {
          path: 'baseline',
          name: 'baseline',
          component: () => import('@/views/system/Baseline.vue'),
          meta: { title: '状态模型与基线说明', icon: 'InfoFilled' },
        },
        {
          path: '403',
          name: 'forbidden',
          component: () => import('@/views/system/Forbidden.vue'),
          meta: { title: '无权访问', hidden: true },
        },
        {
          path: ':pathMatch(.*)*',
          name: 'not-found',
          component: () => import('@/views/system/Forbidden.vue'),
          meta: { title: '页面不存在', hidden: true, notFound: true },
        },
      ],
    },
  ],
})

// 全局前置守卫：把纯函数决策落地成跳转。
router.beforeEach((to) => {
  const decision = resolveNavigation(to.path, to.meta.roles as RoleCode[] | undefined,
    getToken(), getRole())
  if (decision === true) return true
  return decision
})

// 标题跟随页面，便于演示时浏览器标签也能对上。
router.afterEach((to) => {
  const title = (to.meta.title as string | undefined) ?? 'KYC 智能开户'
  document.title = `${title} · KYC 智能开户与合规审核`
})

export default router
