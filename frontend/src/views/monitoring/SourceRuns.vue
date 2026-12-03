<script setup lang="ts">
import { accessMethods, displayLabel, sourceStatuses, sourceTitle as keyTitle, type SourceRun } from '../../api/monitoring'

const props = defineProps<{ sources: SourceRun[]; names: Record<string, string> }>()
const sourceTitle = (s: SourceRun) => {
  const name = props.names[s.source_id] || String(s.details?.adapter_key || '')
  return keyTitle(name) || 'Источник'
}
function reason(s: SourceRun) {
  const text = [...(s.details?.warnings || []), s.error || ''].join('; ')
  if (text.includes('Targeted document retrieval failed')) return `Ошибки получения документов; сохранено записей: ${s.records_count}.`
  if (text.includes('No approved import') || text.includes('Manual batch')) return 'Требуется импорт подтверждённых документов'
  if (text.includes('SourceProtocolError')) return 'Ошибка ответа внешнего источника'
  if (/budget/i.test(text)) return `Достигнут лимит сбора. Сохранено записей: ${s.records_count}.`
  if (text.includes('Approval indication must be confirmed')) return 'Показание требует подтверждения официальной инструкцией.'
  if (s.status === 'partial' && s.records_count > 0) return `Сохранено записей: ${s.records_count}. Покрытие источника неполное.`
  return s.status === 'completed' ? '—' : s.status === 'partial' ? 'Неполное покрытие' : s.status === 'unavailable' ? 'Нет доступных данных' : '—'
}
</script>

<template>
  <p v-if="!sources.length" class="muted">Источники не опрашивались.</p>
  <template v-else>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Источник</th><th>Статус</th><th>Метод</th><th>Записи</th><th>Сообщение</th></tr></thead>
        <tbody>
          <tr v-for="source in sources" :key="source.id">
            <td>{{ sourceTitle(source) }}</td>
            <td><span class="badge" :data-status="source.status">{{ displayLabel(sourceStatuses, source.status) }}</span></td>
            <td>{{ displayLabel(accessMethods, source.method) }}</td>
            <td>{{ source.status === 'unavailable' || source.status === 'failed' ? '—' : source.records_count }}</td>
            <td>{{ reason(source) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </template>
</template>
