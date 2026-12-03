<script setup lang="ts">
import mascotUrl from '../../assets/radar-mascot.webp'
import { canResearch } from '../../api/client'
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { api, type Page } from '../../api/client'
import {
  displayDate, formatError, listAll, ready, runPath, runStatuses, snapshotKinds,
  type DiseaseOption, type RunDetail, type RunSummary, type Snapshot,
} from '../../api/monitoring'

const runs = ref<RunSummary[]>([])
const snapshots = ref<Snapshot[]>([])
const diseaseNames = ref<Record<string, string>>({})
const backend = ref<'loading' | 'ok' | 'unavailable'>('loading')
const loading = ref(true)
const failures = ref<string[]>([])
const selected = ref('')
const detail = ref<RunDetail>()
const detailError = ref('')
const request = new AbortController()

async function load() {
  const signal = request.signal
  const health = api<{ status: string; database: string }>('/health', { signal })
    .then((result) => { backend.value = result.status === 'ok' && result.database === 'ok' ? 'ok' : 'unavailable' })
    .catch(() => { if (!signal.aborted) backend.value = 'unavailable' })
  await Promise.all([
    health,
    api<Page<RunSummary>>('/runs', { query: { limit: 8, offset: 0 }, signal })
      .then((page) => {
        runs.value = page.items
        selected.value = runs.value.find((run) => ready(run.status))?.id ?? ''
      }).catch((cause: unknown) => { if (!signal.aborted) failures.value.push('Выпуски: ' + formatError(cause)) }),
    api<Page<Snapshot>>('/snapshots', { query: { limit: 6, offset: 0 }, signal })
      .then((page) => { snapshots.value = page.items })
      .catch((cause: unknown) => { if (!signal.aborted) failures.value.push('Срезы: ' + formatError(cause)) }),
    listAll<DiseaseOption>('/diseases', {}, signal)
      .then((entries) => { diseaseNames.value = Object.fromEntries(entries.map((entry) => [entry.id, entry.name])) })
      .catch((cause: unknown) => { if (!signal.aborted) failures.value.push('Справочник заболеваний: ' + formatError(cause)) }),
  ])
  loading.value = false
}

watch(selected, async (id, _old, clean) => {
  detail.value = undefined
  detailError.value = ''
  if (!id) return
  const controller = new AbortController()
  clean(() => controller.abort())
  try {
    detail.value = await api<RunDetail>(runPath(id), { signal: controller.signal })
  } catch (cause) {
    if (!controller.signal.aborted) detailError.value = formatError(cause)
  }
})
onMounted(load)
onUnmounted(() => request.abort())

const metrics = [
  { key: 'candidate_count', label: 'Кандидаты' },
  { key: 'event_count', label: 'События' },
  { key: 'eligible_record_count', label: 'Обработанные записи' },
]
function count(key: string) {
  const figure = detail.value?.statistics[key]
  return typeof figure === 'number' ? figure.toLocaleString('ru-RU') : '—'
}
</script>

<template>
  <header class="home-hero">
    <div class="home-hero-copy">
      <h1>Радар перспективных лекарственных молекул</h1>
      <p class="muted">Клинические и регуляторные события по информационным срезам.</p>
      <RouterLink v-if="canResearch" class="primary" to="/search">Новый запуск</RouterLink>
    </div>
    <div class="home-hero-mascot">
      <img :src="mascotUrl" alt="Маскот Molecular Radar" width="340" height="398" decoding="async">
    </div>
  </header>

  <section class="panel home-guide" aria-labelledby="home-guide-title">
    <h2 id="home-guide-title">Как пользоваться радаром</h2>
    <ol>
      <li v-if="canResearch">
        <h3><RouterLink to="/search">Запустите исследование</RouterLink></h3>
        <p>Выберите заболевание или подготовьте личный профиль. Укажите период, дату среза, страны и типы событий, затем нажмите «Запустить мониторинг».</p>
      </li>
      <li>
        <h3><RouterLink to="/runs">Откройте выпуск</RouterLink></h3>
        <p>В списке выпусков выберите исследование. На странице запуска видны ход обработки и покрытие источников. В готовом выпуске можно фильтровать кандидатов и события и открыть подтверждающие записи.</p>
      </li>
      <li>
        <h3><RouterLink to="/dossiers">Посмотрите досье</RouterLink></h3>
        <p><template v-if="canResearch">Владелец запуска может создать досье из карточки кандидата. </template>Из досье доступны экономическая модель, экспертная проверка и экспорт в Excel.</p>
      </li>
      <li>
        <h3><RouterLink to="/snapshots/compare">Сравните срезы</RouterLink></h3>
        <p>Выберите два готовых выпуска по одному заболеванию, чтобы увидеть изменения в составе кандидатов, событиях и покрытии источников.</p>
      </li>
    </ol>
    <p v-if="!canResearch" class="muted">Вы видите исследования, к которым вам предоставили доступ.</p>
  </section>

  <section class="panel" aria-labelledby="dashboard-overview">
    <div class="toolbar">
      <h2 id="dashboard-overview">Обзор выпуска</h2>
      <span class="badge" :data-status="backend === 'ok' ? 'completed' : backend === 'unavailable' ? 'failed' : 'pending'" role="status">
        {{ backend === 'ok' ? 'Сервер доступен' : backend === 'unavailable' ? 'Сервер недоступен' : 'Проверяем сервер…' }}
      </span>
    </div>
    <div v-if="runs.some((run) => ready(run.status))" class="fields">
      <label>Выбранный выпуск
        <select v-model="selected">
          <option v-for="run in runs.filter((item) => ready(item.status))" :key="run.id" :value="run.id">
            {{ diseaseNames[run.disease_id] || run.disease_id }} · {{ displayDate(run.as_of) }} · {{ runStatuses[run.status] }}
          </option>
        </select>
      </label>
    </div>
    <p v-else class="muted">{{ loading ? 'Загружаем выпуски…' : 'Готовых выпусков пока нет.' }}</p>
    <p v-if="detailError" class="notice" role="alert">{{ detailError }}</p>
    <div class="monitor-stats">
      <div v-for="metric in metrics" :key="metric.key" class="monitor-stat">
        <span class="muted">{{ metric.label }}</span>
        <strong>{{ count(metric.key) }}</strong>
      </div>
    </div>
    <div class="toolbar">
      <RouterLink v-if="selected" :to="runPath(selected, '/results')">Открыть выпуск</RouterLink>
      <RouterLink to="/dossiers">Перейти к досье</RouterLink>
    </div>
  </section>

  <p v-for="failure in failures" :key="failure" class="notice" role="alert">{{ failure }}</p>
  <div class="monitor-dashboard-grid">
    <section class="panel">
      <h2>Последние запуски</h2>
      <p v-if="!runs.length" class="muted">{{ loading ? 'Загружаем…' : 'Запуски отсутствуют.' }}</p>
      <div v-else class="table-wrap">
        <table>
          <thead><tr><th>Заболевание</th><th>Дата среза</th><th>Статус</th></tr></thead>
          <tbody>
            <tr v-for="run in runs" :key="run.id">
              <td><RouterLink :to="runPath(run.id)">{{ diseaseNames[run.disease_id] || 'Запуск ' + run.id.slice(0, 8) }}</RouterLink></td>
              <td>{{ displayDate(run.as_of) }}</td>
              <td><span class="badge" :data-status="ready(run.status) ? 'completed' : run.status">{{ runStatuses[run.status] }}</span></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <section class="panel">
      <h2>Последние срезы</h2>
      <p v-if="!snapshots.length" class="muted">{{ loading ? 'Загружаем…' : 'Срезы отсутствуют.' }}</p>
      <div v-else class="table-wrap">
        <table>
          <thead><tr><th>Дата</th><th>Тип</th><th>Записи</th></tr></thead>
          <tbody>
            <tr v-for="snapshot in snapshots" :key="snapshot.id">
              <td>{{ displayDate(snapshot.as_of) }}</td>
              <td>{{ snapshotKinds[snapshot.kind] }}</td>
              <td>{{ snapshot.record_count }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <RouterLink to="/snapshots/compare">Сравнить срезы</RouterLink>
    </section>
  </div>
</template>

<style scoped>
.home-hero { display:grid; grid-template-columns:minmax(0,1fr) minmax(140px,26%); align-items:center; gap:clamp(14px,4vw,48px); margin-bottom:18px; padding:clamp(16px,3.2vw,36px); border:1px solid var(--line); border-radius:16px; background:linear-gradient(120deg,var(--surface) 40%,var(--soft-accent)); }
.home-hero-copy h1 { max-width:24ch; text-wrap:balance; }
.home-hero-copy p { margin:.65rem 0 1rem; }
.home-hero-copy a { display:inline-block; }
.home-hero-mascot { display:grid; place-items:center; }
.home-hero-mascot img { display:block; width:min(100%,170px); height:auto; }
@media(max-width:560px) {
  .home-hero { grid-template-columns:minmax(0,1fr) minmax(68px,25%); gap:10px; }
  .home-hero-copy h1 { font-size:clamp(1.25rem,5.2vw,1.55rem); text-wrap:initial; }
}

.home-guide ol { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:1rem 2rem; margin:0; padding-left:1.5rem; }
.home-guide li { padding-left:.25rem; }
.home-guide h3 { margin:0 0 .25rem; }
.home-guide p { margin:0; }
.home-guide > p { margin-top:.75rem; }
.monitor-stats,.monitor-dashboard-grid { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:1rem; margin:1rem 0; }
.monitor-dashboard-grid { grid-template-columns:minmax(0,1.6fr) minmax(0,1fr); }
.monitor-stat { display:grid; gap:.3rem; padding:1rem; border:1px solid var(--line); border-radius:.65rem; }
.monitor-stat strong { font-size:1.8rem; }
@media(max-width:820px) { .monitor-dashboard-grid { grid-template-columns:minmax(0,1fr); } }
@media(max-width:640px) { .home-guide ol { grid-template-columns:minmax(0,1fr); } }
@media(max-width:520px) { .monitor-stats { grid-template-columns:minmax(0,1fr); } }
</style>
