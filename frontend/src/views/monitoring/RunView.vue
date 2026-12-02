<script setup lang="ts">
import { canResearch, demoMode, ownsRun } from '../../api/client'
import SharePanel from '../account/SharePanel.vue'
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, ApiError } from '../../api/client'
import {
  displayDate, displayTimestamp, formatError, listAll, ready, runPath, runStatuses, snapshotKinds,
  type RunDetail, type Snapshot, type SourceOption, type SourceRun,
} from '../../api/monitoring'
import SourceRuns from './SourceRuns.vue'

const route = useRoute()
const router = useRouter()
const runId = computed(() => String(route.params.runId))
const run = ref<RunDetail>()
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
  return run.value?.disease_id
})
const stageNames: Record<string, string> = { running:'Подготовка этапа', queued_stage:'Следующий этап в очереди', retry_wait:'Ожидание квоты или повторной попытки', paused:'На паузе', cancelled:'Отменён', researching:'Исследователь: поиск доказательств', collecting: 'Сбор источников', normalizing: 'Нормализация данных', enriching: 'Обогащение сведений', analyzing: 'Анализ ИИ', finalizing: 'Формирование выпуска', finished: 'Обработка завершена' }
const aiResponses = computed(() => run.value?.statistics.ai_responses_count)
const aiCompleted = computed(() => run.value?.statistics.ai_completed_count)
const coverage = computed(() => ({ full: sources.value.filter(s=>s.status==='completed').length, partial: sources.value.filter(s=>s.status==='partial').length, unavailable: sources.value.filter(s=>s.status==='unavailable'||s.status==='failed').length }))
const aiState = computed(() => {
  const value = run.value?.statistics.ai_state
  const labels: Record<string,string> = { no_token:'Токен AI Service не настроен', offline:'Исторический или автономный запуск', no_documents:'Нет документов для семантического извлечения', time_budget:'Недостаточно времени для анализа', no_responses:'Анализ начат, но ответы не сохранены', responses_saved:'Ответы сохранены', replayed:'Воспроизведён сохранённый срез без новых запросов к ИИ' }
  return typeof value === 'string' ? labels[value] || value : aiResponses.value === 0 ? 'Ответы ИИ отсутствуют; причина требует диагностики' : 'Нет сведений'
})
const aiDiagnostics = computed(() => {
  const value = run.value?.statistics.ai_diagnostics
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : []
})
const records = computed(() => {
  const figure = run.value?.statistics.eligible_record_count ?? run.value?.statistics.raw_record_count ?? run.value?.statistics.records_after
  return typeof figure === 'number' ? figure : '—'
})

watch([runId, retry], ([id], _prior, clean) => {
  const controller = new AbortController()
  const signal = controller.signal
  let timer: ReturnType<typeof setTimeout> | undefined
  clean(() => { controller.abort(); clearTimeout(timer) })
  run.value = undefined
  sources.value = []
  sourceNames.value = {}
  snapshot.value = undefined
  error.value = ''
  sourceError.value = ''
  loading.value = true

  void listAll<SourceOption>('/sources', {}, signal).then((entries) => {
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
    if (schedule) timer = setTimeout(refresh, 2500)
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
    <RouterLink v-if="ready(run?.status)" class="primary" :to="runPath(runId, '/results')">Открыть выпуск</RouterLink>
    <RouterLink v-else-if="run?.status === 'failed' && canResearch" class="primary" :to="{ path: '/search', query: { retry: runId } }">Повторить с теми же параметрами</RouterLink>
  </header>
  <p v-if="loading" class="notice" aria-live="polite">Загружаем состояние запуска…</p>
  <SharePanel v-if="run && !demoMode && ownsRun(run.owner_id)" :run-id="run.id" />
  <div v-if="error" class="notice" role="alert">{{ error }} <button type="button" @click="retry++">Обновить</button></div>
  <template v-if="run">
    <section class="panel">
      <div class="toolbar">
        <h2>Ход обработки</h2>
        <span class="badge" :data-status="run.status" role="status">{{ run.stage === 'cancelled' ? 'Отменён' : paused && updating ? (controlState === 'pause_requested' ? 'Запрошена пауза' : 'На паузе') : runStatuses[run.status] }}</span>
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
        <strong>Этапы завершены для кандидатов: {{ run.statistics.agent_candidates_done ?? 0 }} / {{ run.statistics.agent_candidates_total }}</strong>
        <progress :value="Number(run.statistics.agent_candidates_done ?? 0)" :max="Math.max(1, Number(run.statistics.agent_candidates_total))" />
        <p v-if="typeof run.statistics.agent_candidates_analyzed === 'number'" class="muted">Получено заключений с проверяемыми цитатами: {{ run.statistics.agent_candidates_analyzed }}</p>
        <p v-if="run.statistics.agent_candidate && updating" class="muted">Текущий кандидат: {{ run.statistics.agent_candidate }}</p>
      </div>
      <dl class="monitor-details">
        <div><dt>Период</dt><dd>{{ displayDate(run.period_start) }} — {{ displayDate(run.period_end) }}</dd></div>
        <div><dt>Дата среза</dt><dd>{{ displayDate(run.as_of) }}<span v-if="snapshot"> · {{ snapshotKinds[snapshot.kind] }}</span></dd></div>
        <div><dt>Текущий этап</dt><dd>{{ stageNames[run.stage || ''] || run.stage || '—' }}<template v-if="run.stage === 'analyzing' && typeof run.statistics.ai_document_index === 'number'"> · {{ run.statistics.ai_document_index }}/{{ run.statistics.ai_document_total }}</template></dd></div>
        <div><dt>Начало</dt><dd>{{ displayTimestamp(run.started_at) }}</dd></div>
        <div><dt>Завершение</dt><dd>{{ displayTimestamp(run.finished_at) }}</dd></div>
        <div><dt>Обработано записей</dt><dd>{{ records }}</dd></div>
        <div><dt>Ответов AI Service сохранено</dt><dd>{{ aiResponses ?? "Нет сведений" }}</dd></div>
        <div><dt>Завершённых ответов ИИ</dt><dd>{{ aiCompleted ?? "Нет сведений" }}</dd></div>
        <div><dt>Документов с ошибкой ИИ</dt><dd>{{ run.statistics.ai_failed_documents ?? "Нет сведений" }}</dd></div>
        <div><dt>Запросов к модели (по сохранённым ответам)</dt><dd>{{ run.statistics.ai_reported_requests ?? "Нет сведений" }}</dd></div>
        <div><dt>Входные / выходные токены (по сохранённым ответам)</dt><dd>{{ run.statistics.ai_reported_input_tokens ?? "—" }} / {{ run.statistics.ai_reported_output_tokens ?? "—" }}</dd></div>
        <div v-if="updating && typeof run.statistics.ai_wait_seconds === 'number' && run.statistics.ai_wait_seconds > 0"><dt>Пауза до повторной попытки</dt><dd>{{ run.statistics.ai_wait_seconds }} с</dd></div>
      </dl>
      <div class="coverage-summary"><div><strong>{{ coverage.full }}</strong><span>Полный сбор</span></div><div><strong>{{ coverage.partial }}</strong><span>Частичный сбор</span></div><div><strong>{{ coverage.unavailable }}</strong><span>Недоступны</span></div></div>
      <p v-if="!updating" class="notice">ИИ: {{ aiState }}</p>
      <details v-if="aiDiagnostics.length"><summary>Диагностика ИИ</summary><ul class="limitations-list"><li v-for="(note,index) in aiDiagnostics" :key="index">{{ note }}</li></ul></details>
      <p v-if="run.status === 'partial'" class="notice">Выпуск доступен, но часть источников или этапов осталась недоступна.</p>
      <p v-if="run.status === 'failed' && !run.errors.length" class="notice" role="alert">Пригодного выпуска нет. Причина недоступна в ответе сервера.</p>
      <template v-if="run.errors.length">
        <details><summary>Диагностика ошибок ({{ run.errors.length }})</summary>
        <ul class="limitations-list">
          <li v-for="(item, index) in run.errors" :key="index">{{ item.source_id ? (sourceNames[item.source_id] || item.source_id) + ' · ' : '' }}{{ item.message }} <small>({{ item.code }})</small></li>
        </ul></details>
      </template>
      <template v-if="snapshot?.limitations?.length">
        <h3>Ограничения среза</h3>
        <details>
          <summary>Показать ограничения ({{ snapshot.limitations.length }})</summary>
          <ul class="limitations-list"><li v-for="(item, index) in snapshot.limitations" :key="index">{{ item }}</li></ul>
        </details>
      </template>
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
.monitor-details dt { color:var(--muted,#657187); }
.monitor-details dd { margin:.25rem 0 0; font-weight:650; }
.limitations-list { max-height: 24rem; overflow: auto; overflow-wrap: anywhere; }
.coverage-summary {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,8rem),1fr));gap:.75rem;margin:1rem 0;}
.coverage-summary > div {border:1px solid var(--line,#dce6e8);padding:.8rem;border-radius:8px;display:grid;gap:.3rem;}
.coverage-summary strong {font-size:1.6rem;}
.coverage-summary span {color:var(--muted,#657187);}
.run-controls {margin:1rem 0;flex-wrap:wrap;}
.agent-progress {display:grid;gap:.45rem;margin:1rem 0;}
.agent-progress progress {width:100%;height:.65rem;}
</style>
