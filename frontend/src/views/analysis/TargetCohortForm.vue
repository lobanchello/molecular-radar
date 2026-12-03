<script setup lang="ts">
import RussianDateInput from '../../components/RussianDateInput.vue'
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../../api/client'
import { listAll } from '../../api/monitoring'
import EvidenceRecord from './EvidenceRecord.vue'
import type { Dossier, Schema } from './data'
import { fieldIssues, message } from './data'
import FieldIssue from './FieldIssue.vue'

const props = defineProps<{ dossier: Dossier }>()
const emit = defineEmits<{ saved: [dossier: Dossier]; dirty: [] }>()
const emptyForm = () => ({
  name: '', assessment_date: new Date().toISOString().slice(0, 10), source_record_id: '', assumption: '',
  disease_form: '', line_of_therapy: '', severity: '', territory: 'Россия',
  age_min: '', age_max: '', inclusion: '', exclusion: '',
  population: '', population_min: '', population_max: '', population_source_record_id: '', population_assumption: '', reason: '',
})
const form = reactive(emptyForm())
type CohortDraft = {
  name: string; study_label: string | null; source_record_id: string;
  inclusion: string; exclusion: string; age_min: string | null; age_max: string | null; condition: string;
}
const proposal = computed<CohortDraft | undefined>(() => {
  const value = props.dossier.content.russian_alternatives?.target_cohort_draft
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const draft = value as Record<string, unknown>
  const { name, eligibility_text, source_record_id, study_label, age_min, age_max } = draft
  if (typeof name !== 'string' || typeof eligibility_text !== 'string' || typeof source_record_id !== 'string') return undefined
  const ageText = (age: unknown): string | null =>
    typeof age === 'string' ? age : typeof age === 'number' && Number.isFinite(age) ? String(age) : null
  return {
    name, source_record_id,
    inclusion: typeof draft.inclusion_text === 'string' ? draft.inclusion_text : (eligibility_text.split(/Exclusion Criteria\s*:/i)[0] ?? '').replace(/Inclusion Criteria\s*:/i, '').trim(),
    exclusion: typeof draft.exclusion_text === 'string' ? draft.exclusion_text : (eligibility_text.split(/Exclusion Criteria\s*:/i)[1] ?? '').trim(),
    condition: typeof draft.condition === 'string' ? draft.condition : '',
    study_label: typeof study_label === 'string' ? study_label : null,
    age_min: ageText(age_min),
    age_max: ageText(age_max),
  }
})
function applyProposal(changed = false) {
  if (changed) emit('dirty')
  const draft = proposal.value
  if (!draft) return
  form.name = draft.name
  form.age_min = draft.age_min ?? ''
  form.age_max = draft.age_max ?? ''
  form.inclusion = draft.inclusion
  form.exclusion = draft.exclusion
  form.disease_form = draft.condition
  form.source_record_id = draft.source_record_id
  form.assumption = 'Черновик из критериев исследования; применимость к популяции РФ требует экспертной проверки.'
  form.reason = 'Экспертная проверка и адаптация предложенной когорты'
}
function text(value: unknown) {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : ''
}
function criteriaText(value: unknown) {
  return Array.isArray(value) ? value.filter(item => typeof item === 'string').join('\n') : ''
}
watch(() => [props.dossier.id, props.dossier.cohort_id], () => {
  Object.assign(form, emptyForm())
  const cohort = props.dossier.content.target_cohort
  if (!cohort) {
    applyProposal()
    return
  }
  const raw = cohort.criteria
  const criteria = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw as Record<string, unknown> : {}
  Object.assign(form, {
    name: text(cohort.name), disease_form: text(cohort.disease_form),
    age_min: text(cohort.age_min), age_max: text(cohort.age_max),
    line_of_therapy: text(cohort.prior_therapy || criteria.line_of_therapy),
    severity: text(criteria.severity), territory: text(criteria.territory) || 'Россия',
    inclusion: criteriaText(criteria.inclusion), exclusion: criteriaText(criteria.exclusion),
    source_record_id: text(criteria.source_record_id), assumption: text(criteria.assumption), assessment_date: text(criteria.assessment_date) || form.assessment_date,
    population: text(criteria.population), population_min: text(criteria.population_min), population_max: text(criteria.population_max),
    population_source_record_id: text(criteria.population_source_record_id),
    population_assumption: text(criteria.population_assumption),
  })
}, { immediate: true })
const busy = ref(false)
const error = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
function clearField(event: Event) {
  const name = (event.target as HTMLInputElement).name
  if (name) issues.value = issues.value.filter(issue => issue.field.at(-1) !== name)
}
const records = ref<Schema<'SourceRecordSummary'>[]>([])
const evidenceError = ref('')
watch(() => props.dossier.snapshot_id, async (id, before, cleanup) => {
  const request = new AbortController()
  cleanup(() => request.abort())
  records.value = []
  evidenceError.value = ''
  try {
    const items = await listAll<Schema<'SourceRecordSummary'>>(`/snapshots/${id}/records`, {}, request.signal)
    if (!request.signal.aborted) records.value = items
  } catch (cause) { if (!request.signal.aborted) evidenceError.value = message(cause) }
}, { immediate: true })
const optional = (value: string | number) => String(value).trim() || null
const age = (value: string | number) => optional(value)?.replace(',', '.') ?? null
const count = (value: string | number) => String(value).trim() === '' ? null : Number(value)
const lines = (value: string) => value.split('\n').map(item => item.trim()).filter(Boolean)

async function save() {
  if (busy.value) return
  error.value = ''
  issues.value = []
  if (!form.source_record_id && !form.assumption.trim()) {
    error.value = 'Укажите источник или обоснуйте экспертное допущение.'
    return
  }
  if (optional(form.population) && !form.population_source_record_id && !form.population_assumption.trim()) {
    error.value = 'Укажите отдельный источник или допущение для оценки численности.'
    return
  }
  busy.value = true
  try {
    const result = await api<Dossier>(`/dossiers/${props.dossier.id}/target-cohort`, {
      method: 'POST',
      body: {
        name: form.name.trim(), assessment_date: form.assessment_date,
        source_record_id: optional(form.source_record_id), assumption: optional(form.assumption),
        expected_cohort_id: props.dossier.cohort_id ?? null,
        reason: form.reason.trim(), disease_form: optional(form.disease_form),
        line_of_therapy: optional(form.line_of_therapy), severity: optional(form.severity), territory: optional(form.territory),
        population_source_record_id: optional(form.population_source_record_id),
        population_assumption: optional(form.population_assumption), age_min: age(form.age_min),
        age_max: age(form.age_max), inclusion: lines(form.inclusion), exclusion: lines(form.exclusion),
        population: count(form.population), population_min: count(form.population_min) ?? count(form.population), population_max: count(form.population_max) ?? count(form.population),
      },
    })
    emit('saved', result)
  } catch (cause) { error.value = message(cause); issues.value = fieldIssues(cause) }
  finally { busy.value = false }
}
</script>

<template>
  <form class="panel" @submit.prevent="save" @input="emit('dirty'); clearField($event)">
    <h2>Российская целевая когорта</h2>
    <p class="muted">Оценка применяется к текущему досье. Численность и критерии можно уточнять отдельно.</p>
    <div v-if="proposal" class="notice">
      <strong>Подготовлен черновик по {{ proposal.study_label || 'клиническому исследованию' }}</strong>
      <p>Проверьте применимость критериев исследования к российской популяции. Численность оставлена открытой для отдельной оценки.</p>
      <button type="button" @click="applyProposal(true)">Восстановить критерии из исследования</button>
      <EvidenceRecord :id="proposal.source_record_id" />
    </div>
    <div class="fields">
      <label>Название когорты<input v-model="form.name" name="name" :aria-invalid="issues.some(issue => issue.field.at(-1) === 'name')" aria-describedby="cohort-error-name" required><span id="cohort-error-name"><FieldIssue :issues="issues" path="name" /></span></label>
      <label>Подтип или форма заболевания<input v-model="form.disease_form"></label>
      <label>Предшествующая терапия<input v-model="form.line_of_therapy"></label>
      <label>Тяжесть заболевания<input v-model="form.severity"></label>
      <label>Территория<input v-model="form.territory"></label>
      <label>Возраст от, лет<input v-model="form.age_min" name="age_min" :aria-invalid="issues.some(issue => issue.field.at(-1) === 'age_min')" aria-describedby="cohort-error-age_min" inputmode="decimal"><span id="cohort-error-age_min"><FieldIssue :issues="issues" path="age_min" /></span></label>
      <label>Возраст до, лет<input v-model="form.age_max" name="age_max" :aria-invalid="issues.some(issue => issue.field.at(-1) === 'age_max')" aria-describedby="cohort-error-age_max" inputmode="decimal"><span id="cohort-error-age_max"><FieldIssue :issues="issues" path="age_max" /></span></label>
      <label>Дата оценки<RussianDateInput v-model="form.assessment_date" required /><FieldIssue :issues="issues" path="assessment_date" /></label>
      <label>Критерии включения<textarea v-model="form.inclusion" placeholder="По одному критерию на строку" /></label>
      <label>Критерии исключения<textarea v-model="form.exclusion" placeholder="По одному критерию на строку" /></label>
      <label>Оценка численности, чел.<input v-model="form.population" name="population" :aria-invalid="issues.some(issue => issue.field.at(-1) === 'population')" aria-describedby="cohort-error-population" type="number" min="0" step="1"><span id="cohort-error-population"><FieldIssue :issues="issues" path="population" /></span></label>
      <label>Нижняя граница, чел.<input v-model="form.population_min" name="population_min" :aria-invalid="issues.some(issue => issue.field.at(-1) === 'population_min')" aria-describedby="cohort-error-population_min" type="number" min="0" step="1"><span id="cohort-error-population_min"><FieldIssue :issues="issues" path="population_min" /></span></label>
      <label>Верхняя граница, чел.<input v-model="form.population_max" name="population_max" :aria-invalid="issues.some(issue => issue.field.at(-1) === 'population_max')" aria-describedby="cohort-error-population_max" type="number" min="0" step="1"><span id="cohort-error-population_max"><FieldIssue :issues="issues" path="population_max" /></span></label>
      <label>Источник из среза
        <select v-model="form.source_record_id"><option value="">Без ссылки</option>
          <option v-if="form.source_record_id && !records.some(record => record.id === form.source_record_id)" :value="form.source_record_id">Документ, на котором основаны критерии</option>
          <option v-for="record in records" :key="record.id" :value="record.id">{{ record.title || record.external_id }}</option>
        </select>
      </label>
      <label>Обоснование критериев<textarea v-model="form.assumption" /></label>
      <label>Источник оценки численности
        <select v-model="form.population_source_record_id"><option value="">Не выбран</option>
          <option v-if="form.population_source_record_id && !records.some(record => record.id === form.population_source_record_id)" :value="form.population_source_record_id">Документ из среза</option>
          <option v-for="record in records" :key="record.id" :value="record.id">{{ record.title || record.external_id }}</option>
        </select>
      </label>
      <label>Допущение о численности<textarea v-model="form.population_assumption" /></label>
      <label>Причина изменения<input v-model="form.reason" name="reason" :aria-invalid="issues.some(issue => issue.field.at(-1) === 'reason')" aria-describedby="cohort-error-reason" required><span id="cohort-error-reason"><FieldIssue :issues="issues" path="reason" /></span></label>
    </div>
    <p v-if="evidenceError" class="muted">Список источников недоступен: {{ evidenceError }}</p>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <button class="primary" :disabled="busy">{{ busy ? 'Сохраняем…' : 'Сохранить когорту' }}</button>
  </form>
</template>
