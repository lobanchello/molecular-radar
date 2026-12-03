<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { api, demoMode, downloadComparison } from '../../api/client'
import {
  countryLabel, displayDate, displayTimestamp, displayLabel, eventKinds, formatError, listAll, listSources, runPath, runStatuses, signals,
  snapshotKinds, sourceStatuses, type CandidateSummary, type DiseaseOption, type RadarEvent,
  type RunSummary, type Snapshot, type SnapshotComparison,
} from '../../api/monitoring'
import LimitationGroups from './LimitationGroups.vue'
import EventTable from './EventTable.vue'
import EvidenceList from './EvidenceList.vue'

const runs = ref<RunSummary[]>([])
const snapshots = ref<Record<string, Snapshot>>({})
const diseaseNames = ref<Record<string, string>>({})
const sourceNames = ref<Record<string, string>>({})
const loading = ref(true)
const comparing = ref(false)
const error = ref('')
const result = ref<SnapshotComparison>()
const fromId = ref('')
const toId = ref('')
const request = new AbortController()
let comparisonRequest: AbortController | undefined
const fromRun = computed(() => runs.value.find((run) => run.id === fromId.value))
const toRun = computed(() => runs.value.find((run) => run.id === toId.value))
const selected = computed(() => [
  { label: 'Исходный срез', run: fromRun.value },
  { label: 'Новый срез', run: toRun.value },
])
const validation = computed(() => {
  if (!fromRun.value || !toRun.value) return ''
  if (fromId.value === toId.value) return 'Выберите два разных запуска.'
  if (fromRun.value.disease_id !== toRun.value.disease_id) return 'Сравнивать можно выпуски по одному заболеванию.'
  return ''
})
const names = ref<Record<string, string>>({})
const differentPeriods = computed(() => !!fromRun.value && !!toRun.value && (fromRun.value.period_start !== toRun.value.period_start || fromRun.value.period_end !== toRun.value.period_end))

onMounted(async () => {
  const signal = request.signal
  try {
    const [completed, partial, allSnapshots] = await Promise.all([
      listAll<RunSummary>('/runs', { status: 'completed' }, signal),
      listAll<RunSummary>('/runs', { status: 'partial' }, signal),
      listAll<Snapshot>('/snapshots', {}, signal),
    ])
    if (signal.aborted) return
    runs.value = [...completed, ...partial].sort((a, b) => b.as_of.localeCompare(a.as_of) || b.created_at.localeCompare(a.created_at))
    snapshots.value = Object.fromEntries(allSnapshots.map((item) => [item.id, item]))
    void listAll<DiseaseOption>('/diseases', {}, signal).then((value) => { diseaseNames.value = Object.fromEntries(value.map((item) => [item.id, item.name])) }).catch(() => {})
    void listSources().then((value) => { if (!signal.aborted) sourceNames.value = Object.fromEntries(value.map((item) => [item.id, item.name])) }).catch(() => {})
  } catch (cause) {
    if (!signal.aborted) error.value = formatError(cause)
  } finally {
    if (!signal.aborted) loading.value = false
  }
})
onUnmounted(() => { request.abort(); comparisonRequest?.abort() })
watch([fromId, toId], () => {
  comparisonRequest?.abort()
  comparing.value = false
  result.value = undefined
  error.value = ''
  names.value = {}
})

function title(run: RunSummary) {
  const snapshot = run.snapshot_id ? snapshots.value[run.snapshot_id] : undefined
  return [`#${run.id.slice(0,8)}`, diseaseNames.value[run.disease_id] || 'Исследование', `${displayDate(run.period_start)} — ${displayDate(run.period_end)}`, displayTimestamp(run.created_at), runStatuses[run.status], snapshot ? snapshotKinds[snapshot.kind] : ''].filter(Boolean).join(' · ')
}
function snapshotFor(run?: RunSummary) {
  return run?.snapshot_id ? snapshots.value[run.snapshot_id] : undefined
}
function coverageTitle(item: Record<string, unknown>) {
  const id = typeof item.source_id === 'string' ? item.source_id : ''
  return (typeof item.source_name === 'string' && item.source_name) || (id && (sourceNames.value[id] || id)) || 'Источник'
}
const candidateChanges = computed(() => {
  const groups = new Map<string, { id: string; added: number; changed: number; missing: number }>()
  const add = (event: RadarEvent, field: 'added' | 'changed' | 'missing') => {
    const id = event.candidate_id
    const row = groups.get(id) ?? { id, added: 0, changed: 0, missing: 0 }
    row[field]++
    groups.set(id, row)
  }
  for (const event of result.value?.added_events ?? []) add(event, 'added')
  for (const entry of result.value?.changed_events ?? []) add(entry.after, 'changed')
  for (const event of result.value?.removed_events ?? []) add(event, 'missing')
  return [...groups.values()].sort((a,b) => (names.value[a.id] || a.id).localeCompare(names.value[b.id] || b.id))
})
const coverageRows = computed(() => (result.value?.coverage_changes ?? []).flatMap((change) => {
  const before = change.before ?? change.from
  const after = change.after ?? change.to
  if (!Array.isArray(before) && !Array.isArray(after)) return [{ label: coverageTitle(change), before, after }]
  const grouped = new Map<string, { label: string; before?: unknown; after?: unknown }>()
  for (const [side, entries] of [['before', before], ['after', after]] as const) {
    if (!Array.isArray(entries)) continue
    entries.forEach((entry: unknown, index) => {
      if (!entry || typeof entry !== 'object') return
      const record = entry as Record<string, unknown>
      const key = typeof record.source_id === 'string' ? record.source_id : side + String(index)
      const item = grouped.get(key) ?? { label: coverageTitle(record) }
      item[side] = entry
      grouped.set(key, item)
    })
  }
  return grouped.size ? [...grouped.values()] : [{ label: coverageTitle(change), before, after }]
}))
function coverageText(value: unknown) {
  if (value == null) return '—'
  if (typeof value === 'string') return displayLabel(sourceStatuses, value)
  if (typeof value === 'object') {
    const item = value as Record<string, unknown>
    const text = [
      typeof item.status === 'string' ? displayLabel(sourceStatuses, item.status) : '',
      typeof item.records_count === 'number' ? 'Записи: ' + item.records_count : '',
      typeof item.error === 'string' ? item.error : '',
    ].filter(Boolean).join(' · ')
    return text || 'Подробности доступны в выпуске'
  }
  return String(value)
}
async function compare() {
  if (!fromRun.value || !toRun.value || validation.value) return
  const prior = fromId.value
  const next = toId.value
  comparisonRequest?.abort()
  const controller = new AbortController()
  comparisonRequest = controller
  const signal = controller.signal
  comparing.value = true
  error.value = ''
  try {
    const data = await api<SnapshotComparison>('/snapshots/compare', { query: { from_run_id: prior, to_run_id: next }, signal })
    if (signal.aborted) return
    result.value = data
    names.value = Object.fromEntries([...data.added_candidates, ...data.removed_candidates].map((item) => [item.id, item.name]))
    const visibleEvents = [
      ...data.added_events.slice(0, 20).map((event) => ({ event, runId: next })),
      ...data.removed_events.slice(0, 20).map((event) => ({ event, runId: prior })),
      ...data.changed_events.slice(0, 20).map(({ after }) => ({ event: after, runId: next })),
    ]
    const requested = new Set<string>()
    void Promise.allSettled(visibleEvents.map(async ({ event, runId }) => {
      if (names.value[event.candidate_id] || requested.has(event.candidate_id)) return
      requested.add(event.candidate_id)
      const candidate = await api<CandidateSummary>('/candidates/' + encodeURIComponent(event.candidate_id), { query: { run_id: runId }, signal })
      if (!signal.aborted) names.value[event.candidate_id] = candidate.name
    }))
  } catch (cause) {
    if (!signal.aborted) error.value = formatError(cause)
  } finally {
    if (!signal.aborted) comparing.value = false
  }
}

const exportError = ref('')
const exporting = ref(false)
async function exportComparison(format: 'xlsx') {
  if (!result.value) return
  exportError.value = ''
  exporting.value = true
  try { await downloadComparison(fromId.value, toId.value, format) }
  catch (cause) { exportError.value = formatError(cause) }
  finally { exporting.value = false }
}

function eventLabel(event: RadarEvent) {
  return [
    displayDate(event.event_date, event.date_precision),
    displayLabel(eventKinds, event.kind),
    event.country ? countryLabel(event.country) : '',
    displayLabel(signals, event.signal),
    event.boundary_uncertain ? 'Граница периода не определена' : '',
  ].filter(Boolean).join(' · ')
}
</script>

<template>
  <header class="page-head">
    <div><h1>Сравнение срезов</h1><p class="muted">Сопоставь два выпуска по одному заболеванию.</p></div>
  </header>
  <section class="panel">
    <p v-if="loading" class="notice" aria-live="polite">Загружаем выпуски…</p>
    <p v-else-if="runs.length < 2" class="muted">Для сравнения нужны два завершённых или частичных запуска.</p>
    <form v-else @submit.prevent="compare">
      <div class="fields">
        <label>Исходный выпуск<select v-model="fromId" required><option disabled value="">Выбери выпуск</option><option v-for="run in runs" :key="run.id" :value="run.id">{{ title(run) }}</option></select></label>
        <label>Новый выпуск<select v-model="toId" required><option disabled value="">Выбери выпуск</option><option v-for="run in runs" :key="run.id" :value="run.id">{{ title(run) }}</option></select></label>
      </div>
      <p v-if="validation" class="notice" role="alert">{{ validation }}</p>
      <button class="primary" type="submit" :disabled="!!validation || !fromRun || !toRun || comparing">{{ comparing ? 'Сравниваем…' : 'Сравнить выпуски' }}</button>
    </form>
    <p v-if="error" class="notice" role="alert">{{ error }}</p>
  </section>

  <template v-if="result">
    <div v-if="!demoMode" class="toolbar">
      <button :disabled="exporting" @click="exportComparison('xlsx')">Скачать сравнение (Excel)</button>
    </div>
    <p v-if="exportError" class="notice error" role="alert">{{ exportError }}</p>
    <section class="panel">
      <h2>Что изменилось</h2>
      <p class="muted">Сравниваются записи двух сохранённых выпусков, а не новые медицинские факты сами по себе.</p>
      <div class="summary-grid"><div><strong>{{ result.added_candidates.length }}</strong><span>Кандидаты, появившиеся в выдаче</span></div><div><strong>{{ result.added_events.length }}</strong><span>Добавленные записи событий</span></div><div><strong>{{ result.changed_events.length }}</strong><span>Изменённые записи событий</span></div><div><strong>{{ result.removed_events.length }}</strong><span>Не найдены повторно</span></div></div>
      <p v-if="differentPeriods" class="notice">Периоды поиска различаются. Добавленные записи могут относиться к расширенному периоду, а отсутствующие — к исключённому. Сравнение не доказывает появление или отмену событий.</p>
      <h3>Информационные срезы</h3>
      <div class="monitor-pair">
        <article v-for="item in selected" :key="item.label">
          <h3>{{ item.label }}</h3>
          <template v-if="item.run">
            <p><RouterLink :to="runPath(item.run.id, '/results')">Выпуск #{{ item.run.id.slice(0,8) }}</RouterLink> · {{ runStatuses[item.run.status] }}</p>
            <p>Период: {{ displayDate(item.run.period_start) }} — {{ displayDate(item.run.period_end) }}</p>
            <p class="muted">Создан {{ displayTimestamp(item.run.created_at) }} · дата среза {{ displayDate(item.run.as_of) }}</p>
            <template v-if="snapshotFor(item.run)">
              <p>{{ displayLabel(snapshotKinds, snapshotFor(item.run)?.kind) }}</p>
              <details v-if="snapshotFor(item.run)?.limitations?.length"><summary>Ограничения источников и анализа</summary><LimitationGroups :items="snapshotFor(item.run)?.limitations ?? []" /></details>
            </template>
          </template>
        </article>
      </div>
      <h3>Ограничения сравнения</h3>
      <p v-if="!result.limitations.length" class="muted">Сервер не указал дополнительных ограничений.</p>
      <details v-else><summary>Подробнее об ограничениях ({{ result.limitations.length }})</summary><LimitationGroups :items="result.limitations" /></details>
      <p class="notice">Отсутствие кандидата в новом выпуске само по себе не подтверждает прекращение разработки.</p>
    </section>

    <section class="panel">
      <h2>Кандидаты</h2>
      <div class="monitor-pair">
        <article>
          <h3>Появились · {{ result.added_candidates.length }}</h3>
          <ul v-if="result.added_candidates.length"><li v-for="item in result.added_candidates" :key="item.id"><RouterLink :to="runPath(toId, '/candidates/' + item.id)">{{ item.name }}</RouterLink></li></ul>
          <p v-else class="muted">Дополнительных кандидатов в выдаче нет.</p>
        </article>
        <article>
          <h3>Отсутствуют в новом выпуске · {{ result.removed_candidates.length }}</h3>
          <ul v-if="result.removed_candidates.length"><li v-for="item in result.removed_candidates" :key="item.id"><RouterLink :to="runPath(fromId, '/candidates/' + item.id)">{{ item.name }}</RouterLink></li></ul>
          <p v-else class="muted">Все кандидаты исходного выпуска присутствуют.</p>
        </article>
      </div>
    </section>

    <section class="panel">
      <h2>События</h2>
      <div v-if="candidateChanges.length" class="table-wrap">
        <table><thead><tr><th>Молекула</th><th>Добавлены записи</th><th>Изменены записи</th><th>Не найдены повторно</th></tr></thead>
          <tbody><tr v-for="row in candidateChanges" :key="row.id"><td>{{ names[row.id] || 'Кандидат #' + row.id.slice(0,8) }}</td><td>{{ row.added }}</td><td>{{ row.changed }}</td><td>{{ row.missing }}</td></tr></tbody>
        </table>
      </div>
      <details open>
        <summary>Добавлены в выдачу · {{ result.added_events.length }}</summary>
        <EventTable v-if="result.added_events.length" :entries="result.added_events" :run-id="toId" :names="names" />
        <p v-else class="muted">Дополнительных записей событий нет.</p>
      </details>
      <details open>
        <summary>Изменившиеся · {{ result.changed_events.length }}</summary>
        <p v-if="!result.changed_events.length" class="muted">Изменений нет.</p>
        <article v-for="item in result.changed_events" :key="item.after.id">
          <h3>{{ names[item.after.candidate_id] || 'Кандидат ' + item.after.candidate_id.slice(0, 8) }}</h3>
          <div class="monitor-pair">
            <div>
              <strong>Было</strong>
              <p>{{ eventLabel(item.before) }}</p>
              <p>{{ item.before.summary || 'Описание отсутствует.' }}</p>
              <EvidenceList :entries="item.before.evidence" />
            </div>
            <div>
              <strong>Стало</strong>
              <p>{{ eventLabel(item.after) }}</p>
              <p>{{ item.after.summary || 'Описание отсутствует.' }}</p>
              <EvidenceList :entries="item.after.evidence" />
            </div>
          </div>
        </article>
      </details>
      <details open>
        <summary>Отсутствуют в новом выпуске · {{ result.removed_events.length }}</summary>
        <EventTable v-if="result.removed_events.length" :entries="result.removed_events" :run-id="fromId" :names="names" />
        <p v-else class="muted">Все события исходного выпуска присутствуют.</p>
      </details>
    </section>

    <section class="panel">
      <h2>Изменения покрытия источников</h2>
      <p v-if="!coverageRows.length" class="muted">Сервер не указал изменений покрытия.</p>
      <div v-else class="table-wrap">
        <table>
          <thead><tr><th>Источник</th><th>Было</th><th>Стало</th></tr></thead>
          <tbody><tr v-for="(item, index) in coverageRows" :key="index">
            <td>{{ item.label }}</td>
            <td>{{ coverageText(item.before) }}</td>
            <td>{{ coverageText(item.after) }}</td>
          </tr></tbody>
        </table>
      </div>
    </section>
  </template>
</template>

<style scoped>
.summary-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,10rem),1fr)); gap:.8rem; margin:1rem 0; }
.summary-grid > div { border:1px solid var(--line); padding:.75rem; border-radius:8px; display:grid; gap:.3rem; }
.summary-grid strong { font-size:1.6rem; }
.summary-grid span { color:var(--muted); font-size:.85rem; }
.monitor-pair { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:1rem; }
.monitor-pair > * { border-left:2px solid var(--line); padding-left:1rem; }
@media (max-width:650px) { .monitor-pair { grid-template-columns:minmax(0,1fr); } }
</style>
