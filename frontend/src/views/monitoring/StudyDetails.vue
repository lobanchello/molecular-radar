<script setup lang="ts">
import { computed } from 'vue'
import RestrictionBadge from '../../components/RestrictionBadge.vue'
import {
  allocations, armTypes, codeLabel, comparatorTypes, countryLabel, dateTypes, displayDate, displayLabel, displayTimestamp,
  endpoints, maskings, phaseLabel, resultStatuses, roles, studyStatuses, studyTypes, therapyTypes,
  type Cohort, type Study, type StudyResult,
} from '../../api/monitoring'

const props = defineProps<{ study: Study; cohorts: Cohort[]; results: StudyResult[]; resultTotal: number; resultOffset: number; pageSize: number; loading: boolean }>()
defineEmits<{ inspect: [id: string]; resultsPage: [offset: number] }>()
const identifierText = computed(() => props.study.identifiers.map((row) => row.external_id).join(', '))
const cohortNames = computed(() => Object.fromEntries(props.cohorts.map((item) => [item.id, item.name])))
</script>

<template>
  <div class="monitor-study">
    <h3>{{ identifierText || study.protocol_number || 'Исследование' }}</h3>
    <dl class="monitor-facts">
      <div><dt>Протокол</dt><dd>{{ study.protocol_number || '—' }}</dd></div>
      <div><dt>Фаза</dt><dd>{{ study.phase ? phaseLabel(study.phase) : study.phase_tags?.map((tag) => phaseLabel(tag)).join(', ') || '—' }}</dd></div>
      <div><dt>Спонсор</dt><dd>{{ study.sponsor || '—' }}</dd></div>
      <div><dt>Статус</dt><dd>{{ codeLabel(studyStatuses, study.status) }}</dd></div>
      <div><dt>Страны</dt><dd>{{ study.countries?.map((code) => countryLabel(code)).join(', ') || '—' }}</dd></div>
      <div><dt>Участники</dt><dd>{{ study.enrollment ?? '—' }}<template v-if="study.design?.enrollment_type"> · {{ displayLabel(dateTypes, study.design.enrollment_type) }}</template></dd></div>
      <div><dt>Начало</dt><dd>{{ displayDate(study.start_date) }}</dd></div>
      <div><dt>Завершение</dt><dd>{{ displayDate(study.completion_date) }}<template v-if="study.design?.completion_date_type"> · {{ displayLabel(dateTypes, study.design.completion_date_type) }}</template></dd></div>
      <div v-if="study.design?.study_type"><dt>Тип исследования</dt><dd>{{ codeLabel(studyTypes, study.design.study_type) }}</dd></div>
      <div v-if="study.design?.randomization"><dt>Рандомизация</dt><dd>{{ codeLabel(allocations, study.design.randomization) }}</dd></div>
      <div v-if="study.design?.masking"><dt>Ослепление</dt><dd>{{ codeLabel(maskings, study.design.masking) }}</dd></div>
    </dl>
    <div v-if="study.identifiers.length" class="toolbar">
      <span class="muted">Регистрационные записи</span>
      <template v-for="identifier in study.identifiers" :key="identifier.source_id + identifier.external_id">
        <button v-if="identifier.source_record_id" type="button" @click="$emit('inspect', identifier.source_record_id)">{{ identifier.external_id }}</button>
        <span v-else class="badge">{{ identifier.external_id }}</span>
        <RestrictionBadge :value="identifier" />
      </template>
    </div>
    <p v-if="study.design?.status_conflict" class="notice">Статусы в источниках расходятся.</p>

    <details v-if="study.design?.arms?.length || cohorts.length" open>
      <summary>Группы и когорты</summary>
      <ul><li v-for="arm in study.design?.arms" :key="arm.key">
        {{ arm.name }}<template v-if="arm.arm_type"> · {{ codeLabel(armTypes, arm.arm_type) }}</template><template v-if="arm.description"> — {{ arm.description }}</template>
        <button v-if="arm.source_record_id" type="button" @click="$emit('inspect', arm.source_record_id)">Источник</button>
      </li></ul>
      <ul><li v-for="cohort in cohorts" :key="cohort.id">{{ cohort.name }}<template v-if="cohort.age_min != null || cohort.age_max != null"> · {{ cohort.age_min ?? '—' }}–{{ cohort.age_max ?? '—' }} лет</template></li></ul>
    </details>
    <details v-if="study.design?.interventions?.length || study.candidates.length" open>
      <summary>Вмешательства</summary>
      <ul v-if="study.design?.interventions?.length">
        <li v-for="(item, index) in study.design.interventions" :key="index">
          <strong>{{ item.name }}</strong> · {{ displayLabel(roles, item.role) }} · {{ displayLabel(therapyTypes, item.therapy_type) }}
          <template v-if="item.product_key"> · Форма {{ item.product_key }}</template>
          <template v-if="item.comparator_type"> · {{ displayLabel(comparatorTypes, item.comparator_type) }}</template>
          <template v-if="item.arm_keys.length"> · Группы {{ item.arm_keys.join(', ') }}</template>
          <template v-if="item.description"> — {{ item.description }}</template>
          <button v-if="item.source_record_id" type="button" @click="$emit('inspect', item.source_record_id)">Источник</button>
        </li>
      </ul>
      <ul v-else><li v-for="item in study.candidates" :key="item.candidate_id + item.role">{{ item.candidate_id.slice(0, 8) }} · {{ displayLabel(roles, item.role) }}</li></ul>
    </details>
    <details v-if="study.design?.status_observations?.length">
      <summary>Наблюдения статусов</summary>
      <ul>
        <li v-for="(item, index) in study.design.status_observations" :key="index">
          {{ item.scope === 'site' ? item.site_name || 'Площадка' : 'Исследование' }} · {{ codeLabel(studyStatuses, item.normalized_status || item.raw_status, 'Статус неизвестен') }} · {{ displayLabel(resultStatuses, item.result_status) }}
          <template v-if="item.updated_at"> · Обновлено {{ displayTimestamp(item.updated_at) }}</template>
          <template v-if="item.verified_at"> · Проверено {{ displayDate(item.verified_at) }}</template>
          <template v-if="item.results_first_published_at"> · Первая публикация {{ displayTimestamp(item.results_first_published_at) }}</template>
          <template v-if="item.stop_reason"> · {{ item.stop_reason }}</template>
          <button type="button" @click="$emit('inspect', item.source_record_id)">Источник</button>
        </li>
      </ul>
    </details>
    <h3>Конечные точки</h3>
    <p v-if="!study.design?.endpoints?.length" class="muted">Определения конечных точек отсутствуют в этом выпуске.</p>
    <div v-else class="table-wrap">
      <table>
        <thead><tr><th>Тип</th><th>Определение</th><th>Срок</th><th>Единица</th><th>Теги</th><th>Источник</th></tr></thead>
        <tbody>
          <tr v-for="point in study.design.endpoints" :key="point.key">
            <td>{{ displayLabel(endpoints, point.type) }}</td>
            <td>{{ point.name }}<small v-if="point.response_criteria" class="muted">{{ point.response_criteria }}</small></td>
            <td>{{ point.time_frame || '—' }}</td><td>{{ point.unit || '—' }}</td><td>{{ point.tags?.join(', ') || '—' }}</td>
            <td><button type="button" @click="$emit('inspect', point.source_record_id)">Открыть</button></td>
          </tr>
        </tbody>
      </table>
    </div>
    <h3>Опубликованные результаты</h3>
    <p v-if="loading" class="notice" aria-live="polite">Загружаем результаты…</p>
    <p v-else-if="!results.length" class="muted">В этом выпуске нет опубликованных результатов. Это не свидетельствует о неэффективности.</p>
    <div v-else class="table-wrap">
      <table>
        <thead><tr><th>Точка</th><th>Группа</th><th>Когорта</th><th>Срок</th><th>Численность</th><th>Значение</th><th>Публикация</th><th>Источник</th></tr></thead>
        <tbody>
          <tr v-for="result in results" :key="result.id">
            <td>{{ result.endpoint }}<small class="muted">{{ displayLabel(endpoints, result.endpoint_type) }}</small></td><td>{{ result.arm }}</td>
            <td>{{ result.cohort_id ? cohortNames[result.cohort_id] || result.cohort_id : '—' }}</td><td>{{ result.followup || '—' }}</td>
            <td>{{ result.sample_size ?? '—' }}</td>
            <td>
              {{ result.value == null ? '—' : [result.value, result.unit].filter(Boolean).join(' ') }}
              <details v-if="result.statistics && Object.keys(result.statistics).length"><summary>Статистика</summary><pre>{{ JSON.stringify(result.statistics, null, 2) }}</pre></details>
            </td>
            <td>{{ displayTimestamp(result.published_at) }}</td>
            <td><button type="button" @click="$emit('inspect', result.source_record_id)">Открыть</button></td>
          </tr>
        </tbody>
      </table>
    </div>
    <nav v-if="resultTotal > pageSize" class="toolbar" aria-label="Страницы опубликованных результатов">
      <button type="button" :disabled="loading || resultOffset === 0" @click="$emit('resultsPage', Math.max(0, resultOffset - pageSize))">Назад</button>
      <span>{{ resultOffset + 1 }}–{{ Math.min(resultOffset + pageSize, resultTotal) }} из {{ resultTotal }}</span>
      <button type="button" :disabled="loading || resultOffset + pageSize >= resultTotal" @click="$emit('resultsPage', resultOffset + pageSize)">Дальше</button>
    </nav>
  </div>
</template>

<style scoped>
.monitor-facts { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%, 9rem), 1fr)); gap:.9rem; }
.monitor-facts dt { color:var(--muted); }
.monitor-facts dd { margin:.25rem 0 0; }
small { display:block; }
</style>
