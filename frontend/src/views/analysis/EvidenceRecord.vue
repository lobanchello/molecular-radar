<script setup lang="ts">
import { ref, watch } from 'vue'
import { api } from '../../api/client'
import RestrictionBadge from '../../components/RestrictionBadge.vue'
import { dateLabel, message, safeLink, type Schema } from './data'

const props = defineProps<{ id: string }>()
const record = ref<Schema<'SourceRecordDetail'>>()
const pending = ref(false)
const error = ref('')
const expanded = ref(false)

watch(() => props.id, () => { record.value = undefined; expanded.value = false; error.value = '' })
async function toggle() {
  expanded.value = !expanded.value
  if (!expanded.value || record.value) return
  const id = props.id
  pending.value = true
  error.value = ''
  try {
    const result = await api<Schema<'SourceRecordDetail'>>(`/source-records/${id}`)
    if (props.id === id) record.value = result
  } catch (cause) {
    if (props.id === id) error.value = message(cause)
  } finally { pending.value = false }
}
</script>

<template>
  <div class="evidence">
    <button type="button" :aria-expanded="expanded" :title="id" @click="toggle">
      {{ expanded ? 'Скрыть источник' : 'Посмотреть источник' }}
    </button>
    <div v-if="expanded" class="evidence__content">
      <p v-if="pending" role="status">Загружаем запись…</p>
      <p v-else-if="error" class="error" role="alert">{{ error }}</p>
      <template v-else-if="record">
        <strong>{{ record.title || record.publisher || 'Первичный документ' }}</strong>
        <p class="muted">{{ record.publisher || 'Источник' }} · Публикация {{ dateLabel(record.published_at) }}</p>
        <a v-if="safeLink(record.url)" :href="safeLink(record.url)" target="_blank" rel="noopener noreferrer">Открыть оригинал ↗</a>
        <RestrictionBadge :value="record" compact />
        <details v-if="record.content"><summary>Текст записи</summary><p>{{ record.content }}</p></details>
      </template>
    </div>
  </div>
</template>

<style scoped>
.evidence__content {padding:.7rem 0;overflow-wrap:anywhere;}
.evidence__content p {white-space:pre-wrap;margin:.45rem 0;}
.evidence__content details {margin-top:.65rem;}
</style>
