<script setup lang="ts">
import { displayValue } from './data'
import { claimField } from './claimFields'
import { computed } from 'vue'
import { claimStatuses } from '../../api/labels'

const props = defineProps<{ value: unknown; field?: string }>()
const fieldType = computed(() => props.field ? claimField(props.field)?.type : undefined)
const display = computed(() => {
  if (typeof props.value === 'string' && fieldType.value?.kind === 'enum'
    && Object.hasOwn(fieldType.value.options, props.value)) return fieldType.value.options[props.value]
  return typeof props.value === 'string' && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(props.value)
    ? 'Связанная запись' : displayValue(props.value)
})
function propertyLabel(key: string) {
  const descriptor = fieldType.value
  return descriptor?.kind === 'object' && Object.hasOwn(descriptor.fields, key) ? descriptor.fields[key].label : undefined
}
const hiddenKeys = new Set(['id', 'dossier_id', 'source_record_id', 'run_id', 'extraction_meta'])
function fieldLabel(value: unknown) {
  return typeof value === 'string' ? claimField(value)?.label ?? 'Поле прежней версии' : 'Поле досье'
}
const labels: Record<string,string> = {name:'Название',design:'Дизайн исследования',cohort:'Когорта и показание',endpoints:'Конечные точки',control:'Контрольная группа',safety:'Безопасность',limitations:'Ограничения сопоставимости',min:'Нижняя граница',max:'Верхняя граница',context:'Контекст',status:'Статус',kind:'Тип',criteria:'Критерии',age_min:'Минимальный возраст',age_max:'Максимальный возраст',description:'Описание',items:'Записи',number:'Номер',holder:'Правообладатель',territory:'Территория',expires_on:'Срок действия',source_record_id:'Запись источника',published_at:'Дата публикации',checked_at:'Дата проверки',price:'Цена',currency:'Валюта',unit:'Единица измерения',value:'Значение',summary:'Резюме',registration:'Регистрация',access:'Доступность',regimen:'Схема лечения'}
</script>

<template>
  <dl v-if="value && typeof value === 'object' && !Array.isArray(value)" class="value-list">
    <template v-for="(entry, key) in value as Record<string, unknown>" :key="key">
      <template v-if="!hiddenKeys.has(key)">
      <dt>{{ propertyLabel(key) || labels[key] || (key === 'field_path' ? 'Поле досье' : 'Дополнительное свойство') }}</dt>
      <dd v-if="key === 'field_path'">{{ fieldLabel(entry) }}</dd>
      <dd v-else-if="key === 'status' && typeof entry === 'string' && Object.hasOwn(claimStatuses, entry)">{{ claimStatuses[entry as keyof typeof claimStatuses] }}</dd>
      <dd v-else><ValuePreview :value="entry" :field="key === 'value' && typeof (value as Record<string, unknown>).field_path === 'string' ? (value as Record<string, string>).field_path : undefined" /></dd>
      </template>
    </template>
  </dl>
  <ul v-else-if="Array.isArray(value) && value.length" class="value-items">
    <li v-for="(item, index) in value" :key="index"><ValuePreview :value="item" /></li>
  </ul>
  <span v-else :class="{ muted: value == null || Array.isArray(value) }">
    {{ Array.isArray(value) ? 'Нет данных' : display }}
  </span>
</template>

<style scoped>
.value-list {display:grid;grid-template-columns:minmax(0, 30%) minmax(0, 1fr);gap:.5rem .8rem;margin:0;}
.value-list dt {color:var(--muted);font-size:.86rem;}
 .value-list dd {margin:0;min-width:0;overflow-wrap:anywhere;} .value-list dt {min-width:0;overflow-wrap:anywhere;} .value-items li {min-width:0;overflow-wrap:anywhere;}
.value-items {margin:0;padding-left:1.2rem;display:grid;gap:.4rem;}
@media (max-width:480px) { .value-list { grid-template-columns:minmax(0,1fr); } .value-list dd { margin-bottom:.4rem; } }
</style>
