<script setup lang="ts">
import { useRunWrite } from '../../api/ownership'
import { computed, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ApiError, api, currentUser, download, type Page } from '../../api/client'
import BarChart from './BarChart.vue'
import FieldIssue from './FieldIssue.vue'
import TargetCohortForm from './TargetCohortForm.vue'
import PageNav from './PageNav.vue'
import { dateLabel, fieldIssues, message, scenarioKinds, toJson, usePage, type Dossier, type Scenario, type Schema } from './data'

const route = useRoute()
const dossierId = computed(() => String(route.params.dossierId))
type Kind = Scenario['kind']
type Inputs = Schema<'MarketInputs-Input'>
type Evidence = Schema<'ParameterEvidence'>
type Outcome = Schema<'CalculationResult'>
type NumericKey = Exclude<keyof Inputs, 'currency' | 'monthly_new_patients' | 'parameter_evidence'>
const parameters: { key: NumericKey; label: string; inputMode: 'text' | 'numeric' | 'decimal'; share?: boolean }[] = [
  { key: 'population', label: 'Численность пациентов', inputMode: 'numeric' },
  { key: 'eligibility_share', label: 'Доля подходящих пациентов', inputMode: 'decimal', share: true },
  { key: 'access_share', label: 'Доля имеющих доступ', inputMode: 'decimal', share: true },
  { key: 'uptake_share', label: 'Доля проникновения', inputMode: 'decimal', share: true },
  { key: 'monthly_dropout_share', label: 'Ежемесячное выбытие', inputMode: 'decimal', share: true },
  { key: 'launch_year', label: 'Год запуска', inputMode: 'numeric' },
  { key: 'launch_month', label: 'Месяц запуска (1–12)', inputMode: 'numeric' },
  { key: 'daily_dose', label: 'Суточная дозировка', inputMode: 'decimal' },
  { key: 'package_amount', label: 'Количество вещества в упаковке', inputMode: 'decimal' },
  { key: 'dose_unit', label: 'Единица дозировки и упаковки', inputMode: 'text' },
  { key: 'net_price', label: 'Чистая цена упаковки, ₽', inputMode: 'decimal' },
]
const evidenceParameters = [...parameters, { key: 'monthly_new_patients', label: 'План новых пациентов' } as const]
const values = reactive(Object.fromEntries(parameters.map(({ key }) => [key, ''])) as Record<NumericKey, string>)
const months = reactive(Array<string>(12).fill(''))
const emptyEvidence = () => ({ source_record_id: '', assumption: '', date: '', range: '', responsible: '', unit: '', denominator: '' })
const evidence = reactive(Object.fromEntries(evidenceParameters.map(({ key }) => [key, emptyEvidence()])) as Record<(typeof evidenceParameters)[number]['key'], ReturnType<typeof emptyEvidence>>)
const monthLabels = ['Янв', 'Фев', 'Мар', 'Апр', 'Май', 'Июн', 'Июл', 'Авг', 'Сен', 'Окт', 'Ноя', 'Дек']
const kinds = Object.keys(scenarioKinds) as Kind[]
const kind = ref<Kind>('base')
const latest = reactive<Partial<Record<Kind, Scenario>>>({})
const selected = ref<Scenario>()
const outcome = ref<Outcome>()
const dossier = ref<Dossier>()
const showCohort = ref(false)
const canWrite = useRunWrite(() => dossier.value?.content.run_id)
const sourceRecords = ref<Schema<'SourceRecordSummary'>[]>([])
const loading = ref(false)
const pending = ref(false)
const loadError = ref('')
const error = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const comparisonError = ref('')
const conflict = ref(false)
const draftChanged = ref(false)
const reason = ref('')
const submitMode = ref<'calculate' | 'save'>('calculate')
type EconomicObservation = { key: string; value: string; unit: string; denominator: string | null; scope: string; country: string; observation_scope?: string; evidence: { source_record_id: string; quote: string; locator: string }[] }
const observations = computed<EconomicObservation[]>(() => {
  const block = dossier.value?.content.russian_alternatives
  const values = block?.market_observations
  return Array.isArray(values) ? values as unknown as EconomicObservation[] : []
})
type ParameterDraft = { value: string; dose_unit: string; unit: string; source_record_id: string; quote: string; scope: string; status: string }
const parameterDrafts = computed<Partial<Record<'daily_dose' | 'package_amount', ParameterDraft>>>(() => {
  const value = dossier.value?.content.russian_alternatives?.parameter_drafts
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
  return value as unknown as Partial<Record<'daily_dose' | 'package_amount', ParameterDraft>>
})
const missingParameters = computed(() => parameters.filter(p => !values[p.key].trim()).map(p => p.label))
function prefillParameters() {
  for (const key of ['daily_dose', 'package_amount'] as const) {
    const item = parameterDrafts.value[key]
    if (!item || values[key]) continue
    if (values.dose_unit && values.dose_unit !== item.dose_unit) continue
    values[key] = item.value
    values.dose_unit = item.dose_unit
    Object.assign(evidence[key], emptyEvidence(), {
      source_record_id: item.source_record_id, unit: item.unit,
      range: item.value,
      assumption: 'Черновое наблюдение, требуется проверка применимости: ' + item.scope,
    })
    Object.assign(evidence.dose_unit, emptyEvidence(), {
      source_record_id: item.source_record_id, unit: item.dose_unit, range: item.dose_unit,
      assumption: 'Единица из чернового наблюдения; проверить обе размерности.',
    })
  }
}
const sensitivityResults = ref<{ parameter: string; value: string; annual_revenue: string }[]>([])
const scenarioNotes = ref<string[]>([])
const observationLabels: Record<string, string> = {
  population: 'Численность', prevalence: 'Распространённость', incidence: 'Заболеваемость',
  eligibility_share: 'Доля подходящих', access_share: 'Доступ', uptake_share: 'Назначения',
  annual_dropout_share: 'Годовое выбытие', daily_dose: 'Суточная доза',
  package_amount: 'Упаковка', net_price: 'Чистая цена', price_reference: 'Ценовой ориентир',
  launch_year: 'Год запуска', launch_month: 'Месяц запуска',
}
const histories = usePage<Scenario>(() => '/market/scenarios', () => ({ dossier_id: dossierId.value, kind: kind.value }))
const { items: versions, pending: versionsLoading, error: versionsError, offset, total, limit } = histories
const activeVersionIsOld = computed(() => selected.value && latest[kind.value] && selected.value.id !== latest[kind.value]?.id)

function scaledDecimal(value: string, places: number) {
  const [mantissa = '0', exponent = '0'] = value.toLowerCase().split('e')
  const [whole = '0', fraction = ''] = mantissa.split('.')
  const digits = whole + fraction
  const position = whole.length + Number(exponent) + places
  const left = (position <= 0 ? '0' : digits.slice(0, position).padEnd(position, '0')).replace(/^0+(?=\d)/, '')
  const right = (position < 0 ? '0'.repeat(-position) + digits : digits.slice(position)).replace(/0+$/, '')
  return right ? `${left}.${right}` : left
}

function numberText(value: string | number, label: string, minimum = 0, strict = false) {
  const text = String(value).trim().replace(',', '.')
  if (!/^\d+(\.\d+)?$/.test(text) || !Number.isFinite(Number(text))
    || (strict ? Number(text) <= minimum : Number(text) < minimum)) throw new Error(`Проверьте поле «${label}».`)
  return text
}

function integer(value: string | number, label: string, min = 0, max = Number.MAX_SAFE_INTEGER) {
  const result = Number(numberText(value, label, min))
  if (!Number.isSafeInteger(result) || result > max) throw new Error(`Проверьте поле «${label}».`)
  return result
}

function share(key: NumericKey) {
  const label = parameters.find(item => item.key === key)?.label || key
  const text = numberText(values[key], label)
  if (Number(text) > 100) throw new Error(`«${label}» должно быть от 0 до 100%.`)
  return scaledDecimal(text, -2)
}

function parameterEvidence(autoPlan = false) {
  return Object.fromEntries(evidenceParameters.map(({ key, label }) => {
    if (autoPlan && key === 'monthly_new_patients') {
      const source = evidence.uptake_share
      return [key, { assumption: 'Равномерное внедрение после запуска; расчёт программой.',
        date: source.date, responsible: source.responsible, range: 'План по доступной популяции',
        unit: 'чел./мес.', source_record_id: null, denominator: null }]
    }
    const source = evidence[key]
    if (!source.source_record_id.trim() && !source.assumption.trim()) throw new Error(`Добавьте источник или допущение: ${label}.`)
    if (!source.date || !source.responsible.trim() || !source.unit.trim() || !source.range.trim()
      || (key.endsWith('_share') && !source.denominator.trim())) {
      throw new Error(`Заполните обоснование параметра «${label}».`)
    }
    let range: unknown = source.range.trim()
    try { range = JSON.parse(source.range) } catch { /* Free-text ranges are valid JSON strings. */ }
    const item: Evidence = { source_record_id: source.source_record_id.trim() || null,
      assumption: source.assumption.trim() || null, date: source.date, range,
      responsible: source.responsible.trim(), unit: source.unit.trim(), denominator: source.denominator.trim() || null }
    return [key, item]
  }))
}

function prepareAssumptions() {
  // Explicit action only: complete metadata for user-entered values, never invent a value.
  const units: Record<NumericKey, string> = {
    population: 'чел.', eligibility_share: 'доля', access_share: 'доля', uptake_share: 'доля',
    monthly_dropout_share: 'доля/мес.', launch_year: 'год', launch_month: 'месяц',
    daily_dose: values.dose_unit.trim() ? values.dose_unit.trim() + '/сут' : '',
    package_amount: values.dose_unit.trim(), dose_unit: values.dose_unit.trim(), net_price: 'RUB/упаковка',
  }
  const denominators: Partial<Record<NumericKey, string>> = {
    eligibility_share: 'Исходная популяция', access_share: 'Подходящие пациенты',
    uptake_share: 'Пациенты с доступом', monthly_dropout_share: 'Пациенты на терапии в течение месяца',
  }
  const day = new Date().toISOString().slice(0, 10)
  const actor = currentUser.value?.username ?? ''
  for (const { key, share: isShare } of parameters) {
    if (!values[key].trim()) continue
    const e = evidence[key]
    if (!e.source_record_id && !e.assumption) e.assumption = 'Экспертное сценарное допущение; значение введено пользователем, не подтверждено источником.'
    if (!e.date) e.date = day
    if (!e.responsible) e.responsible = actor
    if (!e.unit) e.unit = units[key]
    if (!e.denominator) e.denominator = denominators[key] ?? ''
    if (!e.range) {
      const value = values[key].trim().replace(',', '.')
      const parsed = Number(value)
      e.range = isShare && Number.isFinite(parsed) ? String(parsed / 100) : values[key].trim()
    }
  }
  if (months.every(value => value.trim() !== '')) {
    const e = evidence.monthly_new_patients
    if (!e.source_record_id && !e.assumption) e.assumption = 'План новых пациентов задан пользователем.'
    if (!e.date) e.date = day
    if (!e.responsible) e.responsible = actor
    if (!e.unit) e.unit = 'чел./мес.'
    if (!e.range) e.range = 'Введённый план по 12 месяцам'
  }
  draftChanged.value = true
}

function marketInputs(autoPlan = false): Inputs {
  if (!values.dose_unit.trim()) throw new Error('Укажите единицу дозировки и упаковки.')
  return {
    population: integer(values.population, 'Численность пациентов'),
    eligibility_share: share('eligibility_share'), access_share: share('access_share'),
    uptake_share: share('uptake_share'), monthly_dropout_share: share('monthly_dropout_share'),
    launch_year: integer(values.launch_year, 'Год запуска', 1, 9999),
    launch_month: integer(values.launch_month, 'Месяц запуска', 1, 12),
    daily_dose: numberText(values.daily_dose, 'Суточная дозировка', 0, true),
    package_amount: numberText(values.package_amount, 'Количество вещества в упаковке', 0, true),
    dose_unit: values.dose_unit.trim(), net_price: numberText(values.net_price, 'Чистая цена упаковки'),
    currency: 'RUB', monthly_new_patients: autoPlan ? Array<number>(12).fill(0) : months.map((value, i) => integer(value, `Новые пациенты: ${monthLabels[i]}`)),
    parameter_evidence: parameterEvidence(autoPlan),
  }
}

function fill(scenario?: Scenario) {
  selected.value = scenario
  outcome.value = scenario && { formula_version: scenario.formula_version, results: scenario.results }
  const input = scenario?.inputs
  for (const { key, share: isShare } of parameters) {
    values[key] = !input ? '' : isShare ? scaledDecimal(String(input[key]), 2) : String(input[key])
  }
  months.splice(0, 12, ...Array.from({ length: 12 }, (_, index) => String(input?.monthly_new_patients[index] ?? '')))
  for (const { key } of evidenceParameters) {
    const item = input?.parameter_evidence[key]
    Object.assign(evidence[key], emptyEvidence(), item && {
      ...item, source_record_id: item.source_record_id ?? '', assumption: item.assumption ?? '',
      denominator: item.denominator ?? '', range: typeof item.range === 'string' ? item.range : toJson(item.range),
    })
  }
  const criteria = dossier.value?.content.target_cohort?.criteria
  if (!input && criteria && typeof criteria === 'object' && !Array.isArray(criteria)) {
    const { population, population_min, population_max, source_record_id, assumption, assessment_date, responsible } = (criteria as Record<string, unknown>)
    if (typeof population === 'number' && Number.isSafeInteger(population) && population >= 0) {
      values.population = String(population)
      Object.assign(evidence.population, {
        source_record_id: typeof source_record_id === 'string' ? source_record_id : '',
        assumption: typeof assumption === 'string' ? assumption : '',
        date: typeof assessment_date === 'string' ? assessment_date : '',
        responsible: typeof responsible === 'string' ? responsible : '',
        unit: 'чел.',
        range: typeof population_min === 'number' && typeof population_max === 'number'
          ? JSON.stringify([population_min, population_max]) : String(population),
      })
    }
  }
  if (!input) prefillParameters()
  error.value = ''
  issues.value = []
  draftChanged.value = false
  conflict.value = false
}

async function comparison() {
  const current = dossierId.value
  comparisonError.value = ''
  const results = await Promise.allSettled(kinds.map(scenarioKind => api<Page<Scenario>>('/market/scenarios', {
    query: { dossier_id: current, kind: scenarioKind, limit: 1 },
  })))
  if (current !== dossierId.value) return
  for (const [index, result] of results.entries()) {
    const scenarioKind = kinds[index]
    if (!scenarioKind) continue
    if (result.status === 'fulfilled') latest[scenarioKind] = result.value.items[0]
    else comparisonError.value = message(result.reason)
  }
}

async function loadVersion(id: string) {
  try {
    const current = dossierId.value
    const result = await api<Scenario>(`/market/scenarios/${id}`)
    if (current !== dossierId.value) return
    if (result.dossier_id !== current) throw new Error('Сценарий относится к другому досье.')
    if (kind.value !== result.kind) { kind.value = result.kind; void histories.load(true) }
    fill(result)
  } catch (cause) { error.value = message(cause) }
}

function selectKind(next: Kind) {
  kind.value = next
  fill(latest[next])
  void histories.load(true)
}

async function load() {
  const current = dossierId.value
  loading.value = true
  loadError.value = ''
  comparisonError.value = ''
  dossier.value = undefined
  showCohort.value = false
  sensitivityResults.value = []
  scenarioNotes.value = []
  sourceRecords.value = []
  fill()
  for (const key of kinds) delete latest[key]
  try {
    const result = await api<Dossier>(`/dossiers/${current}`)
    if (current !== dossierId.value) return
    dossier.value = result
    void api<Page<Schema<'SourceRecordSummary'>>>(`/snapshots/${result.snapshot_id}/records`, {
      query: { limit: 100 },
    }).then(
      result => { if (dossierId.value === current) sourceRecords.value = result.items },
      () => undefined,
    )
    await comparison()
    if (current !== dossierId.value) return
    const versionId = route.query.scenario
    if (typeof versionId === 'string') await loadVersion(versionId)
    else selectKind('base')
    await histories.load(true)
  } catch (cause) { if (current === dossierId.value) loadError.value = message(cause) }
  finally { if (current === dossierId.value) loading.value = false }
}
watch(dossierId, () => void load(), { immediate: true })
watch(() => route.query.scenario, value => { if (typeof value === 'string' && !loading.value) void loadVersion(value) })

async function submit() {
  if (!canWrite.value) return
  const mode = submitMode.value
  pending.value = true
  error.value = ''
  issues.value = []
  conflict.value = false
  try {
    const inputs = marketInputs()
    if (mode === 'calculate') {
      outcome.value = await api<Outcome>('/market/calculate', { method: 'POST',
        body: { dossier_id: dossierId.value, kind: kind.value, inputs } })
      draftChanged.value = false
    } else {
      const current = selected.value
      const body = current ? { inputs, reason: reason.value.trim() }
        : { dossier_id: dossierId.value, kind: kind.value, inputs }
      const result = await api<Scenario>(current ? `/market/scenarios/${current.id}` : '/market/scenarios', {
        method: current ? 'PATCH' : 'POST', body,
      })
      reason.value = ''
      fill(result)
      await comparison()
      await histories.load(true)
    }
  } catch (cause) { issues.value = fieldIssues(cause)
    error.value = message(cause); conflict.value = cause instanceof ApiError && cause.status === 409 }
  finally { pending.value = false; submitMode.value = 'calculate' }
}

async function prepareScenarios() {
  if (!canWrite.value || !dossier.value?.cohort_id) return
  pending.value = true
  error.value = ''
  issues.value = []
  try {
    const inputs = marketInputs(true)
    const result = await api<{ scenarios: Scenario[]; sensitivity: typeof sensitivityResults.value; limitations: string[] }>(
      '/market/scenarios/prepare', { method: 'POST', body: {
        dossier_id: dossierId.value, inputs,
        reason: reason.value.trim() || 'Формирование трёх сценариев по введённым диапазонам и равномерному плану внедрения',
      } })
    for (const row of result.scenarios) latest[row.kind] = row
    sensitivityResults.value = result.sensitivity
    scenarioNotes.value = result.limitations
    selectKind('base')
    await histories.load(true)
  } catch (cause) {
    issues.value = fieldIssues(cause)
    error.value = message(cause)
  } finally { pending.value = false }
}

function applyObservation(item: EconomicObservation) {
  // The user explicitly selects a draft. Do not equate references with confirmed parameters.
  const key = item.key as NumericKey
  if (!parameters.some(p => p.key === key) || !item.evidence[0]) return
  if (!['daily_dose', 'package_amount'].includes(key) && item.country !== 'RU') {
    error.value = 'Зарубежное значение нельзя автоматически переносить на российский рынок.'
    return
  }
  if (['population','eligibility_share','access_share','uptake_share','net_price','launch_year','launch_month'].includes(key)) {
    error.value = 'Для данного параметра требуется вручную подтвердить соответствие когорте, знаменатель или сценарное допущение.'
    return
  }
  const value = item.value.replace(/[ \u00a0\u202f]/g, '').replace(',', '.')
  if (!/^\d+(\.\d+)?$/.test(value)) return
  values[key] = value
  Object.assign(evidence[key], emptyEvidence(), {
    source_record_id: item.evidence[0].source_record_id,
    assumption: 'Черновое извлечение из источника; требуется экспертная сверка: ' + item.scope,
    unit: item.unit, denominator: item.denominator ?? '',
    range: value,
  })
  draftChanged.value = true
}

async function exportFile(format: 'xlsx') {
  if (!selected.value) return
  pending.value = true
  error.value = ''
  issues.value = []
  try { await download('market_scenario', selected.value.id, format) }
  catch (cause) { error.value = message(cause) }
  finally { pending.value = false }
}

function exact(value: number | string) {
  const [whole, fraction] = String(value).split('.')
  return (whole ?? '').replace(/\B(?=(\d{3})+(?!\d))/g, '\u202f') + (fraction ? `,${fraction}` : '')
}
const charts = computed(() => {
  const results = outcome.value?.results.months ?? []
  return {
    patients: results.map(item => ({ label: monthLabels[item.month - 1] || String(item.month), value: item.closing, description: exact(item.closing) })),
    revenue: results.map(item => ({ label: monthLabels[item.month - 1] || String(item.month), value: item.revenue, description: `${exact(item.revenue)} ₽` })),
    comparison: kinds.map(key => ({ label: scenarioKinds[key], value: latest[key]?.results.annual_revenue ?? null,
      description: latest[key] ? `${exact(latest[key]!.results.annual_revenue)} ₽` : 'Нет сохранённой версии' })),
  }
})
</script>

<template>
  <div>
    <RouterLink class="muted" :to="`/dossiers/${dossierId}`">← Досье</RouterLink>
    <header class="page-head"><div><h1>Экономическая модель</h1><p class="muted">Потенциальный спрос и выручка на российском рынке</p></div></header>
    <p v-if="loading" class="notice" role="status">Загружаем сценарии…</p>
    <div v-else-if="loadError" class="notice error" role="alert">{{ loadError }} <button @click="load">Повторить</button></div>
    <template v-else-if="dossier">
      <div v-if="!dossier.cohort_id" class="notice">
        <p>Для сохранения расчёта нужна российская целевая когорта. Можно подготовить её прямо здесь.</p>
        <button v-if="canWrite && dossier.status !== 'published'" type="button" @click="showCohort = !showCohort">{{ showCohort ? 'Скрыть форму' : 'Подготовить целевую когорту' }}</button>
      </div>
      <TargetCohortForm v-if="showCohort && canWrite" :dossier="dossier" @saved="value => { dossier = value; showCohort = false; if (!draftChanged) fill(selected) }" />
      <section class="panel market-section">
        <h2>Готовность расчёта</h2>
        <p v-if="!observations.length" class="muted">В этом выпуске нет подтверждаемых числовых экономических наблюдений. Это пробел данных, не нулевая потребность.</p>
        <p v-if="missingParameters.length" class="muted">Не заполнены: {{ missingParameters.join(', ') }}.</p>
        <p v-if="Object.keys(parameterDrafts).length" class="muted">Однозначные дозы и упаковки перенесены в редактируемый черновик. Проверьте источник, дату, применимость и ответственного перед расчётом.</p>
      </section>
      <section v-if="observations.length" class="panel market-section">
        <h2>Экономические сведения из исследования</h2>
        <p class="muted">Черновые наблюдения с цитатами. Зарубежные цены, частота среди новорождённых и доли других когорт не являются готовыми российскими параметрами.</p>
        <div class="table-wrap"><table>
          <thead><tr><th>Параметр</th><th>Значение</th><th>Контекст и источник</th><th>Действие</th></tr></thead>
          <tbody><tr v-for="(item, index) in observations" :key="index">
            <td>{{ observationLabels[item.key] || item.key }}</td>
            <td>{{ item.value }} {{ item.unit }} · {{ item.country }}</td>
            <td><span v-if="item.observation_scope === 'disease'" class="muted">Общее по заболеванию · </span>{{ item.scope }}<span v-if="item.denominator"> · {{ item.denominator }}</span>
              <details><summary>Цитата</summary><p>{{ item.evidence[0]?.quote }}</p><small>{{ item.evidence[0]?.source_record_id }}</small></details>
            </td>
            <td><button v-if="canWrite && ['daily_dose', 'package_amount'].includes(item.key)" type="button" @click="applyObservation(item)">В черновик</button><span v-else class="muted">Проверить</span></td>
          </tr></tbody>
        </table></div>
      </section>
      <section class="panel market-section">
        <h2>Сценарии и версии</h2>
        <div class="toolbar">
          <button v-for="scenarioKind in kinds" :key="scenarioKind" type="button" :aria-pressed="kind === scenarioKind"
            :disabled="pending" @click="selectKind(scenarioKind)">{{ scenarioKinds[scenarioKind] }}</button>
        </div>
        <div class="toolbar" v-if="selected">
          <span class="badge">Версия {{ selected.version }} · {{ dateLabel(selected.created_at) }}</span>
          <button type="button" :disabled="pending" @click="exportFile('xlsx')">Скачать Excel</button>
        </div>
        <p v-if="versionsLoading" class="muted" role="status">Загружаем версии…</p>
        <div v-else-if="versionsError" class="notice error" role="alert">{{ versionsError }} <button type="button" @click="histories.load()">Повторить</button></div>
        <template v-else-if="versions.length">
          <div class="toolbar"><button v-for="item in versions" :key="item.id" type="button" :disabled="pending"
            :aria-pressed="selected?.id === item.id" @click="loadVersion(item.id)">v{{ item.version }} · {{ dateLabel(item.created_at) }}</button></div>
          <PageNav :offset="offset" :limit="limit" :total="total" :pending="versionsLoading" @turn="histories.turn" />
        </template>
        <p v-else class="muted">У этого сценария пока нет сохранённых версий.</p>
      </section>
      <div v-if="error" class="notice error" role="alert">
        {{ error }}
        <button v-if="conflict" type="button" @click="comparison().then(() => selectKind(kind))">Загрузить актуальную версию</button>
      </div>
      <section v-if="sensitivityResults.length" class="panel market-section">
        <h2>Чувствительность базового сценария</h2>
        <p class="muted">Меняется только один параметр, остальные фиксированы. Оценки не являются прогнозом цен.</p>
        <div class="table-wrap"><table><thead><tr><th>Параметр</th><th>Значение</th><th>Выручка, ₽</th></tr></thead>
          <tbody><tr v-for="(item, i) in sensitivityResults" :key="i"><td>{{ observationLabels[item.parameter] || item.parameter }}</td><td>{{ item.value }}</td><td>{{ exact(item.annual_revenue) }}</td></tr></tbody></table></div>
        <p v-for="note in scenarioNotes" :key="note" class="muted">{{ note }}</p>
      </section>
      <section v-if="outcome" class="panel market-section" aria-live="polite">
        <h2>Результаты расчёта</h2>
        <p class="muted">Версия формулы {{ outcome.formula_version }}<span v-if="draftChanged"> · Параметры изменены, требуется пересчёт</span></p>
        <div class="market-metrics">
          <div><small>Подходящая популяция</small><strong>{{ exact(outcome.results.eligible) }}</strong></div>
          <div><small>Доступная популяция</small><strong>{{ exact(outcome.results.accessible) }}</strong></div>
          <div><small>Уникальных пациентов</small><strong>{{ exact(outcome.results.unique_patients) }}</strong></div>
          <div><small>Пациенто-дней</small><strong>{{ exact(outcome.results.months.reduce((sum, item) => sum + item.patient_days, 0)) }}</strong></div>
          <div><small>Эквивалентов упаковок</small><strong>{{ exact(outcome.results.annual_packs) }}</strong></div>
          <div><small>Годовая выручка</small><strong>{{ exact(outcome.results.annual_revenue) }} ₽</strong></div>
        </div>
        <div class="chart-grid">
          <BarChart title="Пациенты на конец месяца" :items="charts.patients" />
          <BarChart title="Выручка по месяцам" :items="charts.revenue" />
        </div>
        <div class="table-wrap"><table>
          <thead><tr><th>Месяц</th><th>На начало</th><th>Новые</th><th>Выбыли</th><th>На конец</th><th>Пациенто-дни</th><th>Упаковки</th><th>Выручка, ₽</th></tr></thead>
          <tbody><tr v-for="item in outcome.results.months" :key="item.month">
            <td>{{ monthLabels[item.month - 1] }}</td><td>{{ exact(item.opening) }}</td><td>{{ exact(item.new) }}</td>
            <td>{{ exact(item.discontinued) }}</td><td>{{ exact(item.closing) }}</td><td>{{ exact(item.patient_days) }}</td>
            <td>{{ exact(item.packs) }}</td><td>{{ exact(item.revenue) }}</td>
          </tr></tbody>
        </table></div>
        <ul v-if="outcome.results.assumptions.length">
          <li v-for="note in outcome.results.assumptions" :key="note">{{ note }}</li>
        </ul>
      </section>
      <section class="panel market-section">
        <h2>Сравнение сохранённых сценариев</h2>
        <div v-if="comparisonError" class="notice error" role="alert">{{ comparisonError }} <button type="button" @click="comparison">Повторить</button></div>
        <p v-if="!Object.values(latest).some(Boolean)" class="muted">Сохраните результаты хотя бы одного сценария для сравнения.</p>
        <template v-else>
          <BarChart title="Годовая выручка по актуальным версиям" :items="charts.comparison" />
          <div class="market-metrics scenario-metrics"><div v-for="item in charts.comparison" :key="item.label"><small>{{ item.label }}</small><strong>{{ item.description }}</strong></div></div>
        </template>
      </section>
      <section class="panel">
        <h2>Параметры расчёта</h2>
        <p v-if="!canWrite" class="notice">Доступ только для чтения. Изменять и пересчитывать сценарии может владелец исследования.</p>
        <form v-if="canWrite" @submit.prevent="submit" @input="draftChanged = true">
          <div class="fields">
            <label v-for="param in parameters" :key="param.key">
              {{ param.label }}<span v-if="param.share" class="muted">, % от 0 до 100</span>
              <input v-model="values[param.key]" :inputmode="param.inputMode" required>
              <FieldIssue :issues="issues" :path="param.key" />
            </label>
          </div>
          <div class="notice">
            <p>Для автоматической подготовки трёх сценариев заполните основные параметры, источники и диапазоны вида {"min":0.1,"max":0.4} (доли от 0 до 1). План новых пациентов будет рассчитан равномерно после запуска. Если диапазон не задан численно, значение останется одинаковым во всех сценариях.</p>
            <button type="button" :disabled="pending || !dossier.cohort_id" @click="prepareScenarios">Сформировать и сохранить 3 сценария</button>
          </div>
          <h3>Новые пациенты по месяцам</h3>
          <div class="month-inputs">
            <label v-for="(month, index) in monthLabels" :key="month">{{ month }}
              <input v-model="months[index]" inputmode="numeric" required>
              <FieldIssue :issues="issues" :path="['monthly_new_patients', index]" />
            </label>
          </div>
          <h3>Источники и допущения</h3>
          <div class="notice">
            <p>Если подтверждённых рыночных данных нет, можно вручную ввести сценарные предположения. Программа не подставляет вымышленные значения; заполните числа и явно отметьте их как экспертные допущения.</p>
            <button type="button" :disabled="pending" @click="prepareAssumptions">Заполнить недостающие обоснования введённых значений</button>
          </div>
          <datalist id="market-evidence-records"><option v-for="record in sourceRecords" :key="record.id" :value="record.id">{{ record.title || record.external_id }}</option></datalist>
          <details v-for="param in evidenceParameters" :key="param.key" class="parameter">
            <summary>{{ param.label }} <span v-if="evidence[param.key].date" class="muted">· {{ dateLabel(evidence[param.key].date) }}</span></summary>
            <div class="fields">
              <label>Источник из среза (ID)<input v-model="evidence[param.key].source_record_id" list="market-evidence-records"></label>
              <label>Экспертное допущение<input v-model="evidence[param.key].assumption"></label>
              <label>Дата оценки<input v-model="evidence[param.key].date" type="date"></label>
              <label>Диапазон<input v-model="evidence[param.key].range"></label>
              <label>Единица измерения<input v-model="evidence[param.key].unit"></label>
              <label>Ответственный<input v-model="evidence[param.key].responsible"></label>
              <label v-if="param.key.endsWith('_share')">Знаменатель доли<input v-model="evidence[param.key].denominator"></label>
            </div>
          </details>
          <div v-if="selected && !activeVersionIsOld" class="fields revision-fields">
            <label>Причина изменения<input v-model="reason"></label>
          </div>
          <p v-if="activeVersionIsOld" class="muted">Для сохранения новой версии откройте последнюю версию сценария.</p>
          <div v-if="error" class="notice error" role="alert">{{ error }}</div>
          <div class="toolbar market-actions">
            <button class="primary" type="submit" :disabled="pending || !dossier.cohort_id" @click="submitMode = 'calculate'">{{ pending ? 'Обрабатываем…' : 'Пересчитать' }}</button>
            <button type="submit" :disabled="pending || !dossier.cohort_id || activeVersionIsOld || (selected && !reason.trim())"
              @click="submitMode = 'save'">{{ selected ? 'Сохранить новую версию' : 'Сохранить сценарий' }}</button>
          </div>
        </form>
      </section>
    </template>
  </div>
</template>

<style scoped>
.market-section {margin-bottom:1rem;}
.market-metrics {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(11rem,100%),1fr));gap:.7rem;margin:1rem 0;}
.market-metrics div {background:#f3f8f8;border-radius:8px;padding:.8rem;display:grid;gap:.4rem;}
.market-metrics strong {font-size:1.18rem;}
.scenario-metrics strong {font-size:.95rem;}
.chart-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(22rem,100%),1fr));gap:1.25rem;margin:1.25rem 0;}
.month-inputs {display:grid;grid-template-columns:repeat(auto-fit,minmax(5rem,1fr));gap:.65rem;margin-bottom:1rem;}
.month-inputs label {display:grid;gap:.3rem;}
.parameter {border:1px solid var(--line,#dce6e8);border-radius:8px;padding:.6rem .75rem;margin-bottom:.5rem;}
.parameter summary {cursor:pointer;}
.parameter .fields {margin-top:.75rem;}
.revision-fields,.market-actions {margin-top:1rem;}
[aria-pressed="true"] {font-weight:700;border-color:#136a6c;}
</style>
