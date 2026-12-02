<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { register, signIn, type Role } from '../../api/client'
const route = useRoute()
const router = useRouter()
const registering = computed(() => route.path === '/register')
const admin = computed(() => route.path === '/admin/login')
const username = ref('')
const password = ref('')
const repeat = ref('')
const role = ref<Exclude<Role, 'admin'>>('researcher')
const busy = ref(false)
const error = ref('')
const notice = ref('')
const usernameHint = 'От 3 до 64 символов: латинские буквы, цифры, точка, дефис или подчёркивание.'
const usernamePattern = /^[A-Za-z0-9_.-]{3,64}$/
watch(() => route.path, () => { password.value = ''; repeat.value = ''; error.value = '' })
async function submit() {
  if (busy.value) return
  error.value = ''
  notice.value = ''
  if (!usernamePattern.test(username.value)) {
    error.value = 'Имя пользователя: ' + usernameHint
    return
  }
  busy.value = true
  try {
    if (registering.value) {
      if (password.value !== repeat.value) throw new Error('Пароли не совпадают.')
      await register(username.value, password.value, role.value)
      notice.value = 'Аккаунт создан. Войдите с указанным паролем.'
      await router.replace('/login')
    } else {
      await signIn(username.value, password.value, admin.value)
      await router.replace('/account')
    }
  } catch (cause) { error.value = cause instanceof Error ? cause.message : 'Не удалось выполнить запрос.' }
  finally { password.value = ''; repeat.value = ''; busy.value = false }
}
</script>
<template>
  <div class="auth-layout">
    <div class="auth-brand"><span class="brand-symbol">◎</span><strong>Радар молекул</strong><small>HippoThalamus.team · Клинический мониторинг</small></div>
    <section class="panel auth-panel">
      <p class="auth-kicker">{{ admin ? 'Управление системой' : 'Рабочее пространство' }}</p>
      <h1>{{ registering ? 'Регистрация' : admin ? 'Вход администратора' : 'Вход в систему' }}</h1>
      <p class="muted">{{ admin ? 'Только для существующих администраторов.' : registering ? 'Создайте собственный аккаунт для работы с радаром.' : 'Ваши исследования и доступные вам выпуски.' }}</p>
      <form class="auth-form" @submit.prevent="submit">
        <label>Имя пользователя<input v-model="username" autocomplete="username" required minlength="3" maxlength="64" pattern="[A-Za-z0-9_.\-]+" aria-describedby="username-hint" :disabled="busy">
          <small id="username-hint" class="muted">{{ usernameHint }}</small>
        </label>
        <label>Пароль<input v-model="password" type="password" :autocomplete="registering ? 'new-password' : 'current-password'" required :minlength="registering ? 12 : undefined" maxlength="128" :disabled="busy"></label>
        <template v-if="registering">
          <small class="muted">Пароль от 12 символов.</small>
          <label>Повторите пароль<input v-model="repeat" type="password" autocomplete="new-password" required :disabled="busy"></label>
          <label>Роль<select v-model="role" :disabled="busy"><option value="researcher">Исследователь</option><option value="viewer">Наблюдатель</option></select></label>
          <p class="muted">Исследователь создаёт свои исследования; наблюдатель читает предоставленные ему выпуски.</p>
        </template>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <p v-if="notice" class="notice" role="status">{{ notice }}</p>
        <button class="primary" :disabled="busy">{{ busy ? 'Выполняем…' : registering ? 'Создать аккаунт' : 'Войти' }}</button>
      </form>
      <nav class="auth-links">
        <RouterLink v-if="route.path !== '/login'" to="/login">Обычный вход</RouterLink>
        <RouterLink v-if="!registering && !admin" to="/register">Регистрация</RouterLink>
        <RouterLink v-if="!admin && !registering" to="/admin/login">Вход администратора</RouterLink>
      </nav>
    </section>
  </div>
</template>
