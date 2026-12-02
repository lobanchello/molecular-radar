<script setup lang="ts">
import { canResearch, demoMode, ownsRun } from '../../api/client'
import SharePanel from '../account/SharePanel.vue'
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { api, ApiError } from '../../api/client'
import {
  displayDate, displayTimestamp, formatError, listAll, ready, runPath, runStatuses, snapshotKinds,
  type RunDetail, type Snapshot, type SourceOption, type SourceRun,
} from '../../api/monitoring'
import SourceRuns from './SourceRuns.vue'

const route = useRoute()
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
const diseaseName = computed(() => {
  const dictionary = run.value?.parameters.disease_dictionary
  if (dictionary && typeof dictionary === 'object' && 'name' in dictionary && typeof dictionary.name === 'string') return dictionary.name
  return run.value?.disease_id
})
const stageNames: Record<string, string> = { collecting: 'Сбор источников', normalizing: 'Нормализация данных', enriching: 'Обогащение сведений', analyzing: 'Анализ ИИ', finalizing: 'Формирование выпуска', finished: 'Обработка завершена' }
const aiResponses = computed(() => run.value?.statistics.ai_responses_count)
const aiCompleted = computed(() => run.value?.statistics.ai_completed_count)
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
        <span class="badge" :data-status="run.status" role="status">{{ runStatuses[run.status] }}</span>
      </div>
      <dl class="monitor-details">
        <div><dt>Период</dt><dd>{{ displayDate(run.period_start) }} — {{ displayDate(run.period_end) }}</dd></div>
        <div><dt>Дата среза</dt><dd>{{ displayDate(run.as_of) }}<span v-if="snapshot"> · {{ snapshotKinds[snapshot.kind] }}</span></dd></div>
        <div><dt>Текущий этап</dt><dd>{{ stageNames[run.stage || ''] || run.stage || '—' }}<template v-if="run.stage === 'analyzing' && typeof run.statistics.ai_document_index === 'number'"> · {{ run.statistics.ai_document_index }}/{{ run.statistics.ai_document_total }}</template></dd></div>
        <div><dt>Начало</dt><dd>{{ displayTimestamp(run.started_at) }}</dd></div>
        <div><dt>Завершение</dt><dd>{{ displayTimestamp(run.finished_at) }}</dd></div>
        <div><dt>Обработано записей</dt><dd>{{ records }}</dd></div>
        <div><dt>Ответов ИИ сохранено</dt><dd>{{ aiResponses ?? "Нет сведений" }}</dd></div>
        <div><dt>Завершённых ответов ИИ</dt><dd>{{ aiCompleted ?? "Нет сведений" }}</dd></div>
      </dl>
      <p v-if="run.status === 'partial'" class="notice">Выпуск доступен, но часть источников или этапов осталась недоступна.</p>
      <p v-if="run.status === 'failed' && !run.errors.length" class="notice" role="alert">Пригодного выпуска нет. Причина недоступна в ответе сервера.</p>
      <template v-if="run.errors.length">
        <h3>Ошибки обработки</h3>
        <ul>
          <li v-for="(item, index) in run.errors" :key="index">{{ item.source_id ? (sourceNames[item.source_id] || item.source_id) + ' · ' : '' }}{{ item.message }} <small>({{ item.code }})</small></li>
        </ul>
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
</style>
