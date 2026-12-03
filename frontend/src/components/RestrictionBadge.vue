<script setup lang="ts">
import { computed } from 'vue'
import { restrictionOf } from '../api/extensions'
import { restrictionLabels } from '../api/labels'
import { displayDate, safeUrl } from '../api/monitoring'

// `value` is a restriction object or any API record with an optional `ru_restriction` field.
const props = defineProps<{ value?: unknown; compact?: boolean }>()
const restriction = computed(() => restrictionOf(props.value))
const label = computed(() => restriction.value ? restrictionLabels[restriction.value.code] : '')
const checked = computed(() => restriction.value?.checked_on ? displayDate(restriction.value.checked_on) : '')
const hint = computed(() => [
  restriction.value?.basis ? 'Основание: ' + restriction.value.basis : 'Основание не указано',
  checked.value ? 'Проверено ' + checked.value : '',
].filter(Boolean).join('. '))
</script>

<template>
  <details v-if="restriction" class="restriction" :class="{ compact }">
    <summary class="badge" :class="restriction.code === 'blocked_in_ru' ? 'failed' : 'warning'" :title="hint"><span aria-hidden="true">⚠ </span>{{ label }}</summary>
    <div class="restriction-note">
      <p>{{ restriction.basis ? 'Основание: ' + restriction.basis : 'Основание не указано.' }}</p>
      <p v-if="checked">Дата проверки: {{ checked }}</p>
      <a v-if="safeUrl(restriction.basis_url)" :href="safeUrl(restriction.basis_url)" target="_blank" rel="noopener noreferrer">Документ-основание ↗</a>
      <p class="muted">Ссылка на ресурс сохранена, пометка носит справочный характер.</p>
    </div>
  </details>
</template>

<style scoped>
.restriction { display:inline-block; max-width:100%; margin:.2rem 0 0; vertical-align:top; }
.restriction.compact { display:block; }
.restriction summary { list-style:none; border:1px solid currentColor; font-weight:600; }
.restriction summary::-webkit-details-marker { display:none; }
.restriction-note { max-width:19rem; margin-top:.3rem; padding:.5rem .65rem; border:1px solid var(--line); border-radius:6px; background:var(--surface); color:var(--ink); font-size:.82rem; font-weight:400; overflow-wrap:anywhere; }
.restriction-note p { margin:0 0 .25rem; line-height:1.45; white-space:normal; }
.restriction-note p:last-child { margin-bottom:0; }
</style>
