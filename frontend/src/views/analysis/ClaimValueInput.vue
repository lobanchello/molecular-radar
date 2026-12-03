<script setup lang="ts">
import { computed } from 'vue'
import RussianDateInput from '../../components/RussianDateInput.vue'
import { initialValue, type ClaimValue, type ValueType } from './claimFields'

const props = defineProps<{ modelValue: ClaimValue; type: ValueType; label: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: ClaimValue] }>()
const items = computed(() => Array.isArray(props.modelValue) ? props.modelValue : [])
const attributes = computed(() => props.modelValue && typeof props.modelValue === 'object' && !Array.isArray(props.modelValue)
  ? props.modelValue : {})
function setNumber(input: HTMLInputElement) {
  const raw = input.value.trim().replace(',', '.')
  if (!raw) {
    input.setCustomValidity('')
    emit('update:modelValue', null)
    return
  }
  const value = Number(raw)
  const integer = props.type.kind === 'integer'
  const valid = /^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$/.test(raw) && Number.isFinite(value)
    && (!integer || Number.isSafeInteger(value))
    && raw.replace(/^[+-]?0*/, '').replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '').length <= 16
  input.setCustomValidity(valid ? '' : integer ? 'Укажите целое число.' : 'Укажите число с точкой или запятой, до 15 значащих цифр.')
  if (valid) emit('update:modelValue', value)
}
function updateItem(index: number, value: ClaimValue) {
  emit('update:modelValue', items.value.map((item, position) => position === index ? value : item))
}
</script>

<template>
  <fieldset v-if="type.kind === 'object'" class="value-editor">
    <legend>{{ label }}</legend>
    <ClaimValueInput v-for="(field, name) in type.fields" :key="name" :label="field.label" :type="field.type"
      :model-value="attributes[name] ?? null" @update:model-value="emit('update:modelValue', { ...attributes, [name]: $event })" />
  </fieldset>
  <fieldset v-else-if="type.kind === 'list'" class="value-editor">
    <legend>{{ label }}</legend>
    <div v-for="(item, index) in items" :key="index" class="value-row">
      <ClaimValueInput :label="`Запись ${index + 1}`" :type="type.item" :model-value="item" @update:model-value="updateItem(index, $event)" />
      <button type="button" @click="emit('update:modelValue', items.filter((_, position) => position !== index))">Удалить запись {{ index + 1 }}</button>
    </div>
    <button type="button" @click="emit('update:modelValue', [...items, initialValue(type.item)])">Добавить запись</button>
  </fieldset>
  <label v-else>{{ label }}<template v-if="'unit' in type && type.unit">, {{ type.unit }}</template>
    <select v-if="type.kind === 'boolean'" :value="modelValue === null ? '' : String(modelValue)"
      @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value === '' ? null : ($event.target as HTMLSelectElement).value === 'true')">
      <option value="">Не выбрано</option><option value="true">Да</option><option value="false">Нет</option>
    </select>
    <select v-else-if="type.kind === 'enum'" :value="modelValue ?? ''"
      @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value || null)">
      <option value="">Не выбрано</option><option v-for="(text, key) in type.options" :key="key" :value="key">{{ text }}</option>
    </select>
    <RussianDateInput v-else-if="type.kind === 'date'" :model-value="typeof modelValue === 'string' ? modelValue : ''"
      @update:model-value="emit('update:modelValue', $event || null)" />
    <input v-else-if="type.kind === 'integer' || type.kind === 'decimal'" :value="modelValue ?? ''"
      :inputmode="type.kind === 'integer' ? 'numeric' : 'decimal'" @change="setNumber($event.target as HTMLInputElement)">
    <textarea v-else-if="type.kind === 'long'" :value="typeof modelValue === 'string' ? modelValue : ''" rows="3"
      @input="emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)" />
    <input v-else :value="modelValue ?? ''" @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)">
  </label>
</template>

<style scoped>
.value-editor { min-width: 0; display: grid; gap: .55rem; }
.value-row { display: grid; gap: .35rem; }
.value-editor button { justify-self: start; }
</style>
