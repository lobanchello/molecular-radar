<script setup lang="ts">
import { canResearch } from '../../api/client'
import { useRunWrite } from '../../api/ownership'
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api } from '../../api/client'
import { listAll, ready as runReady, displayDate, displayTimestamp, type RunSummary, type CandidateSummary, type DiseaseOption } from '../../api/monitoring'
import FieldIssue from './FieldIssue.vue'
import PageNav from './PageNav.vue'
import { dossierStatuses, fieldIssues, message, usePage, type Dossier, type DossierStatus, type Schema } from './data'

const router = useRouter()
const route = useRoute()
const routeValue = (key: string) => typeof route.query[key] === 'string' ? route.query[key] as string : ''
const section = computed(() => {
  const value = route.query.section
  return value === 'market' || value === 'review' ? value : undefined
})
const heading = computed(() => section.value === 'market' ? 'Экономическая модель' : section.value === 'review' ? 'Экспертная проверка' : 'Досье')
const dossierPath = (id: string) => `/dossiers/${id}${section.value ? `/${section.value}` : ''}`
const filterRun = ref(routeValue('run_id'))
const run = ref(routeValue('run_id'))
const runs = ref<RunSummary[]>([])
const diseaseNames = ref<Record<string,string>>({})
const choices = ref<CandidateSummary[]>([])
const cohortChoices = ref<Schema<'CohortRead'>[]>([])
const names = ref<Record<string,string>>({})
const selectionError = ref('')
const selectionBusy = ref(false)
const selectedRun = computed(() => runs.value.find(r => r.id === run.value))
const runLabel = (r: RunSummary) => `${diseaseNames.value[r.disease_id] || 'Исследование'} · ${displayDate(r.period_start)} — ${displayDate(r.period_end)} · ${displayTimestamp(r.created_at)} · #${r.id.slice(0,8)}`
const runById = computed(() => Object.fromEntries(runs.value.map(r => [r.id,r])))
const canWrite = useRunWrite(() => run.value.trim())
const candidate = ref(routeValue('candidate_id'))
const filterCandidate = ref(routeValue('candidate_id'))
const disease = ref(routeValue('disease_id'))
const cohort = ref('')
const status = ref<DossierStatus | ''>('')
const showCreate = ref(Boolean(run.value && candidate.value && disease.value))
const saving = ref(false)
const saveError = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const page = usePage<Schema<'DossierSummary'>>(() => '/dossiers', () => ({
  run_id: filterRun.value || undefined, candidate_id: filterCandidate.value || undefined,
  status: status.value || undefined,
}))
const { items, pending, error, total, offset, limit } = page
const ready = computed(() => Boolean(run.value.trim() && candidate.value.trim() && disease.value.trim()))

async function create() {
  if (!ready.value || !canWrite.value) return
  saving.value = true
  saveError.value = ''
  issues.value = []
  try {
    const dossier = await api<Dossier>('/dossiers', { method: 'POST', body: {
      run_id: run.value.trim(), candidate_id: candidate.value.trim(), disease_id: disease.value.trim(),
      cohort_id: cohort.value.trim() || null,
    } })
    await router.push(dossierPath(dossier.id))
  } catch (cause) {
    issues.value = fieldIssues(cause)
    saveError.value = message(cause)
  } finally {
    saving.value = false
  }
}

watch(run, async (id, _old, clean) => {
  const controller = new AbortController()
  clean(() => controller.abort())
  candidate.value = ''; cohort.value = ''; choices.value = []; cohortChoices.value = []
  disease.value = selectedRun.value?.disease_id || ''
  selectionError.value = ''
  if (!id) { selectionBusy.value = false; return }
  selectionBusy.value = true
  try {
    const [c,co] = await Promise.all([
      listAll<CandidateSummary>('/candidates', { run_id: id }, controller.signal),
      listAll<Schema<'CohortRead'>>('/cohorts', { run_id: id, kind: 'russian_target' }, controller.signal),
    ])
    if (!controller.signal.aborted) { choices.value = c; cohortChoices.value = co }
  } catch (e) { if (!controller.signal.aborted) selectionError.value = message(e) }
  finally { if (!controller.signal.aborted) selectionBusy.value = false }
})
watch(items, async (rows, _old, clean) => {
  const controller = new AbortController()
  clean(() => controller.abort())
  await Promise.allSettled(rows.map(async d => {
    const c = await api<CandidateSummary>('/candidates/' + encodeURIComponent(d.candidate_id), {query:{run_id:d.run_id},signal:controller.signal})
    if (!controller.signal.aborted) names.value = {...names.value,[d.id]:c.name}
  }))
}, { immediate:true })
onMounted(async () => {
  void page.load()
  try {
    const [r,d] = await Promise.all([listAll<RunSummary>('/runs'),listAll<DiseaseOption>('/diseases')])
    runs.value = r.filter(x=>runReady(x.status))
    diseaseNames.value = Object.fromEntries(d.map(x=>[x.id,x.name]))
    disease.value = selectedRun.value?.disease_id || disease.value
    if (run.value) {
      choices.value = await listAll<CandidateSummary>('/candidates',{run_id:run.value})
      cohortChoices.value = await listAll<Schema<'CohortRead'>>('/cohorts',{run_id:run.value,kind:'russian_target'})
    }
  } catch(e) { selectionError.value = message(e) }
})
</script>

<template>
  <div>
    <header class="page-head">
      <div>
        <h1>{{ heading }}</h1>
        <p class="muted">{{ section ? 'Выберите досье, чтобы открыть раздел.' : 'Досье каждого выпуска сохраняются отдельно. Редакция — номер изменения досье внутри одного выпуска, а не номер запуска.' }}</p>
      </div>
      <button v-if="canResearch" type="button" class="primary" @click="showCreate = !showCreate">{{ showCreate ? 'Скрыть форму' : 'Создать досье' }}</button>
    </header>

    <section v-if="showCreate && canResearch" class="panel dossier-filter">
      <h2>Новое досье из выпуска</h2>
      <form @submit.prevent="create">
        <div class="fields">
          <label>Выпуск<select v-model="run" required><option value="">Выберите выпуск</option><option v-for="r in runs" :key="r.id" :value="r.id">{{ runLabel(r) }}</option></select><FieldIssue :issues="issues" path="run_id" /></label>
          <label>Молекула<select v-model="candidate" required :disabled="!run || selectionBusy"><option value="">Выберите молекулу</option><option v-for="c in choices" :key="c.id" :value="c.id">{{ c.name }}</option></select><FieldIssue :issues="issues" path="candidate_id" /></label>
          <label>Заболевание<input :value="diseaseNames[disease] || '—'" readonly></label>
          <label>Целевая когорта<select v-model="cohort"><option value="">Не выбрана</option><option v-for="c in cohortChoices" :key="c.id" :value="c.id">{{ c.name }}</option></select><FieldIssue :issues="issues" path="cohort_id" /></label>
        </div>
        <p v-if="selectionError" role="alert">{{ selectionError }}</p>
        <p v-if="saveError" class="error" role="alert">{{ saveError }}</p>
        <button class="primary" :disabled="saving || !ready || !canWrite">{{ saving ? 'Создаём…' : 'Создать черновик' }}</button>
      </form>
    </section>

    <section class="panel">
      <form class="fields dossier-filter" @submit.prevent="page.load(true)">
        <label>Выпуск<select v-model="filterRun" @change="filterCandidate = ''"><option value="">Все выпуски</option><option v-for="r in runs" :key="r.id" :value="r.id">{{ runLabel(r) }}</option></select></label>
        <button v-if="filterCandidate" type="button" @click="filterCandidate = ''; page.load(true)">Все молекулы</button>
        <label>Статус
          <select v-model="status">
            <option value="">Все статусы</option>
            <option v-for="(label, code) in dossierStatuses" :key="code" :value="code">{{ label }}</option>
          </select>
        </label>
        <button :disabled="pending">Применить фильтры</button>
      </form>

      <p v-if="pending" class="notice" role="status">Загружаем досье…</p>
      <div v-else-if="error" class="notice error" role="alert">{{ error }} <button @click="page.load()">Повторить</button></div>
      <p v-else-if="!items.length" class="notice">Досье пока нет. Откройте выпуск и выберите кандидата, чтобы начать.</p>
      <div v-else class="table-wrap">
        <table>
          <thead><tr><th>Кандидат</th><th>Редакция</th><th>Статус</th><th>Выпуск и период поиска</th><th>Дата среза</th><th>Создано</th><th>Действия</th></tr></thead>
          <tbody><tr v-for="dossier in items" :key="dossier.id">
            <td :title="dossier.candidate_id"><RouterLink :to="dossierPath(dossier.id)">{{ names[dossier.id] || 'Молекула' }}</RouterLink></td>
            <td>№ {{ dossier.version }}</td><td><span class="badge" :data-status="dossier.status">{{ dossierStatuses[dossier.status] }}</span></td>
            <td><RouterLink :to="'/runs/' + dossier.run_id + '/results'">Выпуск #{{ dossier.run_id.slice(0,8) }}</RouterLink><small v-if="runById[dossier.run_id]">{{ displayDate(runById[dossier.run_id]?.period_start) }} — {{ displayDate(runById[dossier.run_id]?.period_end) }}</small><small v-if="runById[dossier.run_id]">{{ displayTimestamp(runById[dossier.run_id]?.created_at) }}</small></td>
            <td :title="dossier.snapshot_id">{{ displayDate(runById[dossier.run_id]?.as_of) }}</td><td>{{ displayTimestamp(dossier.created_at) }}</td>
            <td>
              <RouterLink v-if="section" :to="dossierPath(dossier.id)">{{ section === 'market' ? 'Открыть расчёт' : 'Открыть проверку' }}</RouterLink>
              <div v-else class="dossier-actions">
                <RouterLink :to="`/dossiers/${dossier.id}/market`">Расчёт</RouterLink>
                <RouterLink :to="`/dossiers/${dossier.id}/review`">Уточнить данные</RouterLink>
              </div>
              <small v-if="section === 'market' && !dossier.cohort_id" class="muted">Для нового расчёта нужна целевая когорта.</small>
            </td>
          </tr></tbody>
        </table>
      </div>
      <PageNav :offset="offset" :limit="limit" :total="total" :pending="pending" @turn="page.turn" />
    </section>
  </div>
</template>

<style scoped>
.dossier-filter {margin-bottom: 1rem;}
.dossier-filter > button {align-self:end;}
.dossier-actions {display:flex; flex-wrap:wrap; gap:.35rem .8rem;}
td small {display:block; margin-top:.25rem;}
form > button {margin-top:.85rem;}
</style>
