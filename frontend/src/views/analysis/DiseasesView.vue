<script setup lang="ts">
import RussianDateInput from '../../components/RussianDateInput.vue'
import { demoMode, isAdmin } from '../../api/client'
import { computed, ref, onMounted } from 'vue'
import { ApiError, api, type Page } from '../../api/client'
import FieldIssue from './FieldIssue.vue'
import PageNav from './PageNav.vue'
import { dateLabel, fieldIssues, message, usePage, type Disease, type Schema, type Source } from './data'

type Alias = Schema<'DiseaseAlias'>
type Term = Schema<'DiseaseRelatedTerm'>
type Form = {
  name: string; name_en: string; subtype: string; checked_at: string;
  aliases: Alias[]; related_terms: Term[]; queries: { adapter: string; values: string }[];
}
const filter = ref('')
const activeFilter = ref('')
const page = usePage<Disease>(() => '/diseases', () => ({ q: activeFilter.value || undefined }))
const { items, total, offset, limit, pending, error } = page
const form = ref<Form>()
const selected = ref<Disease>()
const sources = ref<Source[]>([])
const loadingDetails = ref(false)
const saving = ref(false)
const formError = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const success = ref('')
const conflict = ref(false)
const aliasKinds = { synonym: 'Синоним', abbreviation: 'Сокращение', transliteration: 'Транслитерация' }
const termKinds = { gene: 'Ген', enzyme: 'Фермент', organ: 'Орган', molecule: 'Молекула', other: 'Другой термин' }
const canSave = computed(() => Boolean(form.value?.name.trim() && form.value.name_en.trim()) && !conflict.value)

function edit(disease?: Disease) {
  selected.value = disease
  formError.value = ''
  issues.value = []
  success.value = ''
  conflict.value = false
  form.value = {
    name: disease?.name ?? '', name_en: disease?.name_en ?? '', subtype: disease?.subtype ?? '',
    checked_at: disease?.checked_at ? new Date(disease.checked_at).toISOString().slice(0, 16) : '',
    aliases: (disease?.aliases ?? []).map(item => ({ ...item })),
    related_terms: (disease?.related_terms ?? []).map(item => ({ ...item })),
    queries: Object.entries(disease?.search_queries ?? {}).map(([adapter, list]) => ({ adapter, values: list.join('\n') })),
  }
}

async function open(id: string) {
  loadingDetails.value = true
  formError.value = ''
  issues.value = []
  try { edit(await api<Disease>(`/diseases/${id}`)) }
  catch (cause) { formError.value = message(cause) }
  finally { loadingDetails.value = false }
}

function submitFilter() {
  activeFilter.value = filter.value.trim()
  return page.load(true)
}

function queryMap(draft: Form) {
  const result: Record<string, string[]> = Object.create(null)
  for (const item of draft.queries) {
    const adapter = item.adapter.trim()
    const values = item.values.split('\n').map(line => line.trim()).filter(Boolean)
    if (!adapter || !values.length) throw new Error('Укажите адаптер и хотя бы одно поисковое выражение.')
    if (Object.hasOwn(result, adapter)) throw new Error(`Адаптер «${adapter}» добавлен дважды.`)
    result[adapter] = values
  }
  return result
}

function normalizeEvidence<Item extends Alias | Term>(item: Item): Item {
  const source_record_id = item.source_record_id?.trim() || null
  const source_url = item.source_url?.trim() || null
  if (item.verified && !source_record_id && !source_url) throw new Error(`Подтвердите «${item.name}» ссылкой или записью источника.`)
  return { ...item, name: item.name.trim(), source_record_id, source_url }
}

async function save() {
  const draft = form.value
  const current = selected.value
  if (!draft || !canSave.value) return
  saving.value = true
  formError.value = ''
  issues.value = []
  success.value = ''
  try {
    const checked_at = draft.checked_at ? `${draft.checked_at}:00Z` : null
    const payload: Schema<'DiseaseCreate'> = {
      name: draft.name.trim(), name_en: draft.name_en.trim(), subtype: draft.subtype.trim() || null,
      aliases: draft.aliases.map(item => normalizeEvidence({ ...item, language: item.language.trim().toLowerCase() })),
      related_terms: draft.related_terms.map(item => normalizeEvidence({ ...item,
        language: item.language?.trim().toLowerCase() || null, relation: item.relation.trim() })),
      search_queries: queryMap(draft),
      checked_at: current?.checked_at && draft.checked_at === new Date(current.checked_at).toISOString().slice(0, 16)
        ? current.checked_at : checked_at,
    }
    const changes = current && Object.fromEntries(Object.entries(payload).filter(([key, value]) => {
      const previous = current[key as keyof typeof payload]
      return JSON.stringify(previous ?? null) !== JSON.stringify(value ?? null)
    }))
    if (changes && !Object.keys(changes).length) {
      success.value = 'Нет изменений для сохранения.'
      return
    }
    const result = await api<Disease>(current ? `/diseases/${current.id}` : '/diseases', {
      method: current ? 'PATCH' : 'POST',
      body: current ? { ...changes, expected_version: current.version } : payload,
    })
    edit(result)
    success.value = `Сохранено. Версия словаря: ${result.version}.`
    await page.load(true)
  } catch (cause) {
    issues.value = fieldIssues(cause)
    conflict.value = cause instanceof ApiError && cause.status === 409 && Boolean(current)
    formError.value = conflict.value ? 'Словарь изменил другой пользователь. Загрузите актуальную версию, прежде чем продолжать.' : message(cause)
  } finally { saving.value = false }
}

onMounted(() => {
  void page.load()
  void api<Page<Source>>('/sources', { query: { limit: 100 } }).then(result => { sources.value = result.items }, () => undefined)
})
</script>

<template>
  <div>
    <header class="page-head">
      <div><h1>Справочник заболеваний</h1><p class="muted">Названия, поисковые термины и версии словаря</p></div>
      <button v-if="demoMode || isAdmin" type="button" class="primary" @click="edit()">Добавить заболевание</button>
    </header>
    <section class="panel dictionary-list">
      <form class="toolbar" role="search" @submit.prevent="submitFilter">
        <label class="filter">Поиск по названию и синонимам<input v-model="filter" type="search"></label>
        <button :disabled="pending">Найти</button>
      </form>
      <p v-if="pending" class="notice" role="status">Загружаем справочник…</p>
      <div v-else-if="error" class="notice error" role="alert">{{ error }} <button @click="page.load()">Повторить</button></div>
      <p v-else-if="!items.length" class="notice">Заболеваний по этому запросу нет.</p>
      <div v-else class="table-wrap disease-table"><table>
        <thead><tr><th>Название</th><th>Подтип</th><th>Синонимы</th><th>Версия</th><th>Дата проверки</th><th v-if="demoMode || isAdmin">Действия</th></tr></thead>
        <tbody><tr v-for="item in items" :key="item.id">
          <td><strong>{{ item.name }}</strong><div class="muted">{{ item.name_en }}</div></td><td>{{ item.subtype ?? '—' }}</td>
          <td class="disease-aliases">
            <span>{{ item.aliases?.slice(0, 3).map(alias => alias.name).join(', ') || '—' }}</span>
            <details v-if="(item.aliases?.length ?? 0) > 3">
              <summary>Все синонимы ({{ item.aliases?.length }})</summary>
              <ul><li v-for="(alias, index) in item.aliases" :key="index">{{ alias.name }}</li></ul>
            </details>
          </td><td>v{{ item.version }}</td>
          <td>{{ dateLabel(item.checked_at) }}</td>
          <td v-if="demoMode || isAdmin"><button type="button" :disabled="loadingDetails" @click="open(item.id)">Редактировать</button></td>
        </tr></tbody>
      </table></div>
      <PageNav :offset="offset" :limit="limit" :total="total" :pending="pending" @turn="page.turn" />
    </section>
    <p v-if="loadingDetails" class="notice" role="status">Загружаем заболевание…</p>
    <p v-if="formError && !form" class="error notice" role="alert">{{ formError }}</p>
    <section v-if="form" class="panel">
      <div class="toolbar dictionary-head">
        <h2>{{ selected ? `Редактирование · версия ${selected.version}` : 'Новое заболевание' }}</h2>
        <button type="button" :disabled="saving" @click="form = undefined">Закрыть</button>
      </div>
      <form @submit.prevent="save">
        <div class="fields">
          <label>Русское название<input v-model="form.name" required><FieldIssue :issues="issues" path="name" /></label>
          <label>Английское название<input v-model="form.name_en" required><FieldIssue :issues="issues" path="name_en" /></label>
          <label>Подтип<input v-model="form.subtype"><FieldIssue :issues="issues" path="subtype" /></label>
          <label>Экспертная проверка (UTC)<RussianDateInput v-model="form.checked_at" with-time /><FieldIssue :issues="issues" path="checked_at" /></label>
        </div>
        <div class="term-group">
          <div class="toolbar"><h3>Синонимы и сокращения</h3>
            <button type="button" @click="form.aliases.push({ name: '', language: 'ru', kind: 'synonym', verified: false, requires_review: true })">Добавить синоним</button></div>
          <fieldset v-for="(item, i) in form.aliases" :key="i">
            <legend>Синоним {{ i + 1 }}</legend>
            <div class="fields">
              <label>Название<input v-model="item.name" required><FieldIssue :issues="issues" :path="['aliases', i, 'name']" /></label>
              <label>Язык<input v-model="item.language" pattern="[a-z]{2,3}" placeholder="ru" required><FieldIssue :issues="issues" :path="['aliases', i, 'language']" /></label>
              <label>Тип<select v-model="item.kind"><option v-for="(label, code) in aliasKinds" :key="code" :value="code">{{ label }}</option></select><FieldIssue :issues="issues" :path="['aliases', i, 'kind']" /></label>
              <label>Запись источника (ID)<input v-model="item.source_record_id"><FieldIssue :issues="issues" :path="['aliases', i, 'source_record_id']" /></label>
              <label>Ссылка на источник<input v-model="item.source_url" type="url"><FieldIssue :issues="issues" :path="['aliases', i, 'source_url']" /></label>
            </div>
            <div class="toolbar">
              <label class="tick"><input v-model="item.verified" type="checkbox"> Подтверждён</label>
              <label class="tick"><input v-model="item.requires_review" type="checkbox"> Требует проверки</label>
              <button type="button" @click="form.aliases.splice(i,1)">Удалить из черновика</button>
            </div>
          </fieldset>
        </div>
        <div class="term-group">
          <div class="toolbar"><h3>Связанные медицинские термины</h3>
            <button type="button" @click="form.related_terms.push({ name: '', relation: '', kind: 'other', verified: false, requires_review: true })">Добавить термин</button></div>
          <fieldset v-for="(item, i) in form.related_terms" :key="i">
            <legend>Термин {{ i + 1 }}</legend>
            <div class="fields">
              <label>Термин<input v-model="item.name" required><FieldIssue :issues="issues" :path="['related_terms', i, 'name']" /></label>
              <label>Тип<select v-model="item.kind"><option v-for="(label, code) in termKinds" :key="code" :value="code">{{ label }}</option></select><FieldIssue :issues="issues" :path="['related_terms', i, 'kind']" /></label>
              <label>Связь с заболеванием<input v-model="item.relation" required><FieldIssue :issues="issues" :path="['related_terms', i, 'relation']" /></label>
              <label>Язык<input v-model="item.language" pattern="[a-z]{2,3}" placeholder="en"><FieldIssue :issues="issues" :path="['related_terms', i, 'language']" /></label>
              <label>Запись источника (ID)<input v-model="item.source_record_id"><FieldIssue :issues="issues" :path="['related_terms', i, 'source_record_id']" /></label>
              <label>Ссылка на источник<input v-model="item.source_url" type="url"><FieldIssue :issues="issues" :path="['related_terms', i, 'source_url']" /></label>
            </div>
            <div class="toolbar">
              <label class="tick"><input v-model="item.verified" type="checkbox"> Подтверждён</label>
              <label class="tick"><input v-model="item.requires_review" type="checkbox"> Требует проверки</label>
              <button type="button" @click="form.related_terms.splice(i,1)">Удалить из черновика</button>
            </div>
          </fieldset>
        </div>
        <div class="term-group">
          <div class="toolbar"><h3>Поисковые выражения</h3>
            <button type="button" @click="form.queries.push({ adapter: '', values: '' })">Добавить источник поиска</button></div>
          <fieldset v-for="(item, i) in form.queries" :key="i">
            <legend>Набор {{ i + 1 }}</legend>
            <div class="fields">
              <label>Ключ адаптера<input v-model="item.adapter" list="disease-adapters" required></label>
              <label>Выражения, по одному на строку<textarea v-model="item.values" rows="3" required></textarea></label>
            </div>
            <button type="button" @click="form.queries.splice(i,1)">Удалить из черновика</button>
          </fieldset>
          <datalist id="disease-adapters"><option v-for="source in sources" :key="source.id" :value="source.adapter_key">{{ source.name }}</option></datalist>
        </div>
        <p v-if="formError" class="error notice" role="alert">{{ formError }}</p>
        <p v-if="success" class="notice" role="status">{{ success }}</p>
        <div class="toolbar">
          <button v-if="conflict && selected" type="button" :disabled="loadingDetails" @click="open(selected.id)">Загрузить актуальную версию</button>
          <button class="primary" :disabled="saving || loadingDetails || !canSave">{{ saving ? 'Сохраняем…' : 'Сохранить словарь' }}</button>
        </div>
      </form>
    </section>
  </div>
</template>

<style scoped>
.disease-table table { min-width: 42rem; }
.disease-table th { white-space: nowrap; }
.disease-table td { overflow-wrap: break-word; word-break: normal; }
.disease-table td:first-child { min-width: 12rem; }
.disease-aliases { width: 32%; min-width: 10rem; }
.disease-aliases ul { margin: .25rem 0; padding-inline-start: 1.25rem; }

.dictionary-list {margin-bottom:1rem;}
.filter {min-width:min(100%,20rem);display:grid;gap:.3rem;}
form[role="search"] {align-items:end;}
.dictionary-head {justify-content:space-between;}
.dictionary-head h2,.term-group h3 {margin:0;}
.term-group {border-top:1px solid var(--line);padding:1rem 0;}
fieldset {margin:0 0 .85rem;min-width:0;border:1px solid var(--line);border-radius:8px;padding:.75rem;}
legend {padding:0 .35rem;}
.tick {display:flex;gap:.35rem;align-items:center;}
.tick input {width:auto;}
</style>
