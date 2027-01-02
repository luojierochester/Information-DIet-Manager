// Spotlight command palette search, debounced live typeahead, snapshot filter,
// 256-d similar discovery, and zero-network client-side filtering for sample preview.
import { ref, reactive, computed, watch, onUnmounted, getCurrentInstance } from 'vue'
import { rankedSearchResults, similarItemsList } from '../dashboard-data.js'

/**
 * Determine if a query string is long enough to trigger debounced live search
 * (supports single CJK/Kana/Hangul characters as well as 2+ Latin characters).
 *
 * @param {string} query
 * @returns {boolean}
 */
export function isLiveSearchEligible(query) {
  return query.length >= 2 || /[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]/.test(query)
}

/**
 * Manage Spotlight search state, live debounced search, snapshot filters,
 * and semantic similarity lookups.
 *
 * @param {Object} deps
 * @param {() => any} deps.getApi
 * @param {import('vue').Ref<boolean>} deps.connected
 * @param {import('vue').Ref<boolean>} deps.samplePreviewActive
 * @param {import('vue').ComputedRef<any>} deps.sampleRecords
 * @param {import('vue').Ref<boolean>} deps.maintenance
 * @param {import('vue').Ref<boolean>} deps.showSpotlight
 * @param {(source: string) => string} deps.sourceLabel
 * @param {(append?: boolean, background?: boolean, opts?: { force?: boolean }) => Promise<any>} deps.fetchRecords
 * @param {() => number} deps.getEpoch
 * @param {() => boolean} deps.isDisposed
 * @param {(err: unknown) => string} deps.formatError
 * @param {() => void} deps.onUnauthorized
 */
export function useSpotlightState({
  getApi,
  connected,
  samplePreviewActive,
  sampleRecords,
  maintenance,
  showSpotlight,
  sourceLabel,
  fetchRecords,
  getEpoch,
  isDisposed,
  formatError,
  onUnauthorized,
  onCloseSpotlight = null,
}) {
  const filterDraft = reactive({ q: '', source: '', mode: 'snapshot' })
  const activeFilters = reactive({ q: '', source: '' })
  const hasActiveFilters = computed(() => Boolean(activeFilters.q || activeFilters.source))
  const activeFilterSummary = computed(() => {
    const parts = []
    if (activeFilters.q) parts.push(`"${activeFilters.q}"`)
    if (activeFilters.source) parts.push(sourceLabel(activeFilters.source))
    return parts.join(' · ')
  })

  const rankedData = ref(null)
  const rankedLoading = ref(false)
  const rankedError = ref('')
  const similarData = ref(null)
  const similarLoading = ref(false)
  const similarError = ref('')
  const similarRecordId = ref('')

  let searchController = null
  let similarController = null
  let liveSearchTimer = null
  let searchSeq = 0
  let similarSeq = 0

  function cancelPendingSearch() {
    clearTimeout(liveSearchTimer)
    liveSearchTimer = undefined
    searchSeq++
    searchController?.abort()
    searchController = undefined
    rankedLoading.value = false
  }

  function cancelPendingSimilar() {
    similarSeq++
    similarController?.abort()
    similarController = undefined
    similarLoading.value = false
  }

  function clearSpotlightTransient() {
    cancelPendingSearch()
    cancelPendingSimilar()
    rankedData.value = null
    rankedError.value = ''
    similarData.value = null
    similarError.value = ''
    similarRecordId.value = ''
  }

  if (getCurrentInstance()) {
    onUnmounted(() => {
      cancelPendingSearch()
      cancelPendingSimilar()
    })
  }

  function resetSpotlightFilters() {
    filterDraft.q = ''
    filterDraft.source = ''
    filterDraft.mode = 'snapshot'
    activeFilters.q = ''
    activeFilters.source = ''
  }

  function runSampleLocalSearch(query) {
    const qLower = query.toLowerCase()
    const items = (sampleRecords.value?.items || []).filter(item => {
      if (filterDraft.source && item.source !== filterDraft.source) return false
      const haystack = [
        item.title || '',
        item.url || '',
        ...(Array.isArray(item.tags) ? item.tags : []),
        ...(Array.isArray(item.nutrition?.refined_tags) ? item.nutrition.refined_tags : []),
      ].join(' ').toLowerCase()
      return !qLower || haystack.includes(qLower)
    })
    rankedData.value = {
      query,
      mode: filterDraft.mode === 'snapshot' ? 'hybrid' : filterDraft.mode,
      total: items.length,
      items,
    }
    rankedError.value = ''
  }

  async function runLiveSearchPreview() {
    if (isDisposed() || !showSpotlight.value || maintenance.value) return
    const query = filterDraft.q.trim()
    if (!isLiveSearchEligible(query)) {
      rankedData.value = null
      rankedError.value = ''
      return
    }
    if (!connected.value && samplePreviewActive.value) {
      runSampleLocalSearch(query)
      return
    }
    const api = getApi()
    if (!connected.value || !api) return
    searchController?.abort()
    const controller = new AbortController()
    searchController = controller
    const seq = ++searchSeq
    const epoch = getEpoch()
    rankedLoading.value = true
    rankedError.value = ''
    try {
      const params = {
        q: query,
        mode: filterDraft.mode === 'snapshot' ? 'hybrid' : filterDraft.mode,
        limit: 20,
        include_curation: true,
      }
      if (filterDraft.source) params.source = filterDraft.source
      const { data } = await api.get('/items/search', { params, signal: controller.signal })
      if (!isDisposed() && epoch === getEpoch() && seq === searchSeq && searchController === controller && !controller.signal.aborted) {
        rankedData.value = rankedSearchResults(data)
      }
    } catch (error) {
      if (isDisposed() || epoch !== getEpoch() || seq !== searchSeq || searchController !== controller || controller.signal.aborted) return
      if (error.message === 'HTTP_401') {
        onUnauthorized()
      } else if (error.name !== 'AbortError') {
        rankedError.value = formatError(error)
      }
    } finally {
      if (!isDisposed() && seq === searchSeq && searchController === controller) {
        searchController = undefined
        rankedLoading.value = false
      }
    }
  }

  watch(showSpotlight, open => {
    if (!open) {
      cancelPendingSearch()
      cancelPendingSimilar()
    }
  })

  watch(
    [() => filterDraft.q, () => filterDraft.mode, () => filterDraft.source],
    ([rawQuery]) => {
      cancelPendingSearch()
      if (!showSpotlight.value || maintenance.value) return
      if (!connected.value && !samplePreviewActive.value) return
      const query = (rawQuery || '').trim()
      if (!isLiveSearchEligible(query)) {
        rankedData.value = null
        rankedError.value = ''
        return
      }
      liveSearchTimer = setTimeout(runLiveSearchPreview, 200)
    }
  )

  async function applyRecordFilters() {
    if (isDisposed() || maintenance.value) return
    cancelPendingSearch()
    cancelPendingSimilar()
    const query = filterDraft.q.trim()
    rankedError.value = ''
    similarError.value = ''
    similarRecordId.value = ''
    similarData.value = null
    if (!connected.value && samplePreviewActive.value) {
      runSampleLocalSearch(query)
      return
    }
    const api = getApi()
    if (!connected.value || !api) return
    if (filterDraft.mode !== 'snapshot' && query) {
      rankedLoading.value = true
      const controller = new AbortController()
      searchController = controller
      const seq = ++searchSeq
      const epoch = getEpoch()
      try {
        const params = { q: query, mode: filterDraft.mode, limit: 20, include_curation: true }
        if (filterDraft.source) params.source = filterDraft.source
        const { data } = await api.get('/items/search', { params, signal: controller.signal })
        if (!isDisposed() && epoch === getEpoch() && seq === searchSeq && searchController === controller && !controller.signal.aborted) {
          rankedData.value = rankedSearchResults(data)
        }
      } catch (error) {
        if (isDisposed() || epoch !== getEpoch() || seq !== searchSeq || searchController !== controller || controller.signal.aborted) return
        if (error.message === 'HTTP_401') onUnauthorized()
        else if (error.name !== 'AbortError') rankedError.value = formatError(error)
      } finally {
        if (!isDisposed() && seq === searchSeq && searchController === controller) {
          searchController = undefined
          rankedLoading.value = false
        }
      }
      return
    }
    rankedData.value = null
    activeFilters.q = query
    activeFilters.source = filterDraft.source
    const result = await fetchRecords(false, false, { force: true })
    if (result && !result.ok && result.error && result.error.name !== 'AbortError' && result.error.message !== 'HTTP_401') {
      rankedError.value = formatError(result.error)
      return
    }
    if (!isDisposed() && showSpotlight.value && typeof onCloseSpotlight === 'function') {
      onCloseSpotlight()
    }
  }

  async function clearRecordFilters() {
    if (isDisposed() || maintenance.value) return
    cancelPendingSearch()
    cancelPendingSimilar()
    resetSpotlightFilters()
    rankedData.value = null
    rankedError.value = ''
    similarData.value = null
    similarError.value = ''
    similarRecordId.value = ''
    if (!connected.value) return
    const result = await fetchRecords(false, false, { force: true })
    if (result && !result.ok && result.error && result.error.name !== 'AbortError' && result.error.message !== 'HTTP_401') {
      rankedError.value = formatError(result.error)
    }
  }

  async function loadSimilarRecords(id) {
    if (isDisposed() || maintenance.value || !id) return
    cancelPendingSimilar()
    if (!connected.value && samplePreviewActive.value) {
      const items = (sampleRecords.value?.items || []).filter(item => String(item.id) !== String(id)).slice(0, 3)
      similarData.value = {
        itemId: Number(id),
        items: items.map((item, idx) => ({ ...item, similarity_score: Number((0.79 - idx * 0.08).toFixed(2)) })),
      }
      similarError.value = ''
      return
    }
    const api = getApi()
    if (!connected.value || !api) return
    const controller = new AbortController()
    similarController = controller
    const seq = ++similarSeq
    const epoch = getEpoch()
    similarLoading.value = true
    similarError.value = ''
    try {
      const { data } = await api.get(`/items/${encodeURIComponent(id)}/similar`, {
        params: { limit: 5 },
        signal: controller.signal,
      })
      if (!isDisposed() && epoch === getEpoch() && seq === similarSeq && similarController === controller && !controller.signal.aborted) {
        similarData.value = similarItemsList(data)
        similarError.value = ''
      }
    } catch (error) {
      if (isDisposed() || epoch !== getEpoch() || seq !== similarSeq || similarController !== controller || controller.signal.aborted) return
      if (error.message === 'HTTP_401') onUnauthorized()
      else if (error.name !== 'AbortError') similarError.value = formatError(error)
    } finally {
      if (similarController === controller) {
        similarController = undefined
        if (!isDisposed() && seq === similarSeq) similarLoading.value = false
      }
    }
  }

  return {
    filterDraft,
    activeFilters,
    hasActiveFilters,
    activeFilterSummary,
    rankedData,
    rankedLoading,
    rankedError,
    similarData,
    similarLoading,
    similarError,
    similarRecordId,
    cancelPendingSearch,
    cancelPendingSimilar,
    clearSpotlightTransient,
    resetSpotlightFilters,
    runLiveSearchPreview,
    applyRecordFilters,
    clearRecordFilters,
    loadSimilarRecords,
  }
}
