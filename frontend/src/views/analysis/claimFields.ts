export type ClaimValue = null | boolean | number | string | ClaimValue[] | { [key: string]: ClaimValue }
export type ValueType =
  | { kind: 'text' | 'long' | 'integer' | 'decimal' | 'date' | 'boolean'; unit?: string }
  | { kind: 'enum'; options: Record<string, string> }
  | { kind: 'list'; item: ValueType }
  | { kind: 'object'; fields: Record<string, { label: string; type: ValueType }> }

const text: ValueType = { kind: 'text' }
const long: ValueType = { kind: 'long' }
const decimal: ValueType = { kind: 'decimal' }
const count: ValueType = { kind: 'integer', unit: 'чел.' }
const list: ValueType = { kind: 'list', item: text }
const date: ValueType = { kind: 'date' }
const flag: ValueType = { kind: 'boolean' }
const populationRange: ValueType = { kind: 'object', fields: {
  min: { label: 'Нижняя граница', type: count },
  max: { label: 'Верхняя граница', type: count },
} }
const dose: ValueType = { kind: 'object', fields: {
  value: { label: 'Количество в сутки', type: decimal },
  unit: { label: 'Единица измерения', type: text },
  context: { label: 'Когорта и схема приёма', type: long },
} }

export const sections: Record<string, string> = {
  passport: 'Паспорт молекулы', target_cohort: 'Целевая когорта',
  clinical_evidence: 'Клинические данные', comparability: 'Сопоставимость',
  russian_alternatives: 'Российские альтернативы', patent_assessment: 'Патенты и права',
  technology: 'Технология', world_context: 'Международные данные',
}
const analysisSections: Record<string, string> = {
  clinical: 'Клинические данные', safety: 'Безопасность', regulatory: 'Регистрация',
  patents: 'Патенты', technology: 'Технология', alternatives: 'Альтернативы', demand: 'Потребность',
}
export const fields = {
  'passport.name': { label: 'Название молекулы', type: text },
  'passport.phases': { label: 'Фазы исследований', type: list },
  'target_cohort.disease_form': { label: 'Форма заболевания', type: text },
  'target_cohort.criteria.inclusion': { label: 'Критерии включения', type: list },
  'target_cohort.criteria.exclusion': { label: 'Критерии исключения', type: list },
  'target_cohort.criteria.population': { label: 'Численность когорты', type: count },
  'target_cohort.criteria.assessment_date': { label: 'Дата оценки', type: date },
  'clinical_evidence.summary': { label: 'Вывод по клиническим данным', type: long },
  'clinical_evidence.decision_context': { label: 'Контекст клинической оценки', type: { kind: 'object', fields: {
    design: { label: 'Дизайн исследования', type: long },
    cohort: { label: 'Когорта и показание', type: long },
    endpoints: { label: 'Конечные точки', type: long },
    control: { label: 'Контрольная группа', type: long },
    safety: { label: 'Безопасность', type: long },
    limitations: { label: 'Ограничения сопоставимости', type: long },
  } } },
  'clinical_evidence.daily_dose': { label: 'Суточная дозировка по источнику', type: dose },
  'comparability.control_group': { label: 'Наличие контрольной группы', type: flag },
  'comparability.limitations': { label: 'Ограничения сопоставимости', type: list },
  'russian_alternatives.demand_assessment': { label: 'Российская потребность и альтернативы', type: long },
  'russian_alternatives.registration_assessment': { label: 'Регистрация в России', type: long },
  'technology.commercial_option': { label: 'Обоснованный коммерческий вариант', type: {
    kind: 'enum', options: {
      consider_development: 'Рассмотреть разработку', consider_licensing: 'Рассмотреть лицензирование',
      consider_manufacturing: 'Рассмотреть производство',
    },
  } },
  'russian_alternatives.population_range': { label: 'Диапазон численности', type: populationRange },
  'patent_assessment.summary': { label: 'Патентная оценка', type: long },
  'technology.summary': { label: 'Технологическая оценка', type: long },
  'world_context.summary': { label: 'Международный контекст', type: long },
  'clinical_evidence.expert_outcome': { label: 'Экспертная оценка клинических данных', type: {
    kind: 'enum', options: {
      supportive: 'Данные обосновывают дальнейшее изучение', active: 'Активное исследование, результаты ожидаются',
      negative: 'Подтверждённый отрицательный результат или остановка программы',
      conflicting: 'Противоречивые данные', insufficient: 'Недостаточно данных',
    },
  } },
} satisfies Record<string, { label: string; type: ValueType }>

export function claimField(path: string): { label: string; type: ValueType } | undefined {
  if (Object.hasOwn(fields, path)) return fields[path as keyof typeof fields]
  const analysis = /^(world_context|russian_alternatives)\.ai_analysis\.([a-z]+)\.item_(\d+)$/.exec(path)
  if (analysis && Object.hasOwn(analysisSections, analysis[2])) {
    return { label: `${analysisSections[analysis[2]]}. Вывод ${analysis[3]}`, type: long }
  }
}

export function claimSection(path: string) {
  const section = path.split('.')[0]
  return Object.hasOwn(sections, section) ? sections[section] : 'Другие сведения'
}

export function supportsValue(type: ValueType, value: unknown): boolean {
  if (value === null) return true
  switch (type.kind) {
    case 'list': return Array.isArray(value) && value.every(item => supportsValue(type.item, item))
    case 'object': return typeof value === 'object' && !Array.isArray(value)
      && Object.entries(value).every(([key, item]) => !Object.hasOwn(type.fields, key) || supportsValue(type.fields[key].type, item))
    case 'boolean': return typeof value === 'boolean'
    case 'integer': return Number.isSafeInteger(value)
    case 'decimal': return typeof value === 'number' && Number.isFinite(value)
      && (!Number.isInteger(value) || Number.isSafeInteger(value))
    case 'enum': return typeof value === 'string' && Object.hasOwn(type.options, value)
    default: return typeof value === 'string'
  }
}

export function initialValue(type: ValueType): ClaimValue {
  switch (type.kind) {
    case 'list': return []
    case 'object': return {}
    case 'boolean': case 'integer': case 'decimal': return null
    default: return ''
  }
}
