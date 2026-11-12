<!--
views/system/Baseline.vue
状态模型与基线说明（原型 13 页中的最后一页，静态内容）。

作用：答辩或演示时「不用翻文档也能讲清规则」。所以它只写**已冻结的口径**：
7 个申请状态、4 个账户状态、3 个风险等级、两级的决定枚举，
以及「教学模拟」边界声明。这些值来自 DESIGN §5.1 / §5.3 与后端枚举，
如果哪天后端变了，这里必须跟着改（宁可少写，也不写没实现的东西）。
-->
<script setup lang="ts">
import { ACCOUNT_STATUS, APPLICATION_STATUS, DECISION_LABEL, RISK_LEVEL, TASK_STATUS } from '@/constants/status'

/** 表格数据：直接由映射表生成，避免手抄出错。 */
const applicationRows = Object.entries(APPLICATION_STATUS).map(([code, meta]) => ({ code, label: meta.label }))
const accountRows = Object.entries(ACCOUNT_STATUS).map(([code, meta]) => ({ code, label: meta.label }))
const riskRows = Object.entries(RISK_LEVEL).map(([code, meta]) => ({ code, label: meta.label }))
const taskRows = Object.entries(TASK_STATUS).map(([code, meta]) => ({ code, label: meta.label }))
const decisions = Object.entries(DECISION_LABEL).map(([code, label]) => ({ code, label }))
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>状态模型与基线说明</h2>
        <p class="hint">本页是口径说明，不是业务数据；所有取值与后端枚举一致。</p>
      </div>
    </div>

    <el-alert type="warning" :closable="false" show-icon title="教学模拟系统">
      客户、证件、名单、核验与开户全部为虚构数据与模拟接口，不接入任何真实服务；
      风险分数由独立规则模块确定性计算，大模型不参与定分，也不决定开户结论。
    </el-alert>

    <div class="grid-2 mt-16">
      <div class="panel">
        <h3 class="panel-title">申请状态（7）</h3>
        <el-table :data="applicationRows" size="small">
          <el-table-column prop="code" label="编码" width="180">
            <template #default="{ row }"><span class="mono">{{ row.code }}</span></template>
          </el-table-column>
          <el-table-column prop="label" label="含义" />
        </el-table>
      </div>

      <div class="panel">
        <h3 class="panel-title">账户状态（4）</h3>
        <el-table :data="accountRows" size="small">
          <el-table-column prop="code" label="编码" width="180">
            <template #default="{ row }"><span class="mono">{{ row.code }}</span></template>
          </el-table-column>
          <el-table-column prop="label" label="含义" />
        </el-table>
        <p class="muted mt-8">
          `OPENING` 表示「请求已发出、结果未知」——它是「开户超时先查外部再决定是否重发」的前提。
        </p>
      </div>

      <div class="panel">
        <h3 class="panel-title">风险等级（3）</h3>
        <el-table :data="riskRows" size="small">
          <el-table-column prop="code" label="编码" width="180">
            <template #default="{ row }"><span class="mono">{{ row.code }}</span></template>
          </el-table-column>
          <el-table-column prop="label" label="含义" />
        </el-table>
        <p class="muted mt-8">区间：LOW 0-29 / MEDIUM 30-69 / HIGH 70-100，阈值由规则模块维护并记版本。</p>
      </div>

      <div class="panel">
        <h3 class="panel-title">审核任务状态（3）与决定（4）</h3>
        <el-table :data="taskRows" size="small">
          <el-table-column prop="code" label="任务状态" width="180">
            <template #default="{ row }"><span class="mono">{{ row.code }}</span></template>
          </el-table-column>
          <el-table-column prop="label" label="含义" />
        </el-table>

        <el-table :data="decisions" size="small" class="mt-16">
          <el-table-column prop="code" label="决定" width="180">
            <template #default="{ row }"><span class="mono">{{ row.code }}</span></template>
          </el-table-column>
          <el-table-column prop="label" label="含义" />
        </el-table>
        <p class="muted mt-8">
          一级可 APPROVE / REJECT / RETURN / ESCALATE；合规复核只有前三种（没有第三级）。
        </p>
      </div>
    </div>

    <div class="panel">
      <h3 class="panel-title">两条贯穿全局的分离</h3>
      <el-descriptions :column="1" size="small" border>
        <el-descriptions-item label="审批通过 ≠ 开户成功">
          审核结论写在申请上（final_decision），账户结果写在 kyc_account；
          结果页两块独立展示，允许「已通过 + 开户失败」同屏出现。
        </el-descriptions-item>
        <el-descriptions-item label="业务库 ≠ 检查点">
          客户与业务事实只进 MySQL；interrupt 快照与恢复上下文只进 SQLite，
          两者物理分离、不共享事务。检查点丢了业务仍可读，靠对账发现漂移。
        </el-descriptions-item>
      </el-descriptions>
    </div>
  </div>
</template>
