<script setup lang="ts">
import RussianDateInput from '../../components/RussianDateInput.vue'
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, ApiError, type FieldError } from '../../api/client'
import {
  countries, displayDate, eventKinds, formatError, listAll, runPath, snapshotKinds,
  type DiseaseOption, type RunCreate, type RunDetail, type Snapshot, type SourceOption,
} from '../../api/monitoring'
import DiseaseProfileForm from './DiseaseProfileForm.vue'

const router = useRouter()
const route = useRoute()
const today = new Date().toISOString().slice(0, 10)
const data = reactive<RunCreate>({
  disease_id: '', period_start: '', period_end: today, as_of: today,
  source_ids: [], countries: ['US', 'JP', 'CN'], event_kinds: Object.keys(eventKinds), snapshot_id: null,
})
const diseaseText = ref('')
const diseases = ref<DiseaseOption[]>([])
const sources = ref<SourceOption[]>([])
const snapshots = ref<Snapshot[]>([])
const loading = ref(true)
const loadingSnapshots = ref(false)
const submitting = ref(false)
const error = ref('')
const catalogError = ref('')
const fieldErrors = ref<FieldError[]>([])
const snapshotError = ref('')
const searchController = new AbortController()
const retryId = typeof route.query.retry === 'string' ? route.query.retry : ''
const restored = ref(false)
const regionNames = new Intl.DisplayNames('ru', { type: 'region' })
const currentSnapshot = computed(() => snapshots.value.find((entry) => entry.id === data.snapshot_id))
const currentDisease = computed(() => diseases.value.find((entry) => entry.id === data.disease_id))
const filteredDiseases = computed(() => {
  const needle = diseaseText.value.trim().toLocaleLowerCase('ru')
  return diseases.value.filter((value) => value.id === data.disease_id || [
    value.name, value.name_en, value.subtype, ...(value.aliases ?? []).map((alias) => alias.name),
  ].some((part) => part?.toLocaleLowerCase('ru').includes(needle)))
})
const availableSources = computed(() => data.snapshot_id ? sources.value : sources.value.filter((source) => source.enabled))
const countryOptions = computed(() => {
  const options: Record<string, string> = { ...countries }
  for (const code of [...data.countries, ...sources.value.map((source) => source.country)]) {
    if (code && /^[A-Z]{2}$/.test(code)) options[code] ??= regionNames.of(code) || code
  }
  return options
})
const periodError = computed(() => {
  if (!data.period_start || !data.period_end || !data.as_of) return ''
  return data.period_start <= data.period_end && data.period_end <= data.as_of && data.as_of <= today
    ? '' : 'Начало периода должно предшествовать его окончанию, а дата среза не может быть раньше конца периода или позже текущей даты.'
})

function stringArray(source: unknown): string[] {
  return Array.isArray(source) ? source.filter((item): item is string => typeof item === 'string') : []
}

async function loadCatalogs() {
  const signal = searchController.signal
  loading.value = true
  catalogError.value = ''
  try {
    const [diseaseList, sourceList, previous] = await Promise.all([
      listAll<DiseaseOption>('/diseases', {}, signal),
      listAll<SourceOption>('/sources', {}, signal),
      retryId ? api<RunDetail>(runPath(retryId), { signal }) : Promise.resolve(undefined),
    ])
    diseases.value = diseaseList
    sources.value = sourceList
    if (previous) {
      const params = previous.parameters
      Object.assign(data, {
        disease_id: previous.disease_id,
        period_start: previous.period_start,
        period_end: previous.period_end,
        as_of: previous.as_of,
        source_ids: stringArray(params.source_ids),
        countries: stringArray(params.countries),
        event_kinds: stringArray(params.event_kinds),
        snapshot_id: typeof params.snapshot_id === 'string' ? params.snapshot_id : null,
      })
      restored.value = true
    }
  } catch (cause) {
    if (!signal.aborted) catalogError.value = formatError(cause)
  } finally {
    if (!signal.aborted) loading.value = false
  }
}
onMounted(loadCatalogs)
onUnmounted(() => searchController.abort())

watch(() => data.disease_id, async (id, prior, clean) => {
  if (prior) data.snapshot_id = null
  snapshots.value = []
  snapshotError.value = ''
  if (!id) return
  const controller = new AbortController()
  clean(() => controller.abort())
  loadingSnapshots.value = true
  try {
    snapshots.value = await listAll<Snapshot>('/snapshots', { disease_id: id }, controller.signal)
    if (data.snapshot_id && !snapshots.value.some((entry) => entry.id === data.snapshot_id)) data.snapshot_id = null
  } catch (cause) {
    if (!controller.signal.aborted) snapshotError.value = formatError(cause)
  } finally {
    if (!controller.signal.aborted) loadingSnapshots.value = false
  }
})
watch(currentSnapshot, async (snapshot, _, clean) => {
  if (!snapshot) { data.source_ids = []; return }
  data.as_of = snapshot.as_of
  const controller = new AbortController()
  clean(() => controller.abort())
  loadingSnapshots.value = true
  try {
    const original = await api<RunDetail>(runPath(snapshot.run_ids[0]), { signal: controller.signal })
    if (!controller.signal.aborted) Object.assign(data, {
      source_ids: stringArray(original.parameters.source_ids),
      countries: stringArray(original.parameters.countries),
      event_kinds: stringArray(original.parameters.event_kinds),
      period_start: original.period_start,
      period_end: original.period_end,
    })
  } catch (cause) {
    if (!controller.signal.aborted) snapshotError.value = formatError(cause)
  } finally { if (!controller.signal.aborted) loadingSnapshots.value = false }
})
watch(availableSources, (entries) => { data.source_ids = data.source_ids.filter((id) => entries.some((entry) => entry.id === id)) })

async function submit() {
  error.value = periodError.value
  fieldErrors.value = []
  if (error.value) return
  if (!data.disease_id || !data.period_start || !data.period_end || !data.as_of) {
    error.value = 'Выбери заболевание и укажи даты периода и среза.'
    return
  }
  if (!data.countries.length || !data.event_kinds.length) {
    error.value = 'Выбери хотя бы одну страну и тип события.'
    return
  }
  submitting.value = true
  try {
    const result = await api<{ id: string }>('/runs', { method: 'POST', body: { ...data } })
    await router.push(runPath(result.id))
  } catch (cause) {
    error.value = formatError(cause)
    if (cause instanceof ApiError && cause.status === 422) fieldErrors.value = cause.details?.fields ?? []
  } finally {
    submitting.value = false
  }
}

function fieldError(field: keyof RunCreate) {
  return fieldErrors.value.find((entry) => entry.field.includes(field))?.message
}
function useProfile(profile: DiseaseOption) {
  diseases.value = [...diseases.value.filter((item) => item.id !== profile.id), profile]
  diseaseText.value = ''
  data.disease_id = profile.id
}
</script>

<template>
  <header class="page-head">
    <div><h1>Новый поиск</h1><p class="muted">Укажи заболевание и период. Источники будут подобраны автоматически.</p></div>
  </header>
  <p v-if="restored" class="notice">Параметры перенесены из предыдущего запуска. Подтверди их перед отправкой.</p>
  <p v-if="loading" class="notice" aria-live="polite">Загружаем справочники…</p>
  <p v-else-if="catalogError" class="notice" role="alert">{{ catalogError }} <button type="button" @click="loadCatalogs">Повторить</button></p>
  <DiseaseProfileForm v-if="!loading && !catalogError" :search="diseaseText" :selected="currentDisease" @use-profile="useProfile" />
  <form v-if="!loading && !catalogError" class="panel" @submit.prevent="submit">
    <div class="fields">
      <label>Поиск заболевания
        <input v-model="diseaseText" type="search" placeholder="Название, сокращение или подтип">
      </label>
      <label>Заболевание
        <select v-model="data.disease_id" required>
          <option value="" disabled>Выбери заболевание</option>
          <option v-for="value in filteredDiseases" :key="value.id" :value="value.id">{{ value.name }}{{ value.subtype ? ' · ' + value.subtype : '' }}{{ value.visibility === 'private' ? ' · личный профиль' : '' }}</option>
        </select>
        <small v-if="fieldError('disease_id')" class="monitor-error">{{ fieldError('disease_id') }}</small>
      </label>
      <label>Начало периода<RussianDateInput v-model="data.period_start" :max="today" required /><small v-if="fieldError('period_start')" class="monitor-error">{{ fieldError('period_start') }}</small></label>
      <label>Конец периода<RussianDateInput v-model="data.period_end" :min="data.period_start" :max="today" required /><small v-if="fieldError('period_end')" class="monitor-error">{{ fieldError('period_end') }}</small></label>
      <label>Дата информационного среза<RussianDateInput v-model="data.as_of" :min="data.period_end" :max="today" :disabled="Boolean(currentSnapshot)" required /><small v-if="fieldError('as_of')" class="monitor-error">{{ fieldError('as_of') }}</small></label>
      <label>Существующий срез
        <select v-model="data.snapshot_id" :disabled="!data.disease_id || loadingSnapshots">
          <option :value="null">{{ loadingSnapshots ? 'Загружаем список…' : 'Создать новый срез' }}</option>
          <option v-for="entry in snapshots" :key="entry.id" :value="entry.id">{{ displayDate(entry.as_of) }} · {{ snapshotKinds[entry.kind] }} · {{ entry.record_count }} записей</option>
        </select>
        <small v-if="fieldError('snapshot_id')" class="monitor-error">{{ fieldError('snapshot_id') }}</small>
      </label>
    </div>
    <p v-if="snapshotError" class="notice" role="alert">Срезы: {{ snapshotError }}</p>
    <p v-if="periodError" class="notice" role="alert">{{ periodError }}</p>

    <div class="monitor-filters">
      <fieldset v-if="data.snapshot_id">
        <legend>Источники сохранённого среза</legend>
        <p v-if="!availableSources.length" class="muted">Доступных источников нет.</p>
        <label v-for="source in availableSources" :key="source.id"><input v-model="data.source_ids" type="checkbox" :value="source.id"> {{ source.name }}{{ source.enabled ? '' : ' (отключён)' }}</label>
        <small v-if="fieldError('source_ids')" class="monitor-error">{{ fieldError('source_ids') }}</small>
      </fieldset>
      <fieldset v-else>
        <legend>Источники данных</legend>
        <p>Международные реестры и национальные источники выбранных стран. Для найденных молекул отдельно собираются сведения о российском рынке.</p>
      </fieldset>
      <fieldset>
        <legend>Страны мониторинга</legend>
        <p class="muted">Фильтр относится к географии клинических и регуляторных событий, а не к стране размещения научной базы. Российский рыночный анализ выполняется отдельно.</p>
        <label v-for="(name, key) in countryOptions" :key="key"><input v-model="data.countries" type="checkbox" :value="key"> {{ name }}</label>
        <small v-if="fieldError('countries')" class="monitor-error">{{ fieldError('countries') }}</small>
      </fieldset>
      <fieldset>
        <legend>Типы событий</legend>
        <div class="toolbar">
          <button type="button" @click="data.event_kinds = Object.keys(eventKinds)">Все</button>
          <button type="button" @click="data.event_kinds = []">Снять выбор</button>
        </div>
        <label v-for="(name, key) in eventKinds" :key="key"><input v-model="data.event_kinds" type="checkbox" :value="key"> {{ name }}</label>
        <small v-if="fieldError('event_kinds')" class="monitor-error">{{ fieldError('event_kinds') }}</small>
      </fieldset>
    </div>
    <p v-if="error" class="notice" role="alert">{{ error }}</p>
    <button class="primary" type="submit" :disabled="submitting || loadingSnapshots || !!periodError">{{ submitting ? 'Запускаем…' : 'Запустить мониторинг' }}</button>
  </form>
</template>

<style scoped>
.monitor-filters { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:1rem; margin:1.2rem 0; }
.monitor-filters fieldset { display:grid; align-content:start; gap:.45rem; min-width:0; border:1px solid var(--line); border-radius:.6rem; padding:.8rem; }
.monitor-filters legend { padding:0 .3rem; font-weight:650; }
.monitor-filters label { display:flex; align-items:center; gap:.5rem; font-weight:400; }
.monitor-filters input { width:auto; min-height:0; }
.monitor-error { color:#9a2438; }
@media(max-width:760px) { .monitor-filters { grid-template-columns:minmax(0,1fr); } }
</style>
