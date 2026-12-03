<script setup lang="ts">
import { demoMode, isAdmin } from '../../api/client'
import { ref, onMounted } from 'vue'
import { api } from '../../api/client'
import FieldIssue from './FieldIssue.vue'
import PageNav from './PageNav.vue'
import RestrictionBadge from '../../components/RestrictionBadge.vue'
import { restrictionOf } from '../../api/extensions'
import { accessMethods as access, countryLabel, displayLabel, sourceKinds as kinds } from '../../api/labels'
import { fieldIssues, message, parseJson, safeLink, usePage, type Schema, type Source } from './data'

const country = ref('')
const kind = ref('')
const availability = ref('')
const page = usePage<Source>(() => '/sources', () => ({
  country: country.value.trim().toUpperCase() || undefined, kind: kind.value || undefined,
  enabled: availability.value ? availability.value === 'yes' : undefined,
}))
const { items, total, offset, limit, pending, error } = page
const details = ref<Source>()
const detailLoading = ref(false)
const detailError = ref('')
const importer = ref(false)
const sourceId = ref('')
const rawRecords = ref('')
const importError = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const importPending = ref(false)
const importResult = ref<Schema<'ImportResult'>>()

async function open(id: string) {
  detailLoading.value = true
  detailError.value = ''
  details.value = undefined
  try { details.value = await api<Source>(`/sources/${id}`) }
  catch (cause) { detailError.value = message(cause) }
  finally { detailLoading.value = false }
}

async function submit() {
  importPending.value = true
  importError.value = ''
  issues.value = []
  importResult.value = undefined
  try {
    const records = parseJson(rawRecords.value, 'Записи импорта')
    if (!Array.isArray(records) || !records.length || records.length > 1000) throw new Error('Укажите массив из 1–1000 записей.')
    if (records.some(item => !item || typeof item !== 'object' || Array.isArray(item)
      || ['external_id', 'url', 'content'].some(key => typeof item[key] !== 'string' || !item[key].trim()))) {
      throw new Error('Для каждой записи укажите external_id, url и content.')
    }
    importResult.value = await api<Schema<'ImportResult'>>('/imports', {
      method: 'POST', body: { source_id: sourceId.value.trim(), records },
    })
  } catch (cause) { issues.value = fieldIssues(cause)
    importError.value = message(cause) }
  finally { importPending.value = false }
}
onMounted(() => void page.load())
</script>

<template>
  <div>
    <header class="page-head">
      <div><h1>Источники данных</h1><p class="muted">Реестры, регуляторы и другие подключённые источники</p></div>
      <button v-if="demoMode || isAdmin" type="button" class="primary" :aria-expanded="importer" @click="importer = !importer">{{ importer ? 'Скрыть импорт' : 'Импортировать записи' }}</button>
    </header>
    <section class="panel source-list">
      <form class="fields" @submit.prevent="page.load(true)">
        <label>Страна (ISO alpha-2)<input v-model="country" maxlength="2" pattern="[a-zA-Z]{2}" placeholder="RU"></label>
        <label>Тип источника<select v-model="kind">
          <option value="">Все типы</option><option v-for="(label, code) in kinds" :key="code" :value="code">{{ label }}</option>
        </select></label>
        <label>Доступность для запуска<select v-model="availability">
          <option value="">Все источники</option><option value="yes">Доступные</option><option value="no">Отключённые</option>
        </select></label>
        <button :disabled="pending">Применить фильтры</button>
      </form>
      <p v-if="pending" class="notice" role="status">Загружаем источники…</p>
      <div v-else-if="error" class="notice error" role="alert">{{ error }} <button @click="page.load()">Повторить</button></div>
      <p v-else-if="!items.length" class="notice">Источников по заданным фильтрам нет.</p>
      <div v-else class="table-wrap">
        <table>
          <thead><tr><th>Источник</th><th>Страна</th><th>Тип</th><th>Способ доступа</th><th>Статус</th><th>Ссылка</th></tr></thead>
          <tbody><tr v-for="item in items" :key="item.id">
            <td><button type="button" :disabled="detailLoading" @click="open(item.id)">{{ item.name }}</button></td>
            <td>{{ countryLabel(item.country, 'Глобальный') }}</td>
            <td>{{ displayLabel(kinds, item.kind) }}</td><td>{{ displayLabel(access, item.access_method) }}</td>
            <td><span class="badge" :data-status="item.enabled ? 'completed' : 'pending'">{{ item.enabled ? 'Доступен' : 'Отключён' }}</span></td>
            <td><a v-if="safeLink(item.base_url)" :href="safeLink(item.base_url)" target="_blank" rel="noopener noreferrer" :aria-label="'Открыть сайт источника ' + item.name">Открыть ↗</a><span v-else>—</span><RestrictionBadge :value="item" compact /></td>
          </tr></tbody>
        </table>
      </div>
      <p v-if="!pending && !error && items.some(item => restrictionOf(item))" class="muted restriction-legend">Пометка у источника означает, что ресурс или сервис может быть недоступен из РФ. Ссылки сохранены, основание и дата проверки раскрываются по нажатию на пометку.</p>
      <PageNav :offset="offset" :limit="limit" :total="total" :pending="pending" @turn="page.turn" />
      <p v-if="detailLoading" class="notice" role="status">Загружаем источник…</p>
      <p v-if="detailError" class="notice error" role="alert">{{ detailError }}</p>
      <div v-if="details" class="source-details">
        <div class="toolbar"><h2>{{ details.name }}</h2><button type="button" @click="details = undefined">Закрыть</button></div>
        <RestrictionBadge :value="details" />
        <p>Страна: {{ countryLabel(details.country, 'Глобальный') }} · {{ displayLabel(kinds, details.kind) }} · {{ displayLabel(access, details.access_method) }}</p>
        <p v-if="safeLink(details.base_url)">Адрес: <a :href="safeLink(details.base_url)" target="_blank" rel="noopener noreferrer">{{ details.base_url }}</a></p>
        <p>Ключ адаптера: <code>{{ details.adapter_key }}</code></p>
        <p>Идентификатор: <code>{{ details.id }}</code></p>
        <button type="button" v-if="details.enabled && (demoMode || isAdmin)" @click="sourceId = details.id; importer = true">Выбрать для импорта</button>
      </div>
    </section>

    <section v-if="importer && (demoMode || isAdmin)" class="panel">
      <h2>Ручной импорт JSON</h2>
      <p class="muted">В каждой записи укажите external_id, url и content. Импорт загружает исходные записи для последующей обработки.</p>
      <form class="import-form" @submit.prevent="submit">
        <label>Источник<input v-model="sourceId" list="import-sources" required><FieldIssue :issues="issues" path="source_id" />
          <datalist id="import-sources"><option v-for="source in items.filter(item => item.enabled)" :key="source.id" :value="source.id">{{ source.name }}</option></datalist>
        </label>
        <label>Массив записей JSON<textarea v-model="rawRecords" rows="9" spellcheck="false" required></textarea><FieldIssue :issues="issues" path="records" /></label>
        <p v-if="importError" class="error notice" role="alert">{{ importError }}</p>
        <p v-if="importResult" class="notice" role="status">Новых записей: {{ importResult.inserted }}. Дубликатов: {{ importResult.duplicates }}.</p>
        <button class="primary" :disabled="importPending">{{ importPending ? 'Импортируем…' : 'Загрузить записи' }}</button>
      </form>
    </section>
  </div>
</template>

<style scoped>
.source-list {margin-bottom:1rem;}
.source-list td > .badge {white-space:nowrap;}
.restriction-legend {margin:.75rem 0 0;font-size:.86rem;}
.source-details {margin-top:1rem;padding:1rem;background:var(--soft-accent);border-radius:9px;overflow-wrap:anywhere;}
.source-details h2 {margin:0;}
.import-form {display:grid;gap:.85rem;}
.import-form textarea {font-family:monospace;}
.import-form > button {justify-self:start;}
</style>
