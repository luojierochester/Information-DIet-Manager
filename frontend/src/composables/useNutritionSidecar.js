// Optional Sidecar AI Nutritionist composable: configuration, unsaved-draft preservation,
// Ollama probing, live loopback connection test, API key clearing, batch enrichment, and per-item cards.
import { ref, reactive, watch } from 'vue'

const OLLAMA_EMBED_MODEL_RE = /(?:^|[:/_-])(?:embed|bge-|mxbai-embed|nomic-embed|snowflake-arctic-embed|all-minilm)/i

/**
 * Return true when an Ollama tag looks like an embedding-only model (cannot answer /api/chat).
 *
 * @param {string} modelTag
 * @returns {boolean}
 */
export function isOllamaEmbeddingModel(modelTag) {
  if (typeof modelTag !== 'string') return false
  const clean = modelTag.trim().toLowerCase()
  if (!clean) return false
  return clean.includes('embed') || OLLAMA_EMBED_MODEL_RE.test(clean)
}

/**
 * Separate chat-capable Ollama tags from embedding-only tags and order the recommended tag first.
 *
 * @param {Array<string>} models
 * @param {string | null} [recommendedModel=null]
 */
export function partitionOllamaModels(models, recommendedModel = null) {
  const list = Array.isArray(models)
    ? [...new Set(models.filter(m => typeof m === 'string' && m.trim().length > 0).map(m => m.trim()))]
    : []
  const chatModels = []
  const embeddingModels = []
  for (const tag of list) {
    if (isOllamaEmbeddingModel(tag)) embeddingModels.push(tag)
    else chatModels.push(tag)
  }
  const rec = typeof recommendedModel === 'string' && recommendedModel.trim() ? recommendedModel.trim() : null
  if (rec && chatModels.includes(rec)) {
    chatModels.splice(chatModels.indexOf(rec), 1)
    chatModels.unshift(rec)
  }
  return { chatModels, embeddingModels, recommended: rec && chatModels.includes(rec) ? rec : (chatModels[0] || null) }
}

/**
 * Format a Contract B `POST /nutrition/ollama/test` response into plain-language UI text.
 *
 * @param {Record<string, any> | null} result
 * @param {Record<string, any>} t
 */
export function formatOllamaTestResultMessage(result, t) {
  if (!result || typeof result !== 'object') return ''
  if (result.errorText) return result.errorText
  const modelName = result.model || ''
  switch (result.statusCode) {
    case 'ready': {
      const ms = typeof result.latencyMs === 'number' && Number.isFinite(result.latencyMs) && result.latencyMs >= 0
        ? Math.round(result.latencyMs)
        : null
      if (ms !== null && t.llmOllamaTestReady) {
        return t.llmOllamaTestReady.replace('{model}', modelName || 'Ollama').replace('{ms}', String(ms))
      }
      return (t.llmOllamaTestReadyNoMs || t.llmOllamaTestReady || 'Ready').replace('{model}', modelName || 'Ollama').replace('{ms}', '—')
    }
    case 'ollama_unreachable':
      return t.llmOllamaTestUnreachable || t.llmOllamaOffline
    case 'no_models_installed':
      return t.llmOllamaTestNoModels || t.llmOllamaNoModels
    case 'model_not_installed':
      return (t.llmOllamaTestNotInstalled || t.llmOllamaNoModels).replace('{model}', modelName || '—')
    case 'inference_timeout':
      return t.llmOllamaTestTimeout || t.errorOffline
    case 'invalid_model_output':
      return t.llmOllamaTestInvalidOutput || t.llmOllamaTestFailed
    default:
      return t.llmOllamaTestFailed || t.failedOperation
  }
}

/**
 * Manage AI Nutritionist sidecar configuration and per-item / batch analysis requests.
 *
 * @param {Object} deps
 * @param {() => any} deps.getApi
 * @param {import('vue').Ref<boolean>} deps.connected
 * @param {import('vue').Ref<boolean>} deps.maintenance
 * @param {Record<string, any>} deps.records
 * @param {Record<string, any>} deps.settings
 * @param {import('vue').ComputedRef<Record<string, any>>} deps.t
 * @param {import('vue').Ref<string>} deps.drawerActionError
 * @param {() => number} deps.getEpoch
 * @param {() => boolean} deps.isDisposed
 * @param {(err: unknown) => string} deps.formatError
 * @param {() => void} deps.onUnauthorized
 */
export function useNutritionSidecar({
  getApi,
  connected,
  maintenance,
  records,
  settings,
  t,
  drawerActionError,
  getEpoch,
  isDisposed,
  formatError,
  onUnauthorized,
}) {
  const nutritionConfig = ref(null)
  const nutritionDraft = reactive({
    provider: 'disabled',
    baseUrl: 'http://127.0.0.1:11434',
    model: 'qwen2.5:3b',
    apiKey: '',
    allowRemoteApi: false,
  })
  const nutritionDraftDirty = ref(false)
  let syncingNutritionDraft = false
  watch(
    nutritionDraft,
    () => {
      if (!syncingNutritionDraft) nutritionDraftDirty.value = true
    },
    { deep: true, flush: 'sync' }
  )

  const nutritionSaving = ref(false)
  const nutritionProbing = ref(false)
  const nutritionTesting = ref(false)
  const nutritionBatchLoading = ref(false)
  const nutritionMessage = ref('')
  const nutritionIsError = ref(false)
  const ollamaTestResult = ref(null)
  const drawerNutritionLoadingId = ref(null)
  const drawerNutritionLoadingMap = reactive({})
  let probeController = null

  watch(
    () => [nutritionDraft.provider, nutritionDraft.baseUrl, nutritionDraft.model],
    () => {
      if (!syncingNutritionDraft) {
        ollamaTestResult.value = null
      }
    }
  )

  function abortPendingProbe() {
    probeController?.abort()
    probeController = null
  }

  function clearNutritionTransientLoading() {
    abortPendingProbe()
    nutritionSaving.value = false
    nutritionProbing.value = false
    nutritionTesting.value = false
    nutritionBatchLoading.value = false
    for (const k of Object.keys(drawerNutritionLoadingMap)) delete drawerNutritionLoadingMap[k]
    drawerNutritionLoadingId.value = null
  }

  function resetNutritionState() {
    clearNutritionTransientLoading()
    nutritionConfig.value = null
    nutritionMessage.value = ''
    nutritionIsError.value = false
    ollamaTestResult.value = null
    syncingNutritionDraft = true
    try {
      nutritionDraft.provider = 'disabled'
      nutritionDraft.baseUrl = 'http://127.0.0.1:11434'
      nutritionDraft.model = 'qwen2.5:3b'
      nutritionDraft.allowRemoteApi = false
      nutritionDraft.apiKey = ''
      nutritionDraftDirty.value = false
    } finally {
      syncingNutritionDraft = false
    }
  }

  function syncNutritionDraftFromConfig(cfg, { forceDraft = false } = {}) {
    if (!cfg || typeof cfg !== 'object') return
    nutritionConfig.value = cfg
    if (!forceDraft && nutritionDraftDirty.value) return
    syncingNutritionDraft = true
    try {
      nutritionDraft.provider = cfg.provider || 'disabled'
      nutritionDraft.baseUrl = cfg.base_url || 'http://127.0.0.1:11434'
      nutritionDraft.model = cfg.model || 'qwen2.5:3b'
      nutritionDraft.allowRemoteApi = Boolean(cfg.allow_remote_api)
      nutritionDraft.apiKey = ''
      nutritionDraftDirty.value = false
    } finally {
      syncingNutritionDraft = false
    }
  }

  async function loadNutritionConfig(
    probe = false,
    { surfaceErrors = false, preserveDraft = false, ollamaEndpoint = null, signal = undefined } = {}
  ) {
    const api = getApi()
    if (isDisposed() || !connected.value || !api) return false
    const epoch = getEpoch()
    try {
      const params = probe ? { probe_ollama: true } : undefined
      if (probe && typeof ollamaEndpoint === 'string' && ollamaEndpoint.trim()) {
        params.ollama_endpoint = ollamaEndpoint.trim()
      }
      const { data } = await api.get('/nutrition/config', { params, signal })
      if (!isDisposed() && epoch === getEpoch() && !signal?.aborted) {
        if (preserveDraft) {
          if (data && typeof data === 'object') nutritionConfig.value = data
        } else {
          syncNutritionDraftFromConfig(data, { forceDraft: false })
        }
        return true
      }
      return false
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && error.message === 'HTTP_401') {
        onUnauthorized()
      } else if (surfaceErrors && !isDisposed() && epoch === getEpoch() && error.name !== 'AbortError') {
        nutritionIsError.value = true
        nutritionMessage.value = formatError(error)
      }
      return false
    }
  }

  async function probeOllamaModels({ silent = false } = {}) {
    const api = getApi()
    if (isDisposed() || !connected.value || !api || nutritionSaving.value) return
    abortPendingProbe()
    const controller = new AbortController()
    probeController = controller
    nutritionProbing.value = true
    if (!silent) {
      nutritionMessage.value = ''
      nutritionIsError.value = false
    }
    const epoch = getEpoch()
    try {
      const endpoint = nutritionDraft.baseUrl.trim() || undefined
      const ok = await loadNutritionConfig(true, {
        surfaceErrors: !silent,
        preserveDraft: true,
        ollamaEndpoint: endpoint,
        signal: controller.signal,
      })
      if (ok && !isDisposed() && epoch === getEpoch() && probeController === controller && nutritionConfig.value) {
        const { chatModels, recommended } = partitionOllamaModels(
          nutritionConfig.value.ollama_models || [],
          nutritionConfig.value.recommended_ollama_model || null
        )
        const currentModel = nutritionDraft.model.trim()
        if (recommended && (!currentModel || (currentModel === 'qwen2.5:3b' && !chatModels.includes(currentModel)))) {
          syncingNutritionDraft = true
          try {
            nutritionDraft.model = recommended
          } finally {
            syncingNutritionDraft = false
          }
        }
      }
    } finally {
      if (probeController === controller) {
        probeController = null
        if (!isDisposed() && epoch === getEpoch()) nutritionProbing.value = false
      }
    }
  }

  async function testOllamaConnection() {
    const api = getApi()
    if (isDisposed() || !connected.value || !api || maintenance.value || nutritionSaving.value || nutritionTesting.value) return null
    abortPendingProbe()
    nutritionProbing.value = false
    nutritionTesting.value = true
    ollamaTestResult.value = null
    const epoch = getEpoch()
    try {
      const payload = {}
      const trimmedUrl = nutritionDraft.baseUrl.trim()
      const trimmedModel = nutritionDraft.model.trim()
      if (trimmedUrl) payload.base_url = trimmedUrl
      if (trimmedModel) payload.model = trimmedModel
      const { data } = await api.post('/nutrition/ollama/test', payload, { timeoutMs: 15000 })
      if (!isDisposed() && epoch === getEpoch()) {
        const normalized = {
          ok: Boolean(data?.ok),
          statusCode: typeof data?.status_code === 'string' ? data.status_code : 'inference_failed',
          reachable: Boolean(data?.reachable),
          endpoint: typeof data?.endpoint === 'string' ? data.endpoint : trimmedUrl,
          model: typeof data?.model === 'string' ? data.model : (trimmedModel || null),
          modelInstalled: Boolean(data?.model_installed),
          installedModels: Array.isArray(data?.installed_models) ? data.installed_models : [],
          recommendedModel: typeof data?.recommended_model === 'string' ? data.recommended_model : null,
          latencyMs: typeof data?.latency_ms === 'number' && Number.isFinite(data.latency_ms) ? Math.round(data.latency_ms) : null,
        }
        ollamaTestResult.value = normalized
        // Sync live discovery status into config readout without altering saved provider or persisting config
        if (nutritionConfig.value && typeof nutritionConfig.value === 'object') {
          nutritionConfig.value = {
            ...nutritionConfig.value,
            ollama_detected: normalized.reachable,
            ollama_models: normalized.installedModels,
            recommended_ollama_model: normalized.recommendedModel,
          }
        }
        return normalized
      }
      return null
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch()) {
        if (error.message === 'HTTP_401') {
          onUnauthorized()
        } else if (error.name !== 'AbortError') {
          ollamaTestResult.value = {
            ok: false,
            statusCode: 'request_error',
            errorText: formatError(error),
          }
        }
      }
      return null
    } finally {
      if (!isDisposed() && epoch === getEpoch()) nutritionTesting.value = false
    }
  }

  async function saveNutritionConfig() {
    const api = getApi()
    if (isDisposed() || !connected.value || !api || maintenance.value || nutritionSaving.value) return
    abortPendingProbe()
    nutritionProbing.value = false
    nutritionSaving.value = true
    nutritionMessage.value = ''
    nutritionIsError.value = false
    const epoch = getEpoch()
    try {
      const payload = {
        provider: nutritionDraft.provider,
        base_url: nutritionDraft.baseUrl.trim() || undefined,
        model: nutritionDraft.model.trim() || undefined,
        allow_remote_api: Boolean(nutritionDraft.allowRemoteApi),
      }
      if (nutritionDraft.apiKey.trim()) payload.api_key = nutritionDraft.apiKey.trim()
      const { data } = await api.post('/nutrition/config', payload, {
        headers: { 'X-IDM-Confirm': 'update-llm-config' },
      })
      if (!isDisposed() && epoch === getEpoch()) {
        syncNutritionDraftFromConfig(data, { forceDraft: true })
        nutritionIsError.value = false
        nutritionMessage.value = t.value.llmSavedMsg
      }
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && error.message === 'HTTP_401') {
        onUnauthorized()
      } else if (!isDisposed() && epoch === getEpoch()) {
        nutritionIsError.value = true
        nutritionMessage.value = formatError(error)
      }
    } finally {
      if (!isDisposed() && epoch === getEpoch()) nutritionSaving.value = false
    }
  }

  async function clearNutritionApiKey() {
    const api = getApi()
    if (isDisposed() || !connected.value || !api || maintenance.value || nutritionSaving.value) return
    nutritionSaving.value = true
    nutritionMessage.value = ''
    nutritionIsError.value = false
    const epoch = getEpoch()
    try {
      const payload = {
        provider: nutritionDraft.provider,
        base_url: nutritionDraft.baseUrl.trim() || undefined,
        model: nutritionDraft.model.trim() || undefined,
        allow_remote_api: Boolean(nutritionDraft.allowRemoteApi),
        clear_api_key: true,
      }
      const { data } = await api.post('/nutrition/config', payload, {
        headers: { 'X-IDM-Confirm': 'update-llm-config' },
      })
      if (!isDisposed() && epoch === getEpoch()) {
        syncNutritionDraftFromConfig(data, { forceDraft: true })
        nutritionIsError.value = false
        nutritionMessage.value = t.value.llmKeyClearedMsg
      }
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && error.message === 'HTTP_401') {
        onUnauthorized()
      } else if (!isDisposed() && epoch === getEpoch()) {
        nutritionIsError.value = true
        nutritionMessage.value = formatError(error)
      }
    } finally {
      if (!isDisposed() && epoch === getEpoch()) nutritionSaving.value = false
    }
  }

  async function runBatchNutrition() {
    const api = getApi()
    if (isDisposed() || !connected.value || !api || maintenance.value || nutritionBatchLoading.value) return
    nutritionBatchLoading.value = true
    nutritionMessage.value = ''
    nutritionIsError.value = false
    const epoch = getEpoch()
    try {
      const { data } = await api.post(
        '/nutrition/analyze_batch',
        { limit: 8, scope: 'priority', force: false },
        { timeoutMs: 180000 }
      )
      if (!isDisposed() && epoch === getEpoch()) {
        if (Array.isArray(data?.items)) {
          const byId = new Map(data.items.map(card => [Number(card.item_id), card]))
          for (const item of records.items) {
            const hit = byId.get(Number(item.id))
            if (hit) item.nutrition = hit
          }
        }
        if (nutritionConfig.value && typeof data?.analyzed_total === 'number') {
          nutritionConfig.value.analyzed_count = data.analyzed_total
        }
        const analyzedCount = Number(data?.analyzed ?? 0)
        const cachedCount = Number(data?.cached ?? 0)
        const totalCount = Number(data?.analyzed_total ?? 0)
        const failedCount = Number(data?.failed ?? 0)
        const skippedPrivacyCount = Number(data?.skipped_privacy ?? 0)
        const lastError = typeof data?.last_error === 'string' && data.last_error.trim()
          ? data.last_error.trim()
          : ''
        if (failedCount > 0 || skippedPrivacyCount > 0 || lastError) {
          const details = []
          if (failedCount > 0) details.push(settings.lang === 'zh' ? `失败 ${failedCount} 篇` : `${failedCount} failed`)
          if (skippedPrivacyCount > 0) details.push(settings.lang === 'zh' ? `隐私跳过 ${skippedPrivacyCount} 篇` : `${skippedPrivacyCount} skipped (privacy)`)
          if (lastError) details.push(settings.lang === 'zh' ? `最近错误：${lastError}` : `last error: ${lastError}`)
          nutritionIsError.value = failedCount > 0
          nutritionMessage.value = settings.lang === 'zh'
            ? `营养精析部分完成：新生成 ${analyzedCount} 篇，复用缓存 ${cachedCount} 篇（全库累计 ${totalCount} 篇）；${details.join('，')}。`
            : `Nutrition pass completed with issues: ${analyzedCount} enriched, ${cachedCount} cached (${totalCount} total); ${details.join(', ')}.`
        } else {
          nutritionIsError.value = false
          nutritionMessage.value = t.value.llmBatchDone
            .replace('{analyzed}', analyzedCount)
            .replace('{cached}', cachedCount)
            .replace('{total}', totalCount)
        }
      }
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && error.message === 'HTTP_401') {
        onUnauthorized()
      } else if (!isDisposed() && epoch === getEpoch()) {
        nutritionIsError.value = true
        nutritionMessage.value = formatError(error)
      }
    } finally {
      if (!isDisposed() && epoch === getEpoch()) nutritionBatchLoading.value = false
    }
  }

  async function analyzeItemNutrition(itemId, force = false) {
    const api = getApi()
    if (isDisposed() || !connected.value || !api || !itemId || drawerNutritionLoadingMap[itemId]) return
    drawerNutritionLoadingMap[itemId] = true
    drawerNutritionLoadingId.value = itemId
    drawerActionError.value = ''
    const epoch = getEpoch()
    try {
      const { data } = await api.post(`/nutrition/analyze/${encodeURIComponent(itemId)}`, null, {
        params: force ? { force: true } : undefined,
        timeoutMs: 90000,
      })
      if (!isDisposed() && epoch === getEpoch() && data?.nutrition) {
        const target = records.items.find(it => Number(it.id) === Number(itemId))
        const hadNutrition = Boolean(target?.nutrition)
        if (target) target.nutrition = data.nutrition
        if (nutritionConfig.value) {
          if (typeof data.analyzed_total === 'number' && Number.isFinite(data.analyzed_total)) {
            nutritionConfig.value.analyzed_count = data.analyzed_total
          } else if (!data.cached && !hadNutrition) {
            nutritionConfig.value.analyzed_count = Number(nutritionConfig.value.analyzed_count || 0) + 1
          }
        }
      }
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && error.message === 'HTTP_401') {
        onUnauthorized()
      } else if (!isDisposed() && epoch === getEpoch() && error.name !== 'AbortError') {
        drawerActionError.value = formatError(error)
      }
    } finally {
      if (!isDisposed() && epoch === getEpoch()) {
        delete drawerNutritionLoadingMap[itemId]
        const remaining = Object.keys(drawerNutritionLoadingMap)
        if (!remaining.length) {
          drawerNutritionLoadingId.value = null
        } else if (String(drawerNutritionLoadingId.value) === String(itemId)) {
          const nextKey = remaining[0]
          const numericNext = Number(nextKey)
          drawerNutritionLoadingId.value = Number.isSafeInteger(numericNext) && String(numericNext) === nextKey
            ? numericNext
            : nextKey
        }
      }
    }
  }

  return {
    nutritionConfig,
    nutritionDraft,
    nutritionDraftDirty,
    nutritionSaving,
    nutritionProbing,
    nutritionTesting,
    nutritionBatchLoading,
    nutritionMessage,
    nutritionIsError,
    ollamaTestResult,
    drawerNutritionLoadingId,
    drawerNutritionLoadingMap,
    clearNutritionTransientLoading,
    resetNutritionState,
    loadNutritionConfig,
    probeOllamaModels,
    testOllamaConnection,
    saveNutritionConfig,
    clearNutritionApiKey,
    runBatchNutrition,
    analyzeItemNutrition,
  }
}
