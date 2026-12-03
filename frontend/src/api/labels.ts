// Shared display dictionaries: every user-facing label for an API code lives here.

export const runStatuses = {
  pending: 'Ожидает выполнения',
  running: 'Выполняется',
  completed: 'Поиск завершён',
  partial: 'Поиск завершён',
  failed: 'Ошибка выполнения',
}
export const sourceStatuses = { ...runStatuses, completed: 'Завершён', partial: 'Частично', unavailable: 'Недоступен' }
export const eventKinds = {
  protocol_published: 'Протокол зарегистрирован',
  recruitment_started: 'Набор начат',
  first_human_data: 'Первые данные у человека',
  target_study_started: 'Целевое исследование начато',
  interim_results: 'Промежуточные результаты',
  final_results: 'Итоговые результаты',
  suspended: 'Исследование приостановлено',
  terminated: 'Исследование прекращено',
  application_submitted: 'Заявка подана',
  application_accepted: 'Заявка принята',
  approved: 'Одобрение',
  indication_added: 'Новое показание',
  rejected: 'Отказ регулятора',
  withdrawn: 'Отзыв заявки или регистрации',
  administrative_update: 'Административное изменение',
}
export const productTypes = {
  small_molecule: 'Малая молекула',
  biologic: 'Биологический препарат',
  cell: 'Клеточная терапия',
  gene: 'Генная терапия',
  other: 'Другое',
  unknown: 'Не указан',
}
export const signals = {
  positive: 'Положительный',
  negative: 'Отрицательный',
  neutral: 'Нейтральный',
  unknown: 'Не оценён',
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

export const dossierStatuses = { draft: 'Черновик', reviewed: 'Проверено', published: 'Опубликовано' }
export const claimStatuses = {
  unverified: 'Не проверено', verified: 'Подтверждено', not_found: 'Сведения не найдены',
  conflicting: 'Противоречие', not_applicable: 'Неприменимо', assumption: 'Предположение',
}
export const actions = {
  develop: 'Собственная разработка', license: 'Лицензирование', manufacture: 'Производство',
  monitor: 'Наблюдение', deprioritize: 'Снижение приоритета',
}
export const scenarioKinds = { low: 'Пессимистичный', base: 'Базовый', high: 'Оптимистичный' }
export const operations = {
  edit: 'Изменение', verify: 'Подтверждение', merge: 'Объединение',
  unmerge: 'Отмена объединения', reject: 'Отклонение',
}
export const patentStatuses = {
  found: 'Патенты найдены', needs_review: 'Требует проверки', restriction_found: 'Найдено ограничение',
}
export const patentLegalStatuses = {
  active: 'Действует', granted: 'Выдан', pending: 'На рассмотрении', expired: 'Истёк',
  lapsed: 'Прекратил действие', withdrawn: 'Отозван', revoked: 'Аннулирован', unknown: 'Не указан',
}

export const sourceKinds = {
  registry: 'Реестр', regulator: 'Регулятор', publication: 'Публикации',
  patent: 'Патенты', market: 'Данные рынка', company: 'Компания', other: 'Другое',
}
export const accessMethods = { api: 'API', import: 'Импорт', web: 'Веб', document: 'Документ' }
export const sourceTitles: Record<string, string> = {
  clinicaltrials: 'ClinicalTrials.gov', pubmed: 'PubMed', dailymed: 'DailyMed / NLM', pubchem: 'PubChem',
  fda: 'FDA / Drugs@FDA', fda_labels: 'Инструкции FDA', pmda: 'PMDA (Япония)', jrct: 'jRCT (Япония)',
  mhlw: 'MHLW (Япония)', cde: 'CDE (Китай)', chictr: 'ChiCTR (Китай)', nmpa: 'NMPA (Китай)',
  grls: 'ГРЛС (Россия)', pmc: 'PubMed Central', company_astrazeneca: 'AstraZeneca', company_visen: 'VISEN',
}

export const resultStatuses = { published: 'Опубликованы', submitted: 'Поданы', not_published: 'Не опубликованы', unknown: 'Неизвестно' }
export const therapyTypes = { replacement: 'Заместительная', gene: 'Генная', other: 'Другая', unknown: 'Не указана' }
export const dateTypes = { planned: 'План', actual: 'Факт', unknown: 'Неизвестно' }
export const comparatorTypes = { active: 'Активный контроль', placebo: 'Плацебо', other: 'Другое сравнение', unknown: 'Сравнение не указано' }
export const studyStatuses: Record<string, string> = {
  COMPLETED: 'Завершено', RECRUITING: 'Набор участников', ACTIVE_NOT_RECRUITING: 'Активно, набор завершён',
  TERMINATED: 'Прекращено', SUSPENDED: 'Приостановлено', WITHDRAWN: 'Отозвано',
  NOT_YET_RECRUITING: 'Набор ещё не начат', ENROLLING_BY_INVITATION: 'Набор по приглашению',
  AVAILABLE: 'Доступно', NO_LONGER_AVAILABLE: 'Больше недоступно', APPROVED_FOR_MARKETING: 'Одобрено к применению',
  TEMPORARILY_NOT_AVAILABLE: 'Временно недоступно', WITHHELD: 'Сведения не раскрыты', UNKNOWN: 'Статус неизвестен',
}
export const studyTypes: Record<string, string> = {
  INTERVENTIONAL: 'Интервенционное', OBSERVATIONAL: 'Наблюдательное', EXPANDED_ACCESS: 'Расширенный доступ',
}
export const allocations: Record<string, string> = {
  RANDOMIZED: 'Рандомизированное', NON_RANDOMIZED: 'Нерандомизированное', NA: 'Неприменимо',
}
export const maskings: Record<string, string> = {
  NONE: 'Открытое', SINGLE: 'Простое слепое', DOUBLE: 'Двойное слепое', TRIPLE: 'Тройное слепое',
  QUADRUPLE: 'Четверное слепое', OPEN_LABEL: 'Открытое',
}
export const armTypes: Record<string, string> = {
  EXPERIMENTAL: 'Экспериментальная', ACTIVE_COMPARATOR: 'Активный контроль', PLACEBO_COMPARATOR: 'Плацебо',
  SHAM_COMPARATOR: 'Имитация вмешательства', NO_INTERVENTION: 'Без вмешательства', OTHER: 'Другая',
}
const phaseCodes: Record<string, string> = {
  ...phases, PHASE1: 'I', PHASE2: 'II', PHASE3: 'III', PHASE4: 'IV', EARLY_PHASE1: 'Ранняя I', EARLY_I: 'Ранняя I',
  '1': 'I', '2': 'II', '3': 'III', '4': 'IV',
}

export const restrictionLabels = {
  blocked_in_ru: 'Ресурс ограничен на территории РФ',
  provider_unavailable_from_ru: 'Сервис недоступен из РФ',
}
export const benchmarkStatuses = { draft: 'Черновик', reviewed: 'Проверен экспертом' }
export const limitationReasons: Record<string, string> = {
  'source coverage incomplete': 'Источник опрошен не полностью',
  'enrichment coverage incomplete': 'Дополнительные сведения собраны не полностью',
  'saved evidence only; source coverage incomplete': 'Использованы только сохранённые записи',
  'targeted documents found; coverage incomplete': 'Найдены отдельные документы, покрытие неполное',
  'PDF text layer only; OCR not performed': 'Из PDF взят только текстовый слой, распознавание не выполнялось',
}

const regionNames = typeof Intl.DisplayNames === 'function' ? new Intl.DisplayNames('ru', { type: 'region' }) : undefined

export function displayLabel(options: Record<string, string>, value?: string | null) {
  if (!value) return '—'
  return options[value] ?? value
}
// Registry codes arrive in mixed case and with spaces; unknown values are shown as received.
export function codeLabel(options: Record<string, string>, value?: string | null, empty = '—') {
  if (!value) return empty
  return options[value] ?? options[value.trim().toUpperCase().replace(/[\s-]+/g, '_')] ?? options[value.trim().toLowerCase()] ?? value
}
export function countryLabel(code?: string | null, empty = '—') {
  if (!code) return empty
  const key = code.trim().toUpperCase()
  const known = (countries as Record<string, string>)[key]
  if (known) return known
  try {
    return (/^[A-Z]{2}$/.test(key) && regionNames?.of(key)) || code
  } catch {
    return code
  }
}
export function phaseLabel(value?: string | null, empty = '—') {
  if (!value) return empty
  return value.split('/').map((part) => {
    const key = part.trim()
    return phaseCodes[key] ?? phaseCodes[key.toUpperCase().replace(/[\s-]+/g, '_')] ?? key
  }).join(' / ')
}
export function sourceTitle(key?: string | null) {
  if (!key) return ''
  return sourceTitles[key] ?? key.replace(/^web:/, '').replace(/^www\./, '')
}
