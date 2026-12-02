<script setup lang="ts">
import { ref, watch } from 'vue'
import { api } from '../../api/client'
import { displayTimestamp } from '../../api/monitoring'
interface Permission { run_id: string; user_id: string; username: string; granted_at: string }
const props = defineProps<{ runId: string }>()
const rows = ref<Permission[]>([])
const username = ref('')
const busy = ref(false)
const error = ref('')
const opened = ref(false)
const base = () => '/runs/' + encodeURIComponent(props.runId) + '/permissions'
async function load() { busy.value = true; error.value = ''; try { rows.value = await api<Permission[]>(base()) } catch (cause) { rows.value = []; error.value = cause instanceof Error ? cause.message : 'Ошибка доступа.' } finally { busy.value = false } }
async function grant() { busy.value = true; error.value = ''; try { await api<Permission>(base(), { method: 'POST', body: {username: username.value.trim()} }); username.value = ''; await load() } catch (cause) { error.value = cause instanceof Error ? cause.message : 'Ошибка предоставления доступа.' } finally { busy.value = false } }
async function revoke(row: Permission) { if (!window.confirm('Отозвать доступ у ' + row.username + '?')) return; busy.value = true; error.value = ''; try { await api<void>(base() + '/' + encodeURIComponent(row.user_id), {method:'DELETE'}); await load() } catch (cause) { error.value = cause instanceof Error ? cause.message : 'Ошибка отзыва доступа.' } finally { busy.value = false } }
watch(() => props.runId, () => { opened.value = false; rows.value = []; error.value = '' })
function toggle() { opened.value = !opened.value; if (opened.value) void load() }
</script>
<template>
  <section class="panel">
    <div class="page-head"><h2>Доступ к исследованию</h2><button type="button" :aria-expanded="opened" @click="toggle">{{ opened ? 'Скрыть' : 'Управлять доступом' }}</button></div>
    <template v-if="opened">
      <p class="muted">Предоставляется доступ только к чтению этого исследования и связанных материалов, не к вашему личному кабинету.</p>
      <form class="fields" @submit.prevent="grant"><label>Имя пользователя<input v-model.trim="username" required minlength="3" maxlength="64"></label><button class="primary" :disabled="busy">Предоставить доступ</button></form>
      <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="!rows.length && !busy" class="muted">Доступ никому не предоставлен.</p>
      <div v-if="rows.length" class="table-wrap"><table><thead><tr><th>Пользователь</th><th>Предоставлен</th><th></th></tr></thead><tbody><tr v-for="row in rows" :key="row.user_id"><td>{{ row.username }}</td><td>{{ displayTimestamp(row.granted_at) }}</td><td><button :disabled="busy" @click="revoke(row)">Отозвать</button></td></tr></tbody></table></div>
    </template>
  </section>
</template>
