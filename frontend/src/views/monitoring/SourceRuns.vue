<script setup lang="ts">
import { displayLabel, sourceStatuses, type SourceRun } from '../../api/monitoring'

const props = defineProps<{ sources: SourceRun[]; names: Record<string, string> }>()
const sourceTitle = (s: SourceRun) => {
  const name = props.names[s.source_id] || String(s.details?.adapter_key || '')
  return ({clinicaltrials:'ClinicalTrials.gov',pubmed:'PubMed',dailymed:'DailyMed / NLM',pubchem:'PubChem',fda:'FDA / Drugs@FDA',fda_labels:'Инструкции FDA',pmda:'PMDA (Япония)',jrct:'jRCT (Япония)',mhlw:'MHLW (Япония)',cde:'CDE (Китай)',chictr:'ChiCTR (Китай)',nmpa:'NMPA (Китай)',grls:'ГРЛС (Россия)',pmc:'PubMed Central',company_astrazeneca:'AstraZeneca',company_visen:'VISEN'} as Record<string,string>)[name] || name.replace(/^web:/, '').replace(/^www\./, '') || 'Источник'
}
function reason(s: SourceRun) {
  const text = [...(s.details?.warnings || []), s.error || ''].join('; ')
  if (text.includes('Targeted document retrieval failed')) return `Ошибки получения документов; сохранено записей: ${s.records_count}.`
  if (s.status === 'partial' && s.records_count > 0) {
    return `Сохранено записей: ${s.records_count}. Покрытие источника неполное.`
  }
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
  </template>
</template>
