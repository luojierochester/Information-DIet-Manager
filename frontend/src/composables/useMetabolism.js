// Cognitive metabolism telemetry, diet-mode synchronization, and E2E-safe
// ambient auto-metabolism (debounced silent refresh + non-intrusive stale hint).
import { ref, onUnmounted, getCurrentInstance } from 'vue'
import { DIET_MODES } from '../i18n/messages.js'
import { cognitiveMetabolismSnapshot } from '../dashboard-data.js'

/**
 * Manage /dashboard/metabolism polling, /diet/mode sync, and ambient auto-metabolism
 * when new pages arrive while the user is viewing an already-ready snapshot.
 *
 * @param {Object} deps
 * @param {() => any} deps.getApi
 * @param {import('vue').Ref<boolean>} deps.connected
 * @param {import('vue').Ref<boolean>} deps.maintenance
 * @param {import('vue').Ref<any>} deps.analysis
 * @param {Record<string, any>} deps.analysisOptions
 * @param {Record<string, any>} deps.settings
 * @param {import('vue').ComputedRef<Record<string, any>>} deps.t
 * @param {() => number} deps.getEpoch
 * @param {() => boolean} deps.isDisposed
 * @param {(err: unknown) => string} deps.formatError
 * @param {() => void} deps.onUnauthorized
 * @param {number} [deps.ambientDebounceMs=1500]
 */
export function useMetabolism({
  getApi,
  connected,
  maintenance,
  analysis,
  analysisOptions,
  settings,
  t,
  getEpoch,
  isDisposed,
  formatError,
  onUnauthorized,
  hasActiveFilters = null,
  ambientDebounceMs = 1500,
}) {
  const metabolismData = ref(null)
  const syncStatusError = ref('')
  const snapshotBaselineTotal = ref(null)
  const snapshotNewCount = ref(0)

  let metabolismController = null
  let dietModeController = null
  let ambientMetabolismTimer = null
  let dietModeSeq = 0

  const isFiltered = () => (
    typeof hasActiveFilters === 'function'
      ? Boolean(hasActiveFilters())
      : Boolean(hasActiveFilters?.value)
  )

  function clearAmbientMetabolismTimer() {
    clearTimeout(ambientMetabolismTimer)
    ambientMetabolismTimer = undefined
  }

  function abortMetabolismRequests() {
    clearAmbientMetabolismTimer()
    metabolismController?.abort()
    metabolismController = undefined
    dietModeController?.abort()
    dietModeController = undefined
  }

  if (getCurrentInstance()) onUnmounted(abortMetabolismRequests)

  function resetMetabolismState() {
    abortMetabolismRequests()
    dietModeSeq++
    syncStatusError.value = ''
    metabolismData.value = null
    snapshotBaselineTotal.value = null
    snapshotNewCount.value = 0
  }

  function markSnapshotBaseline(total) {
    clearAmbientMetabolismTimer()
    if (isFiltered()) {
      snapshotBaselineTotal.value = null
      snapshotNewCount.value = 0
      return
    }
    snapshotBaselineTotal.value = typeof total === 'number' && Number.isFinite(total) ? total : null
    snapshotNewCount.value = 0
  }

  async function refreshMetabolism({ silent = false } = {}) {
    const api = getApi()
    if (isDisposed() || !connected.value || !api) return
    metabolismController?.abort()
    const controller = new AbortController()
    metabolismController = controller
    const epoch = getEpoch()
    const params = {
      days: analysisOptions.days,
      tz_offset_minutes: -new Date().getTimezoneOffset(),
      diet_mode: settings.dietMode,
    }
    try {
      const { data } = await api.get('/dashboard/metabolism', { params, signal: controller.signal })
      if (!isDisposed() && epoch === getEpoch() && metabolismController === controller) {
        metabolismData.value = cognitiveMetabolismSnapshot(data)
        syncStatusError.value = ''
      }
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && metabolismController === controller) {
        if (error.message === 'HTTP_401') {
          onUnauthorized()
        } else if (!silent && error.name !== 'AbortError') {
          syncStatusError.value = `${t.value.metabolismSyncError} ${formatError(error)}`
        }
      }
    } finally {
      if (metabolismController === controller) metabolismController = undefined
    }
  }

  /**
   * Called after a background records poll finishes. Only triggers ambient
   * silent metabolism refresh + stale snapshot hint when connected, not in
   * maintenance, and the user already has a ready analysis snapshot whose
   * archive total increased. Never auto-triggers visualization analysis.
   */
  function observeBackgroundTotal({ prevTotal, nextTotal, epoch }) {
    if (
      !connected.value
      || maintenance.value
      || isFiltered()
      || analysis.value?.status !== 'ready'
      || typeof prevTotal !== 'number'
      || typeof nextTotal !== 'number'
      || nextTotal <= prevTotal
    ) {
      return false
    }
    const base = typeof snapshotBaselineTotal.value === 'number' ? snapshotBaselineTotal.value : prevTotal
    snapshotNewCount.value = Math.max(0, nextTotal - base)
    clearAmbientMetabolismTimer()
    ambientMetabolismTimer = setTimeout(() => {
      ambientMetabolismTimer = undefined
      if (
        isDisposed()
        || epoch !== getEpoch()
        || !connected.value
        || maintenance.value
        || isFiltered()
        || analysis.value?.status !== 'ready'
      ) return
      refreshMetabolism({ silent: true })
    }, ambientDebounceMs)
    return true
  }

  async function selectDietMode(modeId) {
    if (!DIET_MODES.some(m => m.id === modeId)) return
    settings.dietMode = modeId
    const api = getApi()
    if (isDisposed() || !connected.value || !api) return
    dietModeController?.abort()
    const controller = new AbortController()
    dietModeController = controller
    const seq = ++dietModeSeq
    const epoch = getEpoch()
    try {
      await api.post('/diet/mode', { mode: modeId }, { signal: controller.signal })
      if (!isDisposed() && epoch === getEpoch() && seq === dietModeSeq) syncStatusError.value = ''
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && seq === dietModeSeq) {
        if (error.message === 'HTTP_401') {
          onUnauthorized()
          return
        }
        if (error.name !== 'AbortError') {
          syncStatusError.value = `${t.value.dietModeSyncError} ${formatError(error)}`
        }
      }
    } finally {
      if (dietModeController === controller) dietModeController = undefined
    }
    if (!isDisposed() && epoch === getEpoch() && seq === dietModeSeq && connected.value) {
      await refreshMetabolism()
    }
  }

  return {
    metabolismData,
    syncStatusError,
    snapshotBaselineTotal,
    snapshotNewCount,
    clearAmbientMetabolismTimer,
    abortMetabolismRequests,
    resetMetabolismState,
    markSnapshotBaseline,
    observeBackgroundTotal,
    refreshMetabolism,
    selectDietMode,
  }
}
