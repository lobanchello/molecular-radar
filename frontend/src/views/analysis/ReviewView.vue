<script setup lang="ts">
import { useRunWrite } from '../../api/ownership'
import { computed, onScopeDispose, reactive, ref, shallowReactive, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../../api/client'
import { listAll } from '../../api/monitoring'
import ClaimValueInput from './ClaimValueInput.vue'
import { claimField, claimSection, fields, initialValue, sections, supportsValue, type ClaimValue } from './claimFields'
import EvidenceRecord from './EvidenceRecord.vue'
import FieldIssue from './FieldIssue.vue'
import PageNav from './PageNav.vue'
import ValuePreview from './ValuePreview.vue'
import { claimStatuses, dateLabel, fieldIssues, message, operations, toJson, usePage,
  type Claim, type ClaimStatus, type Dossier, type Schema } from './data'

const route = useRoute()
const id = computed(() => String(route.params.dossierId))
const dossier = ref<Dossier>()
const canWrite = useRunWrite(() => dossier.value?.content.run_id)
const loadError = ref('')
const loading = ref(false)
const tab = ref<'claims' | 'journal' | 'duplicates'>('claims')
const filter = ref<ClaimStatus | ''>('')
const sectionFilter = ref('')
const sourceFilter = ref('')
const search = ref('')
const conflictsOnly = ref(false)
const sourceError = ref('')
let sourceRequest: AbortController | undefined
onScopeDispose(() => sourceRequest?.abort())
const filtered = computed(() => (dossier.value?.claims ?? []).filter(claim =>
  (!filter.value || claim.status === filter.value)
  && (!sectionFilter.value || claimSection(claim.field_path) === sectionFilter.value)
  && (!sourceFilter.value || claim.source_record_id === sourceFilter.value)
  && (!conflictsOnly.value || claim.status === 'conflicting')
  && (!search.value.trim() || (claimField(claim.field_path)?.label ?? claimSection(claim.field_path))
    .toLocaleLowerCase('ru').includes(search.value.trim().toLocaleLowerCase('ru')))))
const counts = computed(() => Object.entries(claimStatuses).map(([status, label]) => ({
  label, count: dossier.value?.claims.filter(claim => claim.status === status).length ?? 0,
})))
const catalog = Object.entries(sections).map(([key, label]) => ({
  label, fields: Object.entries(fields).filter(([path]) => path.startsWith(key + '.')),
})).filter(section => section.fields.length)

const claims = usePage<Claim>(() => `/dossiers/${id.value}/claims`, () => ({ status: filter.value || undefined }))
const claimHistoryId = ref('')
const history = usePage<Schema<'ReviewEntry'>>(() => claimHistoryId.value
  ? `/claims/${claimHistoryId.value}/history` : '/reviews',
() => claimHistoryId.value ? {} : { dossier_id: id.value })
const duplicates = usePage<Schema<'DuplicateProposal'>>(() => '/reviews/duplicates', () => ({
  run_id: dossier.value?.content.run_id,
}))
const activePage = computed(() => tab.value === 'claims' ? claims : tab.value === 'journal' ? history : duplicates)
const pending = computed(() => activePage.value.pending.value)
const error = computed(() => activePage.value.error.value)
const claimRows = computed(() => filtered.value.slice(claims.offset.value, claims.offset.value + claims.limit))
watch([filter, sectionFilter, sourceFilter, search, conflictsOnly], () => { claims.offset.value = 0 })
const historyRows = history.items
const duplicateRows = duplicates.items
const evidence = ref<Schema<'SourceRecordSummary'>[]>([])
const saving = ref(false)
const saveError = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const duplicateError = ref('')
const editClaim = ref<Claim | null | undefined>(undefined)
const rejectProposal = ref<Schema<'DuplicateProposal'>>()
const form = shallowReactive({
  field: '', value: null as ClaimValue, unknown: false, source: '', excerpt: '', status: 'unverified' as ClaimStatus,
  reason: '',
})
const rejection = reactive({ reason: '' })
const valueField = computed(() => claimField(form.field))
const editableValue = computed(() => valueField.value && (!editClaim.value || supportsValue(valueField.value.type, editClaim.value.value)))
function historyField(entry: unknown) {
  if (!entry || typeof entry !== 'object') return ''
  const path = (entry as Record<string, unknown>).field_path
  return typeof path === 'string' ? (claimField(path)?.label || claimSection(path)) : ''
}
function historySource(entry: unknown) {
  if (!entry || typeof entry !== 'object') return undefined
  const source = (entry as Record<string, unknown>).source_record_id
  return typeof source === 'string' ? source : undefined
}
const selectedEvidence = computed(() => evidence.value.find(item => item.id === form.source))
function selectField() {
  form.value = valueField.value ? initialValue(valueField.value.type) : null
  form.unknown = false
}
function evidenceFor(id: string) { return evidence.value.find(item => item.id === id) }
function clearIssue(path: string) {
  issues.value = issues.value.filter(item => item.field.at(-1) !== path)
}


async function load() {
  const current = id.value
  sourceRequest?.abort()
  evidence.value = []
  sourceError.value = ''
  dossier.value = undefined
  editClaim.value = undefined
  loading.value = true
  loadError.value = ''
  try {
    const result = await api<Dossier>(`/dossiers/${current}`)
    if (id.value !== current) return
    dossier.value = result
    void loadEvidence(result.snapshot_id)
    if (tab.value !== 'claims') await activePage.value.load(true)
  } catch (cause) { if (id.value === current) loadError.value = message(cause) }
  finally { if (id.value === current) loading.value = false }
}
watch(id, () => {
  filter.value = ''
  sectionFilter.value = ''
  sourceFilter.value = ''
  search.value = ''
  conflictsOnly.value = false
  claims.offset.value = 0
  tab.value = 'claims'
  claimHistoryId.value = ''
  rejectProposal.value = undefined
  void load()
}, { immediate: true })

function showTab(next: typeof tab.value, claimId = '') {
  tab.value = next
  editClaim.value = undefined
  rejectProposal.value = undefined
  claimHistoryId.value = claimId
  if (next !== 'claims') void activePage.value.load(true)
  else claims.offset.value = 0
}

async function loadEvidence(snapshot: string) {
  sourceRequest?.abort()
  const controller = new AbortController()
  sourceRequest = controller
  try {
    const records = await listAll<Schema<'SourceRecordSummary'>>(
      `/snapshots/${snapshot}/records`, {}, controller.signal,
    )
    if (!controller.signal.aborted) evidence.value = records
  } catch (cause) {
    if (!controller.signal.aborted) sourceError.value = message(cause)
  }
}

function edit(claim: Claim | null) {
  editClaim.value = claim
  saveError.value = ''
  issues.value = []
  Object.assign(form, { field: claim?.field_path ?? '', value: claim?.value ?? null,
    unknown: claim !== null && claim.value === null,
    source: claim?.source_record_id ?? '', excerpt: claim?.excerpt ?? '',
    status: claim?.status ?? 'unverified', reason: '' })
}

async function save() {
  if (!canWrite.value || dossier.value?.status === 'published' || saving.value) return
  if (editClaim.value === undefined) return
  saveError.value = ''
  issues.value = []
  saving.value = true
  try {
    const current = id.value
    const value = editableValue.value ? (form.unknown ? null : form.value) : editClaim.value?.value
    const source = form.source.trim() || null
    const excerpt = form.excerpt.trim() || null
    const editing = editClaim.value
    const evidenceChanged = editing && (
      toJson(value) !== toJson(editing.value) || source !== (editing.source_record_id ?? null)
      || excerpt !== (editing.excerpt ?? null)
    )
    const verify = form.status === 'verified' && (editing?.status !== form.status || !evidenceChanged)
    if (verify) {
      if (!source) throw new Error('Для подтверждения выберите источник из среза.')
      if (!excerpt) throw new Error('Для подтверждения добавьте цитату из выбранного источника.')
      if (value == null || value === '' || (typeof value === 'object' && !Object.keys(value).length)) {
        throw new Error('Для подтверждения заполните значение.')
      }
    }
    const body: Record<string, unknown> = { reason: form.reason.trim() }
    if (!editing) {
      Object.assign(body, { field_path: form.field.trim(), value, source_record_id: source, excerpt, status: form.status })
    } else {
      if (toJson(value) !== toJson(editing.value)) body.value = value
      if (source !== (editing.source_record_id ?? null)) body.source_record_id = source
      if (excerpt !== (editing.excerpt ?? null)) body.excerpt = excerpt
      if (form.status !== editing.status) body.status = form.status
    }
    if (editing && Object.keys(body).length === 1) throw new Error('Измените значение, источник, цитату или статус.')
    const saved = await api<Claim>(editing ? `/claims/${editing.id}` : `/dossiers/${id.value}/claims`, {
      method: editing ? 'PATCH' : 'POST', body,
    })
    if (id.value !== current || !dossier.value) return
    const updated = dossier.value.claims.filter(claim => claim.id !== saved.id)
    dossier.value = { ...dossier.value, claims: [...updated, saved] }
    editClaim.value = undefined
  } catch (cause) {
    issues.value = fieldIssues(cause)
    saveError.value = message(cause)
  }
  finally { saving.value = false }
}

async function reject() {
  if (!canWrite.value || saving.value) return
  const item = rejectProposal.value
  if (!item) return
  duplicateError.value = ''
  saving.value = true
  try {
    await api<Schema<'ReviewEntry'>>('/reviews/duplicates/resolve', { method: 'POST',
      body: { run_id: item.run_id, proposal_id: item.proposal_id, decision: 'reject',
        reason: rejection.reason.trim() } })
    rejectProposal.value = undefined
    rejection.reason = ''
    await duplicates.load()
  } catch (cause) { duplicateError.value = message(cause) }
  finally { saving.value = false }
}
</script>

<template>
  <div>
    <RouterLink class="muted" :to="`/dossiers/${id}`">← Досье</RouterLink>
    <header class="page-head"><div><h1>Уточнение данных досье</h1><p class="muted">Необязательная проверка отдельных утверждений и история изменений. Она не блокирует предварительную оценку радара.</p></div></header>
    <p v-if="loading" class="notice" role="status">Загружаем досье…</p>
    <div v-else-if="loadError" class="notice error" role="alert">{{ loadError }} <button @click="load">Повторить</button></div>
    <template v-else-if="dossier">
      <nav class="toolbar" aria-label="Разделы проверки">
        <button type="button" :aria-pressed="tab === 'claims'" @click="showTab('claims')">Утверждения</button>
        <button type="button" :aria-pressed="tab === 'journal'" @click="showTab('journal')">Журнал</button>
        <button type="button" :aria-pressed="tab === 'duplicates'" @click="showTab('duplicates')">Предложения по дубликатам</button>
      </nav>
      <section class="panel">
        <template v-if="tab === 'claims'">
          <div class="toolbar" aria-label="Прогресс проверки">
            <span v-for="item in counts" :key="item.label" class="badge">{{ item.label }} · {{ item.count }}</span>
          </div>
          <div class="fields">
            <label>Поиск по названию поля<input v-model="search" type="search"></label>
            <label>Раздел<select v-model="sectionFilter"><option value="">Все разделы</option>
              <option v-for="label in sections" :key="label">{{ label }}</option>
            </select></label>
            <label>Статус <select v-model="filter"><option value="">Все статусы</option>
              <option v-for="(label, code) in claimStatuses" :key="code" :value="code">{{ label }}</option>
            </select></label>
            <label>Источник<select v-model="sourceFilter"><option value="">Все источники</option>
              <option v-for="record in evidence" :key="record.id" :value="record.id">{{ record.title || record.publisher || 'Первичный документ' }}</option>
            </select></label>
            <label class="inline"><input v-model="conflictsOnly" type="checkbox"> Только противоречия</label>
          </div>
          <p v-if="sourceError" class="error" role="alert">{{ sourceError }}</p>
          <button v-if="canWrite && dossier.status !== 'published'" class="primary" type="button" @click="edit(null)">Добавить утверждение</button>
        </template>
        <form v-if="canWrite && dossier.status !== 'published' && editClaim !== undefined" class="review-form" @submit.prevent="save">
          <h2>{{ editClaim ? 'Изменение утверждения' : 'Новое утверждение' }}</h2>
          <div class="fields">
            <p v-if="editClaim"><strong>{{ valueField?.label ?? 'Поле прежней версии' }}</strong><br>{{ claimSection(form.field) }}</p>
            <label v-else>Поле досье<select v-model="form.field" required @change="selectField">
              <option value="" disabled>Выберите поле</option>
              <optgroup v-for="group in catalog" :key="group.label" :label="group.label">
                <option v-for="[path, field] in group.fields" :key="path" :value="path">{{ field.label }}</option>
              </optgroup>
            </select><FieldIssue :issues="issues" path="field_path" /></label>
            <label>Статус<select v-model="form.status" @change="form.unknown = form.status === 'verified' ? false : form.unknown">
              <option v-for="(label, code) in claimStatuses" :key="code" :value="code">{{ label }}</option>
            </select></label>
            <div v-if="editableValue && valueField">
              <label class="inline"><input v-model="form.unknown" type="checkbox" :disabled="form.status === 'verified'"> Нет данных</label>
              <ClaimValueInput v-if="!form.unknown" :key="form.field" v-model="form.value" :type="valueField.type" label="Значение" @update:model-value="clearIssue('value')" />
              <FieldIssue :issues="issues" path="value" />
            </div>
            <div v-else-if="editClaim">
              <ValuePreview :value="editClaim.value" />
              <p class="muted">Формат значения из прежней версии. Можно уточнить источник, цитату и статус.</p>
            </div>
            <label>Источник из выпуска<select v-model="form.source" :aria-invalid="issues.some(item => item.field.at(-1) === 'source_record_id')" @change="clearIssue('source_record_id')">
              <option value="">Не выбран</option>
              <option v-if="form.source && !selectedEvidence" :value="form.source">Текущий источник</option>
              <option v-for="record in evidence" :key="record.id" :value="record.id">{{ record.title || record.publisher || 'Первичный документ' }}</option>
            </select><FieldIssue :issues="issues" path="source_record_id" /></label>
            <div v-if="form.source">
              <p v-if="selectedEvidence" class="muted">{{ selectedEvidence.publisher }} · {{ dateLabel(selectedEvidence.published_at) }}</p>
              <EvidenceRecord :id="form.source" />
            </div>
            <label>Цитата<textarea v-model="form.excerpt" rows="3" :aria-invalid="issues.some(item => item.field.at(-1) === 'excerpt')" @input="clearIssue('excerpt')"></textarea><FieldIssue :issues="issues" path="excerpt" /></label>
            <label>Причина изменения<input v-model="form.reason" required @input="clearIssue('reason')"><FieldIssue :issues="issues" path="reason" /></label>
          </div>
          <p v-if="editClaim?.status === 'verified'" class="muted">Изменение значения или источника требует повторной проверки.</p>
          <p v-if="saveError" class="error" role="alert">{{ saveError }}</p>
          <div class="toolbar"><button class="primary" :disabled="saving">{{ saving ? 'Сохраняем…' : 'Сохранить' }}</button>
            <button type="button" :disabled="saving" @click="editClaim = undefined">Отмена</button></div>
        </form>

        <p v-if="pending" class="notice" role="status">Загружаем данные…</p>
        <div v-else-if="error" class="notice error" role="alert">{{ error }} <button @click="activePage.load()">Повторить</button></div>
        <template v-else-if="tab === 'claims'">
          <p v-if="!claimRows.length" class="notice">По выбранному статусу утверждений нет.</p>
          <div v-else class="table-wrap"><table>
            <thead><tr><th>Поле и значение</th><th>Источник и цитата</th><th>Статус</th><th>Проверка</th><th>Действия</th></tr></thead>
            <tbody><tr v-for="claim in claimRows" :key="claim.id">
              <td><strong>{{ claimField(claim.field_path)?.label ?? 'Поле прежней версии' }}</strong>
                <span class="muted">{{ claimSection(claim.field_path) }}</span>
                <ValuePreview :value="claim.value" :field="claim.field_path" /></td>
              <td><template v-if="claim.source_record_id">
                <template v-if="evidenceFor(claim.source_record_id)">
                  <strong>{{ evidenceFor(claim.source_record_id)?.title || 'Первичный документ' }}</strong>
                  <span class="muted">{{ evidenceFor(claim.source_record_id)?.publisher }} · {{ dateLabel(evidenceFor(claim.source_record_id)?.published_at) }}</span>
                </template>
                <EvidenceRecord :id="claim.source_record_id" />
              </template><p v-if="claim.excerpt">{{ claim.excerpt }}</p></td>
              <td><span class="badge" :data-status="claim.status">{{ claimStatuses[claim.status] }}</span>
                <p v-if="claim.extraction_meta && claim.status === 'unverified'" class="muted">Черновик анализа · Требует экспертной проверки</p></td>
              <td>{{ claim.reviewed_by || '—' }}<br>{{ dateLabel(claim.reviewed_at) }}</td>
              <td><div class="toolbar">
                <button v-if="canWrite && dossier.status !== 'published'" type="button" @click="edit(claim)">Изменить</button>
                <button type="button" @click="showTab('journal', claim.id)">История</button>
              </div></td>
            </tr></tbody>
          </table></div>
        </template>
        <template v-else-if="tab === 'journal'">
          <div class="toolbar"><h2>{{ claimHistoryId ? 'История утверждения' : 'Журнал изменений' }}</h2>
            <button v-if="claimHistoryId" type="button" @click="showTab('journal')">Весь журнал</button></div>
          <p v-if="!historyRows.length" class="notice">Изменений пока нет.</p>
          <article v-for="entry in historyRows" :key="entry.id" class="history">
            <div class="toolbar"><strong>{{ operations[entry.operation] }}<template v-if="historyField(entry.after) || historyField(entry.before)">: {{ historyField(entry.after) || historyField(entry.before) }}</template></strong><span class="muted">{{ entry.actor }} · {{ dateLabel(entry.created_at) }}</span></div>
            <p>{{ entry.reason }}</p>
            <EvidenceRecord v-if="historySource(entry.after) || historySource(entry.before)" :id="(historySource(entry.after) || historySource(entry.before))!" />
            <details><summary>До и после</summary><div class="fields">
              <div><h3>До</h3><ValuePreview :value="entry.before" /></div>
              <div><h3>После</h3><ValuePreview :value="entry.after" /></div>
            </div></details>
          </article>
        </template>
        <template v-else>
          <h2>Возможные дубликаты</h2>
          <p v-if="!duplicateRows.length" class="notice">В исходном выпуске нет предложений по дубликатам.</p>
          <article v-for="item in duplicateRows" :key="item.proposal_id" class="history">
            <strong>{{ item.entity_type === 'candidate' ? 'Кандидаты' : 'Исследования' }}</strong>
            <span class="badge duplicate-status">{{ { pending: 'Ожидает проверки', merged: 'Объединено', rejected: 'Отклонено', unmerged: 'Объединение отменено' }[item.status] }}</span>
            <ul><li v-for="reason in item.reasons" :key="reason">{{ reason }}</li></ul>
            <button v-if="canWrite && item.status === 'pending'" type="button" @click="rejectProposal = item; duplicateError = ''">Отклонить предложение</button>
            <form v-if="canWrite && rejectProposal?.proposal_id === item.proposal_id" class="review-form" @submit.prevent="reject">
              <div class="fields">
                <label>Причина отклонения<input v-model="rejection.reason" required></label>
              </div>
              <p v-if="duplicateError" class="error" role="alert">{{ duplicateError }}</p>
              <div class="toolbar"><button :disabled="saving">Подтвердить отклонение</button>
                <button type="button" @click="rejectProposal = undefined">Отмена</button></div>
            </form>
          </article>
        </template>
        <PageNav v-if="tab === 'claims'" :offset="claims.offset.value" :limit="claims.limit" :total="filtered.length" :pending="false"
          @turn="claims.offset.value += $event * claims.limit" />
        <PageNav v-else :offset="activePage.offset.value" :limit="activePage.limit" :total="activePage.total.value" :pending="pending" @turn="activePage.turn" />
      </section>
    </template>
  </div>
</template>

<style scoped>
.review-form {margin:1rem 0;padding:1rem;border:1px solid var(--line);border-radius:10px;}
.history {border-top:1px solid var(--line);padding:1rem 0;}
.history + .history {margin-top:.5rem;}
.history h3 {margin:1rem 0 .4rem;}
.duplicate-status {margin-left:.65rem;}
td strong {display:block;margin-bottom:.35rem;}
td p {margin:.5rem 0 0;}
[aria-pressed="true"] {font-weight:700;border-color:var(--accent);}
</style>
