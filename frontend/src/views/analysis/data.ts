import { computed, onScopeDispose, ref, shallowRef } from 'vue'
import { ApiError, api, type Page } from '../../api/client'
import { displayDate, displayTimestamp } from '../../api/monitoring'
import type { components } from '../../api/openapi'

export type Schema<Name extends keyof components['schemas']> = components['schemas'][Name]
export type Query = Record<string, string | number | boolean | undefined>
export type Dossier = Schema<'DossierDetail'>
export type DossierStatus = Schema<'DossierSummary'>['status']
export type Claim = Schema<'ClaimRead'>
export type ClaimStatus = Claim['status']
export type Recommendation = Schema<'RecommendationRead'>
export type Scenario = Schema<'ScenarioRead'>
export type Source = Schema<'SourceRead'>
export type Disease = Schema<'DiseaseRead'>

export const dossierStatuses: Record<DossierStatus, string> = {
  draft: 'Черновик', reviewed: 'Проверено', published: 'Опубликовано',
}
export const claimStatuses: Record<ClaimStatus, string> = {
  unverified: 'Не проверено', verified: 'Подтверждено', not_found: 'Сведения не найдены',
  conflicting: 'Противоречие', not_applicable: 'Неприменимо', assumption: 'Предположение',
}
export const actions: Record<Recommendation['action'], string> = {
  develop: 'Собственная разработка', license: 'Лицензирование', manufacture: 'Производство',
  monitor: 'Наблюдение', deprioritize: 'Снижение приоритета',
}
export const scenarioKinds: Record<Scenario['kind'], string> = {
  low: 'Пессимистичный', base: 'Базовый', high: 'Оптимистичный',
}
export const operations: Record<Schema<'ReviewEntry'>['operation'], string> = {
  edit: 'Изменение', verify: 'Подтверждение', merge: 'Объединение',
  unmerge: 'Отмена объединения', reject: 'Отклонение',
}

const dateFormat = new Intl.DateTimeFormat('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'UTC' })
export function dateLabel(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : dateFormat.format(date)
}
export function fieldIssues(error: unknown) {
  return error instanceof ApiError ? error.details?.fields ?? [] : []
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : 'Не удалось выполнить запрос.'
}
export function toJson(value: unknown): string {
  return JSON.stringify(value ?? null, null, 2)
}
export function parseJson(value: string, label: string): unknown {
  try {
    return JSON.parse(value)
  } catch {
    throw new Error(`${label}: проверьте формат JSON.`)
  }
}
export function parseObject(value: string, label: string) {
  const result = parseJson(value, label)
  if (result !== null && typeof result === 'object' && !Array.isArray(result)) {
    return result as Record<string, unknown>
  }
  throw new Error(`${label}: требуется JSON-объект.`)
}
export function shortId(value: string | null | undefined) {
  return value ? value.slice(0, 8) : '—'
}
export function displayValue(value: unknown) {
  if (value === null || value === undefined || value === '') return 'Нет данных'
  if (typeof value === 'boolean') return value ? 'Да' : 'Нет'
  if (typeof value === 'string') {
    if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return displayDate(value)
    if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value)) return displayTimestamp(value)
  }
  return typeof value === 'string' || typeof value === 'number' ? String(value) : toJson(value)
}
export function safeLink(value: string) {
  try {
    const url = new URL(value)
    return ['https:', 'http:'].includes(url.protocol) ? url.href : undefined
  } catch {
    return undefined
  }
}

export function usePage<Row>(path: () => string, filters: () => Query = () => ({})) {
  const data = shallowRef<Page<Row>>()
  const pending = ref(false)
  const error = ref('')
  const offset = ref(0)
  const limit = 20
  const items = computed(() => data.value?.items ?? [])
  const total = computed(() => data.value?.total ?? 0)
  let request: AbortController | undefined
  onScopeDispose(() => request?.abort())

  async function load(reset = false) {
    if (reset) offset.value = 0
    request?.abort()
    const controller = new AbortController()
    request = controller
    pending.value = true
    error.value = ''
    try {
      const page = await api<Page<Row>>(path(), {
        query: { ...filters(), limit, offset: offset.value }, signal: controller.signal,
      })
      if (!controller.signal.aborted) data.value = page
    } catch (cause) {
      if (!controller.signal.aborted) {
        data.value = undefined
        error.value = message(cause)
      }
    } finally {
      if (!controller.signal.aborted) pending.value = false
    }
  }

  function turn(delta: number) {
    offset.value = Math.max(0, offset.value + delta * limit)
    return load()
  }

  return { items, total, pending, error, limit, offset, load, turn }
}
