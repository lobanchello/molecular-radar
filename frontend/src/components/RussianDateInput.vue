<script setup lang="ts">
import { ref, watch, watchEffect } from 'vue'

const value = defineModel<string>({ required: true })
const props = defineProps<{ min?: string; max?: string; withTime?: boolean }>()
const input = ref<HTMLInputElement>()

function display(iso: string) {
  const [date, time] = iso.split('T')
  return date?.split('-').reverse().join('.') + (time ? ` ${time}` : '')
}

const text = ref(display(value.value))
const parsed = ref(value.value)

watch(value, (next) => {
  if (next !== parsed.value) {
    parsed.value = next
    text.value = display(next)
  }
})

function onInput(event: Event) {
  text.value = (event.target as HTMLInputElement).value
  const pattern = props.withTime
    ? /^(\d{2})\.(\d{2})\.(\d{4}) ([01]\d|2[0-3]):([0-5]\d)$/
    : /^(\d{2})\.(\d{2})\.(\d{4})$/
  const match = pattern.exec(text.value.trim())
  parsed.value = ''
  if (match) {
    const [, day, month, year, hours, minutes] = match
    const date = `${year}-${month}-${day}`
    const instant = new Date(`${date}T00:00:00Z`)
    if (year !== '0000' && Number.isFinite(instant.valueOf()) && instant.toISOString().startsWith(date)) {
      parsed.value = props.withTime ? `${date}T${hours}:${minutes}` : date
    }
  }
  value.value = parsed.value
}

watchEffect(() => {
  if (!input.value) return
  let message = ''
  if (text.value.trim() && !parsed.value) {
    message = props.withTime ? 'Введите дату и время в формате ДД.ММ.ГГГГ ЧЧ:ММ.' : 'Введите существующую дату в формате ДД.ММ.ГГГГ.'
  } else if (parsed.value && props.min && parsed.value < props.min) {
    message = `Укажите дату не раньше ${display(props.min)}.`
  } else if (parsed.value && props.max && parsed.value > props.max) {
    message = `Укажите дату не позже ${display(props.max)}.`
  }
  input.value.setCustomValidity(message)
})
</script>

<template>
  <input
    ref="input"
    type="text"
    :value="text"
    :placeholder="withTime ? 'ДД.ММ.ГГГГ ЧЧ:ММ' : 'ДД.ММ.ГГГГ'"
    :maxlength="withTime ? 16 : 10"
    @input="onInput"
  >
</template>
