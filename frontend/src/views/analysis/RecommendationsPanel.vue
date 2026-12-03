<script setup lang="ts">
import { computed, onScopeDispose, reactive, ref, watch } from 'vue'
import { ApiError, api, type Page } from '../../api/client'
import { listAll } from '../../api/monitoring'
import DecisionCards from './DecisionCards.vue'
import FieldIssue from './FieldIssue.vue'
import PageNav from './PageNav.vue'
import { fieldIssues, message, scenarioKinds, usePage, type Dossier, type Recommendation, type Scenario, type Schema } from './data'

const props = defineProps<{ dossier: Dossier; canWrite: boolean }>()
const id = computed(() => props.dossier.id)
const page = usePage<Recommendation>(() => '/recommendations', () => ({ dossier_id: id.value }))
const { items, total, offset, limit, pending, error } = page
const latest = ref<Recommendation>()
const shown = computed(() => items.value.filter(item => item.id !== latest.value?.id))
const scenarios = ref<Scenario[]>([])
const sources = ref<Schema<'SourceRecordSummary'>[]>([])
const available = computed(() => scenarios.value.filter(item => item.cohort_id && item.cohort_id === props.dossier.cohort_id))
const dataError = ref('')
const loading = ref(false)
const submitting = ref(false)
const submitError = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const showForm = ref(false)
const showHistory = ref(false)
let refreshRequest: AbortController | undefined
let saveRequest: AbortController | undefined
onScopeDispose(() => { refreshRequest?.abort(); saveRequest?.abort() })
const options = {
  consider_development: 'Рассмотреть разработку',
  consider_licensing: 'Рассмотреть лицензирование',
  consider_manufacturing: 'Рассмотреть производство',
} as const
const form = reactive({
  scenario: '', reason: '', expert: false, prioritize: false, commercial: '' as '' | keyof typeof options,
})
const kinds = Object.keys(scenarioKinds) as Scenario['kind'][]
const format = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 })

async function refresh() {
  refreshRequest?.abort()
  const controller = new AbortController()
  refreshRequest = controller
  loading.value = true
  dataError.value = ''
  const query = { dossier_id: id.value, limit: 1 }
  const results = await Promise.allSettled([
    api<Page<Recommendation>>('/recommendations', { query, signal: controller.signal }),
    Promise.all(kinds.map(kind => api<Page<Scenario>>('/market/scenarios', {
      query: { ...query, kind }, signal: controller.signal,
    }))),
    listAll<Schema<'SourceRecordSummary'>>(`/snapshots/${props.dossier.snapshot_id}/records`, {}, controller.signal),
  ])
  if (controller.signal.aborted) return
  const [rec, market, records] = results
  if (rec.status === 'fulfilled') latest.value = rec.value.items[0]
  if (market.status === 'fulfilled') scenarios.value = market.value.flatMap(result => result.items)
  if (records.status === 'fulfilled') sources.value = records.value
  const failed = results.find(item => item.status === 'rejected')
  if (failed?.status === 'rejected') dataError.value = message(failed.reason)
  if (showHistory.value) void page.load(true)
  loading.value = false
}

watch(id, () => {
  saveRequest?.abort()
  submitting.value = false
  latest.value = undefined
  scenarios.value = []
  sources.value = []
  showForm.value = false
  showHistory.value = false
  void refresh()
}, { immediate: true })

function toggleForm() {
  showForm.value = !showForm.value
  if (!showForm.value) return
  Object.assign(form, { scenario: available.value.find(item => item.kind === 'base')?.id ?? available.value[0]?.id ?? '',
    reason: '', expert: false, prioritize: false, commercial: '' })
  issues.value = []
  submitError.value = ''
}
function toggleHistory() {
  showHistory.value = !showHistory.value
  if (showHistory.value) void page.load(true)
}
async function create() {
  if (!props.canWrite || submitting.value || props.dossier.status === 'published') return
  const controller = new AbortController()
  saveRequest = controller
  submitting.value = true
  submitError.value = ''
  issues.value = []
  try {
    const body: Schema<'DecisionRevisionCreate'> = {
      dossier_id: id.value,
      expected_recommendation_id: latest.value?.assessment ? latest.value.id : null,
      expected_cohort_id: props.dossier.cohort_id ?? null,
      market_scenario_id: form.scenario || null,
      reason: form.reason.trim(),
      expert: form.expert,
      prioritize_research: form.expert && form.prioritize,
      commercial_option: form.expert ? form.commercial || null : null,
    }
    const result = await api<Recommendation>('/recommendations/revisions', {
      method: 'POST', body, signal: controller.signal,
    })
    if (controller.signal.aborted) return
    latest.value = result
    showForm.value = false
    if (showHistory.value) await page.load(true)
  } catch (cause) {
    if (controller.signal.aborted) return
    issues.value = fieldIssues(cause)
    submitError.value = message(cause)
    if (cause instanceof ApiError && cause.status === 409) {
      submitError.value = cause.code === 'DECISION_COHORT_CONFLICT'
        ? 'Когорта изменилась. Откройте актуальное досье и повторите оценку.'
        : 'Рекомендация или сценарий изменились. Сверьте обновлённые версии и при необходимости повторите сохранение.'
      await refresh()
      if (form.scenario && !available.value.some(item => item.id === form.scenario)) form.scenario = ''
    }
  } finally { if (!controller.signal.aborted) submitting.value = false }
}
</script>

<template>
  <section class="panel recommendation-panel">
    <h2>Рекомендации</h2>
    <div class="toolbar">
      <RouterLink :to="`/dossiers/${id}/market`">Перейти к экономической модели</RouterLink>
      <button v-if="canWrite && dossier.status !== 'published'" type="button" :disabled="loading || !!dataError || submitting"
        :aria-expanded="showForm" @click="toggleForm">{{ showForm ? 'Отмена' : latest ? 'Пересмотреть рекомендацию' : 'Создать рекомендацию' }}</button>
      <button v-if="latest" type="button" :aria-expanded="showHistory" @click="toggleHistory">История</button>
    </div>
    <p v-if="loading" role="status">Загружаем рекомендации и сценарии…</p>
    <div v-if="dataError" class="notice error" role="alert">{{ dataError }} <button type="button" @click="refresh">Повторить</button></div>
    <p v-if="latest?.assessment && latest.assessment.rules_version !== '3.6.0'" class="notice">Эта оценка создана по прежним правилам. Нажмите «Пересмотреть рекомендацию», чтобы получить новую оценку из сохранённого выпуска; история сохранится.</p>
    <p v-if="!loading && !available.length" class="muted">Экономический прогноз пока не сохранён. Научная рекомендация доступна; коммерческая оценка ограничена.</p>
    <div v-if="scenarios.length" class="table-wrap">
      <table>
        <caption>Последние сохранённые сценарии</caption>
        <thead><tr><th>Вид и версия</th><th>Год запуска</th><th>Пациенты</th><th>Выручка, ₽</th><th>Основание и применимость</th></tr></thead>
        <tbody>
          <tr v-for="scenario in scenarios" :key="scenario.id">
            <th><RouterLink :to="{ path: `/dossiers/${id}/market`, query: { scenario: scenario.id } }">{{ scenarioKinds[scenario.kind] }} · {{ scenario.version }}</RouterLink></th>
            <td>{{ scenario.inputs.launch_year }}</td><td>{{ format.format(scenario.results.unique_patients) }}</td>
            <td>{{ format.format(Number(scenario.results.annual_revenue)) }}</td>
            <td>{{ scenario.inputs.mode === 'evidence' ? 'Доказательный расчёт' : 'Прогнозные допущения' }}
              <p v-if="!available.includes(scenario)" class="muted">Применимость к текущей когорте требует проверки</p>
              <details v-if="scenario.results.assumptions.length"><summary>Условия расчёта</summary>
                <ul><li v-for="note in scenario.results.assumptions" :key="note">{{ note }}</li></ul>
              </details>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <form v-if="showForm && canWrite && dossier.status !== 'published'" class="revision-form" @submit.prevent="create">
      <div class="fields">
        <label>Экономический сценарий
          <select v-model="form.scenario" :required="available.length > 0">
            <option value="">{{ available.length ? 'Выберите версию' : 'Подходящего сценария нет' }}</option>
            <option v-for="scenario in available" :key="scenario.id" :value="scenario.id">{{ scenarioKinds[scenario.kind] }} · версия {{ scenario.version }}</option>
          </select>
        </label>
        <label>Причина пересмотра<textarea v-model="form.reason" required rows="2"></textarea><FieldIssue :issues="issues" path="reason" /></label>
      </div>
      <label class="tick"><input v-model="form.expert" type="checkbox"> Я проверил основания обеих рекомендаций</label>
      <template v-if="form.expert">
        <label class="tick"><input v-model="form.prioritize" type="checkbox"> Отметить приоритетное изучение при наличии проверенных клинических оснований</label>
        <FieldIssue :issues="issues" path="prioritize_research" />
        <label>Условный коммерческий вариант
          <select v-model="form.commercial"><option value="">По правилам на основе данных</option>
            <option v-for="(label, value) in options" :key="value" :value="value">{{ label }}</option>
          </select><FieldIssue :issues="issues" path="commercial_option" />
        </label>
        <RouterLink :to="`/dossiers/${id}/review`">Открыть экспертную проверку оснований</RouterLink>
      </template>
      <p v-if="submitError" class="error" role="alert">{{ submitError }}</p>
      <button class="primary" :disabled="submitting || loading">{{ submitting ? 'Сохраняем…' : 'Сохранить версию' }}</button>
    </form>
    <DecisionCards v-if="latest" :item="latest" :dossier-id="id" :sources="sources" />
    <p v-else-if="!loading && !dataError">Рекомендаций пока нет.</p>
    <section v-if="showHistory" class="history">
      <h3>История рекомендаций</h3>
      <p v-if="pending" role="status">Загружаем историю…</p>
      <div v-else-if="error" class="notice error" role="alert">{{ error }} <button type="button" @click="page.load()">Повторить</button></div>
      <p v-else-if="!shown.length">Предыдущих версий на этой странице нет.</p>
      <details v-for="item in shown" :key="item.id">
        <summary>{{ item.assessment ? `Версия ${item.assessment.version}` : 'Запись прежней версии' }} · {{ new Date(item.created_at).toLocaleDateString('ru-RU') }}</summary>
        <DecisionCards :item="item" :dossier-id="id" :sources="sources" />
      </details>
      <PageNav :offset="offset" :limit="limit" :total="total" :pending="pending" @turn="page.turn" />
    </section>
  </section>
</template>

<style scoped>
.recommendation-panel { margin-top: 1rem; min-width: 0; overflow-wrap: anywhere; }
.revision-form { display: grid; gap: .6rem; margin: 1rem 0; }
.revision-form > button { justify-self: start; }
.tick { display: flex; align-items: flex-start; gap: .5rem; }
.history > details { padding-block: .6rem; border-bottom: 1px solid var(--line); }
</style>
