<script setup lang="ts">
defineProps<{ offset: number; limit: number; total: number; pending?: boolean }>()
defineEmits<{ turn: [direction: number] }>()
</script>

<template>
  <nav v-if="total > 0" class="toolbar page-nav" aria-label="Страницы списка">
    <span class="muted">{{ offset + 1 }}–{{ Math.min(offset + limit, total) }} из {{ total }}</span>
    <button type="button" :disabled="offset === 0 || pending" @click="$emit('turn', -1)">Назад</button>
    <button type="button" :disabled="offset + limit >= total || pending" @click="$emit('turn', 1)">Далее</button>
  </nav>
</template>

<style scoped>
.page-nav {margin-top: 1rem;}
</style>
