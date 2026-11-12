<!--
views/system/Users.vue
用户与角色（13 页之 13）。

两件事：
1. 列出演示账号与角色 —— 数据来自 `GET /users`，**不返回任何密码哈希**，
   页面上也不显示密码（演示口令统一写在 README）；
2. 展示 RBAC 矩阵，说明「谁能做什么」。矩阵在这里是**说明性文案**，
   真正的判定在服务端：前端即便把角色改掉，越权请求仍会被 403。
-->
<script setup lang="ts">
import { onMounted, ref } from 'vue'

import PageState from '@/components/PageState.vue'
import { listUsers } from '@/api/statistics'
import type { UserItem } from '@/types/domain'

const rows = ref<UserItem[]>([])
const loading = ref(true)
const error = ref<string | null>(null)

/** RBAC 矩阵（与 DESIGN §4 一致，纯展示）。 */
const matrix = [
  { action: '查看本人申请 / 上传资料 / 提交补件', customer: true, reviewer: false, officer: false, admin: false },
  { action: '查看审核待办与详情', customer: false, reviewer: true, officer: true, admin: false },
  { action: '提交一级审核决定（含升级）', customer: false, reviewer: true, officer: false, admin: false },
  { action: '提交合规复核决定', customer: false, reviewer: false, officer: true, admin: false },
  { action: '查看统计 / 审计 / 用户', customer: false, reviewer: false, officer: false, admin: true },
  { action: '人工修改账户状态', customer: false, reviewer: false, officer: false, admin: false },
]

/** 加载账号列表。 */
async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const result = await listUsers()
    rows.value = result.items
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>用户与角色</h2>
        <p class="hint">演示账号与权限矩阵；密码统一为演示口令，界面不展示任何凭据。</p>
      </div>
      <el-button @click="load">刷新</el-button>
    </div>

    <PageState :loading="loading" :error="error" @retry="load">
      <div class="panel">
        <h3 class="panel-title">演示账号</h3>
        <el-table :data="rows" size="small">
          <el-table-column prop="username" label="用户名" width="180" />
          <el-table-column prop="role_code" label="角色编码" width="200">
            <template #default="{ row }"><span class="mono">{{ row.role_code }}</span></template>
          </el-table-column>
          <el-table-column prop="role_name" label="角色" width="150" />
          <el-table-column prop="status" label="状态" width="110" />
          <el-table-column label="登录后落地页" min-width="160">
            <template #default="{ row }">
              <span class="muted">
                {{ row.role_code === 'CUSTOMER' ? '/applications'
                  : row.role_code === 'ADMIN' ? '/statistics' : '/reviews' }}
              </span>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="panel">
        <h3 class="panel-title">RBAC 矩阵</h3>
        <el-table :data="matrix" size="small">
          <el-table-column prop="action" label="能力" min-width="280" />
          <el-table-column label="客户" width="90" align="center">
            <template #default="{ row }">
              <el-tag v-if="row.customer" size="small" type="success">✓</el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="KYC 审核员" width="110" align="center">
            <template #default="{ row }">
              <el-tag v-if="row.reviewer" size="small" type="success">✓</el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="合规主管" width="110" align="center">
            <template #default="{ row }">
              <el-tag v-if="row.officer" size="small" type="success">✓</el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="管理员" width="100" align="center">
            <template #default="{ row }">
              <el-tag v-if="row.admin" size="small" type="success">✓</el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
        </el-table>
        <p class="muted mt-8">
          说明：矩阵是文档化说明；权限的最终判定始终在服务端（Token 角色 + 对象级授权）。
          账户状态只能由工作流与对账修复动作改变，没有任何角色可以手工改。
        </p>
      </div>
    </PageState>
  </div>
</template>
