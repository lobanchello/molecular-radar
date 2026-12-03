<script setup lang="ts">
import { computed } from 'vue'
import { avatarUrl } from '../api/avatar'

const props = defineProps<{ username: string; compact?: boolean }>()
const initials = computed(() => Array.from(props.username.trim()).slice(0, 2).join('').toLocaleUpperCase() || '?')
</script>

<template>
  <span class="user-avatar" :class="{ compact }" aria-hidden="true">
    <img v-if="avatarUrl" :src="avatarUrl" alt="">
    <template v-else>{{ initials }}</template>
  </span>
</template>

<style scoped>
.user-avatar { display:grid; place-items:center; flex:none; width:64px; height:64px; overflow:hidden; border-radius:12px; background:var(--soft-accent); color:var(--accent-dark); font-size:1.35rem; font-weight:650; }
.user-avatar.compact { width:28px; height:28px; border-radius:8px; font-size:.75rem; }
.user-avatar img { display:block; width:100%; height:100%; object-fit:cover; }
</style>
