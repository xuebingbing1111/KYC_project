<!--
views/customer/Progress.vue
申请进度与工作流事件（13 页之 5）。

这一页是「LangGraph 在工作」的主要证据，所以要显示：
当前节点、等待原因、`thread_id`、节点时间线、每节点耗时、失败原因。

两条实现约束：
1. **5 秒轮询 + 页面隐藏即停 + 手动停止**：不做无限轮询把后端压住；
2. **检查点缺失时降级**：`checkpoint_available=false` 时只显示业务状态，
   并明确说明「流程图快照不可用」，绝不让页面变成空白或 500。
-->
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import PageState from '@/components/PageState.vue'
import StatusTag from '@/components/StatusTag.vue'
import TimelineList from '@/components/TimelineList.vue'
import { getWorkflowStatus, listWorkflowEvents } from '@/api/workflow'
import type { WorkflowEvent, WorkflowStatus } from '@/types/domain'

const route = useRoute()
const router = useRouter()
const applicationId = route.params.id as string

const status = ref<WorkflowStatus | null>(null)
const events = ref<WorkflowEvent[]>([])
const loading = ref(false)
const error = ref<string | null>(null)
const polling = ref(true)
let timer: ReturnType<typeof setInterval> | null = null

/** 轮询间隔：教学演示够快，又不至于把后端压住。 */
const INTERVAL_MS = 5000

/**
 * 终态判断：已完成/已终止/待补件/待人工审核时不再自动轮询。
 *
 * 为什么「待人工审核」也停：它可能停很久（等人来审），
 * 继续轮询只是白白打接口；用户点「刷新」即可。
 */
const isSettled = computed(() => {
  const value = status.value
  if (!value) return false
  if (['COMPLETED', 'FAILED', 'WAITING_CUSTOMER', 'WAITING_REVIEW'].includes(value.application_status)) {
    return true
  }
  return value.is_waiting
})

/** 拉一次状态 + 事件；任一失败也算失败（页面要能看出问题）。 */
async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const [summary, eventPage] = await Promise.all([
      getWorkflowStatus(applicationId),
      listWorkflowEvents(applicationId),
    ])
    status.value = summary
    events.value = eventPage.items
    if (isSettled.value) stopPolling()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

/** 开始轮询（幂等：重复调用不会叠多个定时器）。 */
function startPolling(): void {
  stopPolling()
  polling.value = true
  timer = setInterval(() => {
    // 页面在后台时不打接口：切回来自动恢复。
    if (document.visibilityState === 'visible') void load()
  }, INTERVAL_MS)
}

/** 停止轮询。 */
function stopPolling(): void {
  polling.value = false
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

onMounted(async () => {
  await load()
  if (!isSettled.value) startPolling()
})

onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>申请进度</h2>
        <p class="hint">
          thread_id <span class="mono">{{ status?.thread_id ?? applicationId }}</span>
          （工作流检查点按此编号存取，恒等于申请编号）
        </p>
      </div>
      <div class="row">
        <el-button @click="router.push('/applications')">返回列表</el-button>
        <el-button @click="router.push(`/applications/${applicationId}/result`)">查看结果</el-button>
        <el-button :type="polling ? 'warning' : 'primary'" @click="polling ? stopPolling() : startPolling()">
          {{ polling ? '停止自动刷新' : '开始自动刷新' }}
        </el-button>
      </div>
    </div>

    <PageState :loading="loading && !status" :error="error" @retry="load">
      <div class="panel">
        <h3 class="panel-title">当前状态</h3>
        <div class="row">
          <StatusTag :code="status?.application_status" kind="application" />
          <span v-if="status?.current_step" class="muted">
            当前节点 <span class="mono">{{ status.current_step }}</span>
          </span>
          <span v-if="status?.current_review_stage" class="muted">
            · 审核阶段 {{ status.current_review_stage }}
          </span>
          <span v-if="status?.last_event_at" class="muted">· 最后事件 {{ status.last_event_at }}</span>
        </div>

        <el-alert v-if="status?.waiting_reason" class="mt-16" type="info" :closable="false" show-icon
                  :title="status.waiting_reason" />

        <el-alert v-if="status && !status.checkpoint_available" class="mt-16" type="warning"
                  :closable="false" show-icon title="流程图快照不可用"
                  description="只能显示业务库里的状态与事件；不影响业务数据本身，也不影响审核结论。" />

        <p v-if="status?.is_waiting" class="muted mt-8">
          工作流正停在人工审核中断点，等待审核员提交决定后恢复。
        </p>
      </div>

      <div class="panel">
        <h3 class="panel-title">
          节点时间线
          <span class="muted" style="font-weight: 400">共 {{ events.length }} 条事件</span>
        </h3>
        <TimelineList v-if="events.length" :events="events" />
        <p v-else class="muted">暂无事件记录（可能尚未启动工作流）。</p>
      </div>
    </PageState>
  </div>
</template>
