import { api, type Page } from './client'

export const runStatuses = {
  pending: 'Ожидает выполнения',
  running: 'Выполняется',
  completed: 'Завершён',
  partial: 'Завершён частично',
  failed: 'Ошибка выполнения',
}
export const sourceStatuses = { ...runStatuses, unavailable: 'Недоступен' }
export const eventKinds = {
  protocol_published: 'Публикация протокола',
  recruitment_started: 'Начало набора',
  first_human_data: 'Первые данные у человека',
  target_study_started: 'Старт целевого исследования',
  interim_results: 'Промежуточные результаты',
  final_results: 'Итоговые результаты',
  suspended: 'Приостановка',
  terminated: 'Прекращение',
  application_submitted: 'Подача заявки',
  application_accepted: 'Принятие заявки',
  approved: 'Регистрация',
  indication_added: 'Новое показание',
  rejected: 'Отказ',
  withdrawn: 'Отзыв',
  administrative_update: 'Изменение статуса',
}
export const productTypes = {
  small_molecule: 'Малая молекула',
  biologic: 'Биологический препарат',
  cell: 'Клеточная терапия',
  gene: 'Генная терапия',
  other: 'Другое',
  unknown: 'Неизвестно',
}
export const signals = {
  positive: 'Положительный',
  negative: 'Отрицательный',
  neutral: 'Нейтральный',
  unknown: 'Неизвестный',
}
export const snapshotKinds = { observed: 'Наблюдаемый', reconstructed: 'Реконструированный' }
export const countries = { US: 'США', JP: 'Япония', CN: 'Китай', RU: 'Россия' }
export const phases = { early_I: 'Ранняя I', I: 'I', II: 'II', III: 'III', IV: 'IV', NA: 'Неприменимо' }
export const datePrecision = { day: 'До дня', month: 'До месяца', year: 'До года', unknown: 'Неизвестна' }
export const queryStatuses = {
  found: 'Найдены записи',
  no_matches: 'Совпадений нет',
  unavailable: 'Источник недоступен',
  not_checked: 'Не проверено',
}
export const endpoints = {
  primary: 'Первичная',
  secondary: 'Вторичная',
  exploratory: 'Исследовательская',
  safety: 'Безопасность',
  other: 'Другая',
}
export const roles = {
  investigational: 'Исследуемый препарат',
  comparator: 'Препарат сравнения',
  background: 'Фоновая терапия',
  unknown: 'Неизвестная роль',
}

export type Query = Record<string, string | number | boolean | null | undefined | string[]>
export type RunStatus = keyof typeof runStatuses
export type EventKind = keyof typeof eventKinds

export interface DiseaseOption { id: string; name: string; name_en: string; subtype?: string | null; aliases?: { name: string }[]; visibility?: 'shared' | 'private' }
export interface SourceOption { id: string; name: string; enabled: boolean; country?: string | null }
export interface RunCreate {
  disease_id: string
  period_start: string
  period_end: string
  as_of: string
  source_ids: string[]
  countries: string[]
  event_kinds: string[]
  snapshot_id: string | null
}

export interface RunSummary {
  id: string
  owner_id?: string
  disease_id: string
  snapshot_id: string | null
  period_start: string
  period_end: string
  as_of: string
  status: RunStatus
  created_at: string
  started_at?: string | null
  finished_at?: string | null
}
export interface RunDetail extends RunSummary {
  parameters: Record<string, unknown>
  versions: Record<string, unknown>
  errors: { source_id?: string | null; code: string; message: string }[]
  statistics: Record<string, unknown>
  stage?: string | null
}
export interface SourceRun {
  id: string
  source_id: string
  status: keyof typeof sourceStatuses
  method: string
  started_at?: string | null
  finished_at?: string | null
  records_count: number
  error?: string | null
  details?: {
    adapter_key?: string
    warnings?: string[]
    queries?: {
      query: string
      country?: string | null
      status: keyof typeof queryStatuses
      checked_at?: string | null
      records_count?: number | null
      error?: string | null
    }[]
  } | null
}
export interface Snapshot {
  id: string
  as_of: string
  created_at: string
  kind: keyof typeof snapshotKinds
  limitations?: string[] | null
  frozen_at?: string | null
  record_count: number
  run_ids: string[]
}
export interface Evidence {
  id: string
  source_id: string
  external_id: string
  url: string
  title?: string | null
  publisher?: string | null
  published_at?: string | null
  updated_at?: string | null
  fetched_at: string
}
export interface EvidenceDetail extends Evidence { content: string; raw_payload?: unknown }
export interface RadarEvent {
  id: string
  candidate_id: string
  study_id?: string | null
  disease_id?: string | null
  kind: EventKind
  country?: string | null
  event_date?: string | null
  date_precision: keyof typeof datePrecision
  publication_date?: string | null
  summary?: string | null
  signal: keyof typeof signals
  evidence: Evidence[]
  boundary_uncertain: boolean
}
export interface CandidateSummary {
  id: string
  name: string
  product_type: keyof typeof productTypes
  aliases: { alias: string; kind: string; language?: string | null }[]
  event_count: number
  latest_event_date?: string | null
  phases: string[]
}
interface CandidateEvidence {
  verified?: boolean
  source_record_id?: string | null
  source_url?: string | null
}
export interface CandidateDetail extends CandidateSummary {
  targets?: string[] | null
  mechanism_of_action?: string | null
  developers?: string[] | null
  products?: (CandidateEvidence & {
    key: string
    name: string
    dosage_form?: string | null
    release_type?: string | null
    route?: string | null
    aliases?: string[]
  })[]
  classification_codes?: (CandidateEvidence & {
    system: string
    code: string
    jurisdiction?: string | null
    product_key?: string | null
  })[]
  disease_ids: string[]
  study_ids: string[]
  evidence: Evidence[]
  events: RadarEvent[]
}
export interface Study {
  id: string
  protocol_number?: string | null
  sponsor?: string | null
  phase?: string | null
  phase_tags?: string[] | null
  status?: string | null
  countries?: string[] | null
  start_date?: string | null
  completion_date?: string | null
  enrollment?: number | null
  identifiers: { source_id: string; external_id: string; source_record_id?: string | null }[]
  candidates: { candidate_id: string; role: keyof typeof roles }[]
  design?: {
    study_type?: string | null
    randomization?: string | null
    masking?: string | null
    enrollment_type?: string | null
    completion_date_type?: string | null
    status_conflict?: boolean | null
    arms?: { key: string; name: string; arm_type?: string | null; description?: string | null; source_record_id?: string | null }[]
    interventions?: { candidate_id: string; product_key?: string | null; name: string; therapy_type: string; role: keyof typeof roles; comparator_type?: string | null; arm_keys: string[]; source_record_id?: string | null; description?: string | null }[]
    endpoints?: { key: string; name: string; type: keyof typeof endpoints; time_frame?: string | null; unit?: string | null; tags?: string[]; response_criteria?: string | null; source_record_id: string }[]
    status_observations?: { source_record_id: string; raw_status?: string | null; normalized_status?: string | null; scope: string; site_name?: string | null; verified_at?: string | null; updated_at?: string | null; stop_reason?: string | null; result_status: string; results_first_published_at?: string | null }[]
  } | null
}
export interface Cohort { id: string; name: string; age_min?: string | null; age_max?: string | null }
export interface StudyResult {
  id: string
  endpoint: string
  endpoint_type: keyof typeof endpoints
  endpoint_key?: string | null
  published_at?: string | null
  followup?: string | null
  arm: string
  cohort_id?: string | null
  sample_size?: number | null
  value?: string | null
  unit?: string | null
  source_record_id: string
  statistics?: Record<string, unknown> | null
}
export interface Patent {
  id: string
  number: string
  territory: string
  family?: string | null
  status?: string | null
  holder?: string | null
  expires_on?: string | null
  source_record_id?: string | null
}
export interface SnapshotComparison {
  from_run_id: string
  to_run_id: string
  added_events: RadarEvent[]
  removed_events: RadarEvent[]
  changed_events: { before: RadarEvent; after: RadarEvent }[]
  added_candidates: CandidateSummary[]
  removed_candidates: CandidateSummary[]
  coverage_changes: Record<string, unknown>[]
  limitations: string[]
}

export function displayLabel(options: Record<string, string>, value?: string | null) {
  if (!value) return '—'
  return options[value] ?? value
}
export function displayDate(value?: string | null, precision?: keyof typeof datePrecision) {
  if (!value || precision === 'unknown') return 'Дата неизвестна'
  const date = value.slice(0, 10)
  const parts = date.split('-')
  if (precision === 'year') return parts[0]
  if (precision === 'month') return parts.slice(0, 2).reverse().join('.')
  return parts.length === 3 ? parts.reverse().join('.') : date
}
export function displayTimestamp(value?: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ru-RU')
}
export function formatError(cause: unknown) {
  return cause instanceof Error ? cause.message : 'Не удалось получить данные.'
}
export function safeUrl(value?: string | null) {
  if (!value) return undefined
  try {
    const url = new URL(value)
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : undefined
  } catch {
    return undefined
  }
}
export function ready(status?: RunStatus) {
  return status === 'completed' || status === 'partial'
}
export async function listAll<T>(path: string, query: Query = {}, signal?: AbortSignal) {
  const entries: T[] = []
  for (;;) {
    const page = await api<Page<T>>(path, { query: { ...query, limit: 100, offset: entries.length }, signal })
    entries.push(...page.items)
    if (!page.items.length || entries.length >= page.total) return entries
  }
}
export function runPath(runId: string, tail = '') {
  return '/runs/' + encodeURIComponent(runId) + tail
}
export function recordPath(id: string) {
  return '/source-records/' + encodeURIComponent(id)
}
