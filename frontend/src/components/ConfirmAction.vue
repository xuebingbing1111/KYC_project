<!--
components/ConfirmAction.vue
需要二次确认的操作按钮（提交申请、审批决定、补件）。

为什么抽出来：这三个动作都会改变业务状态且不可撤销，
「点一下就走」在演示时最容易误触。统一走 ElMessageBox 确认，
按钮的 loading / disabled 也统一处理，避免每页写一套。
-->
<script setup lang="ts">
import { ElMessageBox } from 'element-plus'

const props = withDefaults(defineProps<{
  label: string
  title?: string
  message?: string
  type?: 'primary' | 'success' | 'warning' | 'danger' | 'info'
  disabled?: boolean
  loading?: boolean
  confirmText?: string
}>(), {
  title: '请确认',
  message: '该操作会改变业务状态，确认继续？',
  type: 'primary',
  disabled: false,
  loading: false,
  confirmText: '确认',
})

const emit = defineEmits<{ (event: 'confirm'): void }>()

/** 先弹确认框，用户确认后才把事件抛给页面（页面再发请求）。 */
async function handleClick(): Promise<void> {
  try {
    await ElMessageBox.confirm(props.message, props.title, {
      confirmButtonText: props.confirmText,
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    // 取消：什么都不做，不抛错也不提示（用户知道自己点了取消）。
    return
  }
  emit('confirm')
}
</script>

<template>
  <el-button :type="type" :disabled="disabled" :loading="loading" @click="handleClick">
    {{ label }}
  </el-button>
</template>
