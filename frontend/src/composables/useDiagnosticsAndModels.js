// Local Model Hub readiness (GET /models/status) and Sanitized Diagnostics Bundle
// (GET /diagnostics/bundle) composable. Fails gracefully if backend omits or errors.
import { ref, onUnmounted, getCurrentInstance } from 'vue'
import { triggerBrowserDownload, copyTextToClipboard, localIsoDate } from './useErrorFormatting.js'

const KNOWN_TIERS = new Set(['heuristic_only', 'onnx_local', 'ollama_hybrid'])

export const ENGINE_TIER_META = {
  heuristic_only: { id: 'heuristic_only', tone: 'cyan' },
  onnx_local: { id: 'onnx_local', tone: 'emerald' },
  ollama_hybrid: { id: 'ollama_hybrid', tone: 'violet' },
}

/**
 * Defensively normalize a GET /models/status response payload.
 *
 * @param {unknown} payload
 */
export function normalizeModelsStatus(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('Invalid models status payload')
  }
  const tierRaw = typeof payload.engine_tier === 'string' ? payload.engine_tier : 'heuristic_only'
  const engineTier = KNOWN_TIERS.has(tierRaw) ? tierRaw : 'heuristic_only'

  const installedOnnx = Array.isArray(payload.installed_onnx)
    ? payload.installed_onnx
      .filter(entry => entry && typeof entry === 'object' && !Array.isArray(entry))
      .map(entry => ({
        task: String(entry.task || 'unknown'),
        filename: String(entry.filename || ''),
        valid: Boolean(entry.valid),
        sizeMb: typeof entry.size_mb === 'number' && Number.isFinite(entry.size_mb) && entry.size_mb >= 0
          ? Number(entry.size_mb.toFixed(1))
          : null,
        hasTokenizer: Boolean(entry.has_tokenizer),
        hasId2label: Boolean(entry.has_id2label),
      }))
    : []

  const rawOllama = payload.ollama && typeof payload.ollama === 'object' && !Array.isArray(payload.ollama)
    ? payload.ollama
    : {}
  const ollama = {
    configured: Boolean(rawOllama.configured),
    reachable: Boolean(rawOllama.reachable),
    endpoint: typeof rawOllama.endpoint === 'string' ? rawOllama.endpoint : null,
    activeModel: typeof rawOllama.active_model === 'string' ? rawOllama.active_model : null,
    installedModels: Array.isArray(rawOllama.installed_models)
      ? rawOllama.installed_models.filter(m => typeof m === 'string' && m.trim().length > 0)
      : [],
  }

  const recommendedCatalog = Array.isArray(payload.recommended_catalog)
    ? payload.recommended_catalog
      .filter(entry => entry && typeof entry === 'object' && !Array.isArray(entry))
      .map((entry, idx) => ({
        id: String(entry.id || `model-${idx}`),
        name: String(entry.name || entry.id || 'Local Model'),
        runtime: String(entry.runtime || 'ollama'),
        task: String(entry.task || ''),
        approxSizeMb: typeof entry.approx_size_mb === 'number' && Number.isFinite(entry.approx_size_mb) && entry.approx_size_mb > 0
          ? Math.round(entry.approx_size_mb)
          : null,
        minRamGb: typeof entry.min_ram_gb === 'number' && Number.isFinite(entry.min_ram_gb) && entry.min_ram_gb > 0
          ? Number(entry.min_ram_gb)
          : null,
        command: typeof entry.command === 'string' ? entry.command.trim() : '',
        installed: Boolean(entry.installed),
      }))
    : []

  return {
    engineTier,
    tierMeta: ENGINE_TIER_META[engineTier] || ENGINE_TIER_META.heuristic_only,
    modelsDir: typeof payload.models_dir === 'string' ? payload.models_dir : null,
    onnxRuntimeAvailable: Boolean(payload.onnx_runtime_available),
    installedOnnx,
    ollama,
    recommendedCatalog,
  }
}

/**
 * Defensively normalize a GET /diagnostics/bundle response payload while keeping
 * the sanitized payload ready for faithful JSON copy/download.
 *
 * @param {unknown} payload
 */
export function normalizeDiagnosticsBundle(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('Invalid diagnostics bundle payload')
  }
  const platform = payload.platform && typeof payload.platform === 'object' ? payload.platform : {}
  const database = payload.database && typeof payload.database === 'object' ? payload.database : {}
  const engine = payload.engine && typeof payload.engine === 'object' ? payload.engine : {}
  return {
    bundleVersion: String(payload.bundle_version || '1'),
    generatedAt: payload.generated_at ?? null,
    appVersion: String(payload.app_version || 'unknown'),
    platform: {
      os: String(platform.os || 'unknown'),
      pythonVersion: String(platform.python_version || 'unknown'),
      arch: String(platform.arch || 'unknown'),
    },
    database: {
      schemaVersion: database.schema_version ?? null,
      journalMode: String(database.journal_mode || 'unknown'),
      itemCount: Number.isSafeInteger(database.item_count) ? database.item_count : null,
      visitCount: Number.isSafeInteger(database.visit_count) ? database.visit_count : null,
      feedSessionCount: Number.isSafeInteger(database.feed_session_count) ? database.feed_session_count : null,
      sidecars: database.sidecars ?? null,
    },
    engine: {
      tier: KNOWN_TIERS.has(engine.tier) ? engine.tier : 'heuristic_only',
      onnxRuntimeAvailable: Boolean(engine.onnx_runtime_available),
      ollamaConfigured: Boolean(engine.ollama_configured),
    },
    recentErrors: Array.isArray(payload.recent_errors) ? payload.recent_errors : [],
    privacyGuarantees: payload.privacy_guarantees ?? null,
    raw: payload,
  }
}

/**
 * Composable for Local Model Hub status and Sanitized Diagnostics Bundle export.
 *
 * @param {Object} deps
 * @param {() => any} deps.getApi
 * @param {import('vue').Ref<boolean>} deps.connected
 * @param {import('vue').Ref<boolean>} deps.maintenance
 * @param {() => number} deps.getEpoch
 * @param {() => boolean} deps.isDisposed
 * @param {import('vue').ComputedRef<Record<string, any>>} deps.t
 * @param {(err: unknown) => string} deps.formatError
 * @param {() => void} deps.onUnauthorized
 */
export function useDiagnosticsAndModels({
  getApi,
  connected,
  maintenance,
  getEpoch,
  isDisposed,
  t,
  formatError,
  onUnauthorized,
}) {
  const modelsStatus = ref(null)
  const modelsLoading = ref(false)
  const modelsError = ref('')

  const diagnosticsBundle = ref(null)
  const diagnosticsLoading = ref(false)
  const diagnosticsError = ref('')
  const diagnosticsCopied = ref(false)
  const diagnosticsDownloaded = ref(false)

  let modelsController = null
  let diagnosticsController = null
  let copyTimer = null
  let downloadTimer = null
  let diagnosticsOpSeq = 0
  let unmounted = false

  function resetDiagnosticsAndModels() {
    diagnosticsOpSeq++
    modelsController?.abort()
    modelsController = null
    diagnosticsController?.abort()
    diagnosticsController = null
    modelsStatus.value = null
    modelsLoading.value = false
    modelsError.value = ''
    diagnosticsBundle.value = null
    diagnosticsLoading.value = false
    diagnosticsError.value = ''
    diagnosticsCopied.value = false
    diagnosticsDownloaded.value = false
    clearTimeout(copyTimer)
    clearTimeout(downloadTimer)
  }

  if (getCurrentInstance()) {
    onUnmounted(() => {
      unmounted = true
      resetDiagnosticsAndModels()
    })
  }

  async function loadModelsStatus() {
    const api = getApi()
    if (isDisposed() || !connected.value || maintenance.value || !api) return null
    modelsController?.abort()
    const controller = new AbortController()
    modelsController = controller
    modelsLoading.value = true
    modelsError.value = ''
    const epoch = getEpoch()
    try {
      const { data } = await api.getModelsStatus({ signal: controller.signal })
      if (!isDisposed() && epoch === getEpoch() && modelsController === controller) {
        modelsStatus.value = normalizeModelsStatus(data)
        return modelsStatus.value
      }
      return null
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && modelsController === controller) {
        if (error?.message === 'HTTP_401') {
          onUnauthorized()
        } else if (error?.name !== 'AbortError') {
          modelsError.value = error?.status === 404 || error?.status === 501
            ? t.value.modelHubUnavailable
            : `${t.value.modelHubUnavailable} (${formatError(error)})`
        }
      }
      return null
    } finally {
      if (modelsController === controller) {
        modelsController = null
        if (!isDisposed() && epoch === getEpoch()) modelsLoading.value = false
      }
    }
  }

  async function fetchDiagnosticsBundle() {
    const api = getApi()
    if (isDisposed() || !connected.value || maintenance.value || !api) return null
    diagnosticsController?.abort()
    const controller = new AbortController()
    diagnosticsController = controller
    diagnosticsLoading.value = true
    diagnosticsError.value = ''
    const epoch = getEpoch()
    try {
      const { data } = await api.getDiagnosticsBundle({ signal: controller.signal })
      if (!isDisposed() && epoch === getEpoch() && diagnosticsController === controller) {
        diagnosticsBundle.value = normalizeDiagnosticsBundle(data)
        return diagnosticsBundle.value
      }
      return null
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && diagnosticsController === controller) {
        if (error?.message === 'HTTP_401') {
          onUnauthorized()
        } else if (error?.name !== 'AbortError') {
          diagnosticsError.value = error?.status === 404 || error?.status === 501
            ? t.value.diagnosticsUnavailable
            : `${t.value.diagnosticsUnavailable} (${formatError(error)})`
        }
      }
      return null
    } finally {
      if (diagnosticsController === controller) {
        diagnosticsController = null
        if (!isDisposed() && epoch === getEpoch()) diagnosticsLoading.value = false
      }
    }
  }

  async function copyDiagnosticsJson() {
    if (unmounted || isDisposed()) return false
    const epoch = getEpoch()
    const seq = ++diagnosticsOpSeq
    const bundle = await fetchDiagnosticsBundle()
    if (!bundle || unmounted || isDisposed() || epoch !== getEpoch() || seq !== diagnosticsOpSeq) return false
    const json = JSON.stringify(bundle.raw, null, 2)
    const ok = await copyTextToClipboard(json)
    if (unmounted || isDisposed() || epoch !== getEpoch() || seq !== diagnosticsOpSeq) return false
    if (!ok) {
      diagnosticsCopied.value = false
      diagnosticsError.value = t.value.diagnosticsCopyFailed
      return false
    }
    diagnosticsError.value = ''
    diagnosticsCopied.value = true
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => {
      if (!unmounted && !isDisposed() && epoch === getEpoch() && seq === diagnosticsOpSeq) {
        diagnosticsCopied.value = false
      }
    }, 2000)
    return true
  }

  async function downloadDiagnosticsJson() {
    if (unmounted || isDisposed()) return false
    const epoch = getEpoch()
    const seq = ++diagnosticsOpSeq
    const bundle = await fetchDiagnosticsBundle()
    if (!bundle || unmounted || isDisposed() || epoch !== getEpoch() || seq !== diagnosticsOpSeq) return false
    const json = JSON.stringify(bundle.raw, null, 2)
    const blob = new Blob([json], { type: 'application/json;charset=utf-8' })
    triggerBrowserDownload(blob, `idm-diagnostics-${localIsoDate()}.json`)
    diagnosticsDownloaded.value = true
    clearTimeout(downloadTimer)
    downloadTimer = setTimeout(() => {
      if (!unmounted && !isDisposed() && epoch === getEpoch() && seq === diagnosticsOpSeq) {
        diagnosticsDownloaded.value = false
      }
    }, 2000)
    return true
  }

  return {
    modelsStatus,
    modelsLoading,
    modelsError,
    diagnosticsBundle,
    diagnosticsLoading,
    diagnosticsError,
    diagnosticsCopied,
    diagnosticsDownloaded,
    loadModelsStatus,
    fetchDiagnosticsBundle,
    copyDiagnosticsJson,
    downloadDiagnosticsJson,
    resetDiagnosticsAndModels,
  }
}
