<!--
components/TimelineList.vue
工作流节点时间线（进度页与审核页共用）。

为什么按「节点」聚合而不是逐条事件：事件表的时间精度是秒（kyc_workflow_log.started_at），
一次快跑里几乎所有节点都在同一秒，逐条展示会变成一串没有因果的「开始/成功」。
按节点聚合后，每个节点一行：最终状态 + 总耗时 + 第几次尝试，一眼能看出流程走到哪、
哪一步慢、哪一步失败或暂停过。

聚合规则（只做展示合并，不改任何语义）：
- 取每个节点**最后一次**事件作为它的最终状态（SUCCEEDED / FAILED / INTERRUPTED）；
- 耗时取该节点最后一次成功/失败记录的 duration_ms；
- attempt 取该节点出现过的最大值（节点级重试时 >1）；
- 节点顺序按其**首次开始**的时间，保证与执行顺序一致。
-->
<script setup lang="ts">
import { computed } from 'vue'

import { EVENT_TYPE_LABEL, labelOf } from '@/constants/status'
import type { WorkflowEvent } from '@/types/domain'

const props = withDefaults(defineProps<{
  events: WorkflowEvent[]
}>(), { events: () => [] })

/** 单个节点的聚合视图。 */
interface NodeSummary {
  node: string
  finalType: string
  durationMs: number | null
  attempt: number
  startedAt: string | null
  interrupted: boolean
}

/** 把事件列表聚合成节点序列。 */
const nodes = computed<NodeSummary[]>(() => {
  const order: string[] = []
  const byNode = new Map<string, WorkflowEvent[]>()
  for (const event of props.events) {
    if (!byNode.has(event.node_name)) {
      byNode.set(event.node_name, [])
      order.push(event.node_name)
    }
    byNode.get(event.node_name)!.push(event)
  }
  return order.map((node) => {
    const list = byNode.get(node)!
    const finished = [...list].reverse().find((item) => item.finished_at)
    const final = list[list.length - 1]!
    return {
      node,
      // 有「结束」记录就用它的类型；只有「开始」说明节点还悬着（或被重试打断）。
      finalType: finished?.event_type ?? final.event_type,
      durationMs: finished?.duration_ms ?? null,
      attempt: Math.max(...list.map((item) => item.attempt ?? 1)),
      startedAt: list[0]?.started_at ?? null,
      interrupted: list.some((item) => item.event_type === 'INTERRUPTED'),
    }
  })
})

/** 最终状态的颜色：失败红、暂停黄、成功绿、进行中蓝。 */
function typeOf(eventType: string): 'success' | 'warning' | 'danger' | 'primary' {
  if (eventType === 'FAILED') return 'danger'
  if (eventType === 'INTERRUPTED') return 'warning'
  if (eventType === 'SUCCEEDED' || eventType === 'RESUMED') return 'success'
  return 'primary'
}

/** 时间只留到秒。 */
function shortTime(value?: string | null): string {
  return value ? value.replace('T', ' ').slice(0, 19) : '—'
}
</script>

<template>
  <el-timeline>
    <el-timeline-item v-for="item in nodes" :key="item.node"
                      :timestamp="shortTime(item.startedAt)" :type="typeOf(item.finalType)">
      <div class="row">
        <span class="node mono">{{ item.node }}</span>
        <el-tag size="small" :type="typeOf(item.finalType)" effect="plain">
          {{ labelOf(EVENT_TYPE_LABEL, item.finalType) }}
        </el-tag>
        <el-tag v-if="item.interrupted" size="small" type="warning" effect="plain">
          曾暂停待审
        </el-tag>
        <span v-if="item.durationMs !== null" class="muted">耗时 {{ item.durationMs }} ms</span>
        <span v-if="item.attempt > 1" class="muted">第 {{ item.attempt }} 次尝试</span>
      </div>
    </el-timeline-item>
  </el-timeline>
</template>

<style scoped>
.node {
  font-weight: 600;
  color: var(--kyc-text);
}
</style>
