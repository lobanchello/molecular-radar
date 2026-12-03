<script setup lang="ts">
import { canResearch, demoMode, ownsRun } from '../../api/client'
import SharePanel from '../account/SharePanel.vue'
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, ApiError } from '../../api/client'
import {
  displayDate, displayLabel, displayTimestamp, formatError, listSources, ready, runPath, runStatuses, snapshotKinds,
  type RunDetail, type Snapshot, type SourceRun,
} from '../../api/monitoring'
import SourceRuns from './SourceRuns.vue'
import { researchOutcome } from '../../api/researchOutcome'

const route = useRoute()
const router = useRouter()
const runId = computed(() => String(route.params.runId))
const run = ref<RunDetail>()
const outcome = computed(() => researchOutcome(run.value))
const sources = ref<SourceRun[]>([])
const snapshot = ref<Snapshot>()
const sourceNames = ref<Record<string, string>>({})
const loading = ref(true)
const error = ref('')
const sourceError = ref('')
const retry = ref(0)
const updating = computed(() => run.value?.status === 'pending' || run.value?.status === 'running')
const controlBusy = ref(false)
const controlError = ref('')
const controlState = computed(() => run.value?.statistics.control)
const paused = computed(() => controlState.value === 'paused' || controlState.value === 'pause_requested')
const terminal = computed(() => !!run.value && !updating.value)
const canControl = computed(() => !!run.value && !demoMode && ownsRun(run.value.owner_id))
async function control(action: 'pause'|'resume'|'stop'|'archive'|'restore') {
  if (!run.value || !canControl.value || controlBusy.value) return
  if (action === 'stop' && !window.confirm('Остановить исследование после текущего шага и сохранить доступные результаты?')) return
  controlBusy.value = true; controlError.value = ''
  try {
    await api<RunDetail>(runPath(runId.value, '/control'), {method:'POST', body:{action}})
    retry.value++
  } catch (e) { controlError.value = formatError(e) }
  finally { controlBusy.value = false }
}
async function repeat(replay: boolean) {
  if (!canControl.value || controlBusy.value) return
  controlBusy.value = true; controlError.value = ''
  try {
    const next = await api<{id:string}>(runPath(runId.value, '/repeat'), {method:'POST', body:{replay}})
    await router.push(runPath(next.id))
  } catch (e) { controlError.value = formatError(e) }
  finally { controlBusy.value = false }
}
async function removeRun() {
  if (!canControl.value || controlBusy.value || !window.confirm('Удалить запуск? Досье и связанные срезы защищены от удаления.')) return
  controlBusy.value = true; controlError.value = ''
  try { await api(runPath(runId.value), {method:'DELETE'}); await router.push('/runs') }
  catch(e) { controlError.value = e instanceof ApiError && ['RUN_HAS_DOSSIERS','RUN_HAS_REPLAYS'].includes(e.code) ? 'У запуска есть связанные досье или повторные срезы. Вместо удаления используйте архив.' : formatError(e) }
  finally {controlBusy.value = false}
}
const diseaseName = computed(() => {
  const dictionary = run.value?.parameters.disease_dictionary
  if (dictionary && typeof dictionary === 'object' && 'name' in dictionary && typeof dictionary.name === 'string') return dictionary.name
  return run.value ? "Название не указано" : undefined
})
const stageNames: Record<string, string> = { running:'Подготовка этапа', queued_stage:'Следующий этап в очереди', retry_wait:'Ожидание квоты или повторной попытки', paused:'На паузе', cancelled:'Отменён', researching:'Исследователь: поиск доказательств', collecting: 'Сбор источников', normalizing: 'Нормализация данных', enriching: 'Обогащение сведений', analyzing: 'Анализ ИИ', finalizing: 'Формирование выпуска', finished: 'Обработка завершена' }
const coverage = computed(() => ({ full: sources.value.filter(s=>s.status==='completed').length, partial: sources.value.filter(s=>s.status==='partial').length, unavailable: sources.value.filter(s=>s.status==='unavailable'||s.status==='failed').length }))
const elapsed = computed(() => {
  const current = run.value
  if (!current?.started_at) return '—'
  const seconds = Math.max(0, Math.floor(((current.finished_at ? Date.parse(current.finished_at) : Date.now()) - Date.parse(current.started_at)) / 1000))
  return Number.isFinite(seconds) ? `${Math.floor(seconds / 60)} мин ${seconds % 60} с` : '—'
})
const regionalSearch = computed(() => {
  const value = run.value?.statistics.regional_search_progress
  if (!value || typeof value !== 'object' || Array.isArray(value)) return []
  return Object.entries(value).flatMap(([candidate, item]) => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return []
    const regions = Array.isArray(item.regions) ? item.regions.filter((r: unknown): r is string => typeof r === 'string') : []
    const done = typeof item.finished_searches === 'number' ? item.finished_searches : 0
    return [{ candidate, regions, done }]
  })
})
const sectionNames: Record<string, string> = {global_clinical:'Клиника и безопасность',global_regulatory:'Регуляторика',russia_access:'Доступ в РФ',russia_market:'Рынок РФ',global_legal:'Права и технология',russia_legal:'Права в РФ'}
const sectionLabels: Record<string,string> = {grounded:'Есть доказательства',partial:'Частично',invalid_or_insufficient:'Выводы не прошли проверку или сведений недостаточно',no_evidence:'Нет источников',failed:'Ошибка',quota:'Ограничение квоты',not_evaluated:'Не обработано'}
const candidateProgress = computed(() => {
  const value = run.value?.statistics.agent_section_progress
  if (!value || typeof value !== 'object' || Array.isArray(value)) return []
  return Object.entries(value).flatMap(([name, item]) => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return []
    const statuses = item as Record<string, unknown>
    const sections = Object.entries(sectionNames).map(([key,label]) => ({label,status:typeof statuses[key] === 'string' ? statuses[key] as string : ''}))
    return [{name, sections, evaluated:sections.filter(s => s.status && s.status !== 'not_evaluated').length,
      grounded:sections.filter(s => s.status === 'grounded').length}]
  })
})
const records = computed(() => {
  const figure = run.value?.statistics.eligible_record_count ?? run.value?.statistics.raw_record_count ?? run.value?.statistics.records_after
  return typeof figure === 'number' ? figure : '—'
})

const searchStopLabels: Record<string, string> = {
  SEARCH_DAILY_LIMIT: 'достигнут дневной лимит поиска',
  SEARCH_CREDITS_EXHAUSTED: 'исчерпан лимит провайдера',
  PROVIDER_AUTH_FAILED: 'провайдер отклонил авторизацию',
  LIVE_SEARCH_DENIED: 'внешний поиск недоступен для этого запуска',
}
const unreportedUsage = computed(() => {
  const account = run.value?.statistics.pipeline_ai_accounting
  if (!account || typeof account !== 'object' || Array.isArray(account)) return 0
  const value = (account as Record<string, unknown>).unreported_failures
  return typeof value === 'number' ? value : 0
})

watch([runId, retry], ([id], _prior, clean) => {
  const controller = new AbortController()
  const signal = controller.signal
  let timer: ReturnType<typeof setTimeout> | undefined
  let deferred = false
  // Polling stops while the tab is hidden and resumes with an immediate refresh.
  const resume = () => {
    if (document.hidden || !deferred || signal.aborted) return
    deferred = false
    void refresh()
  }
  document.addEventListener('visibilitychange', resume)
  clean(() => { controller.abort(); clearTimeout(timer); document.removeEventListener('visibilitychange', resume) })
  run.value = undefined
  sources.value = []
  sourceNames.value = {}
  snapshot.value = undefined
  error.value = ''
  sourceError.value = ''
  loading.value = true

  void listSources().then((entries) => {
    if (!signal.aborted) sourceNames.value = Object.fromEntries(entries.map((entry) => [entry.id, entry.name]))
  }).catch(() => {})

  async function refresh() {
    let schedule = false
    const [runResponse, sourceResponse] = await Promise.allSettled([
      api<RunDetail>(runPath(id), { signal }),
      api<SourceRun[]>(runPath(id, '/sources'), { signal }),
    ])
    if (signal.aborted) return
    if (runResponse.status === 'fulfilled') {
      run.value = runResponse.value
      error.value = ''
      schedule = updating.value
      const snapshotId = run.value.snapshot_id
      if (snapshotId && snapshot.value?.id !== snapshotId) {
        void api<Snapshot>('/snapshots/' + encodeURIComponent(snapshotId), { signal })
          .then((result) => { if (!signal.aborted) snapshot.value = result })
          .catch(() => {})
      }
    } else {
      error.value = formatError(runResponse.reason)
      schedule = updating.value && !(runResponse.reason instanceof ApiError && runResponse.reason.status === 404)
    }
    if (sourceResponse.status === 'fulfilled') {
      sources.value = sourceResponse.value
      sourceError.value = ''
    } else {
      sourceError.value = formatError(sourceResponse.reason)
    }
    loading.value = false
    if (schedule) timer = setTimeout(poll, 2500)
  }
  function poll() {
    if (document.hidden) deferred = true
    else void refresh()
  }
  void refresh()
}, { immediate: true })
</script>

<template>
  <header class="page-head">
    <div>
      <h1>Состояние запуска</h1>
      <p v-if="diseaseName" class="muted">{{ diseaseName }}</p>
    </div>
    <RouterLink v-if="ready(run?.status)" class="primary" :to="runPath(runId, '/results')">{{ outcome?.empty ? 'Открыть отчёт поиска' : 'Открыть выпуск' }}</RouterLink>
    <RouterLink v-else-if="run?.status === 'failed' && canResearch" class="primary" :to="{ path: '/search', query: { retry: runId } }">Повторить с теми же параметрами</RouterLink>
  </header>
  <p v-if="loading" class="notice" aria-live="polite">Загружаем состояние запуска…</p>
  <SharePanel v-if="run && !demoMode && ownsRun(run.owner_id)" :run-id="run.id" />
  <div v-if="error" class="notice" role="alert">{{ error }} <button type="button" @click="retry++">Обновить</button></div>
  <template v-if="run">
    <section class="panel">
      <div class="toolbar">
        <h2>Ход обработки</h2>
        <span class="badge" :data-status="ready(run.status) ? 'completed' : run.status" role="status">{{ run.stage === 'cancelled' || (ready(run.status) && controlState === 'stop_requested') ? 'Отменён' : paused && updating ? (controlState === 'pause_requested' ? 'Запрошена пауза' : 'Приостановлен') : displayLabel(runStatuses, run.status) }}</span>
      </div>
      <div v-if="canControl" class="toolbar run-controls">
        <button v-if="updating && !paused && controlState !== 'stop_requested'" :disabled="controlBusy" @click="control('pause')">Пауза</button>
        <button v-if="updating && paused" class="primary" :disabled="controlBusy" @click="control('resume')">Продолжить</button>
        <button v-if="updating && controlState !== 'stop_requested'" :disabled="controlBusy" @click="control('stop')">Остановить</button>
        <button v-if="terminal" :disabled="controlBusy" @click="repeat(false)">Повторить поиск</button>
        <button v-if="terminal && ready(run.status)" :disabled="controlBusy" @click="repeat(true)">Воспроизвести срез</button>
        <button v-if="terminal" :disabled="controlBusy" @click="control(run.statistics.archived ? 'restore' : 'archive')">{{ run.statistics.archived ? 'Вернуть из архива' : 'Архивировать' }}</button>
        <button v-if="terminal" :disabled="controlBusy" @click="removeRun">Удалить</button>
      </div>
      <p v-if="controlError" class="notice error" role="alert">{{ controlError }}</p>
      <p v-if="updating && controlState === 'stop_requested'" class="notice">Остановка запрошена; завершается текущий шаг.</p>
      <p v-if="updating && paused" class="notice">Контрольные точки сохранены между этапами. Пауза ограничена общим сроком жизни запуска.</p>
      <div v-if="typeof run.statistics.agent_candidates_total === 'number'" class="agent-progress">
        <strong v-if="Number(run.statistics.agent_candidates_total) > 0">Этапы завершены для кандидатов: {{ run.statistics.agent_candidates_done ?? 0 }} / {{ run.statistics.agent_candidates_total }}</strong>
        <p v-else class="muted">Кандидаты для углублённого анализа не отобраны.</p>
        <progress v-if="Number(run.statistics.agent_candidates_total) > 0" :value="Number(run.statistics.agent_candidates_done ?? 0)" :max="Math.max(1, Number(run.statistics.agent_candidates_total))" />
        <p v-if="typeof run.statistics.agent_candidates_analyzed === 'number'" class="muted">Кандидатов с заключениями и проверяемыми цитатами: {{ run.statistics.agent_candidates_analyzed }}</p>
        <p v-if="Number(run.statistics.agent_candidates_interrupted ?? 0) > 0" class="notice">Досрочно завершена обработка кандидатов: {{ run.statistics.agent_candidates_interrupted }}. Необработанные разделы не считаются подтверждёнными.</p>
        <p v-if="run.statistics.browser_disabled_reason" class="notice">Дополнительный веб-поиск остановлен: {{ searchStopLabels[String(run.statistics.browser_disabled_reason)] || 'ограничение сервиса' }}. Используются сохранённые источники.</p>
        <p v-if="typeof run.statistics.agent_candidates_analyzed_russia === 'number'" class="muted">Заключения по России: {{ run.statistics.agent_candidates_analyzed_russia }}</p>
        <p v-if="typeof run.statistics.market_candidates_with_observations === 'number'" class="muted">Кандидатов с экономическими наблюдениями: {{ run.statistics.market_candidates_with_observations }}</p>
        <div v-for="item in regionalSearch" :key="item.candidate" class="muted">
          {{ item.candidate }}: {{ item.done }} / {{ item.regions.length }} региональных поисковых этапов
          <span v-if="item.regions.length">({{ item.regions.join(', ') }})</span>
        </div>
        <p v-if="typeof run.statistics.russia_disease_observations === 'number'" class="muted">Общие числовые наблюдения по заболеванию в РФ: {{ run.statistics.russia_disease_observations }}</p>
        <div v-for="candidate in candidateProgress" :key="candidate.name" style="margin-block: 0.6rem">
          <strong>{{ candidate.name }} — рассмотрено {{ candidate.evaluated }}/{{ candidate.sections.length }}, с доказательствами {{ candidate.grounded }}</strong>
          <progress :value="candidate.evaluated" :max="candidate.sections.length" />
          <details><summary>Аналитические разделы</summary><p v-for="section in candidate.sections" :key="section.label" class="muted">{{ section.label }}: {{ sectionLabels[section.status] || (updating ? 'Ожидает' : 'Не обработано') }}</p></details>
        </div>
        <p v-if="run.statistics.agent_candidate && updating" class="muted">Текущий кандидат: {{ run.statistics.agent_candidate }}</p>
      </div>
      <dl class="monitor-details">
        <div><dt>Период</dt><dd>{{ displayDate(run.period_start) }} — {{ displayDate(run.period_end) }}</dd></div>
        <div><dt>Дата среза</dt><dd>{{ displayDate(run.as_of) }}<span v-if="snapshot"> · {{ snapshotKinds[snapshot.kind] }}</span></dd></div>
        <div><dt>Текущий этап</dt><dd>{{ stageNames[run.stage || ''] || '—' }}</dd></div>
        <div><dt>Начало</dt><dd>{{ displayTimestamp(run.started_at) }}</dd></div>
        <div><dt>Завершение</dt><dd>{{ displayTimestamp(run.finished_at) }}</dd></div>
        <div><dt>Найдено записей</dt><dd>{{ run.statistics.raw_record_count ?? records }}</dd></div>
        <div><dt>Записей, допустимых по дате среза</dt><dd>{{ records }}</dd></div>
        <div v-if="typeof run.statistics.grounded_record_count === 'number'"><dt>Источники с цитатами в выводах</dt><dd>{{ run.statistics.grounded_record_count }}</dd></div>
        <div v-if="typeof run.statistics.structured_record_count === 'number'"><dt>Источники структурированных фактов</dt><dd>{{ run.statistics.structured_record_count }}</dd></div>
        <div><dt>Длительность обработки</dt><dd>{{ elapsed }}</dd></div>
        <div v-if="typeof run.statistics.ai_reported_requests === 'number'"><dt>Запросы AI с отчётом об использовании</dt><dd>{{ run.statistics.ai_reported_requests }}</dd></div>
        <div v-if="typeof run.statistics.ai_reported_input_tokens === 'number'"><dt>Полученные от AI данные о токенах</dt><dd>{{ run.statistics.ai_reported_input_tokens }} входных · {{ run.statistics.ai_reported_output_tokens ?? '—' }} выходных</dd></div>
        <div v-if="unreportedUsage"><dt>Сбои без данных о расходе</dt><dd>{{ unreportedUsage }}</dd></div>
        <div v-if="updating && typeof run.statistics.ai_wait_seconds === 'number' && run.statistics.ai_wait_seconds > 0"><dt>Пауза до повторной попытки</dt><dd>{{ run.statistics.ai_wait_seconds }} с</dd></div>
      </dl>
      <div class="coverage-summary"><div><strong>{{ coverage.full }}</strong><span>Полный сбор</span></div><div><strong>{{ coverage.partial }}</strong><span>Неполное покрытие</span></div><div><strong>{{ coverage.unavailable }}</strong><span>Недоступны</span></div></div>
      <div v-if="outcome" class="notice"><strong>{{ outcome.label }}</strong><p>{{ outcome.description }}</p><ul v-if="outcome.reasons.length"><li v-for="reason in outcome.reasons" :key="reason">{{ reason }}</li></ul></div>
      <p v-if="Number((run.statistics.local_discovery as Record<string,number> | undefined)?.local_relevant ?? 0) > 0" class="muted">Резервная проверка публикаций: {{ (run.statistics.local_discovery as Record<string,number>).local_checked }} проверено, {{ (run.statistics.local_discovery as Record<string,number>).local_failed }} ошибок, {{ (run.statistics.local_discovery as Record<string,number>).local_remaining }} вне бюджета.</p>
      <dl v-if="run.statistics.event_filter_counts" class="muted">
        <template v-for="(label, key) in { observed_events:'Событий извлечено до фильтрации', outside_period_or_cutoff:'Вне периода или даты среза', excluded_kind:'Исключено по типу', excluded_country:'Исключено по стране', matching_events:'Прошло фильтры (до удаления дублей)', unknown_jurisdiction:'Из них с неустановленной юрисдикцией' }" :key="key">
          <dt>{{ label }}</dt><dd>{{ (run.statistics.event_filter_counts as Record<string, number>)[key] ?? '—' }}</dd>
        </template>
      </dl>
      <p v-if="run.status === 'failed'" class="notice" role="alert">Пригодного выпуска нет. Проверьте состояние источников или повторите запуск.</p>
      <p v-if="snapshot?.kind === 'reconstructed'" class="notice">Исторический срез восстановлен по доступным версиям источников. Покрытие на выбранную дату может быть неполным.</p>
      <p v-else-if="snapshot?.limitations?.length" class="notice">У среза есть ограничения доказательств. Учитывайте покрытие источников при чтении выпуска.</p>
    </section>
    <section class="panel">
      <h2>Источники</h2>
      <p v-if="sourceError" class="notice" role="alert">{{ sourceError }} <button type="button" @click="retry++">Обновить</button></p>
      <SourceRuns v-else :sources="sources" :names="sourceNames" />
    </section>
  </template>
</template>

<style scoped>
.monitor-details { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%, 11rem), 1fr)); gap:1rem; }
.monitor-details dt { color:var(--muted); }
.monitor-details dd { margin:.25rem 0 0; font-weight:650; }
.limitations-list { max-height: 24rem; overflow: auto; overflow-wrap: anywhere; }
.coverage-summary {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,8rem),1fr));gap:.75rem;margin:1rem 0;}
.coverage-summary > div {border:1px solid var(--line);padding:.8rem;border-radius:8px;display:grid;gap:.3rem;}
.coverage-summary strong {font-size:1.6rem;}
.coverage-summary span {color:var(--muted);}
.run-controls {margin:1rem 0;flex-wrap:wrap;}
.agent-progress {display:grid;gap:.45rem;margin:1rem 0;}
.agent-progress progress {width:100%;height:.65rem;}
</style>
