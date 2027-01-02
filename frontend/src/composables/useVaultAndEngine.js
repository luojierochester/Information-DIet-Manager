// Data Vault (import, export, backup, restore, delete), Engine Telemetry
// (summary, attention, history, inference status, vector reindex), and
// Chrome extension PKCE pairing composable.
import { ref, reactive } from 'vue'
import {
  librarySummary,
  analysisHistory,
  importAcknowledgement,
  attentionSummary,
  inferenceEngineStatus,
  reindexAcknowledgement,
  pendingPairingsList,
} from '../dashboard-data.js'
import { triggerBrowserDownload } from './useErrorFormatting.js'

/**
 * Manage Data Vault maintenance actions, Engine telemetry calls, and PKCE extension pairings.
 *
 * @param {Object} deps
 * @param {() => any} deps.getApi
 * @param {import('vue').Ref<boolean>} deps.connected
 * @param {import('vue').Ref<boolean>} deps.maintenance
 * @param {import('vue').Ref<string>} deps.maintenanceMessage
 * @param {import('vue').Ref<string>} deps.connectionMessage
 * @param {Record<string, any>} deps.records
 * @param {Record<string, any>} deps.analysisOptions
 * @param {import('vue').ComputedRef<Record<string, any>>} deps.t
 * @param {() => number} deps.getEpoch
 * @param {() => boolean} deps.isDisposed
 * @param {(err: unknown) => string} deps.formatError
 * @param {() => void} deps.onUnauthorized
 * @param {(opts?: { preserveFilters?: boolean }) => void} deps.resetData
 * @param {() => Promise<any>} deps.afterMutationRefresh
 */
export function useVaultAndEngine({
  getApi,
  connected,
  maintenance,
  maintenanceMessage,
  connectionMessage,
  records,
  analysisOptions,
  t,
  getEpoch,
  isDisposed,
  formatError,
  onUnauthorized,
  resetData,
  afterMutationRefresh,
}) {
  const restoreFile = ref(null)
  const importFile = ref(null)
  const activeMaintenanceOp = ref('')
  const exportOptions = reactive({ view: 'analysis', fmt: 'csv' })
  const backupOptions = reactive({ scope: 'all', restoreMode: 'replace' })

  const summaryData = ref(null)
  const summaryLoading = ref(false)
  const historyData = ref(null)
  const historyLoading = ref(false)
  const summaryError = ref('')
  const attentionData = ref(null)
  const attentionLoading = ref(false)
  const inferenceData = ref(null)
  const inferenceLoading = ref(false)

  const pendingPairings = ref(null)
  const pairingsLoading = ref(false)
  const resolvingPairingId = ref('')
  let pairingsController = null
  let pairingsSeq = 0

  function clearVaultEngineCaches() {
    summaryData.value = null
    historyData.value = null
    summaryError.value = ''
    attentionData.value = null
    inferenceData.value = null
    summaryLoading.value = false
    attentionLoading.value = false
    historyLoading.value = false
    inferenceLoading.value = false
    pairingsController?.abort()
    pairingsController = null
    pairingsSeq++
    pairingsLoading.value = false
    resolvingPairingId.value = ''
  }

  function clearPairingsOnReset() {
    pendingPairings.value = null
  }

  function clearFilesOnDisconnect() {
    restoreFile.value = null
    importFile.value = null
    activeMaintenanceOp.value = ''
    maintenanceMessage.value = ''
  }

  function abortPairings() {
    pairingsController?.abort()
    pairingsController = null
  }

  function selectBackup(event) {
    const file = event.target.files?.[0]
    restoreFile.value = file && file.size <= 20 * 1024 * 1024 ? file : null
    maintenanceMessage.value = file && !restoreFile.value ? t.value.largeBackup : ''
  }

  function selectImportFile(event) {
    const file = event.target.files?.[0]
    importFile.value = file && file.size <= 10 * 1024 * 1024 ? file : null
    maintenanceMessage.value = file && !importFile.value ? t.value.largeImport : ''
  }

  async function dataAction(task, successMessage, { clearView = true, op = '' } = {}) {
    if (isDisposed() || !connected.value || maintenance.value) return
    maintenance.value = true
    activeMaintenanceOp.value = op
    maintenanceMessage.value = ''
    if (clearView) resetData({ preserveFilters: true })
    const epoch = getEpoch()
    try {
      const dynamicMsg = await task()
      if (!isDisposed() && epoch === getEpoch()) {
        maintenanceMessage.value = typeof dynamicMsg === 'string' ? dynamicMsg : successMessage
      }
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch()) {
        if (error.message === 'HTTP_401') {
          onUnauthorized()
        } else {
          maintenanceMessage.value = formatError(error)
        }
      }
    } finally {
      if (!isDisposed()) {
        maintenance.value = false
        activeMaintenanceOp.value = ''
      }
      if (!isDisposed() && epoch === getEpoch() && connected.value && clearView) {
        await afterMutationRefresh(epoch)
      }
    }
  }

  async function downloadBackup() {
    const api = getApi()
    await dataAction(async () => {
      const now = Date.now()
      const params = backupOptions.scope === 'window'
        ? { from_ts: Math.max(0, now - analysisOptions.days * 86400000), to_ts: now }
        : undefined
      const { data } = await api.get('/data/backup', { params, responseType: 'blob' })
      triggerBrowserDownload(data, 'idm-pages-backup.json')
    }, t.value.backupDone, { clearView: false, op: 'backup' })
  }

  async function submitImport() {
    if (!importFile.value) return
    const api = getApi()
    const file = importFile.value
    try {
      await dataAction(async () => {
        const form = new FormData()
        form.append('file', file, file.name)
        const { data } = await api.post('/import', form, { timeoutMs: 120000 })
        const ack = importAcknowledgement(data)
        return t.value.importDone
          .replace('{inserted}', ack.inserted)
          .replace('{duplicates}', ack.duplicates)
          .replace('{failed}', ack.failed)
      }, '', { op: 'import' })
    } finally {
      importFile.value = null
    }
  }

  async function downloadExport() {
    const api = getApi()
    const view = exportOptions.view
    const fmt = exportOptions.fmt
    await dataAction(async () => {
      const isTraining = view === 'training' || view === 'curated'
      const path = isTraining ? '/export/lsj/training' : '/export/lsj'
      const params = view === 'curated'
        ? { fmt, label_field: 'curated' }
        : view === 'training'
          ? { fmt }
          : { view, fmt }
      const { data } = await api.get(path, { params, responseType: 'blob' })
      triggerBrowserDownload(data, `idm-export-${view}.${fmt}`)
    }, t.value.exportDone, { clearView: false, op: 'export' })
  }

  async function restoreBackup() {
    const api = getApi()
    const isMerge = backupOptions.restoreMode === 'merge'
    if (!restoreFile.value || !window.confirm(isMerge ? t.value.confirmMergeRestore : t.value.confirmRestore)) return
    const file = restoreFile.value
    try {
      if (!isMerge) {
        await dataAction(
          () => api.post('/data/restore', file, { headers: { 'X-IDM-Confirm': 'replace-records' }, timeoutMs: 120000 }),
          t.value.restoreDone,
          { op: 'restore' }
        )
        return
      }
      await dataAction(async () => {
        const { data } = await api.post('/data/restore', file, {
          params: { mode: 'merge' },
          headers: { 'X-IDM-Confirm': 'merge-records' },
          timeoutMs: 120000,
        })
        return t.value.restoreMergeDone
          .replace('{restored}', Number(data?.restored ?? 0))
          .replace('{duplicates}', Number(data?.duplicates ?? 0))
      }, '', { op: 'restore' })
    } finally {
      restoreFile.value = null
    }
  }

  async function deleteAll() {
    const api = getApi()
    if (window.confirm(t.value.confirmDelete)) {
      await dataAction(
        () => api.delete('/data', { headers: { 'X-IDM-Confirm': 'delete-all' } }),
        t.value.deleteDone,
        { op: 'delete-all' }
      )
    }
  }

  async function deleteRecord(id) {
    const api = getApi()
    if (!records.items.some(item => String(item.id) === String(id))) return
    if (window.confirm(t.value.confirmRecord)) {
      await dataAction(
        () => api.delete('/items/' + encodeURIComponent(id), { headers: { 'X-IDM-Confirm': 'delete-record' } }),
        t.value.deleteDone,
        { op: 'delete-record' }
      )
    }
  }

  async function runLibrarySummary() {
    const api = getApi()
    if (isDisposed() || !connected.value || maintenance.value || summaryLoading.value || !api) return
    summaryLoading.value = true
    summaryError.value = ''
    const epoch = getEpoch()
    try {
      const { data } = await api.get('/dashboard/summary')
      if (!isDisposed() && epoch === getEpoch()) summaryData.value = librarySummary(data)
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && error.message === 'HTTP_401') onUnauthorized()
      else if (!isDisposed() && epoch === getEpoch() && error.name !== 'AbortError') summaryError.value = formatError(error)
    } finally {
      if (!isDisposed() && epoch === getEpoch()) summaryLoading.value = false
    }
  }

  async function loadAnalysisHistory() {
    const api = getApi()
    if (isDisposed() || !connected.value || maintenance.value || historyLoading.value || !api) return
    historyLoading.value = true
    summaryError.value = ''
    const epoch = getEpoch()
    try {
      const { data } = await api.get('/analyze/history', { params: { limit: 5 } })
      if (!isDisposed() && epoch === getEpoch()) historyData.value = analysisHistory(data)
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && error.message === 'HTTP_401') onUnauthorized()
      else if (!isDisposed() && epoch === getEpoch() && error.name !== 'AbortError') summaryError.value = formatError(error)
    } finally {
      if (!isDisposed() && epoch === getEpoch()) historyLoading.value = false
    }
  }

  async function runAttentionSummary() {
    const api = getApi()
    if (isDisposed() || !connected.value || maintenance.value || attentionLoading.value || !api) return
    attentionLoading.value = true
    summaryError.value = ''
    const epoch = getEpoch()
    const params = { days: analysisOptions.days }
    if (analysisOptions.timezone === 'local') params.tz_offset_minutes = -new Date().getTimezoneOffset()
    try {
      const { data } = await api.get('/dashboard/attention', { params })
      if (!isDisposed() && epoch === getEpoch()) attentionData.value = attentionSummary(data)
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && error.message === 'HTTP_401') onUnauthorized()
      else if (!isDisposed() && epoch === getEpoch() && error.name !== 'AbortError') summaryError.value = formatError(error)
    } finally {
      if (!isDisposed() && epoch === getEpoch()) attentionLoading.value = false
    }
  }

  async function loadInferenceStatus() {
    const api = getApi()
    if (isDisposed() || !connected.value || maintenance.value || inferenceLoading.value || !api) return
    inferenceLoading.value = true
    summaryError.value = ''
    const epoch = getEpoch()
    try {
      const { data } = await api.get('/inference/status')
      if (!isDisposed() && epoch === getEpoch()) inferenceData.value = inferenceEngineStatus(data)
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && error.message === 'HTTP_401') onUnauthorized()
      else if (!isDisposed() && epoch === getEpoch() && error.name !== 'AbortError') summaryError.value = formatError(error)
    } finally {
      if (!isDisposed() && epoch === getEpoch()) inferenceLoading.value = false
    }
  }

  async function reindexEmbeddings() {
    const api = getApi()
    await dataAction(async () => {
      const epoch = getEpoch()
      const { data } = await api.post('/embeddings/reindex', null, { params: { force: true }, timeoutMs: 120000 })
      const ack = reindexAcknowledgement(data)
      const statusRes = await api.get('/inference/status')
      if (!isDisposed() && epoch === getEpoch()) {
        inferenceData.value = inferenceEngineStatus(statusRes.data)
      }
      return t.value.reindexDone
        .replace('{reindexed}', ack.reindexed)
        .replace('{model}', ack.model)
        .replace('{dim}', ack.dim)
    }, '', { clearView: false, op: 'reindex' })
  }

  async function loadPendingPairings({ preserveMessage = false, force = false } = {}) {
    const api = getApi()
    if (isDisposed() || !connected.value || maintenance.value || !api) return
    if (pairingsLoading.value) {
      if (!force) return
      pairingsController?.abort()
    }
    const controller = new AbortController()
    pairingsController = controller
    const seq = ++pairingsSeq
    pairingsLoading.value = true
    if (!preserveMessage) connectionMessage.value = ''
    const epoch = getEpoch()
    try {
      const { data } = await api.get('/pair/pending', { signal: controller.signal })
      if (!isDisposed() && epoch === getEpoch() && seq === pairingsSeq && pairingsController === controller) {
        pendingPairings.value = pendingPairingsList(data)
      }
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && seq === pairingsSeq && pairingsController === controller) {
        if (error.message === 'HTTP_401') onUnauthorized()
        else if (error.name !== 'AbortError') connectionMessage.value = formatError(error)
      }
    } finally {
      if (pairingsController === controller) pairingsController = undefined
      if (!isDisposed() && epoch === getEpoch() && seq === pairingsSeq) pairingsLoading.value = false
    }
  }

  async function resolvePairing(requestId, approve) {
    const api = getApi()
    if (isDisposed() || !connected.value || maintenance.value || !requestId || resolvingPairingId.value || !api) return
    resolvingPairingId.value = requestId
    const epoch = getEpoch()
    try {
      const safeId = encodeURIComponent(requestId)
      const route = approve ? `/pair/approve/${safeId}` : `/pair/reject/${safeId}`
      const confirmHeader = approve ? 'approve-pairing' : 'reject-pairing'
      await api.post(route, undefined, { headers: { 'X-IDM-Confirm': confirmHeader } })
      if (isDisposed() || epoch !== getEpoch()) return
      if (Array.isArray(pendingPairings.value)) {
        pendingPairings.value = pendingPairings.value.filter(req => req.requestId !== requestId)
      }
      connectionMessage.value = approve ? t.value.pairApprovedMsg : t.value.pairRejectedMsg
      await loadPendingPairings({ preserveMessage: true, force: true })
    } catch (error) {
      if (isDisposed() || epoch !== getEpoch()) return
      if (error.message === 'HTTP_401') onUnauthorized()
      else connectionMessage.value = formatError(error)
    } finally {
      if (!isDisposed() && epoch === getEpoch()) resolvingPairingId.value = ''
    }
  }

  return {
    restoreFile,
    importFile,
    activeMaintenanceOp,
    exportOptions,
    backupOptions,
    summaryData,
    summaryLoading,
    historyData,
    historyLoading,
    summaryError,
    attentionData,
    attentionLoading,
    inferenceData,
    inferenceLoading,
    pendingPairings,
    pairingsLoading,
    resolvingPairingId,
    clearVaultEngineCaches,
    clearPairingsOnReset,
    clearFilesOnDisconnect,
    abortPairings,
    selectBackup,
    selectImportFile,
    downloadBackup,
    submitImport,
    downloadExport,
    restoreBackup,
    deleteAll,
    deleteRecord,
    runLibrarySummary,
    loadAnalysisHistory,
    runAttentionSummary,
    loadInferenceStatus,
    reindexEmbeddings,
    loadPendingPairings,
    resolvePairing,
  }
}
