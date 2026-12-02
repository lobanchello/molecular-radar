<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { api, type Page } from '../../api/client'
import type { Schema } from './data'
const props = defineProps<{runId:string;candidateId:string}>()
const router = useRouter()
const opened = ref(false)
const cohorts = ref<Schema<'CohortRead'>[]>([])
const cohort = ref('')
const reason = ref('')
const raw = ref('{}')
const busy = ref(false)
const error = ref('')
let requestId = ''
let lastBody = ''
watch(() => [props.runId,props.candidateId], () => { opened.value = false; cohorts.value = []; cohort.value = ''; reason.value = ''; raw.value = '{}'; requestId = ''; lastBody = ''; error.value = '' })
async function toggle() {
  opened.value = !opened.value
  if (!opened.value) return
  error.value = ''
  try { cohorts.value = (await api<Page<Schema<'CohortRead'>>>('/cohorts', {query:{run_id:props.runId,kind:'russian_target',limit:100}})).items }
  catch(cause) { error.value = cause instanceof Error ? cause.message : 'Не удалось получить когорты.' }
}
async function submit() {
  busy.value = true; error.value = ''
  try {
    const data: unknown = JSON.parse(raw.value)
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('Требуется JSON-объект.')
    const fields = data as Record<string, unknown>
    if (Object.keys(fields).some(k => !['claims','scenarios','decision'].includes(k))) throw new Error('Допустимые поля: claims, scenarios, decision.')
    const payload = {...fields,candidate_id:props.candidateId,cohort_id:cohort.value || null,reason:reason.value.trim()}
    const fingerprint = JSON.stringify(payload)
    if (fingerprint !== lastBody) { requestId = crypto.randomUUID(); lastBody = fingerprint }
    const result = await api<{dossier:{id:string}}>('/runs/'+encodeURIComponent(props.runId)+'/analysis', {method:'POST',body:{...payload,request_id:requestId}})
    await router.push('/dossiers/'+result.dossier.id)
  } catch(cause) { error.value = cause instanceof Error ? cause.message : 'Ошибка импорта.' }
  finally { busy.value = false }
}
</script>
<template><section class="panel"><div class="page-head"><h2>Импорт экспертного анализа</h2><button @click="toggle">{{ opened ? 'Скрыть' : 'Открыть' }}</button></div>
  <form v-if="opened" class="auth-form" @submit.prevent="submit">
    <p class="muted">Создание досье с утверждениями, сценариями и условной рекомендацией. Используйте подтверждённые данные команды. JSON: claims, scenarios, decision (необязательные поля). Формат соответствует POST /runs/{run_id}/analysis.</p>
    <label>Российская целевая когорта<select v-model="cohort"><option value="">Не выбрана</option><option v-for="item in cohorts" :key="item.id" :value="item.id">{{ item.name }}</option></select></label>
    <label>Данные анализа (JSON)<textarea v-model="raw" rows="8" spellcheck="false" required></textarea></label>
    <label>Причина импорта<input v-model.trim="reason" required></label><p v-if="error" class="error" role="alert">{{ error }}</p><button class="primary" :disabled="busy">{{ busy ? 'Импортируем…' : 'Создать досье из анализа' }}</button>
  </form></section></template>
