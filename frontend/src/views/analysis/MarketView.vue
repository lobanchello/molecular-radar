<script setup lang="ts">
import RussianDateInput from '../../components/RussianDateInput.vue'
import { useRunWrite } from '../../api/ownership'
import { computed, nextTick, onScopeDispose, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute } from 'vue-router'
import { ApiError, api, currentUser, download, type Page } from '../../api/client'
import { listAll } from '../../api/monitoring'
import BarChart from './BarChart.vue'
import EvidenceRecord from './EvidenceRecord.vue'
import FieldIssue from './FieldIssue.vue'
import TargetCohortForm from './TargetCohortForm.vue'
import PageNav from './PageNav.vue'
import { dateLabel, fieldIssues, message, scenarioKinds, usePage, type Dossier, type Scenario, type Schema } from './data'

const route = useRoute()
const dossierId = computed(() => String(route.params.dossierId))
type Kind = Scenario['kind']
type Inputs = Schema<'MarketInputs-Input'>
type Evidence = Schema<'ParameterEvidence'>
type Outcome = Schema<'CalculationResult'>
type NumericKey = Exclude<keyof Inputs, 'mode' | 'currency' | 'monthly_new_patients' | 'parameter_evidence'>
const parameters: { key: NumericKey; label: string; inputMode: 'text' | 'numeric' | 'decimal'; share?: boolean }[] = [
  { key: 'population', label: 'Исходная популяция', inputMode: 'numeric' },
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
type Origin = NonNullable<Evidence['origin']>
type EvidenceKey = NumericKey | 'monthly_new_patients'
type Bound = { min: string; max: string; basis: string }
const ranged = parameters.filter(p => !['package_amount', 'dose_unit'].includes(p.key))
const freshRange = (): Bound => ({ min: '', max: '', basis: '' })
const ranges = reactive(Object.fromEntries(ranged.map(({ key }) => [key, freshRange()]))) as Partial<Record<NumericKey, Bound>>
const emptyEvidence = () => ({
  source_record_id: '', assumption: '', date: '', responsible: '', unit: '', denominator: '',
  origin: 'user' as Origin, confirmed: false, source_date: '', geography: '', context: '',
})
const evidence = reactive(Object.fromEntries(evidenceParameters.map(({ key }) => [key, emptyEvidence()]))) as Record<EvidenceKey, ReturnType<typeof emptyEvidence>>
const mode = ref<NonNullable<Inputs['mode']>>('forecast')
const autoPlan = ref(true)
const forecastConfirmation = ref(false)
const originLabels: Record<Origin, string> = {
  source: 'Сведения источника', user_verified: 'Проверено пользователем', user: 'Пользовательское допущение',
  expert: 'Экспертное допущение', ai: 'Допущение ИИ', derived: 'Расчётное значение',
  price_reference: 'Ценовой ориентир', legacy: 'Сохранённое обоснование',
}
const hints: Record<NumericKey, string> = {
  population: 'Начальная численность в заданной географии до применения долей. Если оценка уже относится к целевой когорте, доля подходящих составляет 100%.',
  eligibility_share: 'Доля исходной популяции, соответствующая критериям целевой когорты.',
  access_share: 'Доля подходящих пациентов, имеющих доступ к терапии.',
  uptake_share: 'Доля пациентов с доступом, которых планируется подключить за год.',
  monthly_dropout_share: 'Доля лечащихся в течение месяца, прекративших лечение к его концу.',
  launch_year: 'Календарный год, за который считается выручка.',
  launch_month: 'Первый месяц подключения пациентов. Январь — 1, декабрь — 12.',
  daily_dose: 'Расход действующего вещества на пациента за сутки.',
  package_amount: 'Общее количество вещества в упаковке в той же единице, что и суточная доза.',
  dose_unit: 'Единица учёта действующего вещества, например мг. Для двух полей используется одна и та же единица.',
  net_price: 'Выручка за упаковку в рублях. Отметьте ценовой ориентир или собственное допущение отдельно.',
}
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
const steps = ['Целевая когорта', 'Пациенты и доступность', 'Препарат и запуск', 'Сценарии и основания', 'Результаты']
const step = ref(0)
const cohortChanged = ref(false)
const preview = ref(false)
const stepError = ref('')
const stepHeading = ref<HTMLElement>()
const patients = parameters.filter(({ key }) => key === 'population' || key.endsWith('_share'))
const treatment = parameters.filter(parameter => !patients.includes(parameter))
const stepParameters = computed(() => step.value === 1 ? patients : treatment)
let loadRequest: AbortController | undefined
let versionRequest: AbortController | undefined
let writeRequest: AbortController | undefined
const dirty = () => draftChanged.value || cohortChanged.value
const confirmLeave = () => !dirty() || window.confirm('Есть несохранённые изменения. Покинуть страницу?')
onBeforeRouteLeave(confirmLeave)
onBeforeRouteUpdate((to, from) => to.params.dossierId === from.params.dossierId || confirmLeave())
function beforeUnload(event: BeforeUnloadEvent) {
  if (dirty()) event.preventDefault()
}
window.addEventListener('beforeunload', beforeUnload)
onScopeDispose(() => {
  window.removeEventListener('beforeunload', beforeUnload)
  loadRequest?.abort()
  versionRequest?.abort()
  writeRequest?.abort()
})

function checkParameters(group: typeof parameters) {
  for (const { key, label, share: isShare } of group) {
    if (!values[key].trim()) throw new Error(`Заполните поле «${label}».`)
    if (isShare) share(key)
    else if (key === 'population') integer(values[key], label)
    else if (key === 'launch_year') integer(values[key], label, 1, 9999)
    else if (key === 'launch_month') integer(values[key], label, 1, 12)
    else if (key !== 'dose_unit') numberText(values[key], label, 0, key !== 'net_price')
  }
}
function go(next: number, validate = true) {
  stepError.value = ''
  if (validate && next > step.value) {
    try {
      if (!dossier.value?.cohort_id && next < 4) throw new Error('Сначала сохраните целевую когорту.')
      if (next >= 2 && next < 4) checkParameters(patients)
      if (next === 3) checkParameters(treatment)
    } catch (cause) {
      stepError.value = message(cause)
      return
    }
  }
  step.value = next
  void nextTick(() => stepHeading.value?.focus())
}
function showIssues() {
  const keys = issues.value.flatMap(issue => issue.field)
  const target = issues.value.some(issue => issue.field.includes('parameter_evidence')) ? 3
    : patients.some(parameter => keys.includes(parameter.key)) ? 1
    : treatment.some(parameter => keys.includes(parameter.key)) ? 2 : 3
  go(target, false)
  void nextTick(() => {
    const field = document.querySelector<HTMLElement>('#market-parameters [aria-invalid="true"]')
    field?.closest('details')?.setAttribute('open', '')
    field?.focus()
  })
}
function clearIssue(key: string) {
  issues.value = issues.value.filter(issue => !issue.field.includes(key))
  stepError.value = ''
}
function cohortSaved(value: Dossier) {
  dossier.value = value
  showCohort.value = false
  cohortChanged.value = false
  stepError.value = ''
  if (!draftChanged.value) fill(selected.value)
}
async function rebaseDraft() {
  await comparison(loadRequest?.signal)
  const current = latest[kind.value]
  if (!current || comparisonError.value) return
  selected.value = current
  outcome.value = { formula_version: current.formula_version, results: current.results }
  preview.value = false
  conflict.value = false
  error.value = `Загружена версия ${current.version}. Ваши правки сохранены в форме. Проверьте их перед повторным сохранением.`
  await histories.load(true)
}

type EconomicObservation = {
  key: string; value: string; unit: string; denominator: string | null; scope: string; country: string;
  observation_scope?: string; origin?: Origin; date?: string | null; observed_date?: string | null;
  evidence: { source_record_id: string; quote: string }[];
}
const observations = computed<EconomicObservation[]>(() => {
  const values = dossier.value?.content.russian_alternatives?.market_observations
  return Array.isArray(values) ? values as unknown as EconomicObservation[] : []
})
type ParameterDraft = {
  value: string; dose_unit?: string | null; unit: string; source_record_id: string; quote: string; scope: string;
  status?: string; date?: string | null; country?: string; denominator?: string | null; origin?: Origin;
}
type PrefillKey = 'population' | 'daily_dose' | 'package_amount' | 'net_price'
const parameterDrafts = computed<Partial<Record<PrefillKey, ParameterDraft>>>(() => {
  const value = dossier.value?.content.russian_alternatives?.parameter_drafts
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
  return value as unknown as Partial<Record<PrefillKey, ParameterDraft>>
})
const missingParameters = computed(() => parameters.filter(p => !values[p.key].trim()).map(p => p.label))
const missingVerification = computed(() => parameters.filter(({key}) => {
  const item = evidence[key]
  return !item.confirmed || !['source','derived','user_verified'].includes(item.origin)
    || (['source','derived'].includes(item.origin) && !item.source_record_id)
    || (['population','net_price'].includes(key) && item.geography !== 'RU')
}).map(p => p.label))
const evidenceFields = computed(() => evidenceParameters.filter(({key}) => !autoPlan.value || key !== 'monthly_new_patients'))
const sensitivityResults = ref<{ parameter: string; value: string; annual_revenue: string; delta: string }[]>([])
const scenarioNotes = ref<string[]>([])
const observationLabels: Record<string, string> = {
  ...Object.fromEntries(parameters.map(({key, label}) => [key, label])),
  prevalence: 'Распространённость', incidence: 'Заболеваемость', age_structure: 'Возрастная структура',
  annual_dropout_share: 'Годовое выбытие', price_reference: 'Ценовой ориентир',
  treatment_duration: 'Длительность терапии', procurement_volume: 'Объём закупок',
}
const day = () => new Date().toISOString().slice(0, 10)
const sourceLabel = (recordId: string) => {
  const record = sourceRecords.value.find(item => item.id === recordId)
  return record?.title || record?.external_id || 'Документ из среза'
}
const hasRecord = (recordId: string) => sourceRecords.value.some(item => item.id === recordId)
const countryLabel = (value: string) => ({RU: 'Россия', US: 'США', JP: 'Япония', CN: 'Китай', unknown: 'География неизвестна', other: 'Другая страна'} as Record<string, string>)[value] ?? 'География неизвестна'
function markEdited(key: EvidenceKey, valueChanged = false) {
  const item = evidence[key]
  clearIssue(key)
  item.confirmed = false
  forecastConfirmation.value = false
  if (valueChanged && item.source_record_id) {
    Object.assign(item, { source_record_id: '', origin: 'user', assumption: '', source_date: '', context: '' })
  }
  draftChanged.value = true
}

function applyDraft(key: PrefillKey, item: ParameterDraft) {
  const actor = currentUser.value?.username ?? ''
  if (item.dose_unit && values.dose_unit && values.dose_unit !== item.dose_unit) {
    error.value = 'Приведите дозу и количество в упаковке к одной единице перед переносом.'
    return
  }
  values[key] = item.value
  Object.assign(evidence[key], emptyEvidence(), {
    source_record_id: item.source_record_id, unit: item.unit, date: day(),
    source_date: item.date ?? '', origin: item.origin || 'source', geography: item.country ?? '',
    context: item.scope, denominator: item.denominator ?? '', responsible: actor,
  })
  if (item.dose_unit) {
    values.dose_unit = item.dose_unit
    Object.assign(evidence.dose_unit, evidence[key], { unit: item.dose_unit })
  }
  if (ranges[key]) Object.assign(ranges[key], freshRange())
  forecastConfirmation.value = false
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
  if (!/^[+-]?\d+(?:\.\d+)?$/.test(text) || !Number.isFinite(Number(text))) {
    throw new Error(`«${label}». Укажите число с точкой или запятой.`)
  }
  if (strict && Number(text) <= minimum) throw new Error(`${label} должна быть больше нуля.`)
  if (Number(text) < minimum) {
    if (label === 'Чистая цена упаковки, ₽' || label === 'Чистая цена упаковки') throw new Error('Цена упаковки не может быть отрицательной.')
    throw new Error(`«${label}». Укажите число не меньше ${minimum}.`)
  }
  return text.replace(/^\+/, '').replace(/^-0(?=\.0+$|$)/, '0')
}

function integer(value: string | number, label: string, min = 0, max = Number.MAX_SAFE_INTEGER) {
  const result = Number(numberText(value, label, min))
  if (!Number.isSafeInteger(result) || result > max) throw new Error(`«${label}». Укажите целое число от ${min} до ${max}.`)
  return result
}

function share(key: NumericKey) {
  const label = parameters.find(item => item.key === key)?.label || key
  const text = numberText(values[key], label, -10000)
  if (Number(text) < 0 || Number(text) > 100) throw new Error(`«${label}». Укажите долю от 0 до 100%.`)
  return scaledDecimal(text, -2)
}

function parameterRange(key: EvidenceKey, label: string) {
  if (key === 'monthly_new_patients') return 'План по 12 месяцам'
  const value = values[key].trim().replace(',', '.')
  if (mode.value !== 'forecast') return value
  const range = ranges[key]
  if (!range?.min && !range?.max) return value
  if (!range?.min || !range.max) throw new Error(`Укажите обе границы для поля «${label}».`)
  const isShare = parameters.some(p => p.key === key && p.share)
  const lower = numberText(range.min, label)
  const upper = numberText(range.max, label)
  if (Number(lower) > Number(value) || Number(upper) < Number(value) || (isShare && Number(upper) > 100)) {
    throw new Error(`Базовое значение «${label}» должно лежать внутри диапазона.`)
  }
  return isShare ? { min: scaledDecimal(lower, -2), max: scaledDecimal(upper, -2) } : { min: lower, max: upper }
}

function parameterEvidence(automatic: boolean) {
  return Object.fromEntries(evidenceParameters.filter(({key}) => !automatic || key !== 'monthly_new_patients').map(({ key, label }) => {
    const source = evidence[key]
    if (!source.source_record_id && !source.assumption.trim()) throw new Error(`Добавьте источник или допущение для поля «${label}».`)
    if (!source.date || !source.responsible.trim() || !source.unit.trim()
      || (key.endsWith('_share') && !source.denominator.trim())) {
      throw new Error(`Заполните обоснование параметра «${label}».`)
    }
    const item: Evidence = {
      source_record_id: source.source_record_id || null, source_date: source.source_date || null,
      assumption: source.assumption.trim() || null, date: source.date, range: parameterRange(key, label),
      responsible: source.responsible.trim(), unit: source.unit.trim(), denominator: source.denominator.trim() || null,
      origin: source.origin, confirmed: source.confirmed, geography: source.geography.trim() || null,
      context: source.context.trim() || null,
      range_basis: key !== 'monthly_new_patients' && mode.value === 'forecast' && ranges[key]?.min
        ? (ranges[key]?.basis || 'Диапазон задан пользователем') : null,
    }
    return [key, item]
  }))
}

function prepareAssumptions() {
  const units: Record<EvidenceKey, string> = {
    population: 'чел.', eligibility_share: 'доля', access_share: 'доля', uptake_share: 'доля',
    monthly_dropout_share: 'доля/мес.', launch_year: 'год', launch_month: 'месяц',
    daily_dose: values.dose_unit.trim() ? values.dose_unit.trim() + '/сут' : '',
    package_amount: values.dose_unit.trim(), dose_unit: values.dose_unit.trim(), net_price: 'RUB/упаковка',
    monthly_new_patients: 'чел./мес.',
  }
  const denominators: Partial<Record<EvidenceKey, string>> = {
    eligibility_share: 'Исходная популяция', access_share: 'Подходящие пациенты',
    uptake_share: 'Пациенты с доступом', monthly_dropout_share: 'Пациенты на терапии в течение месяца',
  }
  for (const { key } of evidenceFields.value) {
    if (key === 'monthly_new_patients' ? months.some(value => value.trim() === '') : !values[key].trim()) continue
    const e = evidence[key]
    if (!e.source_record_id && !e.assumption) e.assumption = 'Значение введено пользователем для прогноза.'
    if (!e.date) e.date = day()
    if (!e.responsible) e.responsible = currentUser.value?.username ?? ''
    if (!e.unit) e.unit = units[key]
    if (!e.denominator) e.denominator = denominators[key] ?? ''
    if (!e.geography && !e.source_record_id) e.geography = 'RU'
  }
  draftChanged.value = true
}

function proposeRanges() {
  for (const { key, share: isShare } of ranged) {
    const range = ranges[key]
    if (!range || range.min || range.max || !values[key].trim() || key === 'launch_year' || key === 'launch_month') continue
    const base = Number(values[key].replace(',', '.'))
    if (!Number.isFinite(base) || base < 0 || (isShare && base > 100)) continue
    const low = base * .8
    const high = isShare ? Math.min(100, base * 1.2) : base * 1.2
    range.min = String(key === 'population' ? Math.floor(low) : Number(low.toPrecision(10)))
    range.max = String(key === 'population' ? Math.ceil(high) : Number(high.toPrecision(10)))
    range.basis = 'Сценарное отклонение ±20% от базы с учётом допустимых границ'
  }
  draftChanged.value = true
  forecastConfirmation.value = false
}

function marketInputs(automatic = autoPlan.value): Inputs {
  if (missingParameters.value.length) throw new Error('Заполните параметры: ' + missingParameters.value.join(', ') + '.')
  if (mode.value === 'evidence' && missingVerification.value.length) {
    throw new Error('Нужны проверенные исходные данные: ' + missingVerification.value.join(', ') + '.')
  }
  if (mode.value === 'forecast' && !forecastConfirmation.value) throw new Error('Подтвердите параметры и допущения прогнозного расчёта.')
  const basis = parameterEvidence(automatic)
  if (automatic && basis.uptake_share) basis.monthly_new_patients = {
    ...basis.uptake_share, source_record_id: null, denominator: null, origin: 'derived', unit: 'чел./мес.',
    range: 'Равномерное подключение в месяцы после запуска',
    assumption: 'План рассчитывается из численности, долей доступа и проникновения.',
  }
  return {
    mode: mode.value,
    population: integer(values.population, 'Численность пациентов'),
    eligibility_share: share('eligibility_share'), access_share: share('access_share'),
    uptake_share: share('uptake_share'), monthly_dropout_share: share('monthly_dropout_share'),
    launch_year: integer(values.launch_year, 'Год запуска', 1, 9999),
    launch_month: integer(values.launch_month, 'Месяц запуска', 1, 12),
    daily_dose: numberText(values.daily_dose, 'Суточная дозировка', 0, true),
    package_amount: numberText(values.package_amount, 'Количество вещества в упаковке', 0, true),
    dose_unit: values.dose_unit.trim(), net_price: numberText(values.net_price, 'Чистая цена упаковки'),
    currency: 'RUB', monthly_new_patients: automatic ? Array<number>(12).fill(0) : months.map((value, i) => integer(value, `Новые пациенты: ${monthLabels[i]}`)),
    parameter_evidence: basis,
  }
}

function fill(scenario?: Scenario) {
  preview.value = false
  selected.value = scenario
  outcome.value = scenario && { formula_version: scenario.formula_version, results: scenario.results }
  const input = scenario?.inputs
  mode.value = input?.mode ?? 'forecast'
  autoPlan.value = !input || input.parameter_evidence.monthly_new_patients?.origin === 'derived'
  forecastConfirmation.value = false
  for (const { key, share: isShare } of parameters) {
    values[key] = !input ? '' : isShare ? scaledDecimal(String(input[key]), 2) : String(input[key])
    const range = ranges[key]
    if (!range) continue
    Object.assign(range, freshRange())
    const raw = input?.parameter_evidence[key]?.range
    range.basis = input?.parameter_evidence[key]?.range_basis ?? ''
    const convert = (value: unknown) => typeof value === 'string' || typeof value === 'number'
      ? isShare ? scaledDecimal(String(value), 2) : String(value) : ''
    if (Array.isArray(raw)) Object.assign(range, {min: convert(raw[0]), max: convert(raw[1])})
    else if (raw && typeof raw === 'object' && 'min' in raw && 'max' in raw) {
      Object.assign(range, {min: convert(raw.min), max: convert(raw.max)})
    }
  }
  months.splice(0, 12, ...Array.from({ length: 12 }, (_, index) => String(input?.monthly_new_patients[index] ?? '')))
  for (const { key } of evidenceParameters) {
    const item = input?.parameter_evidence[key]
    Object.assign(evidence[key], emptyEvidence(), item && {
      source_record_id: item.source_record_id ?? '', assumption: item.assumption ?? '',
      origin: item.origin ?? 'legacy', confirmed: item.confirmed ?? false,
      source_date: item.source_date ?? '', geography: item.geography ?? '', context: item.context ?? '',
      date: item.date, responsible: item.responsible, unit: item.unit, denominator: item.denominator ?? '',
    })
  }
  if (!input) {
    for (const key of ['population', 'daily_dose', 'package_amount'] as const) {
      const draft = parameterDrafts.value[key]
      if (draft) applyDraft(key, draft)
    }
    const cohort = dossier.value?.content.target_cohort
    const criteria = cohort?.criteria
    if (criteria && typeof criteria === 'object' && !Array.isArray(criteria)) {
      const {population, population_min, population_max, population_source_record_id,
             population_assumption, assessment_date, responsible} = criteria as Record<string, unknown>
      if (typeof population === 'number' && Number.isSafeInteger(population) && population >= 0) {
        values.population = String(population)
        if (ranges.population && typeof population_min === 'number' && typeof population_max === 'number') {
          Object.assign(ranges.population, { min: String(population_min), max: String(population_max), basis: 'Границы оценки сохранённой когорты' })
        }
        Object.assign(evidence.population, emptyEvidence(), {
          source_record_id: typeof population_source_record_id === 'string' ? population_source_record_id : '',
          assumption: typeof population_assumption === 'string' ? population_assumption : '',
          origin: population_source_record_id ? 'source' : 'expert',
          date: typeof assessment_date === 'string' ? assessment_date : '',
          responsible: typeof responsible === 'string' ? responsible : '',
          geography: 'RU', unit: 'чел.', context: 'Оценка сохранённой целевой когорты',
        })
        values.eligibility_share = '100'
        Object.assign(evidence.eligibility_share, emptyEvidence(), {
          unit: 'доля', geography: 'RU', denominator: 'Сохранённая целевая когорта',
          origin: 'derived', source_record_id: evidence.population.source_record_id,
          date: evidence.population.date, responsible: evidence.population.responsible,
          assumption: 'Исходная популяция уже соответствует сохранённой когорте.',
        })
      }
    }
  }
  error.value = ''
  issues.value = []
  draftChanged.value = false
  conflict.value = false
}

async function comparison(signal = loadRequest?.signal) {
  const current = dossierId.value
  comparisonError.value = ''
  const results = await Promise.allSettled(kinds.map(scenarioKind => api<Page<Scenario>>('/market/scenarios', {
    query: { dossier_id: current, kind: scenarioKind, limit: 1 }, signal,
  })))
  if (current !== dossierId.value || signal?.aborted) return
  for (const [index, result] of results.entries()) {
    const scenarioKind = kinds[index]
    if (!scenarioKind) continue
    if (result.status === 'fulfilled') latest[scenarioKind] = result.value.items[0]
    else comparisonError.value = message(result.reason)
  }
}

async function loadVersion(id: string) {
  versionRequest?.abort()
  const controller = new AbortController()
  versionRequest = controller
  try {
    const current = dossierId.value
    const result = await api<Scenario>(`/market/scenarios/${id}`, { signal: controller.signal })
    if (current !== dossierId.value || controller.signal.aborted) return
    if (result.dossier_id !== current) throw new Error('Сценарий относится к другому досье.')
    if (kind.value !== result.kind) { kind.value = result.kind; void histories.load(true) }
    fill(result)
  } catch (cause) { if (!controller.signal.aborted) error.value = message(cause) }
}

function selectKind(next: Kind) {
  versionRequest?.abort()
  kind.value = next
  fill(latest[next])
  void histories.load(true)
}

async function load() {
  loadRequest?.abort()
  versionRequest?.abort()
  writeRequest?.abort()
  pending.value = false
  const controller = new AbortController()
  loadRequest = controller
  const signal = controller.signal
  step.value = 0
  reason.value = ''
  cohortChanged.value = false
  stepError.value = ''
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
    const result = await api<Dossier>(`/dossiers/${current}`, { signal })
    if (current !== dossierId.value || signal.aborted) return
    dossier.value = result
    void listAll<Schema<'SourceRecordSummary'>>(`/snapshots/${result.snapshot_id}/records`, {}, signal).then(
      records => { if (!signal.aborted && dossierId.value === current) sourceRecords.value = records },
      () => undefined,
    )
    await comparison()
    if (current !== dossierId.value || signal.aborted) return
    const versionId = route.query.scenario
    if (typeof versionId === 'string') await loadVersion(versionId)
    else selectKind('base')
    if (selected.value) step.value = 4
    await histories.load(true)
  } catch (cause) { if (!signal.aborted && current === dossierId.value) loadError.value = message(cause) }
  finally { if (!signal.aborted && current === dossierId.value) loading.value = false }
}
watch(dossierId, () => void load(), { immediate: true })
watch(() => route.query.scenario, value => { if (typeof value === 'string' && !loading.value) void loadVersion(value) })

async function submit() {
  if (!canWrite.value || pending.value) return
  const controller = new AbortController()
  writeRequest = controller
  const signal = controller.signal
  const mode = submitMode.value
  pending.value = true
  error.value = ''
  issues.value = []
  conflict.value = false
  try {
    const inputs = marketInputs()
    if (mode === 'calculate') {
      const result = await api<Outcome>('/market/calculate', { method: 'POST', signal,
        body: { dossier_id: dossierId.value, kind: kind.value, inputs, auto_plan: autoPlan.value } })
      if (signal.aborted) return
      outcome.value = result
      preview.value = true
    } else {
      const current = selected.value
      const body = current ? { inputs, auto_plan: autoPlan.value, reason: reason.value.trim() }
        : { dossier_id: dossierId.value, kind: kind.value, inputs, auto_plan: autoPlan.value }
      const result = await api<Scenario>(current ? `/market/scenarios/${current.id}` : '/market/scenarios', {
        method: current ? 'PATCH' : 'POST', body, signal,
      })
      if (signal.aborted) return
      reason.value = ''
      fill(result)
      await comparison()
      await histories.load(true)
    }
    if (!signal.aborted) go(4, false)
  } catch (cause) { if (signal.aborted) return
    issues.value = fieldIssues(cause)
    error.value = message(cause); conflict.value = cause instanceof ApiError && cause.status === 409
    if (issues.value.length) showIssues() }
  finally { if (!signal.aborted) { pending.value = false; submitMode.value = 'calculate' } }
}

async function prepareScenarios() {
  if (!canWrite.value || pending.value || !dossier.value?.cohort_id || mode.value !== 'forecast') return
  const controller = new AbortController()
  writeRequest = controller
  const signal = controller.signal
  pending.value = true
  error.value = ''
  issues.value = []
  try {
    const inputs = marketInputs(true)
    const result = await api<Schema<'ScenarioPlanResult'>>(
      '/market/scenarios/prepare', { method: 'POST', signal, body: {
        dossier_id: dossierId.value, inputs,
        reason: reason.value.trim() || 'Формирование трёх сценариев по введённым диапазонам и равномерному плану внедрения',
      } })
    if (signal.aborted) return
    for (const row of result.scenarios) latest[row.kind] = row
    sensitivityResults.value = result.sensitivity
    scenarioNotes.value = result.limitations
    selectKind('base')
    go(4, false)
    await histories.load(true)
  } catch (cause) {
    if (signal.aborted) return
    issues.value = fieldIssues(cause)
    error.value = message(cause)
    if (issues.value.length) showIssues()
  } finally { if (!signal.aborted) pending.value = false }
}

function observationKey(item: EconomicObservation): PrefillKey | undefined {
  if (item.observation_scope === 'disease' && ['daily_dose', 'package_amount'].includes(item.key)) return
  if (['daily_dose', 'package_amount'].includes(item.key)) return item.key as 'daily_dose' | 'package_amount'
  if (mode.value === 'forecast' && item.country === 'RU' && ['price_reference','net_price'].includes(item.key)
    && /^(?:rub|руб[.]?|₽)\s*(?:\/|за)\s*(?:упаков(?:ка|ку)|pack)$/i.test(item.unit)) return 'net_price'
}

function applyObservation(item: EconomicObservation) {
  const key = observationKey(item)
  if (!key || !item.evidence[0]) return
  const raw = item.value.trim()
  const value = raw.replace(/[ \u00a0\u202f]/g, '').replace(',', '.')
  if (!/^\d+(\.\d+)?$/.test(value) || /^\d{1,3},\d{3}$/.test(raw)) {
    error.value = 'Уточните десятичный разделитель по первоисточнику.'
    return
  }
  const mass = /^\s*(mg|мг|mcg|мкг|ug|[µμ]g|g|г)(?:\s*\/\s*(?:day|день|сутки|сут|d|pack|упаковка))?\s*$/i.exec(item.unit)?.[1]?.toLowerCase()
  const daily = /\/(?:day|день|сутки|сут|d)$/i.test(item.unit.replace(/\s/g,''))
  if (key !== 'net_price' && (!mass || (key === 'daily_dose') !== daily)) {
    error.value = 'Для переноса требуются сопоставимые единицы суточного расхода и упаковки.'
    return
  }
  const doseUnit = mass && (({мг: 'mg', мкг: 'mcg', 'µg': 'mcg', 'μg': 'mcg', ug: 'mcg', г: 'g'} as Record<string,string>)[mass] ?? mass)
  applyDraft(key, {
    ...item, value, dose_unit: key === 'net_price' ? null : doseUnit, ...item.evidence[0],
    unit: key === 'net_price' ? 'RUB/упаковка' : item.unit,
    origin: key === 'net_price' ? 'price_reference' : item.origin || 'source',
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

function savedValue(kind: Kind, key: NumericKey, isShare: boolean) {
  const value = latest[kind]?.inputs[key]
  if (value === undefined) return '—'
  return isShare ? exact(scaledDecimal(String(value), 2)) + ' %' : key === 'dose_unit' ? value : exact(value)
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
      <nav class="toolbar market-steps" aria-label="Этапы экономической модели">
        <button v-for="(label, index) in steps" :key="label" type="button" :aria-current="step === index ? 'step' : undefined"
          :disabled="pending || (!canWrite && index !== 0 && index !== 4) || (!dossier.cohort_id && index > 0 && index < 4)" @click="go(index)">{{ index + 1 }}. {{ label }}</button>
      </nav>
      <h2 ref="stepHeading" tabindex="-1">{{ steps[step] }}</h2>
      <p v-if="stepError" class="notice error" role="alert">{{ stepError }}</p>
      <template v-if="step === 0">
      <div class="notice">
        <p v-if="!dossier.cohort_id">Для расчёта требуется сохранить российскую целевую когорту.</p>
        <p v-else>Целевая когорта · {{ dossier.content.target_cohort?.name || 'Сохранена' }}</p>
        <div class="toolbar">
          <button v-if="canWrite && dossier.status !== 'published'" type="button" @click="showCohort = !showCohort">
            {{ showCohort ? 'Скрыть форму' : dossier.cohort_id ? 'Изменить целевую когорту' : 'Подготовить целевую когорту' }}
          </button>

        </div>
      </div>
      </template>
      <TargetCohortForm v-if="showCohort && canWrite" v-show="step === 0" :dossier="dossier"
        @dirty="cohortChanged = true" @saved="cohortSaved" />
      <template v-if="step === 1 || step === 2">
      <section class="panel market-section">
        <h2>Готовность расчёта</h2>
        <p v-if="!observations.length" class="muted">В этом выпуске нет подтверждаемых числовых экономических наблюдений. Это пробел данных, не нулевая потребность.</p>
        <p v-if="missingParameters.length" class="muted">Не заполнены: {{ missingParameters.join(', ') }}.</p>
        <p v-if="Object.keys(parameterDrafts).length" class="muted">
          Предзаполнено из источников · {{ Object.keys(parameterDrafts).map(key => observationLabels[key]).join(', ') }}.
          Проверьте применимость к выбранной когорте.
        </p>
      </section>
      <section v-if="observations.length" class="panel market-section">
        <h2>Экономические сведения из исследования</h2>
        <p class="muted">Черновые наблюдения с цитатами. Зарубежные цены, частота среди новорождённых и доли других когорт не являются готовыми российскими параметрами.</p>
        <div class="table-wrap"><table>
          <thead><tr><th>Параметр</th><th>Значение</th><th>Контекст и источник</th><th>Действие</th></tr></thead>
          <tbody><tr v-for="(item, index) in observations" :key="index">
            <td>{{ observationLabels[item.key] || item.key }}</td>
            <td>{{ item.value }} {{ item.unit }} · {{ countryLabel(item.country) }}</td>
            <td><span v-if="item.observation_scope === 'disease'" class="muted">Общее по заболеванию · </span>{{ item.scope }}<span v-if="item.denominator"> · {{ item.denominator }}</span>
              <p class="muted">Дата источника {{ dateLabel(item.date) }} · {{ originLabels[item.origin || 'source'] }} · Черновик</p>
              <details v-if="item.evidence[0]"><summary>Цитата</summary><p>{{ item.evidence[0].quote }}</p><EvidenceRecord :id="item.evidence[0].source_record_id" /></details>
            </td>
            <td><button v-if="canWrite && observationKey(item)" type="button" @click="applyObservation(item)">{{ observationKey(item) === 'net_price' ? 'Выбрать ориентир' : 'В черновик' }}</button></td>
          </tr></tbody>
        </table></div>
      </section>
      </template>
      <template v-if="step === 4">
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
      <section v-if="sensitivityResults.length" class="panel market-section">
        <h2>Чувствительность базового сценария</h2>
        <p class="muted">Числовые параметры изменены по одному на 20% относительно базы. Для даты показан перенос запуска на следующий месяц. Строки упорядочены по влиянию на выручку.</p>
        <div class="table-wrap"><table><thead><tr><th>Параметр</th><th>Значение</th><th>Выручка, ₽</th><th>Отклонение от базы, ₽</th></tr></thead>
          <tbody><tr v-for="(item, i) in sensitivityResults" :key="i">
            <td>{{ observationLabels[item.parameter] || item.parameter }}</td>
            <td>{{ item.parameter.endsWith('_share') ? exact(scaledDecimal(item.value, 2)) + ' %' : exact(item.value) }}</td>
            <td>{{ exact(item.annual_revenue) }}</td><td>{{ exact(item.delta) }}</td>
          </tr></tbody></table></div>
        <p v-for="note in scenarioNotes" :key="note" class="muted">{{ note }}</p>
      </section>
      <section v-if="outcome" class="panel market-section" aria-live="polite">
        <h2>Результаты расчёта</h2>
        <p class="muted">{{ preview ? 'Предпросмотр · не сохранён' : `Сохранённая версия ${selected?.version ?? ''}` }} · {{ outcome.formula_version }}<span v-if="draftChanged && !preview"> · Параметры изменены, требуется пересчёт</span></p>
        <div class="market-metrics">
          <div><small>Годовая выручка</small><strong>{{ exact(outcome.results.annual_revenue) }} ₽</strong></div>
          <div><small>Уникальных пациентов</small><strong>{{ exact(outcome.results.unique_patients) }}</strong></div>
          <div><small>Эквивалентов упаковок</small><strong>{{ exact(outcome.results.annual_packs) }}</strong></div>
          <div><small>Подходящая популяция</small><strong>{{ exact(outcome.results.eligible) }}</strong></div>
          <div><small>Доступная популяция</small><strong>{{ exact(outcome.results.accessible) }}</strong></div>
          <div><small>Пациенто-дней</small><strong>{{ exact(outcome.results.months.reduce((sum, item) => sum + item.patient_days, 0)) }}</strong></div>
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
        <div v-if="comparisonError" class="notice error" role="alert">{{ comparisonError }} <button type="button" @click="comparison()">Повторить</button></div>
        <p v-if="!Object.values(latest).some(Boolean)" class="muted">Сохраните результаты хотя бы одного сценария для сравнения.</p>
        <template v-else>
          <BarChart title="Годовая выручка по актуальным версиям" :items="charts.comparison" />
          <div class="table-wrap"><table>
            <thead><tr><th>Параметр</th><th v-for="item in kinds" :key="item">{{ scenarioKinds[item] }}</th></tr></thead>
            <tbody><tr v-for="param in parameters" :key="param.key">
              <td>{{ param.label }}</td>
              <td v-for="item in kinds" :key="item">{{ savedValue(item, param.key, Boolean(param.share)) }}</td>
            </tr></tbody>
          </table></div>
        </template>
      </section>
      <RouterLink :to="`/dossiers/${dossierId}#dossier-recommendations`">Перейти к рекомендациям</RouterLink>
      </template>
      <section v-if="canWrite && step >= 1 && step <= 3" id="market-parameters" class="panel">
        <h2>Параметры расчёта</h2>
        <p v-if="!canWrite" class="notice">Доступ только для чтения. Изменять и пересчитывать сценарии может владелец исследования.</p>
        <form v-if="canWrite" @submit.prevent="submit" @input="draftChanged = true">
          <div v-if="step === 1 || step === 2" class="fields">
            <label v-for="param in stepParameters" :key="param.key">
              <span>{{ param.label }}<template v-if="param.share">, %</template></span>
              <input v-model="values[param.key]" :inputmode="param.inputMode" :aria-invalid="issues.some(issue => issue.field.includes(param.key))"
                :aria-describedby="`hint-${param.key} error-${param.key}`" @input="markEdited(param.key, true)">
              <small :id="`hint-${param.key}`" class="muted">{{ hints[param.key] }}</small>
              <span :id="`error-${param.key}`"><FieldIssue :issues="issues" :path="param.key" /></span>
            </label>
          </div>
          <template v-if="step === 3">
          <fieldset class="calculation-mode" @change="forecastConfirmation = false">
            <legend>Режим расчёта</legend>
            <label><input v-model="mode" type="radio" value="forecast"> Прогнозные сценарии</label>
            <label><input v-model="mode" type="radio" value="evidence"> Доказательный расчёт</label>
          </fieldset>
          <p v-if="mode === 'evidence' && missingVerification.length" class="notice">
            Требуется подтверждение · {{ missingVerification.join(', ') }}. Откройте обоснование поля для проверки.
          </p>
          <div v-if="mode === 'forecast'" class="scenario-ranges">
            <h3>Диапазоны трёх сценариев</h3>
            <p class="muted">Оставьте обе границы пустыми, чтобы использовать одно значение во всех сценариях. Кнопка предлагает диапазон ±20% для заполненных параметров, кроме даты запуска.</p>
            <button type="button" @click="proposeRanges">Предложить диапазоны</button>
            <div class="table-wrap"><table class="range-table">
              <thead><tr><th>Параметр</th><th>Минимум</th><th>Базовое значение</th><th>Максимум</th><th>Обоснование</th></tr></thead>
              <tbody><template v-for="param in ranged" :key="param.key">
                <tr v-if="ranges[param.key]">
                  <td>{{ param.label }}<span v-if="param.share">, %</span></td>
                  <td><input v-model="ranges[param.key]!.min" :aria-label="param.label + ', минимум'" :inputmode="param.inputMode" @input="ranges[param.key]!.basis = ''; markEdited(param.key)"></td>
                  <td>{{ values[param.key] || '—' }} {{ param.share && values[param.key] ? '%' : evidence[param.key].unit }}</td>
                  <td><input v-model="ranges[param.key]!.max" :aria-label="param.label + ', максимум'" :inputmode="param.inputMode" @input="ranges[param.key]!.basis = ''; markEdited(param.key)"></td>
                  <td>{{ ranges[param.key]?.basis || (evidence[param.key].source_record_id ? sourceLabel(evidence[param.key].source_record_id) : originLabels[evidence[param.key].origin]) }}</td>
                </tr>
              </template></tbody>
            </table></div>
          </div>
          <h3>План новых пациентов</h3>
          <p v-if="mode === 'forecast'" class="muted">Три сценария всегда используют равномерное подключение. Для ручного плана рассчитайте и сохраните один сценарий.</p>
          <label class="inline-field"><input v-model="autoPlan" type="checkbox" @change="forecastConfirmation = false"> Рассчитать равномерное подключение пациентов после запуска</label>
          <div v-if="!autoPlan" class="month-inputs">
            <label v-for="(month, index) in monthLabels" :key="month">{{ month }}
              <input v-model="months[index]" inputmode="numeric" :aria-invalid="issues.some(issue => issue.field.includes('monthly_new_patients') && issue.field.at(-1) === index)" :aria-describedby="`month-error-${index}`" @input="markEdited('monthly_new_patients', true)">
              <span :id="`month-error-${index}`"><FieldIssue :issues="issues" :path="['monthly_new_patients', index]" /></span>
            </label>
          </div>
          <h3>Источники и допущения</h3>
          <div v-if="mode === 'forecast'" class="notice">
            <button type="button" :disabled="pending" @click="prepareAssumptions">Оформить введённые значения как допущения</button>
          </div>
          <details v-for="param in evidenceFields" :key="param.key" class="parameter">
            <summary>{{ param.label }} · {{ originLabels[evidence[param.key].origin] }}<span v-if="evidence[param.key].confirmed"> · Проверено</span></summary>
            <div class="fields" @input="markEdited(param.key)">
              <label>Обоснование
                <select v-model="evidence[param.key].origin">
                  <option v-for="(label, name) in originLabels" :key="name" :value="name">{{ label }}</option>
                </select>
              </label>
              <label>Документ из среза
                <select v-model="evidence[param.key].source_record_id">
                  <option value="">Не выбран</option>
                  <option v-if="evidence[param.key].source_record_id && !hasRecord(evidence[param.key].source_record_id)" :value="evidence[param.key].source_record_id">Документ из среза</option>
                  <option v-for="record in sourceRecords" :key="record.id" :value="record.id">{{ record.title || record.external_id }}</option>
                </select>
              </label>
              <label>Допущение или основание проверки<input v-model="evidence[param.key].assumption"></label>
              <label>Дата оценки<RussianDateInput v-model="evidence[param.key].date" /></label>
              <label>Дата источника, если известна<RussianDateInput v-model="evidence[param.key].source_date" /></label>
              <label>География
                <select v-model="evidence[param.key].geography">
                  <option value="">Не указана</option>
                  <option v-for="country in ['RU','US','JP','CN','other','unknown']" :key="country" :value="country">{{ countryLabel(country) }}</option>
                </select>
              </label>
              <label>Контекст<input v-model="evidence[param.key].context"></label>
              <label>Единица измерения<input v-model="evidence[param.key].unit"></label>
              <label>Ответственный<input v-model="evidence[param.key].responsible"></label>
              <label v-if="param.key.endsWith('_share')">Знаменатель доли<input v-model="evidence[param.key].denominator"></label>
            </div>
            <EvidenceRecord v-if="evidence[param.key].source_record_id" :id="evidence[param.key].source_record_id" />
            <label class="inline-field"><input v-model="evidence[param.key].confirmed" type="checkbox" @change="forecastConfirmation = false"> Подтверждаю значение и его применимость к расчёту</label>
          </details>
          <label v-if="mode === 'forecast'" class="inline-field">
            <input v-model="forecastConfirmation" type="checkbox"> Я проверил параметры, происхождение значений и принял сценарные допущения.
          </label>
          <div v-if="selected && !activeVersionIsOld" class="fields revision-fields">
            <label>Причина изменения<input v-model="reason"></label>
          </div>
          <p v-if="activeVersionIsOld" class="muted">Для сохранения новой версии откройте последнюю версию сценария.</p>

          <p v-if="!dossier.cohort_id" class="muted">Сохраните когорту, чтобы выполнить расчёт.</p>
          <p v-else-if="selected && !reason.trim() && !activeVersionIsOld" class="muted">Укажите причину, чтобы сохранить новую версию.</p>
          <div class="toolbar market-actions">
            <button v-if="mode === 'forecast'" class="primary" type="button" :disabled="pending || !dossier.cohort_id" @click="prepareScenarios">Сформировать и сохранить 3 сценария</button>
            <button type="submit" :disabled="pending || !dossier.cohort_id" @click="submitMode = 'calculate'">{{ pending ? 'Обрабатываем…' : 'Пересчитать' }}</button>
            <button type="submit" :disabled="pending || !dossier.cohort_id || activeVersionIsOld || (selected && !reason.trim())"
              @click="submitMode = 'save'">{{ selected ? 'Сохранить новую версию' : 'Сохранить сценарий' }}</button>
          </div>
          </template>
        </form>
      </section>
      <div v-if="error" class="notice" :class="{ error: conflict || issues.length }" role="alert">
        {{ error }}
        <button v-if="conflict" type="button" @click="rebaseDraft">Загрузить актуальную версию и сохранить черновик</button>
      </div>
      <nav v-if="canWrite" class="toolbar" aria-label="Переход между этапами">
        <button v-if="step > 0" type="button" :disabled="pending" @click="go(step - 1)">Назад</button>
        <button v-if="step < 4" type="button" :disabled="pending || (step === 0 && !dossier.cohort_id)" @click="go(step + 1)">Далее</button>
      </nav>
    </template>
  </div>
</template>

<style scoped>
.market-section {margin-bottom:1rem;}
.market-metrics {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(11rem,100%),1fr));gap:.7rem;margin:1rem 0;}
.market-metrics div {background:var(--soft-accent);border-radius:8px;padding:.8rem;display:grid;gap:.4rem;}
.market-metrics strong {font-size:1.18rem;}
.chart-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(22rem,100%),1fr));gap:1.25rem;margin:1.25rem 0;}
.month-inputs {display:grid;grid-template-columns:repeat(auto-fit,minmax(5rem,1fr));gap:.65rem;margin-bottom:1rem;}
.month-inputs label {display:grid;gap:.3rem;}
.parameter {border:1px solid var(--line);border-radius:8px;padding:.6rem .75rem;margin-bottom:.5rem;}
.parameter summary {cursor:pointer;}
.parameter .fields {margin-top:.75rem;}
.revision-fields,.market-actions,.scenario-ranges {margin-top:1rem;}
.calculation-mode {min-inline-size:0;display:flex;flex-wrap:wrap;gap:.8rem;border:1px solid var(--line);margin:0 0 1rem;padding:.65rem;}
.inline-field {display:flex;align-items:flex-start;gap:.45rem;margin:.75rem 0;}
.inline-field input {flex:none;}
.range-table {min-width:42rem;}
.range-table input {width:6.5rem;max-width:100%;}
.fields:has(small) {align-items:start;}
[aria-current="step"], [aria-pressed="true"] {font-weight:700;border-color:var(--accent);}
</style>
