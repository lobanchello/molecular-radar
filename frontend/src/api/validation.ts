export type FieldError = { field: (string | number)[]; code: string; message: string }

const labels: Record<string, string> = {
  name: 'Название', title: 'Название', code: 'Код', disease_id: 'Заболевание',
  synonyms: 'Синонимы', aliases: 'Синонимы', name_en: 'Английское название', subtype: 'Подтип',
  search_terms: 'Поисковые выражения', queries: 'Поисковые выражения', adapter: 'Адаптер',
  language: 'Язык', relation: 'Связь с заболеванием', source_url: 'Ссылка на источник',
  records: 'Импортируемые записи', external_id: 'Номер записи', content: 'Текст документа',
  countries: 'Страны',
  event_kinds: 'Виды событий', period_start: 'Дата начала', period_end: 'Дата окончания',
  as_of: 'Дата среза', assessment_date: 'Дата оценки', age_min: 'Минимальный возраст',
  age_max: 'Максимальный возраст', population: 'Базовая численность',
  population_min: 'Нижняя граница', population_max: 'Верхняя граница',
  eligibility_share: 'Доля подходящих пациентов', access_share: 'Доля имеющих доступ',
  uptake_share: 'Доля проникновения', monthly_dropout_share: 'Ежемесячное выбытие',
  launch_year: 'Год запуска', launch_month: 'Месяц запуска', daily_dose: 'Суточная дозировка',
  package_amount: 'Количество вещества в упаковке', dose_unit: 'Единица дозировки',
  net_price: 'Цена упаковки', monthly_new_patients: 'План новых пациентов',
  source_record_id: 'Источник', assumption: 'Допущение', excerpt: 'Цитата', date: 'Дата оценки',
  range: 'Диапазон', reason: 'Причина изменения', status: 'Статус', value: 'Значение',
  field_path: 'Поле досье', responsible: 'Ответственный', geography: 'География',
}
const fixed: Record<string, string> = {
  REQUIRED: 'Заполните это поле.',
  INVALID_JSON: 'Проверьте формат запроса.',
  UNEXPECTED_FIELD: 'Поле не поддерживается.',
  INTEGER: 'Укажите целое число.',
  NUMBER: 'Укажите конечное число.',
  TEXT: 'Укажите текст.',
  DISEASE_TERM_BASIS: 'Для подтверждённого термина укажите источник или ссылку на документ.',
  DATE: 'Укажите действительную дату.',
  REFERENCE: 'Выберите существующую запись.',
  URL: 'Укажите действительную ссылку.',
  FORMAT: 'Проверьте формат поля.',
  LIST: 'Укажите список значений.',
  BOOLEAN: 'Выберите «Да» или «Нет».',
  OPTION: 'Выберите один из доступных вариантов.',
  DECISION_BASIS_REQUIRED: 'Подтвердите основания выбранного действия в экспертной проверке.',
  AGE_ORDER: 'Минимальный возраст не может превышать максимальный.',
  POPULATION_REQUIRED: 'Укажите базовую численность, чтобы задать границы.',
  POPULATION_BOUNDS_REQUIRED: 'Укажите границы базовой численности.',
  POPULATION_MAX_ORDER: 'Верхняя граница не может быть меньше базовой численности.',
  PERIOD_ORDER: 'Дата начала должна быть не позже даты окончания.',
  SNAPSHOT_DATE_ORDER: 'Дата среза должна быть не раньше даты окончания.',
  ASSESSMENT_DATE_FUTURE: 'Дата оценки не может быть в будущем.',
  SNAPSHOT_DATE_FUTURE: 'Дата среза не может быть в будущем.',
  PARAMETER_BASIS: 'Выберите источник из среза или укажите обоснованное допущение.',
  COHORT_BASIS: 'Выберите источник из среза или укажите обоснованное допущение.',
  POPULATION_BASIS: 'Выберите источник или укажите допущение для оценки численности.',
  CLAIM_QUOTE: 'Для подтверждения добавьте цитату из выбранного источника.',
  CLAIM_SOURCE: 'Для подтверждения выберите источник из среза.',
  QUOTE_MISMATCH: 'Скопируйте точную цитату из текста выбранного источника.',
  CLAIM_VALUE: 'Для подтверждения заполните значение.',
  RANGE_EXCLUDES_BASE: 'Базовое значение должно входить в указанный диапазон.',
  INVALID_RANGE: 'Укажите корректные границы диапазона. Нижняя граница не должна превышать верхнюю.',
  BEFORE_LAUNCH: 'До месяца запуска укажите ноль новых пациентов.',
  MARKET_COHORT: 'Сохраните российскую целевую когорту перед расчётом.',
  EVIDENCE_CONFIRMATION: 'Подтвердите основание этого параметра.',
  EVIDENCE_OUTSIDE_SNAPSHOT: 'Выберите источник из текущего среза.',
}
const shares = new Set(['eligibility_share', 'access_share', 'uptake_share', 'monthly_dropout_share'])
const format = (value: number) => value.toLocaleString('ru-RU')
function message(field: FieldError['field'], code: string, values: unknown) {
  const number = (key: string) => {
    const value = values && typeof values === 'object' && Object.hasOwn(values, key)
      ? (values as Record<string, unknown>)[key] : undefined
    return typeof value === 'number' && Number.isFinite(value) ? format(value) : undefined
  }
  const key = String(field.at(-1))
  const label = Object.hasOwn(labels, key) ? labels[key] : undefined
  if (code === 'POPULATION_MIN_ORDER') {
    const lower = number('lower'), base = number('base')
    return lower !== undefined && base !== undefined
      ? `Нижняя граница (${lower}) не может превышать базовую численность (${base}).`
      : 'Нижняя граница не может превышать базовую численность.'
  }
  if (code === 'PLAN_LIMIT') {
    const limit = number('limit')
    return limit === undefined ? 'План превышает доступное количество пациентов.'
      : `План превышает доступное количество пациентов (${limit}).`
  }
  if (['MIN_VALUE', 'MAX_VALUE'].includes(code) && shares.has(key)) return 'Укажите долю от 0 до 100%.'
  if (code === 'FORMAT' && key === 'language') return 'Укажите код языка из двух или трёх строчных латинских букв.'
  if (code === 'FORMAT' && key === 'country') return 'Укажите код страны из двух заглавных латинских букв.'
  if (code === 'GREATER_THAN' && key === 'daily_dose') return 'Суточная дозировка должна быть больше нуля.'
  if (code === 'MIN_VALUE' && key === 'net_price') return 'Цена упаковки не может быть отрицательной.'
  const limit = {
    MIN_LENGTH: ['min_length', 'Минимальная длина или количество'],
    MAX_LENGTH: ['max_length', 'Максимальная длина или количество'],
    MIN_VALUE: ['ge', 'Укажите значение не меньше'],
    MAX_VALUE: ['le', 'Укажите значение не больше'],
    GREATER_THAN: ['gt', 'Укажите значение больше'],
    LESS_THAN: ['lt', 'Укажите значение меньше'],
  }[code]
  if (limit) {
    const bound = number(limit[0]!)
    if (bound !== undefined) return `${limit[1]} ${bound}.`
  }
  if (Object.hasOwn(fixed, code)) return fixed[code]!
  return label ? `${label}. Проверьте значение поля.` : 'Проверьте значение поля.'
}

export function safeFieldDetails(payload: unknown): { fields: FieldError[] } | null {
  const details = (payload as { details?: { fields?: unknown } } | null)?.details
  if (!Array.isArray(details?.fields)) return null
  return { fields: details.fields.flatMap((item: unknown) => {
    if (!item || typeof item !== 'object') return []
    const { field, code, parameters } = item as Record<string, unknown>
    if (!Array.isArray(field) || typeof code !== 'string'
      || !field.every(part => typeof part === 'string' || (Number.isSafeInteger(part) && part >= 0))) return []
    return [{ field, code, message: message(field, code, parameters) }]
  }) }
}
