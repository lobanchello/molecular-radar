import { createRouter, createWebHistory } from 'vue-router'
import { canResearch, currentUser, demoMode, isAdmin, restoreSession, setResourceNotFoundHandler } from './api/client'

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  scrollBehavior: (to, _from, saved) => saved ?? (to.hash ? { el: to.hash, top: 12 } : { top: 0 }),
  routes: [
    { path: '/login', component: () => import('./views/account/AuthView.vue'), meta: { public: true } },
    { path: '/register', component: () => import('./views/account/AuthView.vue'), meta: { public: true } },
    { path: '/admin/login', component: () => import('./views/account/AuthView.vue'), meta: { public: true } },
    { path: '/guide', component: () => import('./views/GuideView.vue') },
    { path: '/account', component: () => import('./views/account/AccountView.vue') },
    { path: '/admin/users', component: () => import('./views/account/UsersView.vue'), meta: { admin: true } },
    { path: '/', component: () => import('./views/monitoring/HomeView.vue') },
    { path: '/search', meta: { researcher: true }, component: () => import('./views/monitoring/SearchView.vue') },
    { path: '/runs', component: () => import('./views/monitoring/RunsView.vue') },
    { path: '/runs/:runId', component: () => import('./views/monitoring/RunView.vue') },
    { path: '/runs/:runId/results', component: () => import('./views/monitoring/ResultsView.vue') },
    { path: '/runs/:runId/candidates/:candidateId', component: () => import('./views/monitoring/CandidateView.vue') },
    { path: '/snapshots/compare', component: () => import('./views/monitoring/CompareView.vue') },
    { path: '/dossiers', component: () => import('./views/analysis/DossiersView.vue') },
    { path: '/dossiers/:dossierId', component: () => import('./views/analysis/DossierView.vue') },
    { path: '/dossiers/:dossierId/market', component: () => import('./views/analysis/MarketView.vue') },
    { path: '/dossiers/:dossierId/review', component: () => import('./views/analysis/ReviewView.vue') },
    { path: '/settings/diseases', component: () => import('./views/analysis/DiseasesView.vue') },
    { path: '/settings/sources', component: () => import('./views/analysis/SourcesView.vue') },
    { path: '/forbidden', component: () => import('./views/NotFoundView.vue'), meta: { errorPage: 403 } },
    { path: '/not-found', name: 'not-found', component: () => import('./views/NotFoundView.vue'), meta: { errorPage: 404 } },
    { path: '/:pathMatch(.*)*', meta: { errorPage: 404 }, component: () => import('./views/NotFoundView.vue') },
  ],
})

router.beforeEach(async to => {
  await restoreSession()
  if (demoMode) {
    if (to.meta.public || to.meta.admin || to.path === '/account') return '/'
    return true
  }
  if (to.meta.errorPage === 404) return true
  if (to.meta.public) return currentUser.value ? '/account' : true
  if (!currentUser.value) return to.meta.admin ? '/admin/login' : '/login'
  if (to.meta.admin && !isAdmin.value) return { name: 'not-found' }
  if (to.meta.researcher && !canResearch.value) return '/forbidden'
  return true
})

setResourceNotFoundHandler((path, query) => {
  const { params, path: currentPath } = router.currentRoute.value
  const { runId, candidateId, dossierId } = params
  const deniedRun = typeof runId === 'string' && path === '/runs/' + encodeURIComponent(runId)
  const deniedCandidate = typeof candidateId === 'string' && query?.run_id === runId
    && path === '/candidates/' + encodeURIComponent(candidateId)
  const deniedDossier = typeof dossierId === 'string' && path === '/dossiers/' + encodeURIComponent(dossierId)
  if (deniedRun || deniedCandidate || deniedDossier || (path === '/users' && currentPath === '/admin/users')) {
    void router.replace({ name: 'not-found' })
  }
})
