<script setup lang="ts">
import RestrictionBadge from '../../components/RestrictionBadge.vue'
import { safeUrl, type Evidence } from '../../api/monitoring'

defineProps<{ entries: Evidence[]; inspectable?: boolean }>()
defineEmits<{ inspect: [id: string] }>()
</script>

<template>
  <span v-if="!entries.length" class="muted">Нет подтверждений</span>
  <ul v-else class="monitor-evidence">
    <li v-for="entry in entries" :key="entry.id">
      <button v-if="inspectable" type="button" @click="$emit('inspect', entry.id)">{{ entry.title || entry.external_id }}</button>
      <a v-else-if="safeUrl(entry.url)" :href="safeUrl(entry.url)" target="_blank" rel="noopener noreferrer">{{ entry.title || entry.external_id }}</a>
      <span v-else>{{ entry.title || entry.external_id }}</span>
      <RestrictionBadge :value="entry" compact />
    </li>
  </ul>
</template>

<style scoped>
.monitor-evidence { display:grid; gap:.2rem; margin:0; padding-left:1.15rem; }
</style>
