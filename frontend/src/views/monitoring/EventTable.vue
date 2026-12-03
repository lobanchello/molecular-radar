<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { countryLabel, datePrecision, displayDate, displayLabel, eventKinds, runPath, signals, type RadarEvent } from '../../api/monitoring'
import EvidenceList from './EvidenceList.vue'

defineProps<{ entries: RadarEvent[]; runId: string; names?: Record<string, string>; inspectable?: boolean }>()
defineEmits<{ inspect: [id: string] }>()
</script>

<template>
  <p v-if="!entries.length" class="muted">Событий нет.</p>
  <div v-else class="table-wrap">
    <table>
      <thead><tr><th>Дата события</th><th>Кандидат</th><th>Событие</th><th>Страна</th><th>Описание</th><th>Сигнал</th><th>Доказательства</th></tr></thead>
      <tbody>
        <tr v-for="event in entries" :key="event.id">
          <td>
            <span class="monitor-date">{{ displayDate(event.event_date, event.date_precision) }}</span>
            <small v-if="event.date_precision !== 'day' || event.boundary_uncertain" class="monitor-date-note">
              {{ event.boundary_uncertain ? 'У границы периода · ' : '' }}Точность: {{ displayLabel(datePrecision, event.date_precision).toLocaleLowerCase('ru') }}
            </small>
          </td>
          <td><RouterLink :to="runPath(runId, '/candidates/' + event.candidate_id)">{{ names?.[event.candidate_id] || 'Кандидат ' + event.candidate_id.slice(0, 8) }}</RouterLink></td>
          <td>{{ displayLabel(eventKinds, event.kind) }}</td>
          <td>{{ countryLabel(event.country) }}</td>
          <td>{{ event.summary || '—' }}</td>
          <td><span class="badge" :data-status="event.signal" :class="'signal-' + event.signal">{{ displayLabel(signals, event.signal) }}</span></td>
          <td><EvidenceList :entries="event.evidence" :inspectable="inspectable" @inspect="$emit('inspect', $event)" /></td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.monitor-date, .badge { white-space:nowrap; }
@media (min-width:1200px) { th { overflow-wrap:normal; } }
.monitor-date-note { display:block; color:var(--warning); margin-top:.25rem; max-width:12rem; }
.signal-positive { color:#095b42; background:#e1f5eb; }
.signal-negative { color:#8d2030; background:#ffe8eb; }
.signal-neutral { color:#324b66; background:#e8f0f8; }
.signal-unknown { color:#495360; background:#e9edf0; }
</style>
