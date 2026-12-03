<script setup lang="ts">
import { useRunWrite } from '../../api/ownership'
import { computed, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, demoMode, download, isAdmin, type Page } from '../../api/client'
import DossierClinical from './DossierClinical.vue'
import EvidenceRecord from './EvidenceRecord.vue'
import FieldIssue from './FieldIssue.vue'
import PageNav from './PageNav.vue'
import RecommendationsPanel from './RecommendationsPanel.vue'
import ValuePreview from './ValuePreview.vue'
import TargetCohortForm from './TargetCohortForm.vue'
import { claimStatuses, dateLabel, dossierStatuses, fieldIssues, message, parseObject, toJson, usePage,
  type Dossier, type DossierStatus, type Schema } from './data'

const route = useRoute()
const router = useRouter()
const id = computed(() => String(route.params.dossierId))
const blockLabels = {
  passport: 'Паспорт молекулы', target_cohort: 'Целевая когорта пациентов',
  clinical_evidence: 'Клиническая эффективность и безопасность', comparability: 'Сопоставимость результатов',
  russian_alternatives: 'Терапевтические альтернативы в России', patent_assessment: 'Патентная оценка',
  technology: 'Технологические особенности производства', world_context: 'Международный контекст',
} as const
type BlockKey = keyof typeof blockLabels
const dossier = ref<Dossier>()
const canWrite = useRunWrite(() => dossier.value?.content.run_id)
const pending = ref(false)
const error = ref('')
const editMode = ref<'content' | 'status' | 'revision' | ''>('')
const blocks = reactive<Partial<Record<BlockKey, string>>>({})
const limitations = ref('')
const targetCohort = ref('')
const cohorts = ref<Schema<'CohortRead'>[]>([])
const cohortError = ref('')
const showCohort = ref(false)
const reason = ref('')
const saving = ref(false)
const saveError = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const downloadBusy = ref(false)
const downloadError = ref('')
const nextStatus = computed<DossierStatus>(() => dossier.value?.status === 'draft' ? 'reviewed' : 'published')
const aiSections = {clinical:'Клиническая эффективность',safety:'Безопасность',regulatory:'Регуляторный статус',patents:'Патенты',technology:'Технология',alternatives:'Альтернативы в России',demand:'Спрос в России'} as const
const agentClaims = computed(() => (dossier.value?.claims || []).filter(c=>/^(world_context|russian_alternatives)\.ai_analysis\./.test(c.field_path)))
function sectionClaims(section: string) {return agentClaims.value.filter(c=>c.field_path.split('.')[2] === section)}
const claimRegion = (path: string) => path.startsWith('russian_alternatives.') ? 'Россия' : 'Международные данные'
const title = computed(() => {
  const name = dossier.value?.content.passport?.name
  return typeof name === 'string' && name ? name : 'Досье кандидата'
})
const countryAssessment = computed(() => {
  const value = dossier.value?.content.russian_alternatives?.disease_level_assessment
  if (!value || typeof value !== 'object' || Array.isArray(value)) return []
  const alternatives = (value as Record<string, unknown>).alternatives
  if (!Array.isArray(alternatives)) return []
  return alternatives as { statement: string; evidence: { source_record_id: string; quote: string }[] }[]
})
const cohortCriteria = computed(() => {
  const value = dossier.value?.content.target_cohort?.criteria
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
})
const alternatives = usePage<Schema<'AlternativeRead'>>(() => '/alternatives', () => ({ dossier_id: id.value }))
const { items: alternativeItems, pending: alternativeLoading, error: alternativeError,
  total: alternativeTotal, offset: alternativeOffset, limit: alternativeLimit } = alternatives

async function load() {
  const current = id.value
  pending.value = true
  error.value = ''
  try {
    const result = await api<Dossier>(`/dossiers/${current}`)
    if (id.value === current) dossier.value = result
  } catch (cause) {
    if (id.value === current) error.value = message(cause)
  } finally {
    if (id.value === current) pending.value = false
  }
}
watch(id, () => {
  dossier.value = undefined
  editMode.value = ''
  showCohort.value = false
  downloadError.value = ''
  void load()
  void alternatives.load(true)
}, { immediate: true })

function open(mode: typeof editMode.value) {
  editMode.value = mode
  saveError.value = ''
  issues.value = []
  if (mode === 'content' && dossier.value) {
    for (const key of Object.keys(blockLabels) as BlockKey[]) blocks[key] = toJson(dossier.value.content[key])
    limitations.value = dossier.value.content.limitations.join('\n')
    targetCohort.value = dossier.value.cohort_id ?? ''
    cohorts.value = []
    cohortError.value = ''
    const current = id.value
    void api<Page<Schema<'CohortRead'>>>('/cohorts', { query: {
      run_id: dossier.value.content.run_id, disease_id: dossier.value.disease_id, kind: 'russian_target', limit: 100,
    } }).then(
      result => { if (id.value === current) cohorts.value = result.items },
      cause => { if (id.value === current) cohortError.value = message(cause) },
    )
  }
  reason.value = ''
}

async function save() {
  if (!dossier.value || !editMode.value || !canWrite.value) return
  const current = id.value
  const mode = editMode.value
  saving.value = true
  saveError.value = ''
  issues.value = []
  try {
    const body: Record<string, unknown> = { reason: reason.value.trim() }
    if (mode === 'content') {
      const updates = {} as Record<BlockKey, Record<string, unknown> | null>
      for (const key of Object.keys(blockLabels) as BlockKey[]) {
        const value = blocks[key]?.trim() || 'null'
        updates[key] = value === 'null' ? null : parseObject(value, blockLabels[key])
      }
      const content = { ...updates, run_id: dossier.value.content.run_id,
        limitations: limitations.value.split('\n').map(value => value.trim()).filter(Boolean) }
      body.content = content
      if ((targetCohort.value.trim() || null) !== (dossier.value.cohort_id ?? null)) {
        body.cohort_id = targetCohort.value.trim() || null
      }
    } else if (mode === 'status') body.status = nextStatus.value
    const result = await api<Dossier>(`/dossiers/${current}${mode === 'revision' ? '/revisions' : ''}`, {
      method: mode === 'revision' ? 'POST' : 'PATCH', body,
    })
    if (id.value !== current) return
    editMode.value = ''
    if (mode === 'revision') await router.push(`/dossiers/${result.id}`)
    else { dossier.value = result; void alternatives.load(true) }
  } catch (cause) { if (id.value === current) { saveError.value = message(cause); issues.value = fieldIssues(cause) } }
  finally { saving.value = false }
}

async function exportFile(format: 'xlsx') {
  downloadError.value = ''
  downloadBusy.value = true
  try { await download('dossier', id.value, format) }
  catch (cause) { downloadError.value = message(cause) }
  finally { downloadBusy.value = false }
}
</script>

<template>
  <div>
    <RouterLink class="muted" to="/dossiers">← Все досье</RouterLink>
    <header class="page-head">
      <div><h1>{{ title }}</h1><p v-if="dossier" class="muted">Версия {{ dossier.version }} · {{ dateLabel(dossier.created_at) }}</p></div>
      <span v-if="dossier" class="badge" :data-status="dossier.status">{{ dossierStatuses[dossier.status] }}</span>
    </header>
    <p v-if="pending" class="notice" role="status">Загружаем досье…</p>
    <div v-else-if="error" class="notice error" role="alert">{{ error }} <button @click="load">Повторить</button></div>
    <template v-else-if="dossier">
      <section class="panel dossier-meta">
        <div class="toolbar">
          <RouterLink :to="`/dossiers/${id}/market`">Экономическая модель →</RouterLink>
          <RouterLink :to="`/dossiers/${id}/review`">Экспертная проверка →</RouterLink>
          <RouterLink :to="`/runs/${dossier.run_id}/results`">К выпуску радара</RouterLink>
          <RouterLink :to="{ path: '/dossiers', query: { candidate_id: dossier.candidate_id, run_id: dossier.run_id } }">Версии досье</RouterLink>
        </div>
        <div class="toolbar">
          <button v-if="canWrite && dossier.status !== 'published'" type="button" @click="open('content')">Редактировать</button>
          <button v-if="canWrite && dossier.status !== 'published'" type="button" @click="open('status')">{{ nextStatus === 'reviewed' ? 'Отметить проверенным' : 'Опубликовать' }}</button>
          <button v-if="canWrite && dossier.status === 'published'" type="button" @click="open('revision')">Создать новую редакцию</button>
          <button :disabled="downloadBusy" type="button" @click="exportFile('xlsx')">Скачать Excel</button>
        </div>
        <button v-if="canWrite && !demoMode && dossier.status !== 'published'" type="button" @click="showCohort = !showCohort">
          {{ showCohort ? 'Скрыть форму когорты' : dossier.cohort_id ? 'Изменить российскую когорту' : 'Подготовить российскую когорту' }}
        </button>
        <p v-if="dossier.reviewed_by" class="muted">Проверил {{ dossier.reviewed_by }} · {{ dateLabel(dossier.reviewed_at) }}</p>
        <p v-if="downloadError" class="error" role="alert">{{ downloadError }}</p>

        <form v-if="editMode && canWrite" class="dossier-edit" @submit.prevent="save">
          <h2>{{ editMode === 'content' ? 'Редактирование досье' : editMode === 'revision' ? 'Новая редакция' : 'Изменение статуса' }}</h2>
          <template v-if="editMode === 'content'">
            <p class="muted">Обновление проверенного досье возвращает его в черновик.</p>
            <label>Целевая когорта
              <select v-model="targetCohort">
                <option value="">Не выбрана</option>
                <option v-if="dossier.cohort_id && !cohorts.some(item => item.id === dossier?.cohort_id)" :value="dossier.cohort_id">Текущая когорта</option>
                <option v-for="cohort in cohorts" :key="cohort.id" :value="cohort.id">{{ cohort.name }}</option>
              </select>
              <FieldIssue :issues="issues" path="cohort_id" />
            </label>
            <p v-if="cohortError" class="muted">Список когорт недоступен: {{ cohortError }}</p>
            <details v-if="isAdmin" class="edit-block">
              <summary>Техническое редактирование</summary>
              <p class="muted">Чтобы очистить блок, введите null.</p>
              <details v-for="(label, key) in blockLabels" :key="key">
                <summary>{{ label }}</summary>
                <label>Данные блока (JSON)<textarea v-model="blocks[key]" rows="6" spellcheck="false"></textarea></label>
              </details>
            </details>
            <label>Ограничения, по одному на строку<textarea v-model="limitations" rows="4"></textarea></label>
          </template>
          <p v-else-if="editMode === 'status'">Новый статус: {{ dossierStatuses[nextStatus] }}.</p>
          <div class="fields">
            <label>Причина<input v-model="reason" required><FieldIssue :issues="issues" path="reason" /></label>
          </div>
          <p v-if="saveError" class="error" role="alert">{{ saveError }}</p>
          <div class="toolbar">
            <button class="primary" :disabled="saving">{{ saving ? 'Сохраняем…' : 'Подтвердить' }}</button>
            <button type="button" :disabled="saving" @click="editMode = ''">Отмена</button>
          </div>
        </form>
      </section>

      <TargetCohortForm v-if="showCohort && canWrite" :dossier="dossier"
        @saved="value => { dossier = value; showCohort = false }" />

      <RecommendationsPanel id="dossier-recommendations" :dossier-id="id" :can-write="canWrite" />
      <section class="panel agent-analysis">
        <h2>Заключение ИИ-аналитика</h2>
        <p class="muted">Предварительные выводы. Цитаты проверены на наличие в сохранённых документах; медицинская и правовая интерпретация требует эксперта.</p>
        <p v-if="!agentClaims.length" class="notice">ИИ не сформировал проверяемых утверждений. Ниже доступны фактические данные реестров, включая опубликованные численные результаты.</p>
        <div v-else class="agent-grid">
          <article v-for="(label, section) in aiSections" :key="section">
            <h3>{{ label }}</h3>
            <p v-if="!sectionClaims(section).length" class="muted">Недостаточно доказательств.</p>
            <div v-for="claim in sectionClaims(section)" :key="claim.id" class="agent-claim">
              <p>{{ claim.value }}</p>
              <span class="badge">{{ claimRegion(claim.field_path) }} · {{ claimStatuses[claim.status] }}</span>
              <details><summary>Цитата на языке источника</summary><blockquote>{{ claim.excerpt }}</blockquote></details>
              <EvidenceRecord v-if="claim.source_record_id" :id="claim.source_record_id" />
            </div>
          </article>
        </div>
      </section>
      <div class="dossier-grid">
        <section v-for="(label, key) in blockLabels" :key="key" v-show="key !== 'world_context' || !agentClaims.length" class="panel" :class="{ 'wide-block': key === 'passport' || key === 'clinical_evidence' }">
          <h2>{{ label }}</h2>
          <DossierClinical v-if="key === 'passport' || key === 'clinical_evidence'" :dossier="dossier" :section="key" />
          <template v-else-if="key === 'target_cohort'">
            <p v-if="!dossier.content.target_cohort" class="muted">Российская когорта ещё не утверждена.</p>
            <template v-else>
              <p><strong>{{ dossier.content.target_cohort.name }}</strong> · {{ cohortCriteria.territory || 'Россия' }}</p>
              <p>Численность целевой когорты · {{ cohortCriteria.population ?? 'Требуется оценка' }}</p>
              <p v-if="cohortCriteria.severity">Тяжесть заболевания · {{ cohortCriteria.severity }}</p>
              <p v-if="cohortCriteria.line_of_therapy">Предшествующая терапия · {{ cohortCriteria.line_of_therapy }}</p>
              <details v-if="Array.isArray(cohortCriteria.inclusion) || Array.isArray(cohortCriteria.exclusion)">
                <summary>Критерии когорты</summary>
                <h3>Включение</h3><ul v-if="Array.isArray(cohortCriteria.inclusion)"><li v-for="(item,index) in cohortCriteria.inclusion" :key="index">{{ item }}</li></ul>
                <h3>Исключение</h3><ul v-if="Array.isArray(cohortCriteria.exclusion)"><li v-for="(item,index) in cohortCriteria.exclusion" :key="index">{{ item }}</li></ul>
              </details>
              <EvidenceRecord v-if="typeof cohortCriteria.source_record_id === 'string'" :id="cohortCriteria.source_record_id" />
            </template>
            <RouterLink :to="`/dossiers/${id}/market`">Открыть параметры модели</RouterLink>
          </template>
          <template v-else-if="key === 'russian_alternatives'">
            <p class="muted">Общие клинические рекомендации относятся к заболеванию. Регистрацию, цену и патенты оценивают для конкретного препарата.</p>
            <article v-for="(claim,index) in countryAssessment" :key="index" class="agent-claim">
              <p>{{ claim.statement }}</p>
              <details v-if="claim.evidence[0]"><summary>Цитата из общей рекомендации</summary>
                <blockquote>{{ claim.evidence[0].quote }}</blockquote><EvidenceRecord :id="claim.evidence[0].source_record_id" />
              </details>
            </article>
            <p v-if="!countryAssessment.length" class="muted">Подтверждённых общих рекомендаций в срезе пока нет.</p>
            <a href="#russian-alternatives">Сравнить альтернативы</a>
          </template>
          <ValuePreview v-else :value="dossier.content[key]" />
        </section>
        <section class="panel">
          <h2>Ограничения доказательств</h2>
          <p v-if="dossier.content.limitations.length" class="notice">Часть выводов ограничена доступными доказательствами. Проверьте источники и неподтверждённые утверждения перед принятием решения.</p>
          <p v-else class="muted">Ограничения в досье не зафиксированы.</p>
          <details v-if="dossier.content.limitations.length"><summary>Подробности ({{ dossier.content.limitations.length }})</summary><ul class="bounded-list"><li v-for="(item,index) in dossier.content.limitations" :key="index">{{ item }}</li></ul></details>
        </section>
        <section class="panel">
          <h2>Подтверждение утверждений</h2>
          <p v-if="!dossier.claims.length" class="muted">К этому досье ещё не добавили утверждения.</p>
          <ul v-else class="claim-list">
            <li v-for="claim in dossier.claims" :key="claim.id">
              <strong>{{ claim.field_path.startsWith('world_context.ai_analysis.') ? 'Вывод ИИ' : claim.field_path }}</strong>
              <span class="badge">{{ claimStatuses[claim.status] }}</span>
              <EvidenceRecord v-if="claim.source_record_id" :id="claim.source_record_id" />
            </li>
          </ul>
        </section>
      </div>

      <section id="russian-alternatives" class="panel optional-panel">
        <h2>Российские альтернативы в срезе</h2>
        <p v-if="alternativeLoading" class="notice" role="status">Загружаем…</p>
        <div v-else-if="alternativeError" class="notice error" role="alert">{{ alternativeError }} <button @click="alternatives.load()">Повторить</button></div>
        <p v-else-if="!alternativeItems.length" class="muted">В срезе нет отдельных записей об альтернативах.</p>
        <div v-else class="table-wrap"><table>
          <thead><tr><th>Название</th><th>Доступность</th><th>Цена</th><th>Дата цены</th><th>Доказательство</th></tr></thead>
          <tbody><tr v-for="item in alternativeItems" :key="item.id">
            <td>{{ item.name }}</td><td><ValuePreview :value="item.access" /></td>
            <td>{{ item.price == null ? '—' : `${item.price} ${item.currency || ''}` }}</td>
            <td>{{ dateLabel(item.price_date) }}</td>
            <td><EvidenceRecord v-if="item.source_record_id" :id="item.source_record_id" /><span v-else>—</span></td>
          </tr></tbody>
        </table></div>
        <PageNav :offset="alternativeOffset" :limit="alternativeLimit" :total="alternativeTotal" :pending="alternativeLoading" @turn="alternatives.turn" />
      </section>
    </template>
  </div>
</template>

<style scoped>
.dossier-meta,.optional-panel {margin-bottom:1rem;}
.dossier-meta>.toolbar + .toolbar {margin-top:1rem;}
.dossier-grid {display:grid;gap:1rem;grid-template-columns:repeat(auto-fit,minmax(min(25rem,100%),1fr));margin-bottom:1rem;align-items:start;}
.dossier-edit {display:grid;gap:.75rem;margin-top:1rem;}
.edit-block {border:1px solid var(--line,#dce6e8);border-radius:8px;padding:.75rem;}
.edit-block summary {cursor:pointer;}
.edit-block label {margin-top:.75rem;}
.edit-block textarea {font-family:monospace;}
.claim-list {list-style:none;padding:0;margin:0;display:grid;gap:.7rem;}
.claim-list li {display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;}
.dossier-grid > .panel {min-width:0;overflow-wrap:anywhere;}
.wide-block {grid-column:1/-1;}
.bounded-list {max-height:20rem;overflow:auto;overflow-wrap:anywhere;}
.dossier-edit textarea {width:100%;min-width:0;max-width:100%;}
.agent-analysis {margin:1rem 0;}
.agent-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,19rem),1fr));gap:1rem;}
.agent-grid article {min-width:0;border:1px solid var(--line,#dce6e8);padding:1rem;border-radius:8px;overflow-wrap:anywhere;}
.agent-claim {margin-bottom:1rem;}
.agent-claim blockquote {margin:.5rem 0;color:var(--muted,#536976);white-space:pre-wrap;}
</style>
