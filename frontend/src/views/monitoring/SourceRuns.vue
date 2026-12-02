<script setup lang="ts">
import { displayLabel, displayTimestamp, queryStatuses, sourceStatuses, type SourceRun } from '../../api/monitoring'

const props = defineProps<{ sources: SourceRun[]; names: Record<string, string> }>()
const sourceTitle = (s: SourceRun) => {
  const name = props.names[s.source_id] || ''
  return ({clinicaltrials:'ClinicalTrials.gov',pubmed:'PubMed',pubchem:'PubChem',fda:'FDA / Drugs@FDA',fda_labels:'Инструкции FDA',pmda:'PMDA (Япония)',jrct:'jRCT (Япония)',mhlw:'MHLW (Япония)',cde:'CDE (Китай)',chictr:'ChiCTR (Китай)',nmpa:'NMPA (Китай)',grls:'ГРЛС (Россия)',pmc:'PubMed Central',company_astrazeneca:'AstraZeneca',company_visen:'VISEN'} as Record<string,string>)[name] || name || 'Источник'
}
function reason(s: SourceRun) {
  const text = [...(s.details?.warnings || []), s.error || ''].join('; ')
  if (text.includes('No approved import') || text.includes('Manual batch')) return 'Требуется импорт подтверждённых документов'
  if (text.includes('SourceProtocolError')) return 'Ошибка ответа внешнего источника'
  if (text.includes('budget') || text.includes('budget exhausted')) return 'Достигнут лимит сбора'
  return s.status === 'completed' ? '—' : s.status === 'partial' ? 'Неполное покрытие' : s.status === 'unavailable' ? 'Нет доступных данных' : '—'
}
</script>

<template>
  <p v-if="!sources.length" class="muted">Нет сведений об обработке источников.</p>
  <template v-else>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Источник</th><th>Статус</th><th>Метод</th><th>Записи</th><th>Сообщение</th></tr></thead>
        <tbody>
          <tr v-for="source in sources" :key="source.id">
            <td>{{ sourceTitle(source) }}</td>
            <td><span class="badge" :data-status="source.status">{{ sourceStatuses[source.status] }}</span></td>
            <td>{{ displayLabel({ api: 'API', import: 'Импорт', web: 'Веб', document: 'Документ' }, source.method) }}</td>
            <td>{{ source.status === 'unavailable' || source.status === 'failed' ? '—' : source.records_count }}</td>
            <td>{{ reason(source) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <details class="source-diagnostics"><summary>Техническая диагностика источников</summary>
    <template v-for="source in sources" :key="source.id">
      <details v-if="source.details?.queries?.length">
        <summary>Запросы · {{ names[source.source_id] || source.source_id }}</summary>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Запрос</th><th>Страна</th><th>Статус</th><th>Записи</th><th>Время проверки</th><th>Сообщение</th></tr></thead>
            <tbody>
              <tr v-for="(query, index) in source.details.queries" :key="index">
                <td>{{ query.query }}</td>
                <td>{{ query.country || 'Глобальный' }}</td>
                <td>{{ queryStatuses[query.status] }}</td>
                <td>{{ query.records_count ?? '—' }}</td>
                <td>{{ displayTimestamp(query.checked_at) }}</td>
                <td>{{ query.error || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>
    </template>
    </details>
  </template>
</template>

<style scoped>
.source-diagnostics {margin-top:1rem;overflow-wrap:anywhere;}
.source-diagnostics details {padding:.6rem 0;}
.source-diagnostics td {max-width:28rem;white-space:normal;overflow-wrap:anywhere;}
</style>
