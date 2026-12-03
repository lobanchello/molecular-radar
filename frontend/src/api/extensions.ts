// Optional API fields that are read defensively, so the code builds with any generated schema.
import { restrictionLabels } from './labels'

export type RestrictionCode = keyof typeof restrictionLabels
export interface RuRestriction {
  code: RestrictionCode
  label?: string | null
  basis?: string | null
  basis_url?: string | null
  checked_on?: string | null
}
export interface RunQuality {
  benchmark_status: 'draft' | 'reviewed'
  labeled_records: number
  tp: number
  fp: number
  fn: number
  precision: number | null
  recall: number | null
  missing: string[]
  unexpected: string[]
  unlabeled_release_events: number
}

const text = (value: unknown) => typeof value === 'string' && value.trim() ? value : null
const count = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : 0
const share = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : null
const keys = (value: unknown) => Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []

// Accepts a restriction object or any record that carries one in `ru_restriction`.
export function restrictionOf(value: unknown): RuRestriction | undefined {
  if (!value || typeof value !== 'object') return undefined
  const holder = value as Record<string, unknown>
  const raw = ('ru_restriction' in holder ? holder.ru_restriction : holder) as Record<string, unknown> | null | undefined
  if (!raw || typeof raw !== 'object' || typeof raw.code !== 'string' || !(raw.code in restrictionLabels)) return undefined
  return {
    code: raw.code as RestrictionCode,
    label: text(raw.label),
    basis: text(raw.basis),
    basis_url: text(raw.basis_url),
    checked_on: text(raw.checked_on),
  }
}

export function runQuality(statistics?: Record<string, unknown> | null): RunQuality | undefined {
  const raw = statistics?.quality
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return undefined
  const item = raw as Record<string, unknown>
  if (item.benchmark_status !== 'draft' && item.benchmark_status !== 'reviewed') return undefined
  return {
    benchmark_status: item.benchmark_status,
    labeled_records: count(item.labeled_records),
    tp: count(item.tp),
    fp: count(item.fp),
    fn: count(item.fn),
    precision: share(item.precision),
    recall: share(item.recall),
    missing: keys(item.missing),
    unexpected: keys(item.unexpected),
    unlabeled_release_events: count(item.unlabeled_release_events),
  }
}
