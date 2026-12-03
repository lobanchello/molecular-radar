<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, type Page } from '../../api/client'
import { displayDate, displayTimestamp, ready, runPath, runStatuses, listAll, type DiseaseOption, type RunSummary } from '../../api/monitoring'
const rows = ref<RunSummary[]>([])
const names = ref<Record<string,string>>({})
const offset = ref(0)
const total = ref(0)
const busy = ref(false)
const archived = ref(false)
const error = ref('')
async function load() {
  busy.value = true; error.value = ''
  try {
    const data = await api<Page<RunSummary>>('/runs', { query: { offset: offset.value, limit: 20, archived: archived.value } })
    rows.value = data.items; total.value = data.total
  } catch (e) { error.value = e instanceof Error ? e.message : 'Не удалось загрузить выпуски.' }
  finally { busy.value = false }
}
onMounted(() => {
  void load()
  void listAll<DiseaseOption>('/diseases').then(v => { names.value = Object.fromEntries(v.map(d => [d.id,d.name])) }).catch(() => {})
})
function turn(n:number) { offset.value = Math.max(0,offset.value+n*20); void load() }
</script>
<template>
  <header class="page-head"><div><h1>Выпуски радара</h1><p class="muted">Выберите исследование и дату среза.</p></div></header>
  <section class="panel">
    <div class="toolbar"><button :class="{primary:!archived}" @click="archived=false;offset=0;load()">Активные и завершённые</button><button :class="{primary:archived}" @click="archived=true;offset=0;load()">Архив</button></div>
    <p v-if="busy" role="status">Загружаем выпуски…</p>
    <p v-else-if="error" role="alert">{{ error }} <button @click="load">Повторить</button></p>
    <p v-else-if="!rows.length">Доступных запусков пока нет.</p>
    <div v-else class="table-wrap"><table>
      <thead><tr><th>Выпуск</th><th>Заболевание</th><th>Период</th><th>Срез</th><th>Создан</th><th>Статус</th><th>Действия</th></tr></thead>
      <tbody><tr v-for="r in rows" :key="r.id">
        <td><RouterLink :to="runPath(r.id)">#{{ r.id.slice(0,8) }}</RouterLink></td><td>{{ names[r.disease_id] || 'Исследование' }}</td><td>{{ displayDate(r.period_start) }} — {{ displayDate(r.period_end) }}</td>
        <td>{{ displayDate(r.as_of) }}</td><td>{{ displayTimestamp(r.created_at) }}</td><td>{{ runStatuses[r.status] }}</td>
        <td><div class="toolbar"><RouterLink :to="runPath(r.id)">Состояние</RouterLink><RouterLink v-if="ready(r.status)" :to="runPath(r.id, '/results')">Открыть выпуск</RouterLink><RouterLink v-if="ready(r.status)" :to="{path:'/dossiers',query:{run_id:r.id}}">Досье</RouterLink></div></td>
      </tr></tbody>
    </table></div>
    <div class="toolbar"><button :disabled="busy || !offset" @click="turn(-1)">Назад</button><span>{{ total }} запусков</span><button :disabled="busy || offset + 20 >= total" @click="turn(1)">Далее</button></div>
  </section>
</template>
