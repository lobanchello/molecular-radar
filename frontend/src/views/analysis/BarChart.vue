<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{
  title: string
  items: { label: string; value: string | number | null; description: string }[]
}>()

const max = computed(() => Math.max(0, ...props.items.map(item => Number(item.value) || 0)))
function height(value: number | string | null) {
  return max.value > 0 && value !== null ? Math.min(100, Number(value) / max.value * 100) : 0
}
</script>

<template>
  <figure class="bar-chart">
    <figcaption>{{ title }}</figcaption>
    <div class="chart-bars" :style="{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))` }">
      <div v-for="item in items" :key="item.label" class="chart-item">
        <div class="chart-track" :title="item.description" role="img" :aria-label="`${item.label}: ${item.description}`">
          <span :style="{ height: `${height(item.value)}%` }" :class="{ missing: item.value === null }"></span>
        </div>
        <small aria-hidden="true">{{ item.label }}</small>
      </div>
    </div>
  </figure>
</template>

<style scoped>
.bar-chart {margin:0;min-width:0;}
figcaption {font-weight:650;margin-bottom:.85rem;}
.chart-bars {display:grid;gap:clamp(.18rem,1vw,.65rem);}
.chart-item {min-width:0;text-align:center;}
.chart-track {height:8rem;display:flex;align-items:end;border-bottom:1px solid var(--line);background:repeating-linear-gradient(to top,var(--line) 0 1px,transparent 1px 25%);}
.chart-track span {display:block;width:100%;min-height:1px;border-radius:4px 4px 0 0;background:var(--accent);}
.chart-track span.missing {background:none;}
small {display:block;margin-top:.35rem;font-size:.72rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
</style>
