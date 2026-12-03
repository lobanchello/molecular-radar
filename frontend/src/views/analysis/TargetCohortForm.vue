<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api, type Page } from '../../api/client'
import type { Dossier, Schema } from './data'
import { fieldIssues, message } from './data'
import FieldIssue from './FieldIssue.vue'

const props = defineProps<{ dossier: Dossier }>()
const emit = defineEmits<{ saved: [dossier: Dossier] }>()
const form = reactive({
  name: '', assessment_date: new Date().toISOString().slice(0, 10), source_record_id: '', assumption: '',
  disease_form: '', line_of_therapy: '', age_min: '', age_max: '', inclusion: '', exclusion: '',
  population: '', population_min: '', population_max: '', reason: '',
})
type CohortDraft = { name: string; study_label: string | null; source_record_id: string; eligibility_text: string; age_min: string | null; age_max: string | null }
const proposal = computed<CohortDraft | undefined>(() => {
  const value = props.dossier.content.russian_alternatives?.target_cohort_draft
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const draft = value as Record<string, unknown>
  const { name, eligibility_text, source_record_id, study_label, age_min, age_max } = draft
  if (typeof name !== 'string' || typeof eligibility_text !== 'string' || typeof source_record_id !== 'string') return undefined
  const ageText = (age: unknown): string | null =>
    typeof age === 'string' ? age : typeof age === 'number' && Number.isFinite(age) ? String(age) : null
  return {
    name, eligibility_text, source_record_id,
    study_label: typeof study_label === 'string' ? study_label : null,
    age_min: ageText(age_min),
    age_max: ageText(age_max),
  }
})
function applyProposal() {
  const draft = proposal.value
  if (!draft) return
  form.name = draft.name
  form.age_min = draft.age_min ?? ''
  form.age_max = draft.age_max ?? ''
  const parts = draft.eligibility_text.split(/Exclusion Criteria\s*:/i)
  form.inclusion = (parts[0] ?? '').replace(/Inclusion Criteria\s*:/i, '').trim()
  form.exclusion = (parts[1] ?? '').trim()
  form.source_record_id = draft.source_record_id
  form.assumption = 'Черновик из критериев исследования; применимость к популяции РФ требует экспертной проверки.'
  form.reason = 'Экспертная проверка и адаптация предложенной когорты'
}
const busy = ref(false)
const error = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const records = ref<Schema<'SourceRecordSummary'>[]>([])
const evidenceError = ref('')
watch(() => props.dossier.snapshot_id, async (id, before, cleanup) => {
  const request = new AbortController()
  cleanup(() => request.abort())
  records.value = []
  evidenceError.value = ''
  try {
    const page = await api<Page<Schema<'SourceRecordSummary'>>>(`/snapshots/${id}/records`, { query: { limit: 100 }, signal: request.signal })
    if (!request.signal.aborted) records.value = page.items
  } catch (cause) { if (!request.signal.aborted) evidenceError.value = message(cause) }
}, { immediate: true })
const optional = (value: string | number) => String(value).trim() || null
const count = (value: string | number) => String(value).trim() === '' ? null : Number(value)
const lines = (value: string) => value.split('\n').map(item => item.trim()).filter(Boolean)

async function save() {
  error.value = ''
  issues.value = []
  if (!form.source_record_id && !form.assumption.trim()) {
    error.value = 'Укажите источник или обоснуйте экспертное допущение.'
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
        line_of_therapy: optional(form.line_of_therapy), age_min: optional(form.age_min),
        age_max: optional(form.age_max), inclusion: lines(form.inclusion), exclusion: lines(form.exclusion),
        population: count(form.population), population_min: count(form.population_min), population_max: count(form.population_max),
      },
    })
    emit('saved', result)
  } catch (cause) { error.value = message(cause); issues.value = fieldIssues(cause) }
  finally { busy.value = false }
}
</script>

<template>
  <form class="panel" @submit.prevent="save">
    <h2>Российская целевая когорта</h2>
    <p class="muted">Новая оценка сохраняется в досье. Исходный информационный срез сохраняется без изменений.</p>
    <div v-if="proposal" class="notice">
      <strong>Подготовлен черновик по {{ proposal.study_label || 'клиническому исследованию' }}</strong>
      <p>Это критерии исследовательской популяции, а не утверждённые критерии российского рынка. Проверьте и адаптируйте их перед сохранением. Численность не выдумывается.</p>
      <button type="button" @click="applyProposal">Заполнить черновик из исследования</button>
    </div>
    <div class="fields">
      <label>Название когорты<input v-model="form.name" required><FieldIssue :issues="issues" path="name" /></label>
      <label>Подтип или форма заболевания<input v-model="form.disease_form"></label>
      <label>Линия терапии<input v-model="form.line_of_therapy"></label>
      <label>Возраст от, лет<input v-model="form.age_min" type="number" min="0" step="any"><FieldIssue :issues="issues" path="age_min" /></label>
      <label>Возраст до, лет<input v-model="form.age_max" type="number" min="0" step="any"><FieldIssue :issues="issues" path="age_max" /></label>
      <label>Дата оценки<input v-model="form.assessment_date" type="date" required><FieldIssue :issues="issues" path="assessment_date" /></label>
      <label>Критерии включения<textarea v-model="form.inclusion" placeholder="По одному критерию на строку" /></label>
      <label>Критерии исключения<textarea v-model="form.exclusion" placeholder="По одному критерию на строку" /></label>
      <label>Оценка численности, чел.<input v-model="form.population" type="number" min="0" step="1"><FieldIssue :issues="issues" path="population" /></label>
      <label>Нижняя граница, чел.<input v-model="form.population_min" type="number" min="0" step="1"><FieldIssue :issues="issues" path="population_min" /></label>
      <label>Верхняя граница, чел.<input v-model="form.population_max" type="number" min="0" step="1"><FieldIssue :issues="issues" path="population_max" /></label>
      <label>Источник из среза
        <select v-model="form.source_record_id"><option value="">Без ссылки</option>
          <option v-if="form.source_record_id && !records.some(record => record.id === form.source_record_id)" :value="form.source_record_id">{{ form.source_record_id }} (источник черновика)</option>
          <option v-for="record in records" :key="record.id" :value="record.id">{{ record.title || record.external_id }}</option>
        </select>
      </label>
      <label>Экспертное допущение<textarea v-model="form.assumption" /></label>
      <label>Причина изменения<input v-model="form.reason" required><FieldIssue :issues="issues" path="reason" /></label>
    </div>
    <p v-if="evidenceError" class="muted">Список источников недоступен: {{ evidenceError }}</p>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <button class="primary" :disabled="busy">{{ busy ? 'Сохраняем…' : 'Сохранить когорту' }}</button>
  </form>
</template>
