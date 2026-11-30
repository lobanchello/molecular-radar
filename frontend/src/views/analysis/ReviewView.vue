<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api, type Page } from '../../api/client'
import EvidenceRecord from './EvidenceRecord.vue'
import FieldIssue from './FieldIssue.vue'
import PageNav from './PageNav.vue'
import ValuePreview from './ValuePreview.vue'
import { claimStatuses, dateLabel, fieldIssues, message, operations, parseJson, shortId, toJson, usePage,
  type Claim, type ClaimStatus, type Dossier, type Schema } from './data'

const route = useRoute()
const id = computed(() => String(route.params.dossierId))
const dossier = ref<Dossier>()
const loadError = ref('')
const loading = ref(false)
const tab = ref<'claims' | 'journal' | 'duplicates'>('claims')
const filter = ref<ClaimStatus | ''>('')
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
const claimRows = claims.items
const historyRows = history.items
const duplicateRows = duplicates.items
const evidence = ref<Schema<'SourceRecordSummary'>[]>([])
const saving = ref(false)
const saveError = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const duplicateError = ref('')
const editClaim = ref<Claim | null | undefined>(undefined)
const rejectProposal = ref<Schema<'DuplicateProposal'>>()
const form = reactive({
  field: '', value: 'null', source: '', excerpt: '', status: 'unverified' as ClaimStatus,
  actor: '', reason: '',
})
const rejection = reactive({ actor: '', reason: '' })

async function load() {
  const current = id.value
  dossier.value = undefined
  editClaim.value = undefined
  loading.value = true
  loadError.value = ''
  try {
    const result = await api<Dossier>(`/dossiers/${current}`)
    if (id.value !== current) return
    dossier.value = result
    await activePage.value.load(true)
  } catch (cause) { if (id.value === current) loadError.value = message(cause) }
  finally { if (id.value === current) loading.value = false }
}
watch(id, () => {
  filter.value = ''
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
  void activePage.value.load(true)
}

async function edit(claim: Claim | null) {
  editClaim.value = claim
  saveError.value = ''
  issues.value = []
  Object.assign(form, { field: claim?.field_path ?? '', value: toJson(claim?.value),
    source: claim?.source_record_id ?? '', excerpt: claim?.excerpt ?? '',
    status: claim?.status ?? 'unverified', reason: '' })
  if (!dossier.value) return
  const current = id.value
  try {
    const records = await api<Page<Schema<'SourceRecordSummary'>>>('/source-records', {
      query: { run_id: dossier.value.content.run_id, limit: 100 },
    })
    if (id.value === current) evidence.value = records.items
  } catch { if (id.value === current) evidence.value = [] }
}

async function save() {
  if (editClaim.value === undefined) return
  saveError.value = ''
  issues.value = []
  saving.value = true
  try {
    const value = parseJson(form.value, 'Значение утверждения')
    const source = form.source.trim() || null
    const excerpt = form.excerpt.trim() || null
    const editing = editClaim.value
    const evidenceChanged = editing && (
      toJson(value) !== toJson(editing.value) || source !== (editing.source_record_id ?? null)
      || excerpt !== (editing.excerpt ?? null)
    )
    const verify = form.status === 'verified' && (editing?.status !== form.status || !evidenceChanged)
    if (verify && (value == null || value === '' || (Array.isArray(value) && !value.length)
      || (typeof value === 'object' && !Object.keys(value).length) || !source || !excerpt)) {
      throw new Error('Для подтверждения нужны непустое значение, источник и цитата. Число 0 допустимо.')
    }
    const body: Record<string, unknown> = { actor: form.actor.trim(), reason: form.reason.trim() }
    if (!editing) {
      Object.assign(body, { field_path: form.field.trim(), value, source_record_id: source, excerpt, status: form.status })
    } else {
      if (toJson(value) !== toJson(editing.value)) body.value = value
      if (source !== (editing.source_record_id ?? null)) body.source_record_id = source
      if (excerpt !== (editing.excerpt ?? null)) body.excerpt = excerpt
      if (form.status !== editing.status) body.status = form.status
    }
    await api<Claim>(editing ? `/claims/${editing.id}` : `/dossiers/${id.value}/claims`, {
      method: editing ? 'PATCH' : 'POST', body,
    })
    editClaim.value = undefined
    await claims.load(true)
  } catch (cause) { issues.value = fieldIssues(cause)
    saveError.value = message(cause) }
  finally { saving.value = false }
}

async function reject() {
  const item = rejectProposal.value
  if (!item) return
  duplicateError.value = ''
  saving.value = true
  try {
    await api<Schema<'ReviewEntry'>>('/reviews/duplicates/resolve', { method: 'POST',
      body: { run_id: item.run_id, proposal_id: item.proposal_id, decision: 'reject',
        actor: rejection.actor.trim(), reason: rejection.reason.trim() } })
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
    <header class="page-head"><div><h1>Экспертная проверка</h1><p class="muted">Утверждения, доказательства и история изменений</p></div></header>
    <p v-if="loading" class="notice" role="status">Загружаем досье…</p>
    <div v-else-if="loadError" class="notice error" role="alert">{{ loadError }} <button @click="load">Повторить</button></div>
    <template v-else-if="dossier">
      <nav class="toolbar" aria-label="Разделы проверки">
        <button type="button" :aria-pressed="tab === 'claims'" @click="showTab('claims')">Утверждения</button>
        <button type="button" :aria-pressed="tab === 'journal'" @click="showTab('journal')">Журнал</button>
        <button type="button" :aria-pressed="tab === 'duplicates'" @click="showTab('duplicates')">Предложения по дубликатам</button>
      </nav>
      <section class="panel">
        <div v-if="tab === 'claims'" class="toolbar">
          <label>Статус <select v-model="filter" @change="claims.load(true)">
            <option value="">Все статусы</option>
            <option v-for="(label, code) in claimStatuses" :key="code" :value="code">{{ label }}</option>
          </select></label>
          <button v-if="dossier.status !== 'published'" class="primary" type="button" @click="edit(null)">Добавить утверждение</button>
        </div>
        <form v-if="editClaim !== undefined" class="review-form" @submit.prevent="save">
          <h2>{{ editClaim ? 'Изменение утверждения' : 'Новое утверждение' }}</h2>
          <div class="fields">
            <label>Поле досье<input v-model="form.field" :readonly="editClaim !== null" placeholder="passport.name" required><FieldIssue :issues="issues" path="field_path" /></label>
            <label>Статус<select v-model="form.status">
              <option v-for="(label, code) in claimStatuses" :key="code" :value="code">{{ label }}</option>
            </select></label>
            <label>Значение (JSON)<textarea v-model="form.value" rows="3" required></textarea><FieldIssue :issues="issues" path="value" /></label>
            <label>Источник из выпуска<input v-model="form.source" list="dossier-evidence" :required="form.status === 'verified'">
              <datalist id="dossier-evidence"><option v-for="record in evidence" :key="record.id" :value="record.id">{{ record.title || record.external_id }}</option></datalist>
            </label>
            <label>Цитата<textarea v-model="form.excerpt" rows="3" :required="form.status === 'verified'"></textarea><FieldIssue :issues="issues" path="excerpt" /></label>
            <label>Имя автора<input v-model="form.actor" required><FieldIssue :issues="issues" path="actor" /></label>
            <label>Причина изменения<input v-model="form.reason" required><FieldIssue :issues="issues" path="reason" /></label>
          </div>
          <p class="muted">Строку заключайте в двойные кавычки. Для неизвестного значения используйте null.</p>
          <p v-if="editClaim?.status === 'verified'" class="muted">Изменение значения или источника требует повторной проверки.</p>
          <p v-if="saveError" class="error" role="alert">{{ saveError }}</p>
          <div class="toolbar"><button class="primary" :disabled="saving">{{ saving ? 'Сохраняем…' : 'Сохранить' }}</button>
            <button type="button" @click="editClaim = undefined">Отмена</button></div>
        </form>

        <p v-if="pending" class="notice" role="status">Загружаем данные…</p>
        <div v-else-if="error" class="notice error" role="alert">{{ error }} <button @click="activePage.load()">Повторить</button></div>
        <template v-else-if="tab === 'claims'">
          <p v-if="!claimRows.length" class="notice">По выбранному статусу утверждений нет.</p>
          <div v-else class="table-wrap"><table>
            <thead><tr><th>Поле и значение</th><th>Источник и цитата</th><th>Статус</th><th>Проверка</th><th>Действия</th></tr></thead>
            <tbody><tr v-for="claim in claimRows" :key="claim.id">
              <td><strong>{{ claim.field_path }}</strong><ValuePreview :value="claim.value" /></td>
              <td><EvidenceRecord v-if="claim.source_record_id" :id="claim.source_record_id" /><p v-if="claim.excerpt">{{ claim.excerpt }}</p></td>
              <td><span class="badge" :data-status="claim.status">{{ claimStatuses[claim.status] }}</span></td>
              <td>{{ claim.reviewed_by || '—' }}<br>{{ dateLabel(claim.reviewed_at) }}</td>
              <td><div class="toolbar">
                <button v-if="dossier.status !== 'published'" type="button" @click="edit(claim)">Изменить</button>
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
            <div class="toolbar"><strong>{{ operations[entry.operation] }}</strong><span class="muted">{{ entry.actor }} · {{ dateLabel(entry.created_at) }}</span></div>
            <p>{{ entry.reason }}</p>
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
            <strong>{{ item.entity_type === 'candidate' ? 'Кандидаты' : 'Исследования' }} {{ shortId(item.left_id) }} / {{ shortId(item.right_id) }}</strong>
            <span class="badge duplicate-status">{{ { pending: 'Ожидает проверки', merged: 'Объединено', rejected: 'Отклонено', unmerged: 'Объединение отменено' }[item.status] }}</span>
            <ul><li v-for="reason in item.reasons" :key="reason">{{ reason }}</li></ul>
            <button v-if="item.status === 'pending'" type="button" @click="rejectProposal = item; duplicateError = ''">Отклонить предложение</button>
            <form v-if="rejectProposal?.proposal_id === item.proposal_id" class="review-form" @submit.prevent="reject">
              <div class="fields">
                <label>Имя автора<input v-model="rejection.actor" required></label>
                <label>Причина отклонения<input v-model="rejection.reason" required></label>
              </div>
              <p v-if="duplicateError" class="error" role="alert">{{ duplicateError }}</p>
              <div class="toolbar"><button :disabled="saving">Подтвердить отклонение</button>
                <button type="button" @click="rejectProposal = undefined">Отмена</button></div>
            </form>
          </article>
        </template>
        <PageNav :offset="activePage.offset.value" :limit="activePage.limit" :total="activePage.total.value" :pending="pending" @turn="activePage.turn" />
      </section>
    </template>
  </div>
</template>

<style scoped>
.review-form {margin:1rem 0;padding:1rem;border:1px solid var(--line,#dce6e8);border-radius:10px;}
.history {border-top:1px solid var(--line,#dce6e8);padding:1rem 0;}
.history + .history {margin-top:.5rem;}
.history h3 {margin:1rem 0 .4rem;}
.duplicate-status {margin-left:.65rem;}
td strong {display:block;margin-bottom:.35rem;}
td p {margin:.5rem 0 0;}
[aria-pressed="true"] {font-weight:700;border-color:#136a6c;}
</style>
