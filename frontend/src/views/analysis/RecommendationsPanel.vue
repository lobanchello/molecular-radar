<script setup lang="ts">
import RussianDateInput from '../../components/RussianDateInput.vue'
import { reactive, ref, watch } from 'vue'
import { api, type Page } from '../../api/client'
import EvidenceRecord from './EvidenceRecord.vue'
import FieldIssue from './FieldIssue.vue'
import PageNav from './PageNav.vue'
import ValuePreview from './ValuePreview.vue'
import { actions, dateLabel, fieldIssues, message, scenarioKinds, usePage, type Recommendation, type Scenario } from './data'

const props = defineProps<{ dossierId: string; canWrite: boolean }>()
const rationaleKeys = { clinical: 'Клинические аргументы', russian_demand: 'Потенциальный спрос в России',
  legal: 'Правовые и патентные факторы', technology: 'Технологические ограничения' } as const
const page = usePage<Recommendation>(() => '/recommendations', () => ({ dossier_id: props.dossierId }))
const { items, total, offset, limit, pending, error } = page
const scenarios = ref<Scenario[]>([])
const scenariosError = ref('')
const submitting = ref(false)
const submitError = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const showForm = ref(false)
function emptyForm() {
  return { action: 'monitor' as Recommendation['action'], clinical: '', russian_demand: '',
    legal: '', technology: '', main_risk: '', reconsider_if: '', conditional: true,
    market_scenario_id: '', checked_at: '', evidence_refs: '' }
}
const form = reactive(emptyForm())
watch(() => props.dossierId, () => {
  Object.assign(form, emptyForm())
  showForm.value = false
  void page.load(true)
}, { immediate: true })

async function openForm() {
  showForm.value = !showForm.value
  if (!showForm.value) return
  scenariosError.value = ''
  try {
    const response = await api<Page<Scenario>>('/market/scenarios', { query: { dossier_id: props.dossierId, limit: 100 } })
    scenarios.value = response.items
  } catch (cause) { scenariosError.value = message(cause) }
}

async function create() {
  if (!props.canWrite) return
  submitting.value = true
  submitError.value = ''
  issues.value = []
  try {
    await api<Recommendation>('/recommendations', { method: 'POST', body: {
      dossier_id: props.dossierId, market_scenario_id: form.market_scenario_id || null,
      action: form.action, main_risk: form.main_risk.trim(),
      reconsider_if: form.reconsider_if.trim(), conditional: form.conditional,
      checked_at: form.checked_at ? new Date(form.checked_at).toISOString() : null,
      rationale: {
        clinical: form.clinical.trim() || null, russian_demand: form.russian_demand.trim() || null,
        legal: form.legal.trim() || null, technology: form.technology.trim() || null,
        evidence_refs: [...new Set(form.evidence_refs.split(/[\s,]+/).filter(Boolean))],
      },
    } })
    Object.assign(form, emptyForm())
    showForm.value = false
    await page.load(true)
  } catch (cause) { issues.value = fieldIssues(cause)
    submitError.value = message(cause) }
  finally { submitting.value = false }
}
</script>

<template>
  <section class="panel recommendation-panel">
    <div class="toolbar recommendation-head">
      <h2>Рекомендации</h2>
      <button v-if="canWrite" type="button" :aria-expanded="showForm" @click="openForm">{{ showForm ? 'Скрыть форму' : 'Новая рекомендация' }}</button>
    </div>
    <form v-if="showForm && canWrite" class="recommendation-form" @submit.prevent="create">
      <div class="fields">
        <label>Решение<select v-model="form.action">
          <option v-for="(label, code) in actions" :key="code" :value="code">{{ label }}</option>
        </select></label>
        <label>Экономический сценарий<select v-model="form.market_scenario_id">
          <option value="">Без сценария</option>
          <option v-for="scenario in scenarios" :key="scenario.id" :value="scenario.id">
            {{ scenarioKinds[scenario.kind] }} · v{{ scenario.version }}
          </option>
        </select></label>
        <label>Проверено<RussianDateInput v-model="form.checked_at" with-time /></label>
        <label v-for="(label, key) in rationaleKeys" :key="key">{{ label }}<textarea v-model="form[key]" rows="3"></textarea></label>
        <label>Основной риск<textarea v-model="form.main_risk" rows="3" required></textarea><FieldIssue :issues="issues" path="main_risk" /></label>
        <label>Условия пересмотра<textarea v-model="form.reconsider_if" rows="3" required></textarea><FieldIssue :issues="issues" path="reconsider_if" /></label>
      </div>
      <label>Идентификаторы источников (через запятую или пробел)<input v-model="form.evidence_refs"></label>
      <label class="tick"><input v-model="form.conditional" type="checkbox"> Условная рекомендация</label>
      <p v-if="scenariosError" class="notice" role="status">Сценарии недоступны: {{ scenariosError }}</p>
      <p v-if="submitError" class="error" role="alert">{{ submitError }}</p>
      <button class="primary" :disabled="submitting">{{ submitting ? 'Сохраняем…' : 'Сохранить рекомендацию' }}</button>
    </form>
    <p v-if="pending" class="notice" role="status">Загружаем рекомендации…</p>
    <div v-else-if="error" class="notice error" role="alert">{{ error }} <button @click="page.load()">Повторить</button></div>
    <p v-else-if="!items.length" class="notice">Рекомендаций пока нет.</p>
    <article v-for="item in items" :key="item.id" class="recommendation">
      <header class="toolbar"><h3>{{ actions[item.action] }}</h3><span v-if="item.conditional" class="badge">Условная</span></header>
      <p class="muted">{{ item.author === 'radar-analyst' ? 'Предварительное заключение ИИ-аналитика' : item.author === 'radar-pipeline' ? 'Автоматическая предварительная оценка по правилам (не заключение ИИ)' : 'Автор: ' + item.author }} · {{ dateLabel(item.created_at) }} · {{ item.checked_at ? 'Проверено ' + dateLabel(item.checked_at) : 'Экспертная проверка не выполнена' }}</p>
      <p><strong>Основной риск:</strong> {{ item.main_risk }}</p>
      <p><strong>Когда пересмотреть:</strong> {{ item.reconsider_if }}</p>
      <details><summary>Обоснование решения</summary><div class="rationale">
        <div v-for="(label, key) in rationaleKeys" :key="key"><h4>{{ label }}</h4><ValuePreview :value="item.rationale[key]" /></div>
      </div></details>
      <p v-if="item.market_scenario_id"><RouterLink :to="{ path: `/dossiers/${dossierId}/market`, query: { scenario: item.market_scenario_id } }">Связанный экономический сценарий</RouterLink></p>
      <details v-if="item.rationale.evidence_refs.length" class="sources"><summary>Источники ({{ item.rationale.evidence_refs.length }})</summary><div class="toolbar">
        <EvidenceRecord v-for="id in item.rationale.evidence_refs" :key="id" :id="id" />
      </div></details>
    </article>
    <PageNav :offset="offset" :limit="limit" :total="total" :pending="pending" @turn="page.turn" />
  </section>
</template>

<style scoped>
.recommendation-panel {margin-top:1rem;}
.recommendation-head {justify-content:space-between;}
.recommendation-head h2,.recommendation h3 {margin:0;}
.recommendation-form {display:grid;gap:.85rem;margin:1rem 0;}
.recommendation-form > button {justify-self:start;}
.tick {display:flex;align-items:center;gap:.5rem;}
.tick input {width:auto;}
.recommendation {border-top:1px solid var(--line,#dce6e8);padding:1rem 0;}
.rationale {display:grid;gap:1rem;grid-template-columns:repeat(auto-fit,minmax(min(14rem,100%),1fr));}
.rationale h4 {margin:0 0 .3rem;}
.sources {margin-top:1rem;}
.recommendation {min-width:0;overflow-wrap:anywhere;}
.rationale {margin-top:1rem;}
.rationale > div {min-width:0;}
</style>
