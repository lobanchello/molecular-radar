<script setup lang="ts">
import { displayLabel, displayTimestamp, queryStatuses, sourceStatuses, type SourceRun } from '../../api/monitoring'

defineProps<{ sources: SourceRun[]; names: Record<string, string> }>()
</script>

<template>
  <p v-if="!sources.length" class="muted">Нет сведений об обработке источников.</p>
  <template v-else>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Источник</th><th>Статус</th><th>Метод</th><th>Записи</th><th>Сообщение</th></tr></thead>
        <tbody>
          <tr v-for="source in sources" :key="source.id">
            <td>{{ names[source.source_id] || source.source_id }}</td>
            <td><span class="badge" :data-status="source.status">{{ sourceStatuses[source.status] }}</span></td>
            <td>{{ displayLabel({ api: 'API', import: 'Импорт', web: 'Веб', document: 'Документ' }, source.method) }}</td>
            <td>{{ source.status === 'unavailable' || source.status === 'failed' ? '—' : source.records_count }}</td>
            <td>{{ source.details?.warnings?.join('; ') || source.error || '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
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
  </template>
</template>
