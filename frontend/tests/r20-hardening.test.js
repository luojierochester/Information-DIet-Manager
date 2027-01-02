import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { MESSAGES, DEFAULT_FONT, ALLOWED_FONTS } from '../src/i18n/messages.js'
import { createLocalApi } from '../src/local-api.js'

const readText = relPath => readFileSync(new URL(relPath, import.meta.url), 'utf8')
const readAppSources = () => [
  '../src/App.vue',
  '../src/composables/useErrorFormatting.js',
  '../src/composables/usePreferences.js',
  '../src/composables/useSamplePreview.js',
  '../src/composables/useMarkdownExport.js',
  '../src/composables/useDiagnosticsAndModels.js',
  '../src/composables/useAnalyticsViewModel.js',
  '../src/composables/useNutritionSidecar.js',
  '../src/composables/useSpotlightState.js',
  '../src/composables/useVaultAndEngine.js',
  '../src/composables/useMetabolism.js',
].map(readText).join('\n')

function collectLeafKeys(obj, prefix = '') {
  const keys = []
  for (const [k, v] of Object.entries(obj)) {
    const path = prefix ? `${prefix}.${k}` : k
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      keys.push(...collectLeafKeys(v, path))
    } else {
      keys.push(path)
    }
  }
  return keys.sort()
}

test('i18n ZH/EN leaf keys match 100% and include cross-platform labels + 413/422/429 + digestionLensLabel', () => {
  const zhKeys = collectLeafKeys(MESSAGES.zh)
  const enKeys = collectLeafKeys(MESSAGES.en)
  assert.deepEqual(zhKeys, enKeys, 'ZH and EN message trees must have identical leaf keys')
  for (const required of ['errorHttp413', 'errorHttp422', 'errorHttp429', 'errorHttp429Retry', 'digestionLensLabel']) {
    assert.ok(zhKeys.includes(required), `Missing required i18n key: ${required}`)
    assert.ok(typeof MESSAGES.zh[required] === 'string' && MESSAGES.zh[required].length > 0)
    assert.ok(typeof MESSAGES.en[required] === 'string' && MESSAGES.en[required].length > 0)
  }
  assert.equal(MESSAGES.en.fontOptions.segoe.includes('Windows Native'), false)
  assert.equal(MESSAGES.zh.fontOptions.spatial.includes('微软雅黑'), false)
  assert.ok(DEFAULT_FONT.includes('Noto Sans CJK SC') && DEFAULT_FONT.includes('Source Han Sans SC') && DEFAULT_FONT.includes('WenQuanYi Micro Hei'))
  assert.ok(ALLOWED_FONTS.has(DEFAULT_FONT))
})

test('B1 & B3: App + composables preserve unsaved Ollama draft on probe and reset all loading flags on epoch change', () => {
  const app = readText('../src/App.vue')
  const nutrition = readText('../src/composables/useNutritionSidecar.js')
  const vault = readText('../src/composables/useVaultAndEngine.js')
  assert.ok(nutrition.includes('const nutritionDraftDirty = ref(false)'))
  assert.ok(nutrition.includes("flush: 'sync'"), 'Dirty watcher must flush synchronously to avoid clobbering during config sync')
  assert.ok(nutrition.includes('preserveDraft: true'), 'probeOllamaModels must preserve unsaved nutritionDraft')
  assert.ok(nutrition.includes('forceDraft: true'), 'saveNutritionConfig/clearNutritionApiKey must reset dirty draft')

  const clearBlockMatch = /function clearSecondaryCaches\(\)\s*\{[\s\S]*?\n\}/.exec(app)
  assert.ok(clearBlockMatch, 'clearSecondaryCaches must exist')
  const clearBlock = clearBlockMatch[0]
  assert.ok(clearBlock.includes('clearVaultEngineCaches()'), 'clearSecondaryCaches must reset vault/engine loading flags')
  assert.ok(clearBlock.includes('clearNutritionTransientLoading()'), 'clearSecondaryCaches must reset nutrition loading flags')
  for (const resetLine of ['nutritionSaving.value = false', 'nutritionBatchLoading.value = false', 'drawerNutritionLoadingId.value = null', 'drawerNutritionLoadingMap']) {
    assert.ok(nutrition.includes(resetLine), `useNutritionSidecar must reset ${resetLine}`)
  }
  for (const resetLine of ['pairingsLoading.value = false', "resolvingPairingId.value = ''"]) {
    assert.ok(vault.includes(resetLine), `useVaultAndEngine must reset ${resetLine}`)
  }
})

test('B2: App + composables pass explicit extended timeouts for long local operations', () => {
  const appAll = readAppSources()
  assert.ok(/\/nutrition\/analyze_batch[\s\S]{0,160}timeoutMs:\s*180000/.test(appAll))
  assert.ok(/\/nutrition\/analyze\/\$\{encodeURIComponent\(itemId\)\}[\s\S]{0,160}timeoutMs:\s*90000/.test(appAll))
  assert.ok(/\/embeddings\/reindex[\s\S]{0,120}timeoutMs:\s*120000/.test(appAll))
  assert.ok(/\/dashboard\/visualization[\s\S]{0,120}timeoutMs:\s*90000/.test(appAll))
  const restoreMatches = [...appAll.matchAll(/\/data\/restore[\s\S]{0,180}timeoutMs:\s*120000/g)]
  assert.equal(restoreMatches.length, 2, 'Both replace and merge /data/restore calls must set timeoutMs: 120000')
})

test('B4: RecordsDrawer action buttons stay always interactive in static footer without overlap and focus trap checks computed styles', () => {
  const drawer = readText('../src/components/RecordsDrawer.vue')
  const rowSecondaryBlock = /\.row-action-secondary\s*\{[^}]*\}/.exec(drawer)
  assert.ok(rowSecondaryBlock, '.row-action-secondary CSS rule must exist')
  assert.equal(rowSecondaryBlock[0].includes('visibility: hidden'), false, '.row-action-secondary must not use visibility: hidden')
  assert.equal(rowSecondaryBlock[0].includes('pointer-events: none'), false, '.row-action-secondary must stay clickable without hover-gating')
  assert.ok(rowSecondaryBlock[0].includes('pointer-events: auto'), '.row-action-secondary must keep pointer-events: auto')
  assert.ok(drawer.includes('card-footer-actions'), 'Drawer cards must place action controls in a dedicated static footer')
  assert.ok(drawer.includes('.row-action-secondary:focus-visible'), ':focus-visible must highlight action buttons cleanly')
  assert.equal(
    drawer.includes('.row-action-secondary:not(.is-starred) {\n    display: none;'),
    false,
    'Gallery mode must not use display: none on action buttons'
  )

  for (const rel of ['../src/components/RecordsDrawer.vue', '../src/components/PreferencesModal.vue', '../src/components/SpotlightModal.vue']) {
    const src = readText(rel)
    assert.ok(src.includes("style.visibility !== 'hidden'") && src.includes("style.display !== 'none'"), `${rel} focus trap must filter computed visibility/display`)
  }
})

test('B5 & B8: Concurrent mutation sequencing, Drawer Escape/Ctrl+K cleanup, nutrition counter, and pairing refresh', () => {
  const appAll = readAppSources()
  const drawer = readText('../src/components/RecordsDrawer.vue')
  assert.ok(appAll.includes('let dietModeSeq = 0') && appAll.includes('seq === dietModeSeq'))
  assert.ok(appAll.includes('const curationSeqByItem = new Map()') && appAll.includes('curationSeqByItem.get(itemKey) === seq'))
  assert.ok(appAll.includes('else if (drawerOpen.value)') && appAll.includes('closeRecords({ restoreFocus: false })'))
  assert.ok(appAll.includes('const hadNutrition = Boolean(target?.nutrition)') && appAll.includes('!data.cached && !hadNutrition'))
  assert.ok(appAll.includes('drawerNutritionLoadingMap[itemId] = true'))
  assert.ok(appAll.includes('pendingPairings.value = pendingPairings.value.filter(req => req.requestId !== requestId)'))
  assert.ok(appAll.includes('loadPendingPairings({ preserveMessage: true, force: true })'))
  assert.ok(drawer.includes('expandedNutritionId.value = null') && drawer.includes('delete expandedSkims[key]'))
})

test('B6: Honest snapshot window & scope disclosure in DietNarrativeReceipt and analytics view-model', () => {
  const appAll = readAppSources()
  const receipt = readText('../src/components/DietNarrativeReceipt.vue')
  assert.ok(appAll.includes('const snapshotWindowDays = computed('))
  assert.ok(appAll.includes("t.value.echoNoRepeats.replace('{days}', snapshotWindowDays.value)"))
  assert.ok(appAll.includes(':has-active-filters="hasActiveFilters"'))
  assert.ok(receipt.includes('const effectiveWindowDays = computed('))
  assert.ok(receipt.includes('hasActiveFilters: { type: Boolean, default: false }'))
  assert.ok(receipt.includes('deepSubWithScope') && receipt.includes('digestionStats.value.scopeText'))
})

test('B7: 429 HTTP-date Retry-After parsing, Spotlight error surfacing, and import-file reset', async () => {
  const futureDate = new Date(Date.now() + 25000).toUTCString()
  const key = 'b'.repeat(43)
  const api = createLocalApi('http://127.0.0.1:8000', async url => {
    if (url.endsWith('/session')) return Response.json({ role: 'admin' })
    return new Response('rate limit', { status: 429, headers: { 'Retry-After': futureDate } })
  })
  await api.pair(key)
  await assert.rejects(
    api.get('/items'),
    err => err.message === 'HTTP_429' && err.status === 429 && Number.isInteger(err.retryAfterSeconds) && err.retryAfterSeconds >= 1 && err.retryAfterSeconds <= 30
  )

  const appAll = readAppSources()
  const spotlight = readText('../src/components/SpotlightModal.vue')
  const prefs = readText('../src/components/PreferencesModal.vue')
  assert.ok(appAll.includes("msg === 'HTTP_413'") && appAll.includes("msg === 'HTTP_422'") && appAll.includes("msg === 'HTTP_429'"))
  assert.ok(appAll.includes('similarError.value = formatError(error)'))
  assert.ok(/async function runLiveSearchPreview\(\)[\s\S]{0,650}rankedLoading\.value = true/.test(appAll))
  assert.ok(spotlight.includes('data-testid="spotlight-similar-error"'))
  assert.ok(prefs.includes('ref="importInputRef"') && prefs.includes('importInputRef.value.value = \'\''))
})

test('A1-A5: Cross-platform macOS/Linux fonts, IME guards, Ctrl/Cmd+K, CSS mask, canvas roundRect fallback, and E2E teardown', () => {
  const appAll = readAppSources()
  const styleCss = readText('../src/style.css')
  const glassCss = readText('../src/styles/liquid-glass.css')
  const receipt = readText('../src/components/DietNarrativeReceipt.vue')
  const drawer = readText('../src/components/RecordsDrawer.vue')
  const spotlight = readText('../src/components/SpotlightModal.vue')
  const prefs = readText('../src/components/PreferencesModal.vue')
  const e2e = readText('./lifecycle.e2e.cjs')

  // A1: Portable Python detection, SIGTERM->SIGKILL, listening guard, temp cleanup, Meta+k
  assert.ok(e2e.includes('function resolvePythonExecutable()') && e2e.includes("'python3'"))
  assert.ok(e2e.includes('server.listening'))
  assert.ok(e2e.includes("child.kill('SIGTERM')") && e2e.includes("child.kill('SIGKILL')"))
  assert.ok(e2e.includes('fs.rmSync(temp, { recursive: true, force: true })'))
  assert.ok(e2e.includes("press('Meta+k')"))

  // A2: IME composition guards
  assert.ok(drawer.includes('onCurationTagsEnter') && drawer.includes('event.isComposing || event.keyCode === 229'))
  assert.ok(spotlight.includes('function onEscapeKey') && spotlight.includes('event.isComposing || event.keyCode === 229'))
  assert.ok(prefs.includes('function onEscapeKey') && prefs.includes('event.isComposing || event.keyCode === 229'))
  assert.ok(appAll.includes('if (event.isComposing || event.keyCode === 229) return'))

  // A3: Ctrl/Cmd+K modifiers + macOS editable guard
  assert.ok(appAll.includes('!event.altKey && !event.shiftKey'))
  assert.ok(appAll.includes('isEditableTarget(event.target)') && appAll.includes('event.metaKey && !event.ctrlKey'))

  // A4: Linux CJK fallbacks across style.css, usePreferences resolvedFontStack, DietNarrativeReceipt Canvas
  for (const font of ['Noto Sans CJK SC', 'Source Han Sans SC', 'WenQuanYi Micro Hei']) {
    assert.ok(styleCss.includes(font), `style.css missing ${font}`)
    assert.ok(appAll.includes(font), `resolvedFontStack missing ${font}`)
    assert.ok(receipt.includes(font), `DietNarrativeReceipt Canvas fontStack missing ${font}`)
  }

  // A5: unprefixed mask, roundRect fallback, DOM-attached download anchor
  assert.ok(glassCss.includes('mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);'))
  assert.ok(receipt.includes('function drawRoundedRect(') && receipt.includes("typeof ctx.roundRect === 'function'"))
  assert.ok(receipt.includes('document.body.appendChild(link)') && receipt.includes('link.remove()'))
  assert.ok(appAll.includes('document.body.appendChild(link)') && appAll.includes('link.remove()'))
})

test('C2-C7: Unmeasured spectrum exclusion, surrogate-safe monogram, 1-char CJK search, clipboard fallback, live hoveredHourIndex, hidden poll skip', () => {
  const appAll = readAppSources()
  const drawer = readText('../src/components/RecordsDrawer.vue')
  const spotlight = readText('../src/components/SpotlightModal.vue')
  const studio = readText('../src/components/CognitiveMetabolismStudio.vue')
  const receipt = readText('../src/components/DietNarrativeReceipt.vue')
  const prefs = readText('../src/components/PreferencesModal.vue')
  const charts = readText('../src/cyber-charts.js')

  // C2
  assert.ok(drawer.includes('else if (tier === \'steady\') steady++') && drawer.includes('else unmeasured++'))
  assert.ok(drawer.includes('const measuredTotal = tierCounts.value.deep + tierCounts.value.steady + tierCounts.value.skim'))

  // C3
  assert.ok(drawer.includes('if (!Number.isFinite(d.getTime())) return \'unknown\''))
  assert.ok(spotlight.includes('Array.from(src)[0]'))
  assert.ok(studio.includes('hasFiniteScroll'))

  // C4
  assert.ok(appAll.includes('isLiveSearchEligible') && appAll.includes('[\\u3400-\\u9fff\\u3040-\\u30ff\\uac00-\\ud7af]'))
  assert.ok(spotlight.includes('function onSectionEnterKey'))

  // C5
  assert.ok(charts.includes('ResizeObserver') && charts.includes('requestAnimationFrame'))

  // C6
  assert.ok(appAll.includes('function localIsoDate(') && appAll.includes('function legacyCopyText('))
  assert.ok(receipt.includes('copyTextToClipboard') && receipt.includes('localIsoDate'))
  assert.ok(receipt.includes('if (!copied)'))

  // C7
  assert.ok(studio.includes('const hoveredHourIndex = ref(null)'))
  assert.ok(drawer.includes(':aria-label="t.digestionLensLabel"'))
  assert.ok(appAll.includes("document.visibilityState === 'hidden'"))
  assert.ok(prefs.includes('scrollResizeObserver = new ResizeObserver(updateScrollFades)'))
})

test('R20.1 P1 #4, P2 #10, #11, #13: gallery active button guard, nutritionLoadingId key normalization, ready standby resize, and ResizeObserver nextTick guards', () => {
  const appAll = readAppSources()
  const drawer = readText('../src/components/RecordsDrawer.vue')
  const prefs = readText('../src/components/PreferencesModal.vue')
  const spotlight = readText('../src/components/SpotlightModal.vue')
  const charts = readText('../src/cyber-charts.js')

  // P1 #4 (Round 23 P0 #2): Static bottom footer keeps gallery & timeline actions clickable without hover-gating or overlap
  assert.ok(
    drawer.includes('.card-footer-actions') && drawer.includes('pointer-events: auto'),
    'Drawer card footer actions must remain static and clickable without overlap'
  )
  assert.ok(
    drawer.includes('.row-action-secondary:focus-visible'),
    'Action buttons must preserve clear focus-visible affordance'
  )
  assert.ok(drawer.includes('String(props.nutritionLoadingId) === String(id)'))

  // P2 #10: drawerNutritionLoadingId string-vs-number safe comparison & unconditional null clear when remaining is empty
  assert.ok(/if \(!remaining\.length\) \{\s+drawerNutritionLoadingId\.value = null/.test(appAll))
  assert.ok(appAll.includes('String(drawerNutritionLoadingId.value) === String(itemId)'))

  // P2 #11: cyber-charts.js allows 14 visual units, escapes statisticalStructure names, and updates ready-state standby horizons on resize
  assert.ok(charts.includes('truncateCenterLabel(labels.categoryName(category), 14)'))
  assert.equal(charts.includes("lastState.analysis?.status !== 'ready'"), false, 'resizeAll must not skip standby horizon updates when analysis.status === ready')
  assert.ok(charts.includes('hasStandbyHorizon'))

  // P2 #13: PreferencesModal & SpotlightModal re-check props.open and tear down observer after await nextTick()
  const prefsOpenWatch = /watch\(\s*\(\)\s*=>\s*props\.open,[\s\S]*?\n\)/.exec(prefs)
  assert.ok(prefsOpenWatch, 'PreferencesModal open watcher must exist')
  assert.ok(/await nextTick\(\)\s+if \(!props\.open\) return/.test(prefsOpenWatch[0]), 'PreferencesModal must re-check props.open after nextTick')
  assert.ok(/teardownScrollObserver\(\)\s+if \(typeof ResizeObserver/.test(prefsOpenWatch[0]), 'PreferencesModal must call teardownScrollObserver right before creating ResizeObserver')

  const spotOpenWatch = /watch\(\s*\(\)\s*=>\s*props\.open,[\s\S]*?\n\)/.exec(spotlight)
  assert.ok(spotOpenWatch, 'SpotlightModal open watcher must exist')
  assert.ok(/await nextTick\(\)\s+if \(!props\.open\) return/.test(spotOpenWatch[0]), 'SpotlightModal must re-check props.open after nextTick')
  assert.ok(/teardownOverflowObserver\(\)\s+if \(typeof ResizeObserver/.test(spotOpenWatch[0]), 'SpotlightModal must call teardownOverflowObserver right before creating ResizeObserver')
})
