// Optional Sidecar AI Nutritionist composable: configuration, unsaved-draft preservation,
// Ollama probing, API key clearing, batch enrichment, and per-item nutrition cards.
import { ref, reactive, watch } from 'vue'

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
  const nutritionBatchLoading = ref(false)
  const nutritionMessage = ref('')
  const nutritionIsError = ref(false)
  const drawerNutritionLoadingId = ref(null)
  const drawerNutritionLoadingMap = reactive({})

  function clearNutritionTransientLoading() {
    nutritionSaving.value = false
    nutritionBatchLoading.value = false
    for (const k of Object.keys(drawerNutritionLoadingMap)) delete drawerNutritionLoadingMap[k]
    drawerNutritionLoadingId.value = null
  }

  function resetNutritionState() {
    clearNutritionTransientLoading()
    nutritionConfig.value = null
    nutritionMessage.value = ''
    nutritionIsError.value = false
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

  async function loadNutritionConfig(probe = false, { surfaceErrors = false, preserveDraft = false } = {}) {
    const api = getApi()
    if (isDisposed() || !connected.value || !api) return
    const epoch = getEpoch()
    try {
      const { data } = await api.get('/nutrition/config', { params: probe ? { probe_ollama: true } : undefined })
      if (!isDisposed() && epoch === getEpoch()) {
        if (preserveDraft) {
          if (data && typeof data === 'object') nutritionConfig.value = data
        } else {
          syncNutritionDraftFromConfig(data, { forceDraft: false })
        }
      }
    } catch (error) {
      if (!isDisposed() && epoch === getEpoch() && error.message === 'HTTP_401') {
        onUnauthorized()
      } else if (surfaceErrors && !isDisposed() && epoch === getEpoch() && error.name !== 'AbortError') {
        nutritionIsError.value = true
        nutritionMessage.value = formatError(error)
      }
    }
  }

  async function probeOllamaModels() {
    const api = getApi()
    if (isDisposed() || !connected.value || !api || nutritionSaving.value) return
    nutritionSaving.value = true
    nutritionMessage.value = ''
    nutritionIsError.value = false
    const epoch = getEpoch()
    try {
      await loadNutritionConfig(true, { surfaceErrors: true, preserveDraft: true })
      if (!isDisposed() && epoch === getEpoch() && nutritionConfig.value?.ollama_models?.length && !nutritionDraft.model.trim()) {
        nutritionDraft.model = nutritionConfig.value.ollama_models[0]
      }
    } finally {
      if (!isDisposed() && epoch === getEpoch()) nutritionSaving.value = false
    }
  }

  async function saveNutritionConfig() {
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
    nutritionBatchLoading,
    nutritionMessage,
    nutritionIsError,
    drawerNutritionLoadingId,
    drawerNutritionLoadingMap,
    clearNutritionTransientLoading,
    resetNutritionState,
    loadNutritionConfig,
    probeOllamaModels,
    saveNutritionConfig,
    clearNutritionApiKey,
    runBatchNutrition,
    analyzeItemNutrition,
  }
}
