<script setup lang="ts">
import { displayValue } from './data'

defineProps<{ value: unknown }>()
const labels: Record<string,string> = {name:'Название',status:'Статус',kind:'Тип',criteria:'Критерии',age_min:'Минимальный возраст',age_max:'Максимальный возраст',description:'Описание',items:'Записи',number:'Номер',holder:'Правообладатель',territory:'Территория',expires_on:'Срок действия',source_record_id:'Запись источника',published_at:'Дата публикации',checked_at:'Дата проверки',price:'Цена',currency:'Валюта',unit:'Единица измерения',value:'Значение',summary:'Резюме',registration:'Регистрация',access:'Доступность',regimen:'Схема лечения'}
</script>

<template>
  <dl v-if="value && typeof value === 'object' && !Array.isArray(value)" class="value-list">
    <template v-for="(entry, key) in value as Record<string, unknown>" :key="key">
      <dt>{{ labels[key] || key.replaceAll('_', ' ') }}</dt>
      <dd><ValuePreview :value="entry" /></dd>
    </template>
  </dl>
  <ul v-else-if="Array.isArray(value) && value.length" class="value-items">
    <li v-for="(item, index) in value" :key="index"><ValuePreview :value="item" /></li>
  </ul>
  <span v-else :class="{ muted: value == null || Array.isArray(value) }">
    {{ Array.isArray(value) ? 'Нет данных' : displayValue(value) }}
  </span>
</template>

<style scoped>
.value-list {display:grid;grid-template-columns:minmax(0, 30%) minmax(0, 1fr);gap:.5rem .8rem;margin:0;}
.value-list dt {color:var(--muted,#536976);font-size:.86rem;}
 .value-list dd {margin:0;min-width:0;overflow-wrap:anywhere;} .value-list dt {min-width:0;overflow-wrap:anywhere;} .value-items li {min-width:0;overflow-wrap:anywhere;}
.value-items {margin:0;padding-left:1.2rem;display:grid;gap:.4rem;}
@media (max-width:480px) { .value-list { grid-template-columns:minmax(0,1fr); } .value-list dd { margin-bottom:.4rem; } }
</style>
