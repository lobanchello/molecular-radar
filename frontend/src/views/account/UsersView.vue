<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, currentUser, roleNames, type UserProfile, type Role, type Page } from '../../api/client'
import { displayTimestamp } from '../../api/monitoring'
const users = ref<UserProfile[]>([])
const q = ref('')
const role = ref<Role | ''>('')
const active = ref('')
const total = ref(0)
const offset = ref(0)
const pending = ref(false)
const saving = ref('')
const error = ref('')
const notice = ref('')
async function load(reset = false) {
  if (reset) offset.value = 0
  pending.value = true; error.value = ''
  try {
    const page = await api<Page<UserProfile>>('/users', { query: { q: q.value.trim(), role: role.value, is_active: active.value === '' ? undefined : active.value === 'true', limit: 20, offset: offset.value } })
    users.value = page.items; total.value = page.total
  } catch (cause) { users.value = []; error.value = cause instanceof Error ? cause.message : 'Ошибка загрузки.' }
  finally { pending.value = false }
}
async function change(user: UserProfile, body: { role?: Role; is_active?: boolean }) {
  if (saving.value || user.id === currentUser.value?.id) return
  if (!window.confirm('Изменить права или состояние аккаунта ' + user.username + '?')) { await load(); return }
  saving.value = user.id; notice.value = ''; error.value = ''
  try {
    await api<UserProfile>('/users/' + encodeURIComponent(user.id), { method: 'PATCH', body })
    notice.value = 'Изменения сохранены.'
    await load()
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'Ошибка сохранения.'; users.value = [...users.value] }
  finally { saving.value = '' }
}
function changeRole(user: UserProfile, event: Event) { const el = event.target as HTMLSelectElement; const value = el.value as Role; el.value = user.role; if (value !== user.role) void change(user, { role: value }) }
function turn(delta: number) { offset.value = Math.max(0, offset.value + delta * 20); void load() }
onMounted(() => void load())
</script>
<template>
  <header class="page-head"><div><h1>Управление пользователями</h1><p class="muted">Роли и активность учётных записей. Доступ к чужим личным кабинетам не предоставляется.</p></div></header>
  <section class="panel">
    <form class="fields" @submit.prevent="load(true)"><label>Имя<input v-model="q"></label><label>Роль<select v-model="role"><option value="">Все</option><option v-for="(label,key) in roleNames" :key="key" :value="key">{{ label }}</option></select></label><label>Активность<select v-model="active"><option value="">Все</option><option value="true">Активные</option><option value="false">Отключённые</option></select></label><button :disabled="pending">Найти</button></form>
    <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="notice" class="notice" role="status">{{ notice }}</p><p v-if="pending" class="muted">Загрузка…</p>
    <div v-else class="table-wrap"><table><thead><tr><th>Пользователь</th><th>Роль</th><th>Статус</th><th>Создан</th><th>Действие</th></tr></thead><tbody><tr v-for="user in users" :key="user.id"><td>{{ user.username }} <small v-if="user.id === currentUser?.id">(вы)</small></td><td><select :value="user.role" :disabled="!!saving || user.id === currentUser?.id" @change="changeRole(user, $event)"><option v-for="(label,key) in roleNames" :key="key" :value="key">{{ label }}</option></select></td><td>{{ user.is_active ? 'Активен' : 'Отключён' }}</td><td>{{ displayTimestamp(user.created_at) }}</td><td><button :disabled="!!saving || user.id === currentUser?.id" @click="change(user, {is_active: !user.is_active})">{{ user.is_active ? 'Отключить' : 'Активировать' }}</button></td></tr></tbody></table><p v-if="!users.length" class="muted">Пользователи не найдены.</p></div>
    <div class="toolbar"><button :disabled="pending || !offset" @click="turn(-1)">Назад</button><span class="muted">{{ total }} записей</span><button :disabled="pending || offset + 20 >= total" @click="turn(1)">Дальше</button></div>
  </section>
</template>
