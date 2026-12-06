<template>
  <section class="drill-panel" :data-mode="mode">
    <header class="drill-head">
      <div>
        <h3>{{ mode === 'backup' ? '恢复演练报告与依据' : '模拟设备验收与设备待办' }}</h3>
        <p class="page-desc">
          {{ mode === 'backup'
            ? '导入演练报告（按内容去重），接收检测员更正与补测；已批准的读槽项目不被更正连带改写。'
            : '按模拟设备验收清单逐项校验，验收结果回写设备待办；结束前核对每个项目的历史依据。' }}
        </p>
      </div>
      <button class="btn ghost" type="button" data-testid="drill-refresh" @click="reload">刷新</button>
    </header>

    <p v-if="notice" class="drill-notice" data-testid="drill-notice" :data-ok="notice.ok">{{ notice.message }}</p>
    <p v-if="error" class="error-text">{{ error }}</p>

    <form v-if="mode === 'backup'" class="drill-form" data-testid="drill-upload" @submit.prevent="doUpload">
      <label>
        <span>演练报告文件</span>
        <input type="file" accept=".json,.txt,.report" data-testid="drill-file" @change="pickFile" />
      </label>
      <label>
        <span>绑定设备（可选，覆盖报告内设备）</span>
        <input v-model="uploadDevice" data-testid="drill-upload-device" placeholder="M5" />
      </label>
      <button class="btn primary" type="submit" :disabled="uploading || !file">上传报告</button>
    </form>

    <div class="table-scroll">
      <table class="data-table" data-testid="drill-reports">
        <thead>
          <tr>
            <th>依据</th><th>演练编号</th><th>设备</th><th>报告名称</th>
            <th>项目结论</th><th>来源文件</th><th>状态</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="report in reports" :key="report.id" :data-testid="`drill-report-${report.id}`">
            <td>{{ report.id }}</td>
            <td>{{ report.演练编号 }}</td>
            <td>{{ report.设备编号 }}</td>
            <td>{{ report.报告名称 }}</td>
            <td>
              <span v-for="(value, project) in report.项目结论" :key="project" class="drill-chip">
                {{ project }}：{{ value[0] }}（v{{ value[1] }}）
              </span>
            </td>
            <td class="drill-sources">
              <span v-for="(source, index) in report.source_history" :key="index">{{ source.file_name }}</span>
            </td>
            <td>{{ report.status }}</td>
          </tr>
          <tr v-if="!reports.length"><td colspan="7" class="empty-state">暂无演练报告依据</td></tr>
        </tbody>
      </table>
    </div>

    <form v-if="mode === 'backup'" class="drill-form" data-testid="drill-correction" @submit.prevent="doCorrection">
      <h4>检测员更正</h4>
      <label>
        <span>演练编号</span>
        <input v-model="correction.drill_id" data-testid="correction-drill" required />
      </label>
      <label>
        <span>设备编号</span>
        <input v-model="correction.device_id" data-testid="correction-device" required />
      </label>
      <label>
        <span>项目</span>
        <select v-model="correction.project" data-testid="correction-project">
          <option>恢复读槽</option>
          <option>恢复用时</option>
        </select>
      </label>
      <label>
        <span>结论</span>
        <select v-model="correction.conclusion" data-testid="correction-conclusion">
          <option>待复测</option>
          <option>通过</option>
          <option>未通过</option>
        </select>
      </label>
      <label>
        <span>用时（秒，通过时必填）</span>
        <input v-model="correction.duration" data-testid="correction-duration" placeholder="12" />
      </label>
      <label>
        <span>更正单号（可选）</span>
        <input v-model="correction.correction_id" data-testid="correction-id" placeholder="检测员送来的更正单号" />
      </label>
      <button class="btn primary" type="submit">提交更正</button>
    </form>

    <form v-if="mode === 'backup'" class="drill-form" data-testid="drill-retest" @submit.prevent="doRetest">
      <h4>补测用时</h4>
      <label><span>演练编号</span><input v-model="retest.drill_id" required /></label>
      <label><span>设备编号</span><input v-model="retest.device_id" required /></label>
      <label>
        <span>项目</span>
        <select v-model="retest.project">
          <option>恢复用时</option>
          <option>恢复读槽</option>
        </select>
      </label>
      <label><span>补测用时（秒）</span><input v-model="retest.duration" placeholder="10" /></label>
      <button class="btn primary" type="submit">登记补测</button>
    </form>

    <form class="drill-form" data-testid="drill-acceptance" @submit.prevent="doAccept">
      <h4>设备验收受理</h4>
      <label><span>演练编号</span><input v-model="accept.drill_id" data-testid="accept-drill" required /></label>
      <label><span>设备编号</span><input v-model="accept.device_id" data-testid="accept-device" required /></label>
      <label><span>受理回执号（可选）</span><input v-model="accept.request_message_id" data-testid="accept-message" /></label>
      <button class="btn primary" type="submit">提交设备验收</button>
    </form>

    <div class="table-scroll">
      <table class="data-table" data-testid="drill-todos">
        <thead>
          <tr>
            <th>演练</th><th>设备</th><th>待办状态</th><th>验收清单</th>
            <th>可签收</th><th>待复测</th><th>附注</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="todo in todos" :key="todo.id" :data-testid="`drill-todo-${todo.id}`">
            <td>{{ todo.演练编号 }}</td>
            <td>{{ todo.设备编号 }}</td>
            <td>{{ todo.status }}</td>
            <td>
              <span v-for="item in todo.验收清单" :key="item.project" class="drill-chip"
                    :data-gate="item.gate_status">
                {{ item.project }}：{{ item.gate_status }}（受理 v{{ item.accepted_version }}）
              </span>
            </td>
            <td>{{ todo.可签收项目.join('、') || '—' }}</td>
            <td>{{ todo.复测项目.join('、') || '—' }}</td>
            <td>{{ todo.附注 || '—' }}</td>
          </tr>
          <tr v-if="!todos.length"><td colspan="7" class="empty-state">暂无设备待办</td></tr>
        </tbody>
      </table>
    </div>

    <form class="drill-form" data-testid="drill-finish" @submit.prevent="doFinish">
      <h4>结束设备验收并核对依据</h4>
      <label><span>演练编号</span><input v-model="finish.drill_id" required /></label>
      <label><span>设备编号</span><input v-model="finish.device_id" required /></label>
      <label><span>核对项目</span>
        <select v-model="finish.project">
          <option>恢复读槽</option>
          <option>恢复用时</option>
        </select>
      </label>
      <label><span>受理版本</span><input v-model="finish.accepted_version" placeholder="留空按当前采用版本" /></label>
      <label><span>核对设备（填错应被拒绝）</span><input v-model="finish.check_device" placeholder="如 M6" /></label>
      <button class="btn" type="button" data-testid="check-evidence" @click="doEvidence">核对历史依据</button>
      <button class="btn primary" type="submit">结束验收</button>
    </form>

    <div v-if="evidence" class="drill-evidence" data-testid="drill-evidence">
      <h4>{{ evidence.project }} · {{ evidence.设备编号 }}</h4>
      <p>
        受理冻结：v{{ evidence.accepted_version }}，结论 {{ evidence.conclusion }}，
        用时 {{ evidence.duration_seconds ?? '—' }} 秒；
        签收依据：{{ evidence.signed.version ? `v${evidence.signed.version}（${evidence.signed.source}，${evidence.signed.duration_seconds ?? '—'} 秒）` : '尚未结束' }}
      </p>
      <table class="data-table">
        <thead><tr><th>轮次</th><th>来源</th><th>结论</th><th>用时</th><th>记录时间</th></tr></thead>
        <tbody>
          <tr v-for="record in evidence.history" :key="record.version" :data-testid="`evidence-v${record.version}`">
            <td>v{{ record.version }}</td>
            <td>{{ record.source }}</td>
            <td>{{ record.conclusion }}</td>
            <td>{{ record.duration_seconds ?? '—' }}</td>
            <td>{{ record.at }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import {
  finishAcceptance,
  loadEvidence,
  listReports,
  loadTodos,
  submitAcceptance,
  submitCorrection,
  submitRetest,
  uploadReport,
} from '@/api/drill-service'
import type { DrillEvidence, DrillReport, DrillTodo } from '@/data/drill'

const props = defineProps<{ mode: 'backup' | 'hsm' }>()

const reports = ref<DrillReport[]>([])
const todos = ref<DrillTodo[]>([])
const evidence = ref<DrillEvidence | null>(null)
const notice = reactive<{ ok: boolean; message: string }>({ ok: true, message: '' })
const error = ref('')
const file = ref<File | null>(null)
const uploading = ref(false)
const uploadDevice = ref('')

const correction = reactive({
  drill_id: '', device_id: '', project: '恢复用时', conclusion: '待复测', duration: '', correction_id: '',
})
const retest = reactive({ drill_id: '', device_id: '', project: '恢复用时', duration: '' })
const accept = reactive({ drill_id: '', device_id: '', request_message_id: '' })
const finish = reactive({ drill_id: '', device_id: '', project: '恢复读槽', accepted_version: '', check_device: '' })

function say(result: { ok: boolean; message: string }) {
  notice.ok = result.ok
  notice.message = result.message
}

function pickFile(event: Event) {
  const input = event.target as HTMLInputElement
  file.value = input.files?.[0] ?? null
}

async function reload() {
  error.value = ''
  try {
    reports.value = await listReports()
    todos.value = await loadTodos()
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '演练数据读取失败'
  }
}

async function doUpload() {
  if (!file.value) return
  uploading.value = true
  try {
    const result = await uploadReport(file.value, { device_id: uploadDevice.value })
    say(result)
    await reload()
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '上传失败'
  } finally {
    uploading.value = false
  }
}

async function doCorrection() {
  try {
    const payload: Record<string, unknown> = {
      drill_id: correction.drill_id, device_id: correction.device_id,
      project: correction.project, conclusion: correction.conclusion,
      correction_id: correction.correction_id || undefined,
    }
    if (correction.duration) payload.duration = correction.duration
    say(await submitCorrection(payload))
    await reload()
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '更正失败'
  }
}

async function doRetest() {
  try {
    say(await submitRetest({
      drill_id: retest.drill_id, device_id: retest.device_id, project: retest.project,
      conclusion: '通过', duration: retest.duration,
    }))
    await reload()
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '补测失败'
  }
}

async function doAccept() {
  try {
    say(await submitAcceptance({
      drill_id: accept.drill_id, device_id: accept.device_id,
      request_message_id: accept.request_message_id || undefined,
    }))
    await reload()
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '验收受理失败'
  }
}

async function doEvidence() {
  error.value = ''
  try {
    const params: Record<string, string> = {
      drill_id: finish.drill_id, device_id: finish.check_device || finish.device_id,
      project: finish.project,
    }
    if (finish.accepted_version) params.accepted_version = finish.accepted_version
    const result = await loadEvidence(params)
    if (!result.ok) {
      evidence.value = null
      say(result)
      return
    }
    evidence.value = result as unknown as DrillEvidence
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '依据核对失败'
  }
}

async function doFinish() {
  try {
    const checks = [{ project: finish.project, accepted_version: finish.accepted_version || undefined }]
    say(await finishAcceptance({
      drill_id: finish.drill_id, device_id: finish.device_id, checks,
    }))
    await reload()
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '结束验收失败'
  }
}

onMounted(reload)
</script>
