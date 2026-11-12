<!--
views/customer/ApplicationForm.vue
开户申请表单（13 页之 3）：新建草稿 / 编辑草稿。

两个入口共用一个组件：
- `/applications/new`：新建，保存后跳到资料上传；
- `/applications/:id/edit`：编辑，只有 DRAFT 能进来（后端也会拦）。

字段校验与后端同口径（姓名 2-50、年龄 18-120、手机号 11 位、用途 ≥2 字）。
前端校验只是「少跑一趟」，服务端仍是最终判据。
-->
<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'

import PageState from '@/components/PageState.vue'
import { createApplication, getApplication, updateApplication } from '@/api/application'
import type { ApplicationForm } from '@/api/application'

const route = useRoute()
const router = useRouter()

const formRef = ref<FormInstance>()
const loading = ref(false)
const saving = ref(false)
const error = ref<string | null>(null)

/** 编辑态的申请编号；为空表示新建。 */
const editingId = computed(() => (route.params.id as string | undefined) ?? null)

const form = reactive<ApplicationForm>({
  full_name: '',
  age: 30,
  occupation: '',
  phone: '',
  address: '',
  account_type: 'Ⅰ类账户',
  purpose: '',
})

const rules: FormRules = {
  full_name: [{ required: true, min: 2, max: 50, message: '请填写 2-50 字的姓名', trigger: 'blur' }],
  age: [{ required: true, type: 'number', min: 18, max: 120, message: '年龄需在 18-120 之间', trigger: 'blur' }],
  occupation: [{ required: true, message: '请填写职业', trigger: 'blur' }],
  phone: [{ required: true, pattern: /^1\d{10}$/, message: '请填写 11 位手机号', trigger: 'blur' }],
  address: [{ required: true, min: 2, max: 200, message: '请填写联系地址', trigger: 'blur' }],
  purpose: [{ required: true, min: 2, max: 500, message: '请填写开户用途', trigger: 'blur' }],
}

/** 编辑态加载：非草稿不允许改，直接给出提示并返回列表。 */
async function loadExisting(): Promise<void> {
  if (!editingId.value) return
  loading.value = true
  try {
    const data = await getApplication(editingId.value)
    Object.assign(form, {
      full_name: data.full_name ?? '',
      age: data.age ?? 30,
      occupation: data.occupation ?? '',
      phone: '',
      address: data.address ?? '',
      account_type: (data.account_type as ApplicationForm['account_type']) ?? 'Ⅰ类账户',
      purpose: data.purpose ?? '',
    })
    if (data.status !== 'DRAFT') {
      error.value = `当前状态 ${data.status} 不可编辑；已提交的申请请走补件流程。`
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载申请失败'
  } finally {
    loading.value = false
  }
}

/** 保存草稿：新建 → 跳资料上传；编辑 → 留在本页并提示已保存。 */
async function handleSave(next: 'documents' | 'stay'): Promise<void> {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  saving.value = true
  error.value = null
  try {
    if (editingId.value) {
      await updateApplication(editingId.value, { ...form })
      ElMessage.success('草稿已保存')
      if (next === 'documents') await router.push(`/applications/${editingId.value}/documents`)
      return
    }
    const created = await createApplication({ ...form })
    ElMessage.success('草稿已创建，请继续上传资料')
    await router.push(`/applications/${created.application_id}/documents`)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '保存失败'
  } finally {
    saving.value = false
  }
}

onMounted(loadExisting)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>{{ editingId ? '编辑申请草稿' : '开户申请表单' }}</h2>
        <p class="hint">保存后为草稿；提交前请确认资料齐全，提交会立即启动工作流。</p>
      </div>
      <el-button @click="router.push('/applications')">返回列表</el-button>
    </div>

    <PageState :loading="loading" :error="error">
      <div class="panel">
        <el-form ref="formRef" :model="form" :rules="rules" label-width="96px">
          <div class="grid-2">
            <el-form-item label="姓名" prop="full_name">
              <el-input v-model="form.full_name" placeholder="虚构姓名即可" />
            </el-form-item>
            <el-form-item label="年龄" prop="age">
              <el-input-number v-model="form.age" :min="18" :max="120" controls-position="right" />
            </el-form-item>
            <el-form-item label="职业" prop="occupation">
              <el-input v-model="form.occupation" placeholder="如 教师 / 工程师" />
            </el-form-item>
            <el-form-item label="手机号" prop="phone">
              <el-input v-model="form.phone" placeholder="11 位手机号（虚构）" maxlength="11" />
            </el-form-item>
            <el-form-item label="联系地址" prop="address">
              <el-input v-model="form.address" placeholder="虚构地址" />
            </el-form-item>
            <el-form-item label="账户类型" prop="account_type">
              <el-select v-model="form.account_type" class="full">
                <el-option label="Ⅰ类账户" value="Ⅰ类账户" />
                <el-option label="Ⅱ类账户（需地址证明）" value="Ⅱ类账户" />
              </el-select>
            </el-form-item>
          </div>

          <el-form-item label="开户用途" prop="purpose">
            <el-input v-model="form.purpose" type="textarea" :rows="3" maxlength="500" show-word-limit
                      placeholder="用途描述过短会命中风险规则，例如「工资收入与日常储蓄，用于正常消费」" />
          </el-form-item>

          <div class="row">
            <el-button type="primary" :loading="saving" @click="handleSave('documents')">
              保存并去上传资料
            </el-button>
            <el-button :loading="saving" @click="handleSave('stay')">仅保存草稿</el-button>
            <span class="muted">提交申请在「资料上传与完整性」页完成</span>
          </div>
        </el-form>
      </div>
    </PageState>
  </div>
</template>

<style scoped>
.full {
  width: 100%;
}
</style>
