import { reactive, ref } from 'vue'
import { similarItemsList } from '../dashboard-data.js'

export function useDrawerResonance({
  getApi,
  connected,
  maintenance,
  isSampleView,
  sampleMetabolism,
  sampleRecords,
  getEpoch,
  isDisposed,
  onUnauthorized,
}) {
  const drawerResonanceMap = reactive({})
  const drawerResonanceLoadingId = ref(null)
  const drawerResonanceLoadingMap = reactive({})

  function clearDrawerResonance() {
    for (const k of Object.keys(drawerResonanceMap)) delete drawerResonanceMap[k]
    for (const k of Object.keys(drawerResonanceLoadingMap)) delete drawerResonanceLoadingMap[k]
    drawerResonanceLoadingId.value = null
  }

  async function loadDrawerItemResonance(id, { force = false } = {}) {
    if (isDisposed() || maintenance.value || !id) return
    if (isSampleView.value) {
      const edges = sampleMetabolism.value?.constellation?.edges || []
      const byId = new Map((sampleRecords.value?.items || []).map(it => [Number(it.id), it]))
      const related = []
      for (const edge of edges) {
        const otherId = Number(edge.source) === Number(id)
          ? Number(edge.target)
          : Number(edge.target) === Number(id)
            ? Number(edge.source)
            : null
        if (otherId && byId.has(otherId)) {
          related.push({ ...byId.get(otherId), similarity_score: edge.similarity })
        }
      }
      drawerResonanceMap[id] = { status: 'ready', items: related.slice(0, 3) }
      return
    }
    const api = getApi()
    if (!connected.value || !api) return
    const existing = drawerResonanceMap[id]
    if (existing && (existing.status === 'loading' || (!force && existing.status === 'ready'))) return
    drawerResonanceMap[id] = { status: 'loading', items: [] }
    drawerResonanceLoadingId.value = id
    drawerResonanceLoadingMap[id] = true
    const epoch = getEpoch()
    try {
      const { data } = await api.get(`/items/${encodeURIComponent(id)}/similar`, { params: { limit: 3 } })
      if (!isDisposed() && epoch === getEpoch()) {
        drawerResonanceMap[id] = { status: 'ready', items: similarItemsList(data).items || [] }
      }
    } catch (error) {
      if (isDisposed() || epoch !== getEpoch()) return
      if (error.message === 'HTTP_401') onUnauthorized()
      else drawerResonanceMap[id] = { status: 'error', items: [] }
    } finally {
      if (!isDisposed() && epoch === getEpoch()) {
        delete drawerResonanceLoadingMap[id]
        if (drawerResonanceLoadingId.value === id) drawerResonanceLoadingId.value = null
      }
    }
  }

  return {
    drawerResonanceMap,
    drawerResonanceLoadingId,
    drawerResonanceLoadingMap,
    clearDrawerResonance,
    loadDrawerItemResonance,
  }
}
