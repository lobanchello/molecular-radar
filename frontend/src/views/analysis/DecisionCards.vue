<script setup lang="ts">
import { computed } from 'vue'
import EvidenceRecord from './EvidenceRecord.vue'
import ValuePreview from './ValuePreview.vue'
import { actions, dateLabel, scenarioKinds, type Recommendation, type Schema } from './data'
import { safeLink } from './data'

const props = defineProps<{
  item: Recommendation; dossierId: string; sources: Schema<'SourceRecordSummary'>[]
}>()
const actionLabels = {
  prioritize_research: 'Приоритетное изучение', continue_research: 'Продолжить изучение',
  monitor: 'Наблюдать за результатами', deprioritize: 'Рассмотреть снижение приоритета',
  insufficient_evidence: 'Недостаточно доказательств', consider_development: 'Рассмотреть разработку',
  consider_licensing: 'Рассмотреть лицензирование', consider_manufacturing: 'Рассмотреть производство',
  defer: 'Отложить решение', insufficient_data: 'Недостаточно данных',
}
const assessment = computed(() => props.item.assessment)
const levels = computed(() => assessment.value ? [
  { title: 'Научно-исследовательская рекомендация', result: assessment.value.research, review: assessment.value.research_review_status, stale: false },
  { title: 'Коммерческая рекомендация', result: assessment.value.commercial, review: assessment.value.commercial_review_status, stale: props.item.commercial_stale },
] : [])
const sourceMap = computed(() => new Map(props.sources.map(record => [record.id, record])))
const rationaleKeys = { clinical: 'Клинические аргументы', russian_demand: 'Российский спрос',
  legal: 'Право и патенты', technology: 'Технологические ограничения' } as const
</script>

<template>
  <article class="decision">
    <template v-if="assessment">
      <p class="muted">Версия {{ assessment.version }} · {{ dateLabel(item.created_at) }} ·
        {{ assessment.author_type === 'rules' ? 'Оценка по правилам' : item.author }}</p>
      <p>{{ assessment.reason }}</p>
      <div class="decision-grid">
        <section v-for="level in levels" :key="level.title" class="decision-card">
          <h3>{{ level.title }}</h3>
          <p><strong>{{ actionLabels[level.result.action] }}</strong></p>
          <p class="muted">{{ (level.review ?? assessment.review_status) === 'expert_reviewed' ? 'Экспертно проверена' : 'Предварительная' }}</p>
          <p v-if="level.stale" class="notice">Требует пересмотра. Изменилась когорта или связанная версия сценария.</p>
          <p>{{ level.result.rationale }}</p>
          <ul v-if="level.result.factors?.length"><li v-for="(factor, i) in level.result.factors" :key="i">{{ factor }}</li></ul>
          <p><strong>Следующий шаг.</strong> {{ level.result.next_step }}</p>
          <p><strong>Основной риск.</strong> {{ level.result.main_risk }}</p>
          <p><strong>Когда пересмотреть.</strong> {{ level.result.reconsider_if }}</p>
          <ul v-if="level.result.limitations?.length" class="muted"><li v-for="(note, i) in level.result.limitations" :key="i">{{ note }}</li></ul>
          <details v-if="level.result.evidence_refs?.length">
            <summary>Источники ({{ level.result.evidence_refs.length }})</summary>
            <ul>
              <li v-for="id in level.result.evidence_refs" :key="id">
                <a v-if="safeLink(sourceMap.get(id)?.url ?? '')" :href="safeLink(sourceMap.get(id)?.url ?? '')" target="_blank" rel="noopener noreferrer">
                  {{ sourceMap.get(id)?.title || sourceMap.get(id)?.publisher || 'Первичный документ' }}
                </a>
                <EvidenceRecord v-else :id="id" />
              </li>
            </ul>
          </details>
        </section>
      </div>
    </template>
    <template v-else>
      <p class="muted">Запись прежней версии · {{ dateLabel(item.created_at) }} · {{ item.author }}</p>
      <div class="decision-grid">
        <section class="decision-card"><h3>Научно-исследовательская рекомендация</h3><p>Не оценено</p></section>
        <section class="decision-card">
          <h3>Коммерческая рекомендация</h3>
          <p><strong>{{ actions[item.action] }}</strong><span v-if="item.conditional"> · Условная</span></p>
          <p>{{ item.main_risk }}</p><p>{{ item.reconsider_if }}</p>
          <details><summary>Обоснование решения</summary>
            <template v-for="(label, key) in rationaleKeys" :key="key"><h4>{{ label }}</h4><ValuePreview :value="item.rationale[key]" /></template>
            <EvidenceRecord v-for="id in item.rationale.evidence_refs" :key="id" :id="id" />
          </details>
        </section>
      </div>
    </template>
    <p v-if="item.market_scenario_id">
      <RouterLink :to="{ path: `/dossiers/${dossierId}/market`, query: { scenario: item.market_scenario_id } }">
        {{ assessment?.scenario_kind ? scenarioKinds[assessment.scenario_kind] + ' сценарий, версия ' + assessment.scenario_version : 'Связанный экономический сценарий' }}
      </RouterLink>
    </p>
  </article>
</template>

<style scoped>
.decision { min-width: 0; overflow-wrap: anywhere; }
.decision-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(22rem, 100%), 1fr)); gap: .85rem; }
.decision-card { min-width: 0; border: 1px solid var(--line); border-radius: .65rem; padding: 1rem; }
.decision-card h3 { margin-top: 0; }
</style>
