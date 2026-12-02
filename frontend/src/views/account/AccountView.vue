<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, currentUser, roleNames, canResearch, refreshProfile, type Page } from '../../api/client'
import { displayDate, displayTimestamp, runStatuses, type RunSummary } from '../../api/monitoring'
const items = ref<RunSummary[]>([])
const total = ref(0)
const offset = ref(0)
const loading = ref(false)
const error = ref('')
const own = computed(() => items.value.filter(r => r.owner_id === currentUser.value?.id))
const shared = computed(() => items.value.filter(r => r.owner_id !== currentUser.value?.id))
async function load() {
  loading.value = true; error.value = ''
  try {
    await refreshProfile()
    const page = await api<Page<RunSummary>>('/runs', { query: { limit: 20, offset: offset.value } })
    items.value = page.items; total.value = page.total
  } catch (cause) { items.value = []; total.value = 0; error.value = cause instanceof Error ? cause.message : 'Ошибка загрузки.' }
  finally { loading.value = false }
}
function turn(delta: number) { offset.value = Math.max(0, offset.value + delta * 20); void load() }
onMounted(load)
</script>
<template>
  <header class="page-head"><div><h1>Личный кабинет</h1><p class="muted">Профиль и доступные вам исследования</p></div><RouterLink v-if="canResearch" class="primary" to="/search">Новое исследование</RouterLink></header>
  <section v-if="currentUser" class="panel account-profile">
    <div class="account-avatar" aria-hidden="true">{{ currentUser.username.slice(0, 2).toUpperCase() }}</div>
    <div><h2>{{ currentUser.username }}</h2><span class="badge">{{ roleNames[currentUser.role] }}</span><p class="muted">Аккаунт создан: {{ displayTimestamp(currentUser.created_at) }}</p></div>
    <div><p><strong>Аккаунт активен</strong></p><p class="muted">Профиль получен из /auth/me. Чужие кабинеты недоступны.</p></div>
  </section>
  <p v-if="error" class="error" role="alert">{{ error }} <button @click="load">Повторить</button></p>
  <p v-if="loading" class="notice" role="status">Загружаем исследования…</p>
  <template v-else-if="!error">
    <section v-for="group in [{ title: 'Мои исследования', runs: own }, { title: 'Предоставленные мне исследования', runs: shared }]" :key="group.title" class="panel">
      <h2>{{ group.title }}</h2><p v-if="!group.runs.length" class="muted">На этой странице нет исследований.</p>
      <div v-else class="table-wrap"><table><thead><tr><th>Выпуск</th><th>Срез</th><th>Статус</th><th>Создан</th></tr></thead><tbody><tr v-for="run in group.runs" :key="run.id"><td><RouterLink :to="'/runs/' + run.id">{{ run.id.slice(0, 8) }}</RouterLink></td><td>{{ displayDate(run.as_of) }}</td><td><span class="badge" :data-status="run.status">{{ runStatuses[run.status] }}</span></td><td>{{ displayTimestamp(run.created_at) }}</td></tr></tbody></table></div>
    </section>
    <div class="toolbar"><button :disabled="!offset" @click="turn(-1)">Назад</button><span class="muted">{{ total ? offset + 1 : 0 }}–{{ Math.min(offset + 20, total) }} из {{ total }}</span><button :disabled="offset + 20 >= total" @click="turn(1)">Дальше</button><RouterLink to="/dossiers">Доступные досье</RouterLink></div>
  </template>
</template>
