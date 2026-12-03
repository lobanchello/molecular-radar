import demoScenarios from './demo-scenarios.json'
import type { components } from './openapi'

type Schemas = components['schemas']
type Row = Record<string, unknown> & { id: string }
const instant = '2025-01-20T09:30:00Z'
const dates = ['2025-01-05', '2025-01-20']
const uuid = (id: number) => '00000000-0000-4000-8000-' + String(id).padStart(12, '0')
const diseaseId = uuid(1), sourceId = uuid(2), recordId = uuid(3)
const disease: Row = { id: diseaseId, name: 'Демонстрационное показание', name_en: 'Demo indication', subtype: null, aliases: [], related_terms: [], search_queries: {}, version: 1, checked_at: null }
const diseases = [disease]
const source = { id: sourceId, name: 'Демонстрационный реестр', base_url: 'https://example.invalid', country: 'US', kind: 'registry', access_method: 'import', enabled: true, adapter_key: 'demo' } satisfies Schemas['SourceRead']
// Synthetic restriction marks: one per code, on reserved example.invalid hosts only.
const restriction = (code: string, label: string, basis_url: string | null) => ({
  code, label, basis: 'Условное основание для демонстрации пометки.', basis_url, checked_on: '2025-01-20',
})
const blocked = restriction('blocked_in_ru', 'Ресурс ограничен на территории РФ', 'https://example.invalid/basis')
const unavailable = restriction('provider_unavailable_from_ru', 'Сервис недоступен из РФ', null)
const sources: Row[] = [
  source,
  { ...source, id: uuid(4), name: 'Учебный источник · Япония', country: 'JP' },
  { ...source, id: uuid(5), name: 'Учебный источник · Китай', country: 'CN' },
  { ...source, id: uuid(6), name: 'Условный ограниченный ресурс', base_url: 'https://blocked.example.invalid', country: null, kind: 'publication', access_method: 'web', ru_restriction: blocked },
  { ...source, id: uuid(7), name: 'Условный зарубежный сервис', base_url: 'https://provider.example.invalid', country: null, kind: 'other', access_method: 'api', ru_restriction: unavailable },
]
const record: Row = { id: recordId, source_id: sourceId, external_id: 'DEMO-01', url: 'https://example.invalid/demo', title: 'Учебный источник', publisher: 'Демонстрационный реестр', fetched_at: instant, content_hash: '0'.repeat(64), content: 'Синтетическая запись для проверки интерфейса.', date_precision: {} }
const blockedRecord: Row = { ...record, id: uuid(8), source_id: uuid(6), external_id: 'DEMO-02', url: 'https://blocked.example.invalid/demo', title: 'Учебная запись ограниченного ресурса', publisher: 'Условный ограниченный ресурс', ru_restriction: blocked }
const unavailableRecord: Row = { ...record, id: uuid(9), source_id: uuid(7), external_id: 'DEMO-03', url: 'https://provider.example.invalid/demo', title: 'Учебная запись зарубежного сервиса', publisher: 'Условный зарубежный сервис', ru_restriction: unavailable }
const records = [record, blockedRecord, unavailableRecord]
const evidence = records.map(item => ({ ...item, content: undefined }))
// Synthetic quality checks: an empty draft benchmark and a draft one with every counter filled.
const quality = [
  { benchmark_status: 'draft', labeled_records: 0, tp: 0, fp: 0, fn: 0, precision: null, recall: null, missing: [], unexpected: [], unlabeled_release_events: 1 },
  { benchmark_status: 'draft', labeled_records: 3, tp: 1, fp: 1, fn: 2, precision: 0.5, recall: 0.333, missing: ['DEMO-STUDY|recruitment_started', 'DEMO-STUDY|interim_results'], unexpected: ['DEMO-03|protocol_published'], unlabeled_release_events: 0 },
]
const runs: Row[] = dates.map((day, index) => ({
  id: uuid(10 + index), disease_id: diseaseId, snapshot_id: uuid(20 + index),
  period_start: '2025-01-01', period_end: day, as_of: day, status: 'completed',
  created_at: day + 'T09:00:00Z', started_at: day + 'T09:00:10Z', finished_at: day + 'T09:01:00Z',
  parameters: { source_ids: [sourceId], countries: ['US'], event_kinds: ['protocol_published'] },
  statistics: { candidates_count: index ? 3 : 2, events_count: index ? 2 : 1, records_after: 1, quality: quality[index] }, versions: { demo: '1' }, errors: [],
}))
const coverageNotes = [
  'demo: source coverage incomplete', 'demo: enrichment coverage incomplete',
  ...['a', 'b', 'c', 'd', 'e'].map(host => `web:${host}.example.invalid: targeted documents found; coverage incomplete`),
  'Условные данные: выпуск собран для показа интерфейса.',
]
const snapshots: Row[] = runs.map((run, index) => ({ id: String(run.snapshot_id), as_of: run.as_of, created_at: run.finished_at, kind: 'observed', frozen_at: run.finished_at, limitations: index ? coverageNotes : null, record_count: 1, run_ids: [run.id] }))
const candidates: Row[] = ['DEMO-A', 'DEMO-B', 'DEMO-C'].map((name, index) => ({
  id: uuid(30 + index), name, product_type: index === 1 ? 'biologic' : 'small_molecule', event_count: index === 1 ? 0 : 1, phases: [], aliases: [],
  latest_event_date: index === 1 ? null : dates[index ? 1 : 0], targets: null, mechanism_of_action: null, developers: [], technology: null, products: [], classification_codes: [],
  disease_ids: [diseaseId], study_ids: [], evidence, events: [],
}))
const events: Row[] = [0, 2].map((index, i) => ({ id: uuid(50 + i), candidate_id: candidates[index].id, candidate_name: candidates[index].name, disease_id: diseaseId, kind: 'protocol_published', event_date: dates[i], country: 'US', date_precision: 'day', signal: i ? 'negative' : 'neutral', summary: 'Условное событие для просмотра интерфейса.', evidence: [evidence[0], evidence[i + 1]], boundary_uncertain: false }))
const studyId = uuid(40)
const study: Row = {
  id: studyId, protocol_number: 'DEMO-PROTOCOL', sponsor: 'Условный спонсор', phase: 'I/II', phase_tags: ['I', 'II'],
  status: 'completed', countries: ['US'], enrollment: null, disease_ids: [diseaseId],
  identifiers: [{ source_id: sourceId, external_id: 'DEMO-STUDY', source_record_id: recordId }],
  candidates: [{ candidate_id: candidates[0].id, role: 'investigational' }],
  design: {
    study_type: 'Синтетический пример', arms: [{ key: 'demo-arm', name: 'Условная группа' }],
    interventions: [{ candidate_id: candidates[0].id, name: 'DEMO-A', therapy_type: 'unknown', role: 'investigational', arm_keys: ['demo-arm'] }],
    endpoints: [{ key: 'demo-endpoint', name: 'Условная конечная точка', type: 'exploratory', tags: [], source_record_id: recordId }],
    status_observations: [],
  },
}
const studyCohort: Row = { id: uuid(41), disease_id: diseaseId, study_id: studyId, kind: 'study', name: 'Условная группа' }
const result: Row = { id: uuid(42), study_id: studyId, source_record_id: recordId, cohort_id: studyCohort.id, endpoint: 'Условная конечная точка', endpoint_key: 'demo-endpoint', endpoint_type: 'exploratory', arm: 'Условная группа', value: null, unit: null, sample_size: null }
Object.assign(candidates[0], {
  phases: ['I', 'II'], study_ids: [studyId], events: [events[0]],
  targets: ['Условная мишень'], mechanism_of_action: 'Условный механизм действия', developers: ['Условный разработчик'],
  technology: { description: 'Условное описание технологии производства' },
})
events[0].study_id = studyId
const claims: Row[] = []
const reviews: Row[] = []
const recommendations: Row[] = []
const scenarios: Row[] = demoScenarios
const dossiers: Row[] = []
const targetCohort: Row = { id: uuid(65), name: 'Условная целевая когорта', kind: 'russian_target', disease_id: diseaseId, study_id: null }
function makeDossier(candidate: Row, run: Row, id: string, version = 1): Row {
  return {
    id, candidate_id: candidate.id, disease_id: diseaseId, snapshot_id: run.snapshot_id, version, status: 'draft', created_at: instant, cohort_id: null, reviewed_by: null, reviewed_at: null, claims: [], recommendations: [],
    content: { run_id: run.id, passport: { name: candidate.name, product_type: candidate.product_type }, target_cohort: null, clinical_evidence: null, comparability: null, russian_alternatives: [], patent_assessment: null, technology: null, world_context: null, limitations: ['Демонстрационные данные.'] },
  }
}
const marketDossier = makeDossier(candidates[0], runs[1], uuid(60))
marketDossier.cohort_id = targetCohort.id
Object.assign(marketDossier.content as object, { target_cohort: targetCohort })
for (const scenario of scenarios) {
  if (scenario.dossier_id === marketDossier.id) scenario.cohort_id = targetCohort.id
}
dossiers.push(marketDossier, makeDossier(candidates[1], runs[1], uuid(61)))
claims.push({ id: uuid(80), dossier_id: uuid(60), field_path: 'passport.name', value: 'DEMO-A', source_record_id: recordId, excerpt: record.content, status: 'unverified', reviewed_by: null, reviewed_at: null })
const lookup = (rows: Row[], id?: string) => rows.find(row => row.id === id)
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'content-type': 'application/json' } })
const fail = (status: number, code: string, message: string) => json({ code, message, details: null }, status)
const missing = () => fail(404, 'NOT_FOUND', 'Демонстрационная запись не найдена.')
const unsupported = () => fail(422, 'DEMO_UNAVAILABLE', 'Действие доступно при подключении реального backend.')
const withId = (body: Record<string, unknown>): Row => ({ ...body, id: crypto.randomUUID() })
const dateNow = () => new Date().toISOString()
const matches = (row: Row, key: string, expected: string) => String(row[key] ?? '') === expected
function page<T>(records: T[], query: URLSearchParams) {
  const limit = Math.min(100, Math.max(1, Number(query.get('limit')) || 20))
  const offset = Math.max(0, Number(query.get('offset')) || 0)
  return json({ total: records.length, limit, offset, items: records.slice(offset, offset + limit) })
}
function filtered(rows: Row[], query: URLSearchParams, fields: string[]) {
  return rows.filter(row => fields.every(key => !query.has(key) || query.getAll(key).some(value => matches(row, key, value))))
}
function dossierDetail(row: Row) {
  return { ...row, claims: claims.filter(item => item.dossier_id === row.id), recommendations: recommendations.filter(item => item.dossier_id === row.id) }
}
const simulatedRuns = new Map<string, number>()

export function demoRequest(path: string, method: string, query: URLSearchParams, payload?: unknown, signal?: AbortSignal): Response {
  signal?.throwIfAborted()
  const body = (payload ?? {}) as Record<string, unknown>
  const [resource, id, action] = path.split('/').filter(Boolean)
  if (resource === 'health') return json({ status: 'ok', database: 'ok' })
  if (resource === 'sources') {
    const row = lookup(sources, id)
    return id ? row ? json(row) : missing() : page(filtered(sources, query, ['country', 'kind', 'enabled']), query)
  }
  if (resource === 'diseases') {
    const row = lookup(diseases, id)
    if (method === 'POST') {
      const next = withId({ aliases: [], related_terms: [], search_queries: {}, ...body, version: 1 })
      diseases.push(next)
      return json(next, 201)
    }
    if (id && !row) return missing()
    if (row && method === 'PATCH') {
      if (body.expected_version !== row.version) return fail(409, 'DISEASE_VERSION_CONFLICT', 'Версия справочника изменилась.')
      const { expected_version: _, ...values } = body
      Object.assign(row, values, { version: Number(row.version) + 1 })
    }
    if (row) return json(row)
    const term = query.get('q')?.toLowerCase() ?? ''
    return page(diseases.filter(item => JSON.stringify(item).toLowerCase().includes(term)), query)
  }
  if (resource === 'runs') {
    if (method === 'POST') {
      const next = withId({ ...body, snapshot_id: null, status: 'pending', created_at: dateNow(), started_at: null, finished_at: null, errors: [], versions: { demo: '1' }, parameters: body, statistics: {} })
      runs.unshift(next)
      simulatedRuns.set(next.id, Date.now())
      return json({ id: next.id, status: 'pending' }, 202)
    }
    if (!id) return page(filtered(runs, query, ['status', 'disease_id', 'snapshot_id']), query)
    const row = lookup(runs, id)
    if (!row) return missing()
    const start = simulatedRuns.get(id)
    if (start !== undefined) {
      const elapsed = Date.now() - start
      if (elapsed >= 1000 && row.status === 'pending') Object.assign(row, { status: 'running', started_at: dateNow() })
      if (elapsed >= 3500 && row.status === 'running') {
        const snapshot = withId({ as_of: row.as_of, created_at: dateNow(), frozen_at: dateNow(), kind: 'observed', record_count: 0, run_ids: [id] })
        snapshots.push(snapshot)
        Object.assign(row, { status: 'completed', snapshot_id: snapshot.id, finished_at: dateNow(), statistics: { candidates_count: 0, events_count: 0, records_after: 0 } })
      }
    }
    if (action === 'sources') {
      const parameters = row.parameters as Record<string, unknown>
      const selected = Array.isArray(parameters.source_ids) ? parameters.source_ids : []
      return json(selected.map((source_id, index) => ({ id: uuid(70 + index), run_id: id, source_id, status: row.status, method: 'import', records_count: Number((row.statistics as Row).records_after ?? 0), details: {} })))
    }
    return json(row)
  }
  if (resource === 'snapshots') {
    if (id === 'compare') {
      const from = query.get('from_run_id') ?? ''
      const to = query.get('to_run_id') ?? ''
      if (!lookup(runs, from) || !lookup(runs, to)) return missing()
      const later = to === uuid(11) && from === uuid(10)
      const earlier = from === uuid(11) && to === uuid(10)
      return json({ from_run_id: from, to_run_id: to, added_events: later ? events.slice(1) : [], removed_events: earlier ? events.slice(1) : [], changed_events: [], added_candidates: later ? candidates.slice(2) : [], removed_candidates: earlier ? candidates.slice(2) : [], coverage_changes: [], limitations: ['Сравниваются условные данные.'] })
    }
    if (!id) return page(snapshots, query)
    const row = lookup(snapshots, id)
    return row ? action === 'records' ? page(records, query) : json(row) : missing()
  }
  if (resource === 'candidates' || resource === 'events') {
    const runId = query.get('run_id')
    const older = runId === uuid(10), seeded = older || runId === uuid(11)
    const collection = resource === 'candidates' ? candidates : events
    const visible = seeded ? collection.slice(0, older ? collection.length - 1 : collection.length) : []
    const filterKeys = resource === 'candidates' ? ['product_type'] : ['candidate_id', 'country', 'kind', 'signal']
    const term = query.get('q')?.toLowerCase() ?? ''
    const selected = filtered(visible, query, filterKeys).filter(row => String(row.name ?? row.summary ?? '').toLowerCase().includes(term))
    if (!id) return page(selected, query)
    const row = lookup(selected, id)
    return row ? json(row) : missing()
  }
  if (resource === 'imports' && method === 'POST') {
    const entries = Array.isArray(body.records) ? body.records as Record<string, unknown>[] : []
    const imported = entries.map(item => withId({ ...item, source_id: body.source_id, fetched_at: dateNow(), content_hash: '0'.repeat(64), date_precision: item.date_precision ?? {} }))
    records.push(...imported)
    return json({ source_id: body.source_id, inserted: imported.length, duplicates: 0, record_ids: imported.map(row => row.id) }, 201)
  }
  if (resource === 'source-records') {
    const row = lookup(records, id)
    return id ? row ? json(row) : missing() : page(filtered(records, query, ['source_id']), query)
  }
  if (resource === 'dossiers') {
    const row = lookup(dossiers, id)
    if (id && !row) return missing()
    if (row && action === 'claims') {
      if (method === 'POST') {
        if (row.status === 'published') return fail(409, 'DOSSIER_PUBLISHED', 'Создайте новую редакцию.')
        const claim = withId({ ...body, dossier_id: id, status: body.status ?? 'unverified', reviewed_by: body.status === 'verified' ? body.actor : null, reviewed_at: body.status === 'verified' ? dateNow() : null })
        claims.push(claim)
        return json(claim, 201)
      }
      return page(filtered(claims.filter(item => item.dossier_id === id), query, ['status']), query)
    }
    if (row && action === 'revisions' && method === 'POST') {
      const revision = withId({ ...row, version: Number(row.version) + 1, status: 'draft', reviewed_by: null, reviewed_at: null })
      dossiers.push(revision)
      return json(dossierDetail(revision), 201)
    }
    if (row && method === 'PATCH') {
      if (row.status === 'published') return fail(409, 'DOSSIER_PUBLISHED', 'Создайте новую редакцию.')
      const { actor, reason: _, limitations, ...values } = body
      if (Array.isArray(limitations)) Object.assign(row.content as object, { limitations })
      Object.assign(row, values, { reviewed_by: body.status ? actor : row.reviewed_by, reviewed_at: body.status ? dateNow() : row.reviewed_at })
    }
    if (row) return json(dossierDetail(row))
    if (method === 'POST') {
      const candidate = lookup(candidates, String(body.candidate_id))
      const run = lookup(runs, String(body.run_id))
      if (!candidate || !run) return missing()
      const next = makeDossier(candidate, run, crypto.randomUUID())
      dossiers.push(next)
      return json(dossierDetail(next), 201)
    }
    return page(filtered(dossiers, query, ['candidate_id', 'disease_id', 'snapshot_id', 'status']), query)
  }
  if (resource === 'claims') {
    const row = lookup(claims, id)
    if (!row) return missing()
    if (action === 'history') return page(reviews.filter(entry => entry.entity_id === id), query)
    if (method === 'PATCH') {
      if (lookup(dossiers, String(row.dossier_id))?.status === 'published') return fail(409, 'DOSSIER_PUBLISHED', 'Создайте новую редакцию.')
      const { actor, reason, ...values } = body
      const before = { ...row }
      Object.assign(row, values)
      if (body.status === 'verified') Object.assign(row, { reviewed_by: actor, reviewed_at: dateNow() })
      reviews.unshift(withId({ entity_type: 'claim', entity_id: id, dossier_id: row.dossier_id, actor, reason, operation: 'edit', before, after: { ...row }, created_at: dateNow() }))
    }
    return json(row)
  }
  if (resource === 'recommendations' && id === 'revisions' && method === 'POST') {
    const dossier = lookup(dossiers, String(body.dossier_id))
    if (!dossier) return missing()
    if (dossier.status === 'published') return fail(409, 'DOSSIER_PUBLISHED', 'Создайте новую редакцию.')
    const last = recommendations.find(item => item.dossier_id === dossier.id && item.assessment)
    if ((last?.id ?? null) !== body.expected_recommendation_id || dossier.cohort_id !== body.expected_cohort_id) {
      return fail(409, 'DECISION_VERSION_CONFLICT', 'Откройте актуальную версию.')
    }
    const scenario = lookup(scenarios, String(body.market_scenario_id))
    if (body.market_scenario_id && (!scenario || scenario.dossier_id !== dossier.id)) return missing()
    if (body.prioritize_research || body.commercial_option) return unsupported()
    const basis = { evidence_refs: [], factors: [], limitations: ['Учебные данные.'],
      main_risk: 'Требуется проверка первичных данных.',
      reconsider_if: 'После поступления проверяемых результатов.' }
    const next = withId({
      dossier_id: dossier.id, market_scenario_id: scenario?.id ?? null, action: 'monitor',
      conditional: true, commercial_stale: false, rationale: { evidence_refs: [] },
      main_risk: basis.main_risk, reconsider_if: basis.reconsider_if, checked_at: null,
      created_at: dateNow(), author: 'Демонстрационный режим',
      assessment: {
        research: { ...basis, action: 'insufficient_evidence', rationale: 'В учебном срезе недостаточно клинических данных.',
          next_step: 'Сверьте конечные точки и безопасность с первичным документом.' },
        commercial: { ...basis, action: 'insufficient_data', rationale: 'Российские коммерческие основания требуют проверки.',
          next_step: 'Уточните применимость когорты, доступ и права.' },
        snapshot_id: dossier.snapshot_id, cohort_id: dossier.cohort_id,
        scenario_kind: scenario?.kind ?? null, scenario_version: scenario?.version ?? null,
        version: Number((last?.assessment as Row | undefined)?.version ?? 0) + 1,
        supersedes_id: last?.id ?? null, rules_version: '3.5.0', review_status: 'preliminary',
        author_type: 'rules', reason: body.reason,
      },
    })
    recommendations.unshift(next)
    return json(next, 201)
  }
  if (resource === 'recommendations') {
    if (method === 'POST') {
      const next = withId({ ...body, created_at: dateNow() })
      recommendations.push(next)
      return json(next, 201)
    }
    return page(filtered(recommendations, query, ['dossier_id']), query)
  }
  if (resource === 'market') {
    if (id === 'calculate' || method !== 'GET') return unsupported()
    const scenario = lookup(scenarios, action)
    return action ? scenario ? json(scenario) : missing() : page(filtered(scenarios, query, ['dossier_id', 'kind']).sort((a, b) => Number(b.version) - Number(a.version)), query)
  }
  if (resource === 'exports') {
    if (method !== 'POST' || body.format !== 'json') return unsupported()
    const row = lookup([...runs, ...dossiers, ...scenarios], String(body.resource_id))
    return row ? new Response(JSON.stringify(row, null, 2), { headers: { 'content-type': 'application/json', 'content-disposition': 'attachment; filename="radar-demo.json"' } }) : missing()
  }
  if (resource === 'reviews' && !id) return page(filtered(reviews, query, ['entity_id', 'dossier_id', 'entity_type']), query)
  if (['studies', 'cohorts', 'study-results'].includes(resource ?? '') && method === 'GET') {
    const runId = query.get('run_id')
    const seeded = runId === uuid(10) || runId === uuid(11)
    const rows = seeded ? resource === 'studies' ? [study] : resource === 'cohorts' ? [studyCohort] : [result] : []
    if (id) {
      const row = lookup(rows, id)
      return row ? json(row) : missing()
    }
    const candidateId = query.get('candidate_id')
    return page(candidateId && candidateId !== candidates[0].id ? [] : filtered(rows, query, ['study_id', 'cohort_id', 'endpoint_type']), query)
  }
  if (['patents', 'alternatives', 'reviews'].includes(resource ?? '') && method === 'GET') return page([], query)
  return missing()
}
