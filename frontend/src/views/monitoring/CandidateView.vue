<script setup lang="ts">
import { ownsRun, demoMode } from '../../api/client'
import AnalysisImportPanel from '../analysis/AnalysisImportPanel.vue'
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, type Page } from '../../api/client'
import RestrictionBadge from '../../components/RestrictionBadge.vue'
import ValuePreview from '../analysis/ValuePreview.vue'
import {
  codeLabel, countryLabel, displayDate, displayLabel, displayTimestamp, formatError, listAll, patentLegalStatuses,
  phaseLabel, productTypes, recordPath, runPath, safeUrl,
  type CandidateDetail, type Cohort, type EvidenceDetail, type Patent, type RadarEvent,
  type RunDetail, type Study, type StudyResult,
} from '../../api/monitoring'
import EvidenceList from './EvidenceList.vue'
import EventTable from './EventTable.vue'
import StudyDetails from './StudyDetails.vue'

const route = useRoute()
const router = useRouter()
const runId = computed(() => String(route.params.runId))
const candidateId = computed(() => String(route.params.candidateId))
const tabs = { overview: 'Общая информация', studies: 'Исследования и результаты', events: 'События', patents: 'Патенты', sources: 'Источники' }
const tab = ref<keyof typeof tabs>('overview')
const candidate = ref<CandidateDetail>()
const run = ref<RunDetail>()
const loading = ref(true)
const error = ref('')
const tabError = ref('')
const tabLoading = ref(false)
const detailError = ref('')
const studyError = ref('')
const dossierError = ref('')
const creating = ref(false)
const studyId = ref('')
const study = ref<Study>()
const cohorts = ref<Cohort[]>([])
const results = ref<Page<StudyResult>>()
const resultsOffset = ref(0)
const resultsLoading = ref(false)
const evidenceId = ref('')
const evidence = ref<EvidenceDetail>()
const evidenceLoading = ref(false)
const evidencePanel = ref<HTMLElement>()
const studies = ref<Page<Study>>()
const events = ref<Page<RadarEvent>>()
const patents = ref<Page<Patent>>()
const offset = ref(0)
const limit = 20
const retry = ref(0)
const tabTotal = computed(() => (tab.value === 'studies' ? studies.value : tab.value === 'events' ? events.value : patents.value)?.total ?? 0)
const names = computed(() => candidate.value ? { [candidate.value.id]: candidate.value.name } : {})
const aliasGroups = computed(() => {
  const aliases = candidate.value?.aliases ?? []
  return {
    names: [...new Set(aliases.filter((item) => item.kind !== 'code').map((item) => item.alias))],
    codes: [...new Set(aliases.filter((item) => item.kind === 'code').map((item) => item.alias))],
  }
})
const reference = computed(() => {
  const item = candidate.value
  if (!item) return undefined
  const filled = (values?: string[] | null) => values?.map((value) => value.trim()).filter(Boolean) ?? []
  const technology = item.technology && Object.keys(item.technology).length ? item.technology : undefined
  const fields = {
    productType: item.product_type && item.product_type !== 'unknown' ? displayLabel(productTypes, item.product_type) : '',
    targets: filled(item.targets).join(', '),
    mechanism: item.mechanism_of_action?.trim() ?? '',
    developers: filled(item.developers).join(', '),
  }
  return { ...fields, technology, filled: !!technology || Object.values(fields).some(Boolean) }
})

watch([runId, candidateId, retry], async ([runKey, key], _prior, clean) => {
  const controller = new AbortController()
  const signal = controller.signal
  clean(() => controller.abort())
  candidate.value = undefined
  run.value = undefined
  tab.value = 'overview'
  offset.value = 0
  studyId.value = ''
  evidenceId.value = ''
  dossierError.value = ''
  loading.value = true
  error.value = ''
  try {
    candidate.value = await api<CandidateDetail>('/candidates/' + encodeURIComponent(key), { query: { run_id: runKey }, signal })
    void api<RunDetail>(runPath(runKey), { signal })
      .then((value) => { if (!signal.aborted) run.value = value })
      .catch((cause: unknown) => { if (!signal.aborted) dossierError.value = formatError(cause) })
  } catch (cause) {
    if (!signal.aborted) error.value = formatError(cause)
  } finally {
    if (!signal.aborted) loading.value = false
  }
}, { immediate: true })

watch([runId, candidateId, tab, offset], async ([runKey, key, section, start], _prior, clean) => {
  if (section === 'overview' || section === 'sources') return
  const controller = new AbortController()
  const signal = controller.signal
  clean(() => controller.abort())
  const query = { run_id: runKey, candidate_id: key, limit, offset: start }
  tabLoading.value = true
  tabError.value = ''
  try {
    if (section === 'studies') {
      studies.value = await api<Page<Study>>('/studies', { query, signal })
      if (!signal.aborted && !studies.value.items.some((entry) => entry.id === studyId.value)) {
        studyId.value = studies.value.items[0]?.id ?? ''
      }
    } else if (section === 'events') events.value = await api<Page<RadarEvent>>('/events', { query, signal })
    else patents.value = await api<Page<Patent>>('/patents', { query, signal })
  } catch (cause) {
    if (!signal.aborted) tabError.value = formatError(cause)
  } finally {
    if (!signal.aborted) tabLoading.value = false
  }
})

watch([runId, studyId], async ([runKey, key], _prior, clean) => {
  study.value = undefined
  cohorts.value = []
  studyError.value = ''
  resultsOffset.value = 0
  if (!key) return
  const controller = new AbortController()
  const signal = controller.signal
  clean(() => controller.abort())
  try {
    const [data, groups] = await Promise.all([
      api<Study>('/studies/' + encodeURIComponent(key), { query: { run_id: runKey }, signal }),
      listAll<Cohort>('/cohorts', { run_id: runKey, study_id: key }, signal),
    ])
    if (!signal.aborted) { study.value = data; cohorts.value = groups }
  } catch (cause) {
    if (!signal.aborted) studyError.value = formatError(cause)
  }
})

watch([runId, studyId, resultsOffset], async ([runKey, key, start], _prior, clean) => {
  if (!key) return
  const controller = new AbortController()
  const signal = controller.signal
  clean(() => controller.abort())
  results.value = undefined
  resultsLoading.value = true
  try {
    results.value = await api<Page<StudyResult>>('/study-results', {
      query: { run_id: runKey, study_id: key, limit, offset: start }, signal,
    })
  } catch (cause) {
    if (!signal.aborted) studyError.value = formatError(cause)
  } finally {
    if (!signal.aborted) resultsLoading.value = false
  }
})

watch(evidenceId, async (id, _old, clean) => {
  evidence.value = undefined
  detailError.value = ''
  if (!id) return
  const controller = new AbortController()
  const signal = controller.signal
  clean(() => controller.abort())
  evidenceLoading.value = true
  try {
    evidence.value = await api<EvidenceDetail>(recordPath(id), { signal })
  } catch (cause) {
    if (!signal.aborted) detailError.value = formatError(cause)
  } finally {
    if (!signal.aborted) evidenceLoading.value = false
  }
})
async function inspect(id: string) {
  evidenceId.value = id
  await nextTick()
  evidencePanel.value?.scrollIntoView({ block: 'start' })
  evidencePanel.value?.focus({ preventScroll: true })
}
function select(section: keyof typeof tabs) {
  if (tab.value === section) return
  studyId.value = ''
  evidenceId.value = ''
  offset.value = 0
  tab.value = section
}
async function createDossier() {
  if (!run.value || !candidate.value || !ownsRun(run.value.owner_id)) return
  creating.value = true
  dossierError.value = ''
  try {
    const dossier = await api<{ id: string }>('/dossiers', { method: 'POST', body: {
      run_id: runId.value, candidate_id: candidateId.value, disease_id: run.value.disease_id,
    } })
    await router.push('/dossiers/' + encodeURIComponent(dossier.id))
  } catch (cause) {
    dossierError.value = formatError(cause)
  } finally {
    creating.value = false
  }
}
</script>

<template>
  <header class="page-head">
    <div>
      <RouterLink :to="runPath(runId, '/results')">К выпуску</RouterLink>
      <h1>{{ candidate?.name || 'Карточка молекулы' }}</h1>
      <p v-if="run" class="muted">Данные выпуска на {{ displayDate(run.as_of) }}</p>
    </div>
    <button v-if="candidate && run && ownsRun(run.owner_id)" class="primary" type="button" :disabled="creating || !run" @click="createDossier">{{ creating ? 'Создаём…' : 'Создать досье' }}</button>
  </header>
  <p v-if="loading" class="notice" aria-live="polite">Загружаем карточку…</p>
  <AnalysisImportPanel v-if="candidate && run && !demoMode && ownsRun(run.owner_id)" :run-id="run.id" :candidate-id="candidate.id" />
  <p v-if="error" class="notice" role="alert">{{ error }} <button type="button" @click="retry++">Повторить</button></p>
  <p v-if="dossierError" class="notice" role="alert">Досье: {{ dossierError }}</p>
  <section v-if="candidate" class="panel">
    <nav class="toolbar" aria-label="Разделы карточки">
      <button v-for="(title, section) in tabs" :key="section" type="button" :class="{ primary: tab === section }" :aria-pressed="tab === section" @click="select(section)">{{ title }}</button>
    </nav>
    <div v-if="tab === 'overview'">
      <h2>Общая информация</h2>
      <dl class="monitor-facts">
        <div><dt>Названия</dt><dd>{{ aliasGroups.names.join(', ') || 'нет данных' }}</dd></div>
        <div><dt>Коды разработчика</dt><dd>{{ aliasGroups.codes.join(', ') || 'нет данных' }}</dd></div>
        <div><dt>Фазы исследований</dt><dd>{{ candidate.phases.map((phase) => phaseLabel(phase)).join(', ') || 'нет данных' }}</dd></div>
        <div><dt>Событий в выпуске</dt><dd>{{ candidate.event_count }}</dd></div>
      </dl>
      <section class="monitor-reference" aria-labelledby="reference-title">
        <h3 id="reference-title">Справочные сведения</h3>
        <p class="muted">По справочнику команды, требует проверки.</p>
        <dl v-if="reference?.filled" class="monitor-facts">
          <div><dt>Тип продукта</dt><dd :class="{ muted: !reference.productType }">{{ reference.productType || 'нет данных' }}</dd></div>
          <div><dt>Мишени</dt><dd :class="{ muted: !reference.targets }">{{ reference.targets || 'нет данных' }}</dd></div>
          <div><dt>Механизм действия</dt><dd :class="{ muted: !reference.mechanism }">{{ reference.mechanism || 'нет данных' }}</dd></div>
          <div><dt>Разработчики</dt><dd :class="{ muted: !reference.developers }">{{ reference.developers || 'нет данных' }}</dd></div>
          <div class="monitor-reference-wide"><dt>Технология</dt><dd><ValuePreview v-if="reference.technology" :value="reference.technology" /><span v-else class="muted">нет данных</span></dd></div>
        </dl>
        <p v-else class="muted">Для этой молекулы справочные сведения не заполнены.</p>
      </section>
      <h3>Формы препарата</h3>
      <p v-if="!candidate.products?.length" class="muted">В выпуске нет сведений о формах препарата.</p>
      <div v-else class="table-wrap">
        <table>
          <thead><tr><th>Название</th><th>Форма</th><th>Высвобождение</th><th>Путь введения</th><th>Алиасы</th><th>Подтверждение</th></tr></thead>
          <tbody><tr v-for="product in candidate.products" :key="product.key">
            <td>{{ product.name }}</td><td>{{ product.dosage_form || '—' }}</td><td>{{ product.release_type || '—' }}</td>
            <td>{{ product.route || '—' }}</td><td>{{ product.aliases?.join(', ') || '—' }}</td>
            <td>
              {{ product.verified ? 'Подтверждено' : 'Не подтверждено' }}
              <button v-if="product.source_record_id" type="button" @click="inspect(product.source_record_id)">Источник</button>
              <a v-else-if="safeUrl(product.source_url)" :href="safeUrl(product.source_url)" target="_blank" rel="noopener noreferrer">Источник</a>
            </td>
          </tr></tbody>
        </table>
      </div>
      <h3>Классификационные коды</h3>
      <p v-if="!candidate.classification_codes?.length" class="muted">Коды отсутствуют.</p>
      <ul v-else>
        <li v-for="(item, index) in candidate.classification_codes" :key="index">
          <strong>{{ item.system }} {{ item.code }}</strong>
          <template v-if="item.jurisdiction"> · {{ countryLabel(item.jurisdiction) }}</template>
          <template v-if="item.product_key"> · {{ candidate.products?.find((product) => product.key === item.product_key)?.name || item.product_key }}</template>
          · {{ item.verified ? 'Подтверждено' : 'Не подтверждено' }}
          <button v-if="item.source_record_id" type="button" @click="inspect(item.source_record_id)">Источник</button>
          <a v-else-if="safeUrl(item.source_url)" :href="safeUrl(item.source_url)" target="_blank" rel="noopener noreferrer">Источник</a>
        </li>
      </ul>
    </div>
    <template v-else-if="tab === 'sources'">
      <h2>Источники</h2>
      <EvidenceList :entries="candidate.evidence" inspectable @inspect="inspect" />
    </template>
    <template v-else>
      <p v-if="tabLoading" class="notice" aria-live="polite">Загружаем записи…</p>
      <p v-else-if="tabError" class="notice" role="alert">{{ tabError }}</p>
      <p v-else-if="!tabTotal" class="muted">В этом выпуске записей для раздела нет.</p>
      <template v-else-if="tab === 'studies' && studies">
        <h2>Клинические исследования</h2>
        <label>Исследование
          <select v-model="studyId">
            <option v-for="entry in studies.items" :key="entry.id" :value="entry.id">{{ entry.identifiers.map((item) => item.external_id).join(', ') || entry.protocol_number || entry.id }} · {{ entry.phase ? 'Фаза ' + phaseLabel(entry.phase) : 'Фаза неизвестна' }}</option>
          </select>
        </label>
        <p v-if="studyError" class="notice" role="alert">{{ studyError }}</p>
        <StudyDetails v-if="study" :study="study" :cohorts="cohorts" :results="results?.items || []" :result-total="results?.total || 0" :result-offset="resultsOffset" :page-size="limit" :loading="resultsLoading" @inspect="inspect" @results-page="resultsOffset = $event" />
        <p v-else-if="studyId && !studyError" class="muted" aria-live="polite">Загружаем исследование…</p>
      </template>
      <EventTable v-else-if="tab === 'events' && events" :entries="events.items" :run-id="runId" :names="names" inspectable @inspect="inspect" />
      <div v-else-if="tab === 'patents' && patents" class="table-wrap">
        <table>
          <thead><tr><th>Номер</th><th>Семейство</th><th>Территория</th><th>Правообладатель</th><th>Статус</th><th>Истечение</th><th>Источник</th></tr></thead>
          <tbody><tr v-for="patent in patents.items" :key="patent.id">
            <td>{{ patent.number }}</td><td>{{ patent.family || '—' }}</td><td>{{ countryLabel(patent.territory) }}</td><td>{{ patent.holder || '—' }}</td>
            <td>{{ codeLabel(patentLegalStatuses, patent.status) }}</td><td>{{ displayDate(patent.expires_on) }}</td>
            <td><button v-if="patent.source_record_id" type="button" @click="inspect(patent.source_record_id)">Открыть</button><span v-else>—</span></td>
          </tr></tbody>
        </table>
      </div>
      <nav v-if="tabTotal > limit && !tabError" class="toolbar" aria-label="Страницы раздела">
        <button type="button" :disabled="tabLoading || !offset" @click="offset = Math.max(0, offset - limit)">Назад</button>
        <span>{{ offset + 1 }}–{{ Math.min(offset + limit, tabTotal) }} из {{ tabTotal }}</span>
        <button type="button" :disabled="tabLoading || offset + limit >= tabTotal" @click="offset += limit">Дальше</button>
      </nav>
    </template>
  </section>

  <section v-if="evidenceId" ref="evidencePanel" class="panel" tabindex="-1">
    <div class="toolbar"><h2>Исходная запись</h2><button type="button" @click="evidenceId = ''">Закрыть</button></div>
    <p v-if="evidenceLoading" class="notice" aria-live="polite">Загружаем доказательство…</p>
    <p v-if="detailError" class="notice" role="alert">{{ detailError }}</p>
    <template v-if="evidence">
      <h3>{{ evidence.title || evidence.external_id }}</h3>
      <p>Опубликовано {{ displayTimestamp(evidence.published_at) }} · Загружено {{ displayTimestamp(evidence.fetched_at) }}</p>
      <a v-if="safeUrl(evidence.url)" :href="safeUrl(evidence.url)" target="_blank" rel="noopener noreferrer">Открыть оригинал ↗</a>
      <RestrictionBadge :value="evidence" compact />
      <pre class="monitor-content">{{ evidence.content }}</pre>
    </template>
  </section>
</template>

<style scoped>
.monitor-facts { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%, 12rem), 1fr)); gap:1rem; }
.monitor-facts dt { color:var(--muted); }
.monitor-facts dd { margin:.25rem 0 0; }
.monitor-reference { margin:1.1rem 0; padding:.9rem 1rem; border:1px solid var(--line); border-radius:8px; background:var(--background); }
.monitor-reference h3 { margin:0 0 .2rem; }
.monitor-reference > p { margin:0 0 .75rem; font-size:.86rem; }
.monitor-reference > p:last-child { margin-bottom:0; }
.monitor-reference-wide { grid-column:1 / -1; }
.monitor-content { max-height:25rem; overflow:auto; white-space:pre-wrap; overflow-wrap:anywhere; }
</style>
