<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api } from '../../api/client'
import FieldIssue from './FieldIssue.vue'
import PageNav from './PageNav.vue'
import { dateLabel, dossierStatuses, fieldIssues, message, shortId, usePage, type Dossier, type DossierStatus, type Schema } from './data'

const router = useRouter()
const route = useRoute()
const routeValue = (key: string) => typeof route.query[key] === 'string' ? route.query[key] as string : ''
const run = ref(routeValue('run_id'))
const candidate = ref(routeValue('candidate_id'))
const disease = ref(routeValue('disease_id'))
const snapshot = ref(routeValue('snapshot_id'))
const cohort = ref('')
const status = ref<DossierStatus | ''>('')
const showCreate = ref(Boolean(run.value && candidate.value && disease.value))
const saving = ref(false)
const saveError = ref('')
const issues = ref<ReturnType<typeof fieldIssues>>([])
const page = usePage<Schema<'DossierSummary'>>(() => '/dossiers', () => ({
  candidate_id: candidate.value || undefined, disease_id: disease.value || undefined,
  snapshot_id: snapshot.value || undefined, status: status.value || undefined,
}))
const { items, pending, error, total, offset, limit } = page
const ready = computed(() => Boolean(run.value.trim() && candidate.value.trim() && disease.value.trim()))

async function create() {
  if (!ready.value) return
  saving.value = true
  saveError.value = ''
  issues.value = []
  try {
    const dossier = await api<Dossier>('/dossiers', { method: 'POST', body: {
      run_id: run.value.trim(), candidate_id: candidate.value.trim(), disease_id: disease.value.trim(),
      cohort_id: cohort.value.trim() || null,
    } })
    await router.push(`/dossiers/${dossier.id}`)
  } catch (cause) {
    issues.value = fieldIssues(cause)
    saveError.value = message(cause)
  } finally {
    saving.value = false
  }
}

onMounted(() => void page.load())
</script>

<template>
  <div>
    <header class="page-head">
      <div><h1>Досье</h1><p class="muted">Версии экспертного досье по кандидатам и информационным срезам.</p></div>
      <button type="button" class="primary" @click="showCreate = !showCreate">{{ showCreate ? 'Скрыть форму' : 'Создать досье' }}</button>
    </header>

    <section v-if="showCreate" class="panel dossier-filter">
      <h2>Новое досье из выпуска</h2>
      <form @submit.prevent="create">
        <div class="fields">
          <label>Запуск (ID)<input v-model="run" required><FieldIssue :issues="issues" path="run_id" /></label>
          <label>Кандидат (ID)<input v-model="candidate" required><FieldIssue :issues="issues" path="candidate_id" /></label>
          <label>Заболевание (ID)<input v-model="disease" required><FieldIssue :issues="issues" path="disease_id" /></label>
          <label>Целевая когорта (ID, если есть)<input v-model="cohort"><FieldIssue :issues="issues" path="cohort_id" /></label>
        </div>
        <p v-if="saveError" class="error" role="alert">{{ saveError }}</p>
        <button class="primary" :disabled="saving || !ready">{{ saving ? 'Создаём…' : 'Создать черновик' }}</button>
      </form>
    </section>

    <section class="panel">
      <form class="fields dossier-filter" @submit.prevent="page.load(true)">
        <label>Кандидат (ID)<input v-model.trim="candidate"></label>
        <label>Заболевание (ID)<input v-model.trim="disease"></label>
        <label>Срез (ID)<input v-model.trim="snapshot"></label>
        <label>Статус
          <select v-model="status">
            <option value="">Все статусы</option>
            <option v-for="(label, code) in dossierStatuses" :key="code" :value="code">{{ label }}</option>
          </select>
        </label>
        <button :disabled="pending">Применить фильтры</button>
      </form>

      <p v-if="pending" class="notice" role="status">Загружаем досье…</p>
      <div v-else-if="error" class="notice error" role="alert">{{ error }} <button @click="page.load()">Повторить</button></div>
      <p v-else-if="!items.length" class="notice">Досье пока нет. Откройте выпуск и выберите кандидата, чтобы начать.</p>
      <div v-else class="table-wrap">
        <table>
          <thead><tr><th>Кандидат</th><th>Версия</th><th>Статус</th><th>Срез</th><th>Создано</th><th>Проверил</th></tr></thead>
          <tbody><tr v-for="dossier in items" :key="dossier.id">
            <td :title="dossier.candidate_id"><RouterLink :to="`/dossiers/${dossier.id}`">Кандидат {{ shortId(dossier.candidate_id) }}</RouterLink></td>
            <td>v{{ dossier.version }}</td><td><span class="badge" :data-status="dossier.status">{{ dossierStatuses[dossier.status] }}</span></td>
            <td :title="dossier.snapshot_id">{{ shortId(dossier.snapshot_id) }}</td><td>{{ dateLabel(dossier.created_at) }}</td>
            <td>{{ dossier.reviewed_by || '—' }}</td>
          </tr></tbody>
        </table>
      </div>
      <PageNav :offset="offset" :limit="limit" :total="total" :pending="pending" @turn="page.turn" />
    </section>
  </div>
</template>

<style scoped>
.dossier-filter {margin-bottom: 1rem;}
.dossier-filter > button {align-self:end;}
form > button {margin-top:.85rem;}
</style>
