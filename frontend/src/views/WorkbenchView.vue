<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              class="link"
              type="button"
              :data-testid="`edit-${row.id}`"
              @click="openEdit(row)"
            >
              更正
            </button>
            <button
              v-if="meta.key === 'audio_visual'"
              class="link"
              type="button"
              :data-testid="`receipt-${row.id}`"
              @click="openReceipt(Number(row.id))"
            >
              试音回执
            </button>
            <button
              v-if="meta.key === 'electrical'"
              class="link"
              type="button"
              :data-testid="`trace-${row.id}`"
              @click="openTrace(Number(row.id))"
            >
              试音关联
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>{{ editingId ? `更正${meta.entity}` : `登记${meta.entity}` }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : editingId ? '确认更正' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="receipt" class="modal-backdrop" data-testid="receipt-modal">
      <div class="modal">
        <h3>试音受理回执 · {{ receipt.device?.['设备型号'] || `#${receipt.entry_id}` }}</h3>
        <p class="receipt-verdict" :class="receipt.ok ? 'pass' : 'block'" data-testid="receipt-verdict">
          {{ receipt.ok ? '核验通过：允许试音' : '核验未通过：暂不允许试音' }}
        </p>
        <p class="receipt-reason">{{ receipt.message }}</p>

        <dl class="receipt-grid">
          <dt>归属核验</dt>
          <dd>
            <template v-if="receipt.evaluation.ownership.status === 'clear'">
              归属 {{ receipt.evaluation.ownership.booth_no }}
            </template>
            <template v-else-if="receipt.evaluation.ownership.status === 'conflict'">
              归属冲突：{{ receipt.evaluation.ownership.booths.join('、') }}（更正待核实）
            </template>
            <template v-else>归属不明</template>
          </dd>
          <template v-if="receipt.evaluation.ownership.misplaced_booths.length">
            <dt>错位归属</dt>
            <dd class="warn-text" data-testid="receipt-misplaced">
              {{ receipt.evaluation.ownership.misplaced_booths.join('、') }}
            </dd>
          </template>
          <dt>本展位已核验回路</dt>
          <dd>
            <template v-if="receipt.evaluation.authorized_circuits.length">
              {{ receipt.evaluation.authorized_circuits.map((c) => c['回路编号']).join('、') }}
            </template>
            <template v-else>无</template>
          </dd>
        </dl>

        <h4>历史已办许可（共 {{ receipt.permit_count }} 张，重投不多发）</h4>
        <table class="data-table" data-testid="receipt-permits">
          <thead>
            <tr><th>许可号</th><th>归属展位</th><th>覆盖回路</th><th>登记事件</th></tr>
          </thead>
          <tbody>
            <tr v-for="permit in receipt.permits" :key="permit.permit_no">
              <td>{{ permit.permit_no }}</td>
              <td>{{ permit.booth_no }}</td>
              <td>{{ permit.circuits.join('、') }}</td>
              <td>#{{ permit.issued_event_id }}</td>
            </tr>
            <tr v-if="!receipt.permits.length">
              <td colspan="4" class="empty-state">暂无已办许可</td>
            </tr>
          </tbody>
        </table>

        <label class="create-field">
          <span>办理备注（持原许可继续办理时填写许可号）</span>
          <input v-model="receiptRemark" data-testid="receipt-remark" placeholder="如：凭原许可STAV-0003-1继续办理" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="receipt = null">关闭</button>
          <button class="btn" type="button" data-testid="receipt-resubmit" :disabled="receiptBusy" @click="resubmitPermit">
            重投申请
          </button>
          <button class="btn primary" type="button" data-testid="receipt-debug" :disabled="receiptBusy" @click="debugWithPermit">
            办理调试
          </button>
        </div>
      </div>
    </div>

    <div v-if="trace" class="modal-backdrop" data-testid="trace-modal">
      <div class="modal">
        <h3>回路试音关联 · {{ trace.circuit_no }}</h3>
        <dl class="receipt-grid">
          <dt>所属展位</dt>
          <dd>{{ trace.booth_no || '—' }}</dd>
          <dt>核验状态</dt>
          <dd>{{ trace.verified ? '已核验' : '未核验' }}</dd>
          <dt>支撑的试音许可</dt>
          <dd>{{ trace.permit_count }} 张</dd>
        </dl>
        <table class="data-table">
          <thead>
            <tr><th>许可号</th><th>设备</th><th>归属展位</th><th>设备当前归属</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in trace.devices" :key="item.permit.permit_no">
              <td>{{ item.permit.permit_no }}</td>
              <td>{{ item.permit.device_model }}</td>
              <td>{{ item.permit.booth_no }}</td>
              <td>{{ item.device_current_booths.join('、') || '—' }}</td>
            </tr>
            <tr v-if="!trace.devices.length">
              <td colspan="4" class="empty-state">该回路暂未支撑试音许可</td>
            </tr>
          </tbody>
        </table>
        <div class="page-actions">
          <button class="btn" type="button" @click="trace = null">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="noticeMessage" class="notice-text" data-testid="notice">{{ noticeMessage }}</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
  updateEntry,
} from '@/api/backend-service'
import {
  applySoundTestPermit,
  fetchCircuitSoundTestTrace,
  fetchSoundTestReceipt,
} from '@/api/exhibition-client'
import type { CircuitSoundTestTrace, SoundTestReceipt } from '@/data/exhibition-types'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const noticeMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const editingId = ref<number | null>(null)
const createValues = ref<Record<string, string>>({})
const receipt = ref<SoundTestReceipt | null>(null)
const receiptRemark = ref('')
const receiptBusy = ref(false)
const trace = ref<CircuitSoundTestTrace | null>(null)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  editingId.value = null
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

function openEdit(row: EntryRow) {
  editingId.value = Number(row.id)
  createValues.value = Object.fromEntries(
    meta.fields.map((field) => [field, String(row[field] ?? '')]),
  )
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = editingId.value
      ? await updateEntry(meta.key, editingId.value, createValues.value)
      : await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function openReceipt(entryId: number) {
  errorMessage.value = ''
  receiptRemark.value = ''
  try {
    receipt.value = await fetchSoundTestReceipt(entryId)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '试音回执读取失败'
  }
}

async function refreshReceipt() {
  if (!receipt.value) return
  receipt.value = await fetchSoundTestReceipt(receipt.value.entry_id)
  await reload()
}

async function resubmitPermit() {
  if (!receipt.value) return
  receiptBusy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await applySoundTestPermit(receipt.value.entry_id, receiptRemark.value || undefined)
    noticeMessage.value = result.issued ? result.message : `${result.message}（未多发许可）`
    await refreshReceipt()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '试音许可办理被拒绝'
    await refreshReceipt()
  } finally {
    receiptBusy.value = false
  }
}

async function debugWithPermit() {
  if (!receipt.value) return
  receiptBusy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await applyAction(
      meta.key,
      receipt.value.entry_id,
      '调试设备',
      receiptRemark.value || undefined,
    )
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await refreshReceipt()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
    await refreshReceipt()
  } finally {
    receiptBusy.value = false
  }
}

async function openTrace(circuitId: number) {
  errorMessage.value = ''
  try {
    trace.value = await fetchCircuitSoundTestTrace(circuitId)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '回路试音关联读取失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.notice-text { color: #067647; }
.warn-text { color: #b54708; }
.receipt-verdict { font-weight: 600; margin: 4px 0; }
.receipt-verdict.pass { color: #067647; }
.receipt-verdict.block { color: #b42318; }
.receipt-reason { color: var(--muted); font-size: 13px; }
.receipt-grid { display: grid; grid-template-columns: 120px 1fr; gap: 6px 12px; font-size: 13px; }
.receipt-grid dt { color: var(--muted); }
.receipt-grid dd { margin: 0; }
h4 { margin: 14px 0 8px; font-size: 14px; }
</style>
