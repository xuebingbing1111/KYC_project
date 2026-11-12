<!--
views/customer/Documents.vue
资料上传与完整性（13 页之 4）。

这一页承担两个不同动作，按申请状态切换：
- `DRAFT`：普通上传（POST /documents/upload），齐全后可提交申请；
- `WAITING_CUSTOMER`：补件（POST /applications/{id}/materials），
  补件齐全后后端会**自动重跑工作流**（缺件路径的图已经结束，不重跑就永远没结论）。

前端只做「类型 + 大小」预校验，服务端仍是最终判据（KYC-019/020）。

V1.0.7（KYC-021）：服务端新增教学模拟证件内容校验 —— 随便一张图不再算合格资料。
本页提供 5 张随代码分发的虚构教学样张下载入口，并把 `review_status` 翻译成人话，
让用户一眼看出「为什么被打回」。样张清单与
`backend/scripts/gen_teaching_samples.py` 的 `_SPECS` 保持一致。
-->
<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import ConfirmAction from '@/components/ConfirmAction.vue'
import PageState from '@/components/PageState.vue'
import StatusTag from '@/components/StatusTag.vue'
import { getApplication, submitApplication, supplementMaterial } from '@/api/application'
import { listDocuments, uploadDocument } from '@/api/document'
import { DOC_TYPE_LABEL, labelOf } from '@/constants/status'
import type { Application, DocumentList, WorkflowStart } from '@/types/domain'

/** 教学模拟样张：与后端登记表同源，静态资源放在 public/teaching-samples/。 */
const TEACHING_SAMPLES = [
  { file: 'id_front_01.png', label: '身份证正面（正常）', docType: 'ID_FRONT' },
  { file: 'id_back_01.png', label: '身份证反面（正常）', docType: 'ID_BACK' },
  { file: 'address_proof_01.png', label: '地址证明（正常）', docType: 'ADDRESS_PROOF' },
  { file: 'id_front_expired.png', label: '身份证正面（证件过期·演示 KYC-003）', docType: 'ID_FRONT' },
  { file: 'id_front_name_mismatch.png', label: '身份证正面（姓名不一致·演示 KYC-004）', docType: 'ID_FRONT' },
]

/** 核查状态 → 中文标签 + 标签颜色；历史 PENDING 资料不显示为错误。 */
function reviewMeta(status?: string | null): { label: string; type: 'success' | 'danger' | 'info' } {
  if (status === 'ACCEPTED') return { label: '已通过样张识别', type: 'success' }
  if (status === 'NEEDS_REVIEW') return { label: '内容不合格', type: 'danger' }
  if (status === 'PENDING') return { label: '历史演示数据', type: 'info' }
  return { label: status || '—', type: 'info' }
}

const route = useRoute()
const router = useRouter()
const applicationId = route.params.id as string

const application = ref<Application | null>(null)
const docs = ref<DocumentList | null>(null)
const loading = ref(false)
const uploading = ref(false)
const submitting = ref(false)
const error = ref<string | null>(null)

const docType = ref('ID_BACK')
const file = ref<File | null>(null)

/** 当前是否处于「待补件」：决定上传走普通上传还是补件接口。 */
const supplementMode = computed(() => application.value?.status === 'WAITING_CUSTOMER')

/** 是否可提交：草稿 + 资料齐全。 */
const canSubmit = computed(() => application.value?.status === 'DRAFT'
  && Boolean(docs.value?.document_complete))

/** 内容不合格的资料数量（KYC-021：这些资料不计入「资料齐全」）。 */
const rejectedCount = computed(() => docs.value?.items.filter(
  (item) => item.review_status === 'NEEDS_REVIEW',
).length ?? 0)

/** 加载申请与资料清单（两个请求并行，任一失败都提示）。 */
async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const [app, list] = await Promise.all([getApplication(applicationId), listDocuments(applicationId)])
    application.value = app
    docs.value = list
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载失败'
  } finally {
    loading.value = false
  }
}

/** 选择文件（el-upload 受控模式，不自动上传）。 */
function onChange(uploadFile: { raw?: File }): void {
  file.value = uploadFile.raw ?? null
}

/** 上传/补件：成功后重新拉清单，并按服务端内容校验结论给出明确提示。 */
async function handleUpload(): Promise<void> {
  if (!file.value) {
    ElMessage.warning('请先选择文件')
    return
  }
  uploading.value = true
  try {
    let documentId: string
    if (supplementMode.value) {
      const result = await supplementMaterial(applicationId, docType.value, file.value)
      documentId = result.document_id
      noticeWorkflow(result.workflow_start)
    } else {
      documentId = (await uploadDocument(applicationId, docType.value, file.value)).document_id
    }
    file.value = null
    await load()
    // 服务端才是最终判据：前端不猜文件是不是样张，只翻译后端给出的状态。
    const saved = docs.value?.items.find((item) => item.document_id === documentId)
    if (saved?.review_status === 'NEEDS_REVIEW') {
      ElMessage.warning('未识别为教学模拟证件样张，请下载下方样张后重新上传')
    } else if (saved?.review_status === 'ACCEPTED') {
      ElMessage.success('资料已上传，已通过教学样张识别')
    } else {
      ElMessage.success('资料已上传')
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '上传失败')
  } finally {
    uploading.value = false
  }
}

/** 提交申请：会启动工作流，按返回的启动结果给出不同提示。 */
async function handleSubmit(): Promise<void> {
  submitting.value = true
  try {
    const result = await submitApplication(applicationId)
    ElMessage.success('已提交，工作流已启动')
    noticeWorkflow(result.workflow_start)
    await router.push(`/applications/${applicationId}/progress`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '提交失败')
  } finally {
    submitting.value = false
  }
}

/**
 * 展示工作流启动结果。
 *
 * `FAILED` 必须说出来：申请已提交但图没跑起来，会进入对账，
 * 静默成「提交成功」会让人以为流程在走。
 */
function noticeWorkflow(start: WorkflowStart | undefined): void {
  if (!start) return
  if (start.status === 'FAILED') {
    ElMessage.warning(`工作流未启动：${start.reason ?? '请稍后在进度页查看，或联系管理员对账'}`)
  } else if (start.status === 'SKIPPED') {
    ElMessage.info(start.reason ?? '本次未重复启动工作流')
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>资料上传与完整性</h2>
        <p class="hint">
          申请编号 <span class="mono">{{ applicationId }}</span>
          <template v-if="application"> · 当前状态 <StatusTag :code="application.status" /></template>
        </p>
      </div>
      <div class="row">
        <el-button @click="router.push('/applications')">返回列表</el-button>
        <el-button type="primary" plain @click="router.push(`/applications/${applicationId}/progress`)">
          查看进度
        </el-button>
      </div>
    </div>

    <PageState :loading="loading" :error="error" @retry="load">
      <div class="panel">
        <h3 class="panel-title">资料清单</h3>
        <el-alert v-if="docs && !docs.document_complete" type="warning" :closable="false" show-icon
                  title="资料不齐全，无法自动进入审核"
                  :description="`缺少：${docs.missing_documents.map((item) => labelOf(DOC_TYPE_LABEL, item)).join('、')}`" />
        <el-alert v-if="rejectedCount" class="mt-8" type="error" :closable="false" show-icon
                  :title="`${rejectedCount} 份资料未通过教学样张识别`"
                  description="任意图片 / PDF 不会被当作证件接受。请下载下方「教学模拟样张」，按对应类型重新上传；此类资料不计入资料齐全，也不会进入自动审核。" />
        <el-alert v-else-if="docs" type="success" :closable="false" show-icon title="资料齐全" />

        <el-table v-if="docs && docs.items.length" :data="docs.items" size="small" class="mt-16">
          <el-table-column label="类型" width="160">
            <template #default="{ row }">{{ labelOf(DOC_TYPE_LABEL, row.doc_type) }}</template>
          </el-table-column>
          <el-table-column prop="file_name" label="文件名" min-width="180" />
          <el-table-column label="大小" width="110">
            <template #default="{ row }">
              {{ row.file_size ? `${Math.round(row.file_size / 1024)} KB` : '—' }}
            </template>
          </el-table-column>
          <el-table-column label="核查状态" width="160">
            <template #default="{ row }">
              <el-tag :type="reviewMeta(row.review_status).type" size="small" effect="light">
                {{ reviewMeta(row.review_status).label }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
        <p v-else class="muted mt-16">还没有上传任何资料。</p>
      </div>

      <div class="panel">
        <h3 class="panel-title">{{ supplementMode ? '补充材料' : '上传资料' }}</h3>
        <p class="muted">
          支持 JPG / PNG / PDF，单份不超过 5MB；<strong>必须使用下方教学模拟样张</strong>，
          随便上传一张图不会被识别为证件（V1.0.7 内容校验，KYC-021）。
          <template v-if="supplementMode">当前处于待补件状态，补件齐全后会自动重跑工作流。</template>
        </p>

        <!-- 样张是随代码分发的虚构静态资源，不经过业务接口，也不含任何真实证件信息。 -->
        <div class="sample-box mt-16">
          <div class="sample-title">教学模拟样张（全部虚构数据 · 点击下载）</div>
          <div class="row mt-8">
            <a v-for="sample in TEACHING_SAMPLES" :key="sample.file"
               class="sample-link" :href="`/teaching-samples/${sample.file}`"
               :download="sample.file" :title="`${sample.label} · ${sample.docType}`">
              {{ sample.label }}
            </a>
          </div>
          <p class="muted mt-8 sample-note">
            后两张用于演示分支：上传「证件过期」样张走 KYC-003，上传「姓名不一致」样张走 KYC-004。
            本校验是确定性样张识别，<strong>不是</strong> OCR 或证件真伪鉴定。
          </p>
        </div>

        <div class="row mt-16">
          <el-select v-model="docType" style="width: 180px">
            <el-option label="身份证正面" value="ID_FRONT" />
            <el-option label="身份证反面" value="ID_BACK" />
            <el-option label="地址证明" value="ADDRESS_PROOF" />
          </el-select>
          <el-upload :auto-upload="false" :show-file-list="false" :limit="1"
                     accept=".jpg,.jpeg,.png,.pdf" :on-change="onChange">
            <el-button>选择文件</el-button>
          </el-upload>
          <span v-if="file" class="muted">{{ file.name }}</span>
          <el-button type="primary" :loading="uploading" @click="handleUpload">
            {{ supplementMode ? '提交补件' : '上传' }}
          </el-button>
        </div>
      </div>

      <div class="panel">
        <h3 class="panel-title">提交申请</h3>
        <p class="muted">
          提交后申请进入工作流：校验 → 提取 → 完整性 → 身份核验 → 三路并行核查 → 风险评估 → 报告 / 人工审核。
        </p>
        <div class="row mt-16">
          <ConfirmAction label="提交申请" title="确认提交？"
                         message="提交后进入审核流程，草稿字段将不能再修改。资料不全时会被要求补件。"
                         :disabled="!canSubmit" :loading="submitting" @confirm="handleSubmit" />
          <span v-if="application?.status !== 'DRAFT'" class="muted">
            当前状态不可提交（仅草稿可提交）。
          </span>
          <span v-else-if="!docs?.document_complete" class="muted">资料齐全后才能提交。</span>
        </div>
      </div>
    </PageState>
  </div>
</template>

<style scoped>
/* 教学样张区：虚线框 + 渐变底，明显区别于正式上传控件（避免误以为是业务功能） */
.sample-box {
  border: 1px dashed var(--kyc-border);
  border-radius: var(--kyc-radius);
  padding: 12px 14px;
  background: linear-gradient(135deg, rgba(37, 99, 235, 0.05), rgba(6, 182, 212, 0.05));
}

.sample-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--kyc-brand);
}

.sample-link {
  display: inline-block;
  padding: 4px 10px;
  font-size: 12px;
  color: var(--kyc-brand);
  text-decoration: none;
  border: 1px solid rgba(37, 99, 235, 0.3);
  border-radius: 999px;
  background: #fff;
  transition: all var(--kyc-dur-fast) ease;
}

/* 悬浮时品牌色填充，暗示「可点击下载」 */
.sample-link:hover {
  color: #fff;
  background: var(--kyc-brand-grad);
  border-color: transparent;
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(6, 182, 212, 0.28);
}

.sample-note {
  font-size: 12px;
  margin-bottom: 0;
}
</style>
