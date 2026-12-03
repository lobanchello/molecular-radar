<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { avatarUrl, resetAvatar, updateAvatar } from '../../api/avatar'
import UserAvatar from '../../components/UserAvatar.vue'
import { api, currentUser, roleNames, canResearch, refreshProfile, type Page } from '../../api/client'
import { displayDate, displayTimestamp, runStatuses, type RunSummary } from '../../api/monitoring'
const items = ref<RunSummary[]>([])
const total = ref(0)
const offset = ref(0)
const loading = ref(false)
const error = ref('')
const avatarDialog = ref<HTMLDialogElement>()
const avatarInput = ref<HTMLInputElement>()
const avatarBusy = ref(false)
const avatarError = ref('')
const avatarStatus = ref('')
const avatarResetError = ref('')
const pasteInput = ref<HTMLInputElement>()
const supportedAvatarTypes = ['image/png', 'image/jpeg']
const noClipboardImage = 'Скопируйте изображение PNG или JPEG, затем попробуйте снова.'

function openAvatarDialog() {
  avatarError.value = avatarResetError.value = avatarStatus.value = ''
  avatarDialog.value?.showModal()
}

function onAvatarDialogCancel(event: Event) {
  if (avatarBusy.value) event.preventDefault()
}

function changeAvatar(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) void saveAvatar(async () => file)
}

function pasteAvatar(event: ClipboardEvent) {
  const file = Array.from(event.clipboardData?.files ?? [])
    .find(item => supportedAvatarTypes.includes(item.type))
  void saveAvatar(async () => {
    if (!file) throw new Error(noClipboardImage)
    return file
  })
}

function readAvatarFromClipboard() {
  void saveAvatar(async () => {
    let items: ClipboardItem[]
    try {
      items = await navigator.clipboard.read()
    } catch {
      pasteInput.value?.focus()
      throw new Error('Вставьте изображение в поле ниже с помощью Ctrl+V или ⌘V.')
    }
    for (const item of items) {
      const type = supportedAvatarTypes.find(format => item.types.includes(format))
      if (type) {
        const image = await item.getType(type)
        return new File([image], 'avatar', { type })
      }
    }
    throw new Error(noClipboardImage)
  })
}

async function saveAvatar(getFile: () => Promise<File>) {
  const owner = currentUser.value?.id
  if (!owner || avatarBusy.value) return
  avatarBusy.value = true
  avatarError.value = avatarStatus.value = ''
  try {
    const file = await getFile()
    if (owner !== currentUser.value?.id) return
    await updateAvatar(file)
    avatarDialog.value?.close()
    avatarStatus.value = 'Аватар обновлён.'
  } catch (cause) {
    avatarError.value = cause instanceof Error ? cause.message : 'Не удалось обновить аватар.'
  } finally {
    avatarBusy.value = false
  }
}
function clearAvatar() {
  avatarResetError.value = avatarStatus.value = ''
  try {
    resetAvatar()
    avatarStatus.value = 'Аватар сброшен.'
  } catch (cause) {
    avatarResetError.value = cause instanceof Error ? cause.message : 'Не удалось сбросить аватар.'
  }
}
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
    <UserAvatar :username="currentUser.username" />
    <div><h2>{{ currentUser.username }}</h2><span class="badge">{{ roleNames[currentUser.role] }}</span><p class="muted">Аккаунт создан: {{ displayTimestamp(currentUser.created_at) }}</p></div>
    <div><p><strong>Аккаунт активен</strong></p></div>
    <div class="avatar-settings">
      <div class="toolbar">
        <button type="button" aria-haspopup="dialog" @click="openAvatarDialog">Сменить аватар</button>
        <button v-if="avatarUrl" type="button" @click="clearAvatar">Сбросить аватар</button>
      </div>
      <p v-if="avatarResetError" class="error" role="alert">{{ avatarResetError }}</p>
      <p v-if="avatarStatus" class="muted" role="status">{{ avatarStatus }}</p>
    </div>
    <dialog ref="avatarDialog" class="avatar-dialog" aria-labelledby="avatar-dialog-title"
      aria-describedby="avatar-dialog-hint" @cancel="onAvatarDialogCancel" @paste.prevent="pasteAvatar">
      <h2 id="avatar-dialog-title">Сменить аватар</h2>
      <p id="avatar-dialog-hint" class="muted">PNG или JPEG до 3 МБ. Изображение сохранится в этом браузере.</p>
      <div class="toolbar">
        <button type="button" class="primary" :disabled="avatarBusy" @click="readAvatarFromClipboard">Вставить из буфера</button>
        <button type="button" :disabled="avatarBusy" @click="avatarInput?.click()">Выбрать файл</button>
        <input ref="avatarInput" type="file" accept="image/png,image/jpeg" hidden @change="changeAvatar">
      </div>
      <input ref="pasteInput" class="avatar-paste" aria-label="Поле вставки аватара"
        placeholder="Вставьте изображение: Ctrl+V или ⌘V" @beforeinput.prevent>
      <p v-if="avatarBusy" class="muted" role="status">Обрабатываем изображение…</p>
      <p v-if="avatarError" class="error" role="alert">{{ avatarError }}</p>
      <form method="dialog" class="avatar-dialog-actions">
        <button :disabled="avatarBusy">Отмена</button>
      </form>
    </dialog>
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

<style scoped>
.avatar-settings { margin-inline-start:auto; }
.avatar-settings .toolbar { margin-bottom:0; }
.avatar-dialog { box-sizing:border-box; width:min(30rem, calc(100% - 24px)); padding:1.25rem; border:1px solid var(--line); border-radius:.75rem; color:inherit; }
.avatar-dialog::backdrop { background:rgb(60 24 40 / 50%); }
.avatar-dialog h2 { margin-top:0; }
.avatar-dialog-actions { display:flex; justify-content:flex-end; margin-top:1rem; }
.avatar-paste { width:100%; max-width:24rem; margin-top:.45rem; }
@media (max-width:650px) { .avatar-settings { margin-inline-start:0; width:100%; } }
</style>
