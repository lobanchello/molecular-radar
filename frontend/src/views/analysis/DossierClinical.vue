<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { countries, eventKinds, productTypes, displayLabel, displayDate, safeUrl, endpoints, type CandidateDetail, type Study, type StudyResult } from '../../api/monitoring'
import type { Dossier } from './data'
const props = defineProps<{ dossier: Dossier; section: 'passport' | 'clinical_evidence' }>()
type Label = {
  source_record_id: string; url: string; title: string; date: string; indications: string[]; mechanism: string[];
  products: {brand: string; form: string; strength: string; unit: string; basis: string;
    packages: {ndc: string; count: string; container_unit: string; total_active: string}[]}[];
}
type Application = {
  source_record_id: string; url: string; application: string; applicant?: string;
  actions: {date: string; type: string; status: string; number: string}[];
  products: {brand: string; form: string; strength: string}[];
}
type Safety = {study_id: string; source_record_id: string; url: string; arm: string; measure: string; affected: number; at_risk: number; time_frame?: string}
type Result = StudyResult & {study_id: string; statistics?: {comparisons?: {pValue?: string; pValueModifier?: string}[]}}
const passport = computed(() => props.dossier.content.passport as unknown as (CandidateDetail & {
  label_products?: Label[]; regulatory_applications?: Application[];
}) | null)
const clinical = computed(() => props.dossier.content.clinical_evidence as unknown as {
  studies?: Study[]; results?: Result[]; safety?: Safety[];
} | null)
const studies = computed(() => clinical.value?.studies ?? [])
const results = computed(() => clinical.value?.results ?? [])
const safety = computed(() => clinical.value?.safety ?? [])
const labels = computed(() => passport.value?.label_products ?? [])
const applications = computed(() => passport.value?.regulatory_applications ?? [])
const sponsors = computed(() => [...new Set(studies.value.map(s=>s.sponsor).filter(Boolean))])
const primaryResults = computed(() => results.value.filter(r=>r.endpoint_type === 'primary' && r.value != null))
const displayedPrimary = computed(() => {
  const first = primaryResults.value[0]
  if (!first) return []
  // Keep the intervention and comparator for an endpoint together in the summary.
  const comparable = primaryResults.value.filter(r => r.study_id === first.study_id && r.endpoint === first.endpoint)
  return [...comparable, ...primaryResults.value.filter(r => !comparable.includes(r))].slice(0, 8)
})
const studyNames = computed(() => Object.fromEntries(studies.value.map(s=>[s.id,s.identifiers?.map(x=>x.external_id).join(', ') || s.protocol_number || 'Исследование'])))
const sources = computed(() => passport.value?.evidence ?? [])
const selectedStudy = ref('')
const offset = ref(0)
const filtered = computed(() => results.value.filter(r=>!selectedStudy.value || r.study_id === selectedStudy.value))
watch([selectedStudy,()=>props.dossier.id],()=>{offset.value=0})
const phaseLabel = (p: string) => p.split('/').map(x => ({
  PHASE1: 'I', PHASE2: 'II', PHASE3: 'III', PHASE4: 'IV', EARLY_PHASE1: 'Ранняя I',
  early_I: 'Ранняя I', NA: 'Не применимо',
} as Record<string, string>)[x] ?? x).join(' / ')
const statusLabel = (s?: string | null) => ({
  COMPLETED: 'Завершено', RECRUITING: 'Набор участников', ACTIVE_NOT_RECRUITING: 'Активно, набор завершён',
  TERMINATED: 'Прекращено', SUSPENDED: 'Приостановлено', WITHDRAWN: 'Отозвано',
  NOT_YET_RECRUITING: 'Набор ещё не начат', ENROLLING_BY_INVITATION: 'Набор по приглашению',
} as Record<string, string>)[s || ''] ?? 'Статус не установлен'
const formLabel = (s: string) => ({CAPSULE: 'Капсулы', TABLET: 'Таблетки', SOLUTION: 'Раствор', INJECTION: 'Инъекционная форма'} as Record<string, string>)[s] ?? s
const fdaAction = (s: string) => ({AP: 'Одобрено действие по заявке', TA: 'Предварительное одобрение'} as Record<string, string>)[s] ?? 'Статус указан в первоисточнике'
const fdaSubmission = (s: string) => ({ORIG: 'Первичная заявка', SUPPL: 'Дополнение к заявке'} as Record<string, string>)[s] ?? 'Действие по заявке'
const pValues = (r: Result) => [...new Set((r.statistics?.comparisons ?? []).flatMap(
  comparison => comparison.pValue ? ['p ' + (comparison.pValueModifier || '=') + ' ' + comparison.pValue] : []
))].join(', ')
const summaryText = (s?:string|null) => s?.includes('registry publication, not evidence of clinical success') ? 'В реестре опубликованы результаты. Сам факт публикации не доказывает клиническую эффективность.' : s || 'Описание отсутствует'
</script>
<template>
  <template v-if="section === 'passport'">
    <p v-if="!passport" class="muted">Сведения о молекуле отсутствуют.</p>
    <template v-else>
      <dl class="passport-facts">
        <div><dt>Название</dt><dd>{{ passport.name }}</dd></div>
        <div><dt>Синонимы и коды разработки</dt><dd>{{ [...new Set((passport.aliases || []).map(x=>x.alias))].join(', ') || 'Нет данных' }}</dd></div>
        <div><dt>Тип препарата</dt><dd>{{ displayLabel(productTypes,passport.product_type) }}</dd></div>
        <div><dt>Фазы исследований</dt><dd>{{ (passport.phases || []).map(phaseLabel).join(', ') || 'Нет данных' }}</dd></div>
        <div><dt>Разработчики</dt><dd>{{ passport.developers?.join(', ') || 'Не установлены' }}</dd></div>
        <div v-if="sponsors.length"><dt>Спонсоры исследований (не обязательно разработчики)</dt><dd>{{ sponsors.join(', ') }}</dd></div>
        <div><dt>Мишени</dt><dd>{{ passport.targets?.join(', ') || 'Нет данных' }}</dd></div>
        <div><dt>Механизм действия</dt><dd>{{ passport.mechanism_of_action || 'Нет данных' }}</dd></div>
        <div><dt>Исследования в срезе</dt><dd>{{ passport.study_ids?.length ?? 0 }}</dd></div>
      </dl>
      <section v-if="applications.length || labels.length" class="primary-results">
        <h3>Официальные сведения о препарате в США</h3>
        <div v-if="applications.length" class="table-wrap">
          <table><thead><tr><th>Заявка FDA</th><th>Заявитель</th><th>Действие и дата</th><th>Зарегистрированные формы</th></tr></thead>
          <tbody><tr v-for="item in applications" :key="item.source_record_id">
            <td><a :href="safeUrl(item.url)" target="_blank" rel="noopener noreferrer">{{ item.application }}</a></td>
            <td>{{ item.applicant || 'Нет данных' }}</td>
            <td><div v-for="action in item.actions" :key="`${action.type}-${action.number}-${action.date}`">
              {{ displayDate(action.date) }} · {{ fdaSubmission(action.type) }} · {{ fdaAction(action.status) }}
            </div><span v-if="!item.actions.length">Датированных действий в срезе нет</span></td>
            <td>{{ item.products.map(p => [p.brand, formLabel(p.form), p.strength].filter(Boolean).join(' ')).join(', ') }}</td>
          </tr></tbody></table>
        </div>
        <details v-for="label in labels" :key="label.source_record_id">
          <summary>Инструкция DailyMed · {{ displayDate(label.date) }}</summary>
          <a :href="safeUrl(label.url)" target="_blank" rel="noopener noreferrer">{{ label.title }}</a>
          <p v-for="item in label.indications" :key="item"><strong>Показания по инструкции</strong> {{ item }}</p>
          <p v-for="item in label.mechanism" :key="item"><strong>Механизм действия по инструкции</strong> {{ item }}</p>
          <ul><li v-for="item in label.products" :key="`${item.brand}-${item.strength}-${item.basis}`">
            {{ item.brand }} · {{ formLabel(item.form) }} · {{ item.strength }} {{ item.unit }}{{ item.basis === 'mL' ? '/мл' : ' на единицу' }}.
            <span v-for="pack in item.packages" :key="pack.ndc"> Упаковка {{ pack.count }} {{ pack.container_unit === 'mL' ? 'мл' : 'шт.' }} · NDC {{ pack.ndc }}.</span>
          </li></ul>
        </details>
        <p class="muted">Статус в России оценивается по российским источникам. Отсутствие найденного документа оставляет вопрос открытым.</p>
      </section>
      <details v-if="passport.events?.length"><summary>Ключевые события ({{ passport.events.length }})</summary>
        <ul class="plain-evidence"><li v-for="e in passport.events" :key="e.id"><strong>{{ displayDate(e.event_date) }} · {{ displayLabel(eventKinds,e.kind) }} · {{ displayLabel(countries,e.country) }}</strong><p>{{ summaryText(e.summary) }}</p></li></ul>
      </details>
      <details v-if="sources.length"><summary>Первичные источники ({{ sources.length }})</summary>
        <ul class="plain-evidence"><li v-for="s in sources" :key="s.id"><a v-if="safeUrl(s.url)" :href="safeUrl(s.url)" target="_blank" rel="noopener noreferrer">{{ s.external_id || s.title || 'Первичный источник' }}</a><span v-else>{{ s.external_id || s.title || 'Источник' }}</span><span class="muted"> · {{ s.publisher || '' }} · {{ displayDate(s.updated_at || s.published_at) }}</span><div>{{ s.title }}</div></li></ul>
      </details>
    </template>
  </template>
  <template v-else>
    <p class="muted">Исследований: {{ studies.length }} · Записей результатов: {{ results.length }}. Публикация результатов не равнозначна доказанной эффективности.</p>
    <div v-if="studies.length" class="table-wrap"><table><thead><tr><th>Исследование</th><th>Фаза</th><th>Статус</th><th>Спонсор</th><th>Участники</th></tr></thead><tbody><tr v-for="s in studies" :key="s.id"><td><template v-for="source in sources.filter(r => s.identifiers?.some(id => id.source_record_id === r.id)).slice(0, 1)" :key="source.id"><a :href="safeUrl(source.url)" target="_blank" rel="noopener noreferrer">{{ studyNames[s.id] }}</a></template><span v-if="!sources.some(r => s.identifiers?.some(id => id.source_record_id === r.id))">{{ studyNames[s.id] }}</span></td><td>{{ phaseLabel(s.phase || '—') }}</td><td>{{ statusLabel(s.status) }}</td><td>{{ s.sponsor || 'Нет данных' }}</td><td>{{ s.enrollment ?? 'Нет данных' }}</td></tr></tbody></table></div>
    <p v-else>В срезе нет сведений об исследованиях.</p>
    <section v-if="displayedPrimary.length" class="primary-results">
      <h3>Опубликованные первичные конечные точки</h3>
      <p class="muted">Фактические значения из реестра, независимо от ответа ИИ. Группы и сроки не объединяются; сравнительная эффективность требует проверки.</p>
      <div class="table-wrap"><table><thead><tr><th>Исследование / показатель</th><th>Группа</th><th>Значение</th><th>Размер группы</th><th>Срок</th><th>Сравнения по реестру</th></tr></thead>
      <tbody><tr v-for="r in displayedPrimary" :key="r.id"><td>{{ studyNames[r.study_id] || '—' }} · {{ r.endpoint }}</td><td>{{ r.arm }}</td><td>{{ r.value }} {{ r.unit || '' }}</td><td>{{ r.sample_size ?? '—' }}</td><td>{{ r.followup || '—' }}</td><td>{{ pValues(r) || '—' }}</td></tr></tbody></table></div>
    </section>
    <section v-if="safety.length" class="primary-results">
      <h3>Безопасность по опубликованным данным</h3>
      <div class="table-wrap"><table><thead><tr><th>Исследование</th><th>Показатель</th><th>Группа</th><th>События у пациентов</th><th>Срок</th></tr></thead>
        <tbody><tr v-for="item in safety" :key="`${item.study_id}-${item.arm}-${item.measure}`">
          <td><a :href="safeUrl(item.url)" target="_blank" rel="noopener noreferrer">{{ studyNames[item.study_id] }}</a></td>
          <td>{{ item.measure }}</td><td>{{ item.arm }}</td><td>{{ item.affected }} из {{ item.at_risk }}</td><td>{{ item.time_frame || '—' }}</td>
        </tr></tbody>
      </table></div>
    </section>
    <details v-if="results.length" :open="!primaryResults.length"><summary>Все опубликованные показатели ({{ results.length }})</summary>
      <label>Исследование<select v-model="selectedStudy"><option value="">Все исследования</option><option v-for="s in studies" :key="s.id" :value="s.id">{{ studyNames[s.id] }}</option></select></label>
      <div class="table-wrap"><table class="clinical-table"><thead><tr><th>Исследование</th><th>Конечная точка (оригинал)</th><th>Тип</th><th>Группа</th><th>Значение / единица</th><th>Размер группы</th><th>Наблюдение</th><th>Источник</th></tr></thead><tbody><tr v-for="r in filtered.slice(offset,offset+15)" :key="r.id"><td>{{ studyNames[r.study_id] || '—' }}</td><td>{{ r.endpoint }}</td><td>{{ displayLabel(endpoints,r.endpoint_type) }}</td><td>{{ r.arm }}</td><td>{{ r.value ?? 'Нет данных' }} {{ r.unit || '' }}</td><td>{{ r.sample_size ?? 'Нет данных' }}</td><td>{{ r.followup || 'Нет данных' }}</td><td><template v-for="s in sources.filter(s=>s.id===r.source_record_id)" :key="s.id"><a v-if="safeUrl(s.url)" :href="safeUrl(s.url)" target="_blank" rel="noopener noreferrer">{{ s.external_id }}</a></template></td></tr></tbody></table></div>
      <div class="toolbar"><button :disabled="offset===0" @click="offset=Math.max(0,offset-15)">Назад</button><span>{{ filtered.length ? offset+1 : 0 }}–{{ Math.min(offset+15,filtered.length) }} из {{ filtered.length }}</span><button :disabled="offset+15>=filtered.length" @click="offset+=15">Далее</button></div>
    </details>
    <p v-else>Опубликованные численные результаты в срезе отсутствуют.</p>
  </template>
</template>
<style scoped>
.passport-facts {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,13rem),1fr));gap:1rem;margin:0 0 1rem}
.passport-facts div {min-width:0}
dt {color:var(--muted,#536976);font-size:.86rem}
dd {margin:.3rem 0 0;overflow-wrap:anywhere;font-weight:600}
details {margin-top:1rem}
.plain-evidence {padding-left:1.2rem;overflow-wrap:anywhere}
.plain-evidence li {margin:.75rem 0}
.clinical-table {min-width:780px}
.clinical-table td {max-width:22rem;white-space:normal;overflow-wrap:anywhere}
</style>
