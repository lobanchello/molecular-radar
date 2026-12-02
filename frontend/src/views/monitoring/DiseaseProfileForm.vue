<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, ApiError } from '../../api/client'
import type { DiseaseOption, SourceOption } from '../../api/monitoring'
import type { components } from '../../api/openapi'

type Profile = components['schemas']['DiseaseCreate']
type Alias = components['schemas']['DiseaseAlias']
type Term = components['schemas']['DiseaseRelatedTerm']
type SavedProfile = Profile & DiseaseOption & { version: number }
type Draft = {
  name: string
  name_en: string
  subtype: string
  aliases: Alias[]
  terms: Term[]
  queries: { source: string; expression: string }[]
}
type Preparation = {
  status: 'existing' | 'needs_clarification' | 'draft' | 'unavailable'
  matches: SavedProfile[]
  alternatives: string[]
  ambiguities: string[]
  profile: Profile | null
  terminology_source: string | null
  sources: SourceOption[]
}

const props = defineProps<{ search: string; selected?: DiseaseOption }>()
const emit = defineEmits<{ useProfile: [profile: DiseaseOption] }>()
const query = ref('')
const clarification = ref('')
const response = ref<Preparation>()
const draft = ref<Draft>()
const editing = ref<SavedProfile>()
const message = ref('')
const error = ref('')
const busy = ref(false)
const aliasKinds = { synonym: 'Синоним', abbreviation: 'Сокращение', transliteration: 'Транслитерация' } as const
const termKinds = { gene: 'Ген', enzyme: 'Фермент', organ: 'Орган', molecule: 'Молекула', other: 'Другой термин' } as const
const safeTerminologySource = (value: string) => /^https:\/\/id\.nlm\.nih\.gov\/mesh\/D[0-9]{6,9}$/.test(value)

watch(() => props.search, (text) => { if (!busy.value && !draft.value && !response.value) query.value = text })

function toDraft(profile?: Profile): Draft {
  return {
    name: profile?.name ?? '',
    name_en: profile?.name_en ?? '',
    subtype: profile?.subtype ?? '',
    aliases: (profile?.aliases ?? []).map((item) => ({ ...item })),
    terms: (profile?.related_terms ?? []).map((item) => ({ ...item })),
    queries: Object.entries(profile?.search_queries ?? {}).map(([source, values]) => ({ source, expression: values.join('\n') })),
  }
}
function choose(profile: DiseaseOption) {
  emit('useProfile', profile)
  editing.value = undefined
  draft.value = undefined
  response.value = undefined
  message.value = 'Выбран профиль: ' + profile.name
}
async function prepare() {
  if (busy.value || query.value.trim().length < 2) return
  error.value = ''
  message.value = ''
  response.value = undefined
  draft.value = undefined
  editing.value = undefined
  busy.value = true
  try {
    const prepared = await api<Preparation>('/diseases/prepare', {
      method: 'POST',
      body: {
        query: query.value.trim(),
        language: /[А-ЯЁ]/i.test(query.value) ? 'ru' : 'en',
        clarification: clarification.value.trim() || null,
      },
    })
    response.value = prepared
    if (prepared.status === 'draft' && prepared.profile) draft.value = toDraft(prepared.profile)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Не удалось подготовить профиль.'
  } finally {
    busy.value = false
  }
}
function startManual() {
  error.value = ''
  message.value = ''
  editing.value = undefined
  draft.value = toDraft()
}
async function editSelected() {
  if (!props.selected || props.selected.visibility !== 'private' || busy.value) return
  error.value = ''
  message.value = ''
  response.value = undefined
  busy.value = true
  try {
    const profile = await api<SavedProfile>('/diseases/' + encodeURIComponent(props.selected.id))
    editing.value = profile
    draft.value = toDraft(profile)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Не удалось загрузить профиль.'
  } finally {
    busy.value = false
  }
}
function payload(value: Draft): Profile {
  const search_queries: Record<string, string[]> = Object.create(null)
  for (const { source, expression } of value.queries) {
    const key = source.trim()
    const entries = expression.split('\n').map((line) => line.trim()).filter(Boolean)
    if (!key || !entries.length || Object.hasOwn(search_queries, key)) {
      throw new Error('Укажи уникальный ключ адаптера и хотя бы одно поисковое выражение.')
    }
    search_queries[key] = entries
  }
  return {
    name: value.name.trim(), name_en: value.name_en.trim(), subtype: value.subtype.trim() || null,
    aliases: value.aliases, related_terms: value.terms, search_queries,
  }
}
async function save() {
  if (!draft.value || busy.value) return
  error.value = ''
  message.value = ''
  busy.value = true
  try {
    const profile = payload(draft.value)
    const prior = editing.value
    const saved = await api<SavedProfile>(prior ? '/diseases/' + encodeURIComponent(prior.id) : '/diseases', {
      method: prior ? 'PATCH' : 'POST',
      query: prior ? undefined : { private: true },
      body: prior ? { ...profile, expected_version: prior.version } : profile,
    })
    choose(saved)
    message.value = 'Личный профиль сохранён и выбран для исследования.'
  } catch (cause) {
    error.value = cause instanceof ApiError && cause.code === 'DISEASE_ALREADY_EXISTS'
      ? 'Профиль с этим международным названием и подтипом уже доступен. Найди его в списке заболеваний.'
      : cause instanceof Error ? cause.message : 'Не удалось сохранить профиль.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <details class="panel">
    <summary>Подготовить или изменить личный профиль заболевания</summary>
    <form class="profile-prepare" @submit.prevent="prepare">
      <div class="fields">
        <label>Название, сокращение или описание
          <input v-model="query" required minlength="2" maxlength="500" autocomplete="off" :disabled="busy">
        </label>
        <label v-if="response?.status === 'needs_clarification'">Уточнение
          <input v-model="clarification" maxlength="500" :disabled="busy">
        </label>
      </div>
      <div class="toolbar">
        <button type="submit" :disabled="busy">{{ busy ? 'Обрабатываем…' : 'Подготовить профиль' }}</button>
        <button type="button" :disabled="busy" @click="startManual">Заполнить вручную</button>
        <button v-if="selected?.visibility === 'private'" type="button" :disabled="busy" @click="editSelected">Редактировать выбранный профиль</button>
      </div>
    </form>

    <template v-if="response">
      <p v-if="response.status === 'unavailable'" class="notice">Подготовка с помощью ИИ сейчас недоступна. Можно выбрать существующий профиль или заполнить новый вручную.</p>
      <p v-if="response.status === 'needs_clarification'" class="notice">Уточни, какое заболевание нужно исследовать. Выбери подходящий вариант или добавь контекст и повтори подготовку.</p>
      <ul v-if="response.ambiguities.length"><li v-for="item in response.ambiguities" :key="item">{{ item }}</li></ul>
      <div v-if="response.alternatives.length" class="toolbar">
        <button v-for="item in response.alternatives" :key="item" type="button" @click="clarification = item">{{ item }}</button>
      </div>
      <div v-if="response.matches.length" class="toolbar">
        <span>Найденные профили:</span>
        <button v-for="profile in response.matches" :key="profile.id" type="button" @click="choose(profile)">{{ profile.name }}{{ profile.subtype ? ' · ' + profile.subtype : '' }}</button>
      </div>
    </template>

    <form v-if="draft" @submit.prevent="save">
      <h3>{{ editing ? 'Редактирование личного профиля' : 'Новый личный профиль' }}</h3>
      <p v-if="response?.status === 'draft'" class="notice">
        Проверь названия и область поиска перед сохранением.
        <a v-if="response.terminology_source && safeTerminologySource(response.terminology_source)" :href="response.terminology_source" target="_blank" rel="noopener noreferrer">Найденный термин в MeSH</a>
        <span v-else> Совпадение в MeSH не подтверждено.</span>
      </p>
      <div class="fields">
        <label>Русское название <input v-model="draft.name" required maxlength="250"></label>
        <label>Международное название <input v-model="draft.name_en" required maxlength="250"></label>
        <label>Подтип <input v-model="draft.subtype" maxlength="250"></label>
      </div>
      <details :open="Boolean(draft.aliases.length)">
        <summary>Синонимы</summary>
        <div v-for="(alias, index) in draft.aliases" :key="index" class="fields">
          <label>Название <input v-model.trim="alias.name" required maxlength="250"></label>
          <label>Язык <input v-model.trim="alias.language" required maxlength="3" pattern="[a-z]{2,3}"></label>
          <label>Вид <select v-model="alias.kind"><option v-for="(item, key) in aliasKinds" :key="key" :value="key">{{ item }}</option></select></label>
          <span>{{ alias.verified ? 'Подтверждён' : 'Требует проверки' }}</span>
          <button type="button" @click="draft.aliases.splice(index, 1)">Удалить синоним</button>
        </div>
        <button type="button" @click="draft.aliases.push({ name: '', language: 'ru', kind: 'synonym', verified: false, requires_review: true })">Добавить синоним</button>
      </details>
      <details :open="Boolean(draft.terms.length)">
        <summary>Связанные термины</summary>
        <div v-for="(term, index) in draft.terms" :key="index" class="fields">
          <label>Термин <input v-model.trim="term.name" required maxlength="250"></label>
          <label>Категория <select v-model="term.kind"><option v-for="(item, key) in termKinds" :key="key" :value="key">{{ item }}</option></select></label>
          <label>Связь <input v-model.trim="term.relation" required maxlength="250"></label>
          <span>{{ term.verified ? 'Подтверждён' : 'Требует проверки' }}</span>
          <button type="button" @click="draft.terms.splice(index, 1)">Удалить термин</button>
        </div>
        <button type="button" @click="draft.terms.push({ name: '', kind: 'other', relation: '', verified: false, requires_review: true })">Добавить термин</button>
      </details>
      <details :open="Boolean(draft.queries.length)">
        <summary>Поисковые выражения</summary>
        <div v-for="(item, index) in draft.queries" :key="index" class="fields">
          <label>Ключ адаптера <input v-model.trim="item.source" required></label>
          <label>Выражения, по одному на строку <textarea v-model="item.expression" rows="2" required></textarea></label>
          <button type="button" @click="draft.queries.splice(index, 1)">Удалить выражения</button>
        </div>
        <button type="button" @click="draft.queries.push({ source: '', expression: '' })">Добавить адаптер</button>
      </details>
      <p v-if="response?.sources.length" class="muted">Рекомендуемые источники: {{ response.sources.map((source) => source.name).join(', ') }}.</p>
      <div class="toolbar">
        <button type="submit" class="primary" :disabled="busy">{{ busy ? 'Сохраняем…' : 'Подтвердить и сохранить' }}</button>
        <button type="button" @click="draft = undefined; editing = undefined">Отмена</button>
      </div>
    </form>
    <p v-if="message" class="notice" role="status">{{ message }}</p>
    <p v-if="error" class="notice" role="alert">{{ error }}</p>
  </details>
</template>

<style scoped>
.profile-prepare { margin-top: 12px; }
</style>
