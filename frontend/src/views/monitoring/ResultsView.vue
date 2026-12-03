<script setup lang="ts">
import RussianDateInput from '../../components/RussianDateInput.vue'
import { computed, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { api, download, type Page } from '../../api/client'
import { runQuality } from '../../api/extensions'
import {
  actions, claimStatuses as evidenceStatus, countries, datePrecision, displayDate, displayLabel, eventKinds, formatError,
  listSources, patentStatuses, phaseLabel, phases, productTypes, runPath, signals, snapshotKinds,
  type CandidateSummary, type Query, type RadarEvent, type RunDetail,
  type Snapshot, type SourceOption, type SourceRun,
} from '../../api/monitoring'
import EventTable from './EventTable.vue'
import LimitationGroups from './LimitationGroups.vue'
import QualityPanel from './QualityPanel.vue'
import SourceRuns from './SourceRuns.vue'
import { researchOutcome } from '../../api/researchOutcome'

const route = useRoute()
const runId = computed(() => String(route.params.runId))
const tab = ref<'candidates' | 'events'>('candidates')
const candidates = ref<Page<CandidateSummary>>()
const events = ref<Page<RadarEvent>>()
const offset = ref(0)
const limit = 20
const filters = ref<Query>({})
const candidateFilters = reactive({ q: '', product_type: '', phase: [] as string[], study_status: '', has_results: '', age_min: '', age_max: '', verification_status: '', action: '', patent_status: '' })
const eventFilters = reactive({ country: '', source_id: '', kind: '', phase: [] as string[], study_status: '', date_from: '', date_to: '', signal: '', date_precision: '' })
const loading = ref(true)
const error = ref('')
const validation = ref('')
const exportFeedback = ref('')
const exporting = ref(false)
const metadataError = ref('')
const snapshot = ref<Snapshot>()
const run = ref<RunDetail>()
const outcome = computed(() => researchOutcome(run.value))
const sourceRuns = ref<SourceRun[]>([])
const sources = ref<SourceOption[]>([])
const candidateNames = ref<Record<string, string>>({})
const sourceNames = computed(() => Object.fromEntries(sources.value.map((source) => [source.id, source.name])))
const quality = computed(() => runQuality(run.value?.statistics))
const total = computed(() => (tab.value === 'candidates' ? candidates.value : events.value)?.total ?? 0)

watch(runId, async (id, _prior, clean) => {
  const controller = new AbortController()
  const signal = controller.signal
  clean(() => controller.abort())
  snapshot.value = undefined
  run.value = undefined
  candidateNames.value = {}
  sourceRuns.value = []
  metadataError.value = ''
  offset.value = 0
  await Promise.all([
    api<RunDetail>(runPath(id), { signal }).then(async (value) => {
      if (signal.aborted) return
      run.value = value
      if (value.snapshot_id) snapshot.value = await api<Snapshot>('/snapshots/' + encodeURIComponent(value.snapshot_id), { signal })
    }).catch((cause: unknown) => { if (!signal.aborted) metadataError.value = formatError(cause) }),
    api<SourceRun[]>(runPath(id, '/sources'), { signal }).then((value) => { sourceRuns.value = value })
      .catch((cause: unknown) => { if (!signal.aborted) metadataError.value = formatError(cause) }),
    listSources().then((value) => { if (!signal.aborted) sources.value = value }).catch(() => {}),
  ])
}, { immediate: true })

watch([runId, tab, offset, filters], async ([id, section, start, params], _prior, clean) => {
  const controller = new AbortController()
  const signal = controller.signal
  clean(() => controller.abort())
  loading.value = true
  error.value = ''
  const query = { ...params, run_id: id, offset: start, limit }
  try {
    if (section === 'candidates') {
      const page = await api<Page<CandidateSummary>>('/candidates', { query, signal })
      if (signal.aborted) return
      candidates.value = page
      for (const candidate of page.items) candidateNames.value[candidate.id] = candidate.name
    } else {
      const page = await api<Page<RadarEvent>>('/events', { query, signal })
      if (signal.aborted) return
      events.value = page
      const ids = new Set(page.items.map((event) => event.candidate_id).filter((key) => !candidateNames.value[key]))
      void Promise.allSettled([...ids].map(async (key) => {
        const candidate = await api<CandidateSummary>('/candidates/' + encodeURIComponent(key), { query: { run_id: id }, signal })
        if (!signal.aborted) candidateNames.value[key] = candidate.name
      }))
    }
  } catch (cause) {
    if (!signal.aborted) error.value = formatError(cause)
  } finally {
    if (!signal.aborted) loading.value = false
  }
}, { immediate: true })

function changeTab(section: 'candidates' | 'events') {
  if (tab.value === section) return
  tab.value = section
  apply()
}
function apply() {
  validation.value = ''
  if (tab.value === 'candidates') {
    if (candidateFilters.age_min !== '' && candidateFilters.age_max !== '' && Number(candidateFilters.age_min) > Number(candidateFilters.age_max)) {
      validation.value = 'Минимальный возраст не может превышать максимальный.'
      return
    }
    filters.value = {
      ...candidateFilters,
      phase: [...candidateFilters.phase],
      q: candidateFilters.q.trim(),
      study_status: candidateFilters.study_status.trim(),
    }
  } else {
    if (eventFilters.date_from && eventFilters.date_to && eventFilters.date_from > eventFilters.date_to) {
      validation.value = 'Начальная дата позже конечной.'
      return
    }
    filters.value = { ...eventFilters, phase: [...eventFilters.phase], study_status: eventFilters.study_status.trim() }
  }
  offset.value = 0
}
function clear() {
  const entries = tab.value === 'candidates' ? candidateFilters : eventFilters
  for (const key of Object.keys(entries)) {
    if (key === 'phase') entries.phase = []
    else Reflect.set(entries, key, '')
  }
  apply()
}
async function exportRun(format: 'xlsx') {
  exportFeedback.value = ''
  exporting.value = true
  try {
    await download('run', runId.value, format)
  } catch (cause) {
    exportFeedback.value = formatError(cause)
  } finally {
    exporting.value = false
  }
}
</script>

<template>
  <header class="page-head">
    <div>
      <RouterLink :to="runPath(runId)">К состоянию запуска</RouterLink>
      <h1>Выпуск радара #{{ runId.slice(0,8) }}</h1>
      <p v-if="run" class="muted">{{ displayDate(run.period_start) }} — {{ displayDate(run.period_end) }} · Срез на {{ displayDate(run.as_of) }}<template v-if="snapshot"> · {{ snapshotKinds[snapshot.kind] }}</template></p>
    </div>
    <div class="toolbar">
      <button type="button" :disabled="exporting" @click="exportRun('xlsx')">Экспорт XLSX</button>
    </div>
  </header>
  <section v-if="run" class="panel">
    <h2>{{ outcome?.empty ? 'Результаты поиска' : 'Аналитические результаты' }}</h2>
    <p>Кандидатов для углублённого анализа: {{ run.statistics.agent_candidates_total ?? '—' }}. Этапы завершены: {{ run.statistics.agent_candidates_done ?? '—' }}.</p>
    <p v-if="typeof run.statistics.agent_candidates_analyzed === 'number'">Кандидатов с проверяемыми выводами ИИ: {{ run.statistics.agent_candidates_analyzed }}. Заключения по РФ: {{ run.statistics.agent_candidates_analyzed_russia ?? '—' }}. Экономические наблюдения: {{ run.statistics.market_candidates_with_observations ?? '—' }}.</p>
    <p v-if="run.status === 'partial'" class="muted">Завершение этапов не означает полноту доказательств.</p>
    <RouterLink v-if="!outcome?.empty" class="primary" :to="{path:'/dossiers',query:{run_id:runId}}">Досье и рекомендации выпуска</RouterLink>
  </section>
  <QualityPanel v-if="quality" :quality="quality" />
  <p v-if="exportFeedback" class="notice" role="alert">{{ exportFeedback }}</p>
  <p v-if="metadataError" class="notice" role="alert">Сведения о выпуске: {{ metadataError }}</p>
  <div v-if="outcome" class="notice"><strong>{{ outcome.label }}</strong><p>{{ outcome.description }}</p><ul v-if="outcome.reasons.length"><li v-for="reason in outcome.reasons" :key="reason">{{ reason }}</li></ul></div>
  <details v-if="snapshot?.limitations?.length || sourceRuns.length" class="panel">
    <summary>Покрытие и ограничения среза<template v-if="snapshot?.limitations?.length"> <span class="badge">{{ snapshot.limitations.length }}</span></template></summary>
    <LimitationGroups v-if="snapshot?.limitations?.length" :items="snapshot.limitations" />
    <SourceRuns :sources="sourceRuns" :names="sourceNames" />
  </details>

  <section class="panel">
    <nav class="toolbar" aria-label="Разделы выпуска">
      <button :class="{ primary: tab === 'candidates' }" :aria-pressed="tab === 'candidates'" type="button" @click="changeTab('candidates')">Кандидаты</button>
      <button :class="{ primary: tab === 'events' }" :aria-pressed="tab === 'events'" type="button" @click="changeTab('events')">Клинические и регуляторные события</button>
    </nav>
    <form @submit.prevent="apply">
      <div v-if="tab === 'candidates'" class="fields">
        <label>Название или алиас<input v-model="candidateFilters.q" type="search"></label>
        <label>Тип агента<select v-model="candidateFilters.product_type"><option value="">Все</option><option v-for="(item, key) in productTypes" :key="key" :value="key">{{ item }}</option></select></label>
        <label>Фазы исследования<select v-model="candidateFilters.phase" multiple size="3"><option v-for="(item, key) in phases" :key="key" :value="key">{{ item }}</option></select></label>
        <label>Статус исследования<input v-model="candidateFilters.study_status" type="text" placeholder="Код статуса"></label>
        <label>Опубликованные результаты<select v-model="candidateFilters.has_results"><option value="">Все</option><option value="true">Есть</option><option value="false">Нет</option></select></label>
        <label>Возраст от, лет<input v-model="candidateFilters.age_min" inputmode="decimal" type="number" min="0" step="any"></label>
        <label>Возраст до, лет<input v-model="candidateFilters.age_max" inputmode="decimal" type="number" min="0" step="any"></label>
        <label>Экспертная проверка<select v-model="candidateFilters.verification_status"><option value="">Все</option><option v-for="(item, key) in evidenceStatus" :key="key" :value="key">{{ item }}</option></select></label>
        <label>Рекомендация<select v-model="candidateFilters.action"><option value="">Все</option><option v-for="(item, key) in actions" :key="key" :value="key">{{ item }}</option></select></label>
        <label>Патентный статус<select v-model="candidateFilters.patent_status"><option value="">Все</option><option v-for="(item, key) in patentStatuses" :key="key" :value="key">{{ item }}</option></select></label>
      </div>
      <div v-else class="fields">
        <label>Страна<select v-model="eventFilters.country"><option value="">Все</option><option v-for="(item, key) in countries" :key="key" :value="key">{{ item }}</option></select></label>
        <label>Источник<select v-model="eventFilters.source_id"><option value="">Все</option><option v-for="item in sources" :key="item.id" :value="item.id">{{ item.name }}</option></select></label>
        <label>Тип события<select v-model="eventFilters.kind"><option value="">Все</option><option v-for="(item, key) in eventKinds" :key="key" :value="key">{{ item }}</option></select></label>
        <label>Фазы исследования<select v-model="eventFilters.phase" multiple size="3"><option v-for="(item, key) in phases" :key="key" :value="key">{{ item }}</option></select></label>
        <label>Статус исследования<input v-model="eventFilters.study_status" type="text" placeholder="Код статуса"></label>
        <label>Дата от<RussianDateInput v-model="eventFilters.date_from" /></label>
        <label>Дата до<RussianDateInput v-model="eventFilters.date_to" /></label>
        <label>Сигнал<select v-model="eventFilters.signal"><option value="">Все</option><option v-for="(item, key) in signals" :key="key" :value="key">{{ item }}</option></select></label>
        <label>Точность даты<select v-model="eventFilters.date_precision"><option value="">Любая</option><option v-for="(item, key) in datePrecision" :key="key" :value="key">{{ item }}</option></select></label>
      </div>
      <div class="toolbar">
        <button class="primary" type="submit">Применить фильтры</button>
        <button type="button" @click="clear">Сбросить</button>
      </div>
      <p v-if="validation" class="notice" role="alert">{{ validation }}</p>
    </form>

    <p v-if="loading" class="notice" aria-live="polite">Загружаем записи…</p>
    <p v-else-if="error" class="notice" role="alert">{{ error }} <button type="button" @click="apply">Повторить</button></p>
    <p v-else-if="!total" class="muted">{{ Object.values(filters).some((value) => Array.isArray(value) ? value.length : value !== '' && value != null) ? 'По выбранным условиям записей нет.' : tab === 'events' ? 'Событий нет.' : 'Кандидатов в выпуске нет.' }}</p>
    <div v-else-if="tab === 'candidates' && candidates" class="table-wrap">
      <table>
        <thead><tr><th>Молекула</th><th>Названия и коды</th><th>Тип агента</th><th>Фазы</th><th>События</th><th>Последнее событие</th></tr></thead>
        <tbody>
          <tr v-for="candidate in candidates.items" :key="candidate.id">
            <td><RouterLink :to="runPath(runId, '/candidates/' + candidate.id)">{{ candidate.name }}</RouterLink></td>
            <td>{{ [...new Set(candidate.aliases.map((alias) => alias.alias))].join(', ') || '—' }}</td>
            <td>{{ displayLabel(productTypes, candidate.product_type) }}</td>
            <td>{{ candidate.phases.map((phase) => phaseLabel(phase)).join(', ') || '—' }}</td>
            <td>{{ candidate.event_count }}</td>
            <td>{{ displayDate(candidate.latest_event_date) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <EventTable v-else-if="tab === 'events' && events" :entries="events.items" :run-id="runId" :names="candidateNames" />
    <nav v-if="total > 0 && !error" class="toolbar" aria-label="Страницы выпуска">
      <button type="button" :disabled="loading || offset === 0" @click="offset = Math.max(0, offset - limit)">Назад</button>
      <span aria-live="polite">{{ offset + 1 }}–{{ Math.min(offset + limit, total) }} из {{ total }}</span>
      <button type="button" :disabled="loading || offset + limit >= total" @click="offset += limit">Дальше</button>
    </nav>
  </section>
</template>
