<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { canResearch, currentUser, demoMode, isAdmin, roleNames, signOut } from './api/client'
import UserAvatar from './components/UserAvatar.vue'

const route = useRoute()
const router = useRouter()
const leaving = ref(false)
const mobileNavOpen = ref(false)
watch(() => route.fullPath, () => { mobileNavOpen.value = false })
const logoutError = ref('')
watch(currentUser, user => {
  if (!demoMode && !user && !route.meta.public) void router.replace('/login')
  else if (user && route.meta.admin && !isAdmin.value) void router.replace('/forbidden')
  else if (user && route.meta.researcher && !canResearch.value) void router.replace('/account')
})
async function logout() {
  leaving.value = true
  logoutError.value = ''
  const target = isAdmin.value ? '/admin/login' : '/login'
  try { await signOut() } catch { logoutError.value = 'Не удалось полностью завершить сеанс. Попробуйте позже.' }
  finally { leaving.value = false; await router.replace(target) }
}
const dossierId = computed(() => typeof route.params.dossierId === 'string' ? route.params.dossierId : '')
const dossierSection = computed(() => route.path === '/dossiers' ? route.query.section : undefined)
const sections = computed(() => [
  { label: 'Главная', to: '/', icon: 'home', active: route.path === '/' },
  { label: 'Поиск', to: '/search', icon: 'search', active: route.path === '/search' },
  { label: 'Выпуски радара', to: '/runs', icon: 'list', active: route.path === '/runs' || route.path.startsWith('/runs/') },
  { label: 'Сравнение срезов', to: '/snapshots/compare', icon: 'compare', active: route.path.startsWith('/snapshots') },
  { label: 'Досье', to: '/dossiers', icon: 'file', active: /^\/dossiers(?:\/[^/]+)?$/.test(route.path) && !['market', 'review'].includes(String(dossierSection.value)) },
  { label: 'Экономическая модель', to: dossierId.value ? `/dossiers/${dossierId.value}/market` : '/dossiers?section=market', icon: 'chart', active: route.path.endsWith('/market') || dossierSection.value === 'market' },
  { label: 'Экспертная проверка', to: dossierId.value ? `/dossiers/${dossierId.value}/review` : '/dossiers?section=review', icon: 'check', active: route.path.endsWith('/review') || dossierSection.value === 'review' },
  { label: 'Руководство пользователя', to: '/guide', icon: 'book', active: route.path === '/guide' },
  { label: 'Справочники', to: '/settings/diseases', icon: 'book', active: route.path.startsWith('/settings/') },
  ...(!demoMode ? [{ label: 'Личный кабинет', to: '/account', icon: 'user', active: route.path === '/account' }] : []),
  ...(isAdmin.value ? [{ label: 'Пользователи', to: '/admin/users', icon: 'users', active: route.path === '/admin/users' }] : []),
].filter(item => item.to !== '/search' || canResearch.value))
const icons: Record<string, string> = {
  user:'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-8 8a8 8 0 0 1 16 0', users:'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 9a7 7 0 0 1 14 0m2-16a4 4 0 0 1 0 8m1 3a5 5 0 0 1 3 5',
  home:'M3 10l9-7 9 7v10H3zM9 20v-7h6v7', search:'M15.5 15.5L21 21M17.5 10.5a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z',
  list:'M5 6h14M5 12h14M5 18h14', compare:'M4 7h15m-4-4 4 4-4 4M20 17H5m4-4-4 4 4 4',
  file:'M5 3h9l5 5v13H5zM14 3v5h5M8 13h8M8 17h8', chart:'M4 4v16h16M8 16v-4m5 4V8m5 8v-6',
  check:'M6 4h12v16H6zM9 12l2 2 4-4', book:'M3 5h6l3 2 3-2h6v14h-6l-3 2-3-2H3zM12 7v14',
}
</script>

<template>
  <a class="skip-link" href="#main-content">К основному содержимому</a>
  <template v-if="!demoMode && (route.meta.public || !currentUser)">
    <p v-if="logoutError" class="notice auth-notice" role="alert">{{ logoutError }}</p>
    <RouterView v-if="route.meta.public || route.meta.errorPage === 404" :key="route.path === '/admin/login' ? 'admin' : 'auth'" />
  </template>
  <div v-else class="app-shell">
    <aside class="sidebar">
      <div class="sidebar-header">
      <RouterLink class="brand" to="/">
        <span class="brand-symbol" aria-hidden="true">◎</span>
        <span>Радар молекул<small>HippoThalamus.team</small></span>
      </RouterLink>
        <button type="button" class="mobile-nav-toggle" aria-controls="app-navigation" :aria-expanded="mobileNavOpen" @click="mobileNavOpen = !mobileNavOpen">{{ mobileNavOpen ? 'Закрыть' : 'Меню' }}</button>
      </div>
      <nav id="app-navigation" :class="{ 'is-open': mobileNavOpen }" aria-label="Разделы приложения">
        <RouterLink v-for="item in sections" :key="item.label" :to="item.to" :class="{ current: item.active }" :aria-current="item.active ? 'page' : undefined">
          <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path :d="icons[item.icon]" /></svg>
          <span>{{ item.label }}</span>
        </RouterLink>
      </nav>
    </aside>
    <div class="workspace">
      <header class="workspace-bar">
        <span>Мониторинг клинических исследований</span>
        <span v-if="demoMode" class="demo-label">Демонстрационные данные</span>
        <div v-else-if="currentUser" class="session-bar"><RouterLink class="session-profile" to="/account"><UserAvatar :username="currentUser.username" compact /> {{ currentUser.username }}</RouterLink><span class="badge">{{ roleNames[currentUser.role] }}</span><button :disabled="leaving" @click="logout">Выйти</button></div>
      </header>
      <main id="main-content">
        <p v-if="demoMode" class="notice demo-note">Демонстрационный режим. Записи условные, изменения сохраняются до перезагрузки страницы.</p>
        <nav v-if="route.path.startsWith('/settings/')" class="toolbar" aria-label="Справочники">
          <RouterLink to="/settings/diseases">Заболевания</RouterLink>
          <RouterLink to="/settings/sources">Источники и импорт</RouterLink>
        </nav>
        <RouterView :key="currentUser?.id || 'demo'" />
      </main>
    </div>
  </div>
</template>

<style scoped>
.session-profile { display:inline-flex; align-items:center; gap:.45rem; overflow-wrap:anywhere; }
</style>
