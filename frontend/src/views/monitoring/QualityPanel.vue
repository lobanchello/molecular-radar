<script setup lang="ts">
import { computed } from 'vue'
import type { RunQuality } from '../../api/extensions'
import { benchmarkStatuses, countryLabel, displayLabel, eventKinds } from '../../api/monitoring'

const props = defineProps<{ quality: RunQuality }>()
const draft = computed(() => props.quality.benchmark_status === 'draft')
// The API sends shares in the 0..1 range; a missing value means the metric could not be computed.
function percent(value: number | null) {
  if (value == null) return 'нет данных'
  return (value <= 1 ? value * 100 : value).toLocaleString('ru-RU', { maximumFractionDigits: 1 }) + ' %'
}
// Benchmark keys are "candidate|kind|country|day|study"; "?" marks an absent part.
function keyText(key: string) {
  const parts = key.split('|')
  if (parts.length !== 5) return key
  const [candidate, kind, country, day, study] = parts
  const date = /^\d{4}-\d{2}-\d{2}$/.test(day) ? day.split('-').reverse().join('.') : day === '?' ? 'дата не указана' : day
  return [
    candidate,
    displayLabel(eventKinds, kind),
    country === '?' ? 'страна не указана' : countryLabel(country),
    date,
    ...(study === '?' ? [] : [study]),
  ].join(' · ')
}
const figures = computed(() => [
  { label: 'Размечено записей', value: props.quality.labeled_records, note: 'в контрольном наборе' },
  { label: 'Найдено верно', value: props.quality.tp, note: 'совпали с разметкой' },
  { label: 'Лишних', value: props.quality.fp, note: 'разметкой не подтверждены' },
  { label: 'Пропущено', value: props.quality.fn, note: 'есть в разметке, нет в выпуске' },
  { label: 'Точность', value: percent(props.quality.precision), note: 'доля верных среди найденных' },
  { label: 'Полнота', value: percent(props.quality.recall), note: 'доля найденных среди размеченных' },
  { label: 'События вне разметки', value: props.quality.unlabeled_release_events, note: 'в метриках не учитываются' },
])
</script>

<template>
  <section class="panel" aria-labelledby="quality-title">
    <div class="toolbar">
      <h2 id="quality-title">Проверка качества</h2>
      <span class="badge" :data-status="draft ? 'partial' : 'reviewed'">Контрольный набор: {{ benchmarkStatuses[quality.benchmark_status].toLocaleLowerCase('ru') }}</span>
    </div>
    <p class="muted">События выпуска сверены с контрольным набором записей, размеченных вручную.</p>
    <p v-if="draft" class="notice">Набор не подписан экспертом, метрики предварительные.</p>
    <dl class="quality-figures">
      <div v-for="item in figures" :key="item.label"><dt>{{ item.label }}</dt><dd>{{ item.value }}</dd><small class="muted">{{ item.note }}</small></div>
    </dl>
    <details v-if="quality.missing.length">
      <summary>Пропущенные записи разметки <span class="badge">{{ quality.missing.length }}</span></summary>
      <ul class="quality-keys"><li v-for="key in quality.missing" :key="key">{{ keyText(key) }}</li></ul>
    </details>
    <details v-if="quality.unexpected.length">
      <summary>Неожиданные события выпуска <span class="badge">{{ quality.unexpected.length }}</span></summary>
      <ul class="quality-keys"><li v-for="key in quality.unexpected" :key="key">{{ keyText(key) }}</li></ul>
    </details>
    <p v-if="!quality.missing.length && !quality.unexpected.length" class="muted">Пропущенных и неожиданных записей нет.</p>
  </section>
</template>

<style scoped>
.toolbar h2 { margin:0; }
.quality-figures { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,8.5rem),1fr)); gap:.75rem; margin:1rem 0; }
.quality-figures > div { display:grid; gap:.2rem; align-content:start; padding:.7rem .8rem; border:1px solid var(--line); border-radius:8px; }
.quality-figures dt { color:var(--muted); font-size:.86rem; }
.quality-figures dd { margin:0; font-size:1.35rem; font-weight:650; }
.quality-figures small { font-size:.78rem; line-height:1.35; }
.quality-keys { max-height:16rem; overflow:auto; margin:.5rem 0 0; padding-left:1.15rem; overflow-wrap:anywhere; }
</style>
