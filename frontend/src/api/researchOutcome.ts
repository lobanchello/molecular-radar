import type { RunDetail } from './monitoring'

const labels: Record<string, string> = {
  results_available: 'Результаты исследования',
  results_with_limits: 'Ограничения исследования',
  no_matching_events: 'Подходящих событий не обнаружено',
  search_incomplete: 'Подходящих событий не обнаружено',
  analysis_not_performed: 'Аналитические выводы не получены',
}
const descriptions: Record<string, string> = {
  results_available: 'Получены результаты в пределах проверенных источников.',
  results_with_limits: 'Получены результаты, но часть источников или разделов имеет ограничения.',
  no_matching_events: 'В проверенных источниках не найдено событий по выбранным фильтрам. Это не доказывает отсутствие событий во всём мире.',
  search_incomplete: 'Подходящих событий не найдено, но поиск или анализ документов ограничен. Нельзя сделать вывод об отсутствии новых событий.',
  analysis_not_performed: 'Найдены события или кандидаты, но не получены подтверждённые цитатами аналитические выводы. Доступны только собранные факты.',
}
const reasonLabels: Record<string,string> = {
  source_coverage: 'Неполное покрытие источников',
  no_source_coverage: 'Нет сведений о покрытии',
  saved_evidence_only: 'Использованы только сохранённые доказательства',
  web_search_stopped: 'Веб-поиск остановлен',
  discovery_incomplete: 'Поиск кандидатов не завершён',
  local_extraction_incomplete: 'Не все документы прошли резервный анализ',
  unstructured_not_fully_checked: 'Не все публикации проверены',
  analysis_interrupted: 'Анализ прерван',
  analysis_gaps: 'Пробелы доказательств в аналитических разделах',
  no_grounded_analysis: 'Нет аналитических выводов с проверяемыми цитатами',
}
export function researchOutcome(run?: RunDetail) {
  if (!run || !['completed','partial'].includes(run.status)) return undefined
  const value = run.statistics.research_outcome
  const obj = value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : undefined
  const events = run.statistics.event_count
  const candidates = run.statistics.candidate_count ?? run.statistics.agent_candidates_total
  const legacyEmpty = events === 0 || candidates === 0
  const fallback = legacyEmpty
    ? (run.status === 'partial' || run.statistics.browser_disabled_reason ? 'search_incomplete' : 'no_matching_events')
    : run.statistics.agent_candidates_analyzed === 0 && Number(candidates) > 0
      ? 'analysis_not_performed' : run.status === 'partial' ? 'results_with_limits' : 'results_available'
  const code = typeof obj?.code === 'string' && obj.code in labels ? obj.code : fallback
  return { code, label: labels[code], description: descriptions[code],
    reasons: Array.isArray(obj?.reasons) ? obj.reasons.map(r => reasonLabels[String(r)] || 'Дополнительное ограничение') : [],
    empty: code === 'search_incomplete' || code === 'no_matching_events',
  }
}
