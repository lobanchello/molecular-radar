<script setup lang="ts">
import { useRoute } from 'vue-router'
const route = useRoute()
</script>
<template>
  <section class="panel">
    <h1>{{ route.meta.errorPage === 403 ? '403 — Недостаточно прав' : '404 — Страница не найдена' }}</h1>
    <p>{{ route.meta.errorPage === 403 ? 'У вашей учётной записи нет доступа к этому разделу.' : 'Проверьте адрес страницы.' }}</p>
    <RouterLink to="/">На главную</RouterLink>
  </section>
</template>
