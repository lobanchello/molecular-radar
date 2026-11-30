<script setup lang="ts">
import { computed } from 'vue'
import type { FieldError } from '../../api/client'

const props = defineProps<{ issues: FieldError[]; path: string | (string | number)[] }>()
const translations: Record<string, string> = {
  REQUIRED: 'Заполните это поле.',
  INVALID: 'Проверьте значение поля.',
  INVALID_JSON: 'Исправьте формат JSON.',
  UNEXPECTED_FIELD: 'Поле не поддерживается.',
}
const issue = computed(() => {
  const path = typeof props.path === 'string' ? [props.path] : props.path
  return props.issues.find(item => {
    const field = item.field.slice(1)
    return field.length >= path.length && field.slice(-path.length).every((part, index) => part === path[index])
  })
})
</script>

<template>
  <small v-if="issue" class="error" role="alert">{{ translations[issue.code] ?? issue.message }}</small>
</template>
