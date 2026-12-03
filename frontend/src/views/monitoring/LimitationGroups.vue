<script setup lang="ts">
import { computed } from 'vue'
import { limitationReasons, sourceTitle } from '../../api/monitoring'

const props = defineProps<{ items: string[] }>()

// Lines look like "<source key>: <reason>"; a known reason is the group, otherwise the prefix is.
function parse(line: string) {
  const text = line.trim()
  if (/MODEL_OUTPUT_INVALID/.test(text)) return { title: 'Некорректный ответ ИИ', entry: 'Ответ не прошёл проверку формата. Вывод не принят.' }
  if (/UNGROUNDED_ITEMS_DROPPED|no grounded claims/.test(text)) return { title: 'Недостаточно подтверждённых выводов', entry: 'Часть выводов не подтверждена цитатами и исключена.' }
  if (/no evidence/.test(text)) return { title: 'Сведения не найдены', entry: 'Не удалось получить доказательства для одного из разделов.' }
  if (/Incidental or unresolved indication/.test(text)) return { title: 'Неуточнённое показание', entry: 'Запись исключена: связь с выбранным заболеванием не установлена.' }
  if (/retrieved discovery document needs review/.test(text)) return { title: 'Кандидат требует уточнения', entry: 'Найденный документ не подтверждает включение кандидата.' }
  const cut = text.lastIndexOf(': ')
  if (cut > 0) {
    const reason = limitationReasons[text.slice(cut + 2).trim()]
    if (reason) return { title: reason, entry: sourceTitle(text.slice(0, cut).trim()) }
  }
  const first = text.indexOf(':')
  if (first > 0 && first <= 60 && text.length > first + 1) {
    return { title: sourceTitle(text.slice(0, first).trim()), entry: text.slice(first + 1).trim() }
  }
  return { title: 'Прочие ограничения', entry: limitationReasons[text] ?? text }
}
const groups = computed(() => {
  const grouped = new Map<string, Map<string, number>>()
  for (const line of props.items) {
    if (!line?.trim()) continue
    const { title, entry } = parse(line)
    const entries = grouped.get(title) ?? new Map<string, number>()
    entries.set(entry, (entries.get(entry) ?? 0) + 1)
    grouped.set(title, entries)
  }
  return [...grouped].map(([title, entries]) => ({
    title,
    total: [...entries.values()].reduce((sum, value) => sum + value, 0),
    entries: [...entries].map(([text, repeats]) => repeats > 1 ? `${text} (×${repeats})` : text),
  })).sort((a, b) => b.total - a.total)
})
</script>

<template>
  <div class="limit-groups">
    <p class="muted">Всего ограничений: {{ items.length }}. Сгруппированы по типу, раскройте группу, чтобы увидеть записи.</p>
    <details v-for="group in groups" :key="group.title">
      <summary>{{ group.title }} <span class="badge">{{ group.total }}</span></summary>
      <ul><li v-for="entry in group.entries" :key="entry">{{ entry }}</li></ul>
    </details>
    <details><summary>Исходная техническая диагностика</summary><ul><li v-for="(item, i) in items" :key="i">{{ item }}</li></ul></details>
  </div>
</template>

<style scoped>
.limit-groups details { margin-block:.35rem; padding:.45rem .65rem; border:1px solid var(--line); border-radius:6px; }
.limit-groups summary { font-weight:600; }
.limit-groups ul { max-height:16rem; overflow:auto; margin:.5rem 0 0; padding-left:1.15rem; overflow-wrap:anywhere; }
</style>
