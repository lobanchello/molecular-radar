import { createRouter, createWebHistory } from 'vue-router'

export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  scrollBehavior: (_to, _from, saved) => saved ?? { top: 0 },
  routes: [
    { path: '/', component: () => import('./views/monitoring/HomeView.vue') },
    { path: '/search', component: () => import('./views/monitoring/SearchView.vue') },
    { path: '/runs', redirect: '/' },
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
    { path: '/:pathMatch(.*)*', component: () => import('./views/NotFoundView.vue') },
  ],
})
