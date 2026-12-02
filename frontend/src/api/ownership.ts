import { computed, ref, watch } from 'vue'
import { api, demoMode, ownsRun } from './client'
import type { RunDetail } from './monitoring'

// ACL is enforced on the server. This only controls available UI actions.
export function useRunWrite(runId: () => string | null | undefined) {
  const ownerId = ref<string>()
  watch(runId, async (id, _old, clean) => {
    ownerId.value = undefined
    if (demoMode || !id) return
    const controller = new AbortController()
    clean(() => controller.abort())
    try {
      const run = await api<RunDetail>('/runs/' + encodeURIComponent(id), { signal: controller.signal })
      if (!controller.signal.aborted) ownerId.value = run.owner_id
    } catch { /* fail closed; read view still shows its own error */ }
  }, { immediate: true })
  return computed(() => ownsRun(ownerId.value))
}
