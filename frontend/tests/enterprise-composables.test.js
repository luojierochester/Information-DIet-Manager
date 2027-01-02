import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { ref, reactive, computed } from 'vue'
import { parse, compileStyle } from '@vue/compiler-sfc'
import {
  escapeYamlDoubleQuoted,
  escapeMdLinkText,
  escapeMdLinkUrl,
  buildDietMarkdownDigest,
} from '../src/composables/useMarkdownExport.js'
import { safeExternalHttpUrl } from '../src/composables/useErrorFormatting.js'
import { buildSamplePreviewBundle, useSamplePreview } from '../src/composables/useSamplePreview.js'
import { loadUiPrefs, buildResolvedFontStack, usePreferences, UI_PREFS_KEY } from '../src/composables/usePreferences.js'
import {
  normalizeModelsStatus,
  normalizeDiagnosticsBundle,
  useDiagnosticsAndModels,
} from '../src/composables/useDiagnosticsAndModels.js'
import { useMetabolism } from '../src/composables/useMetabolism.js'
import { useSpotlightState } from '../src/composables/useSpotlightState.js'
import { MESSAGES } from '../src/i18n/messages.js'
import { emptyAnalysis } from '../src/dashboard-data.js'

function loadSfc(relPath) {
  const source = readFileSync(new URL(relPath, import.meta.url), 'utf8')
  const { descriptor, errors } = parse(source, { filename: relPath })
  assert.deepEqual(errors, [], `${relPath} must parse cleanly`)
  const css = descriptor.styles.map(s => s.content).join('\n')
  if (css.trim()) {
    const compiled = compileStyle({ source: css, filename: relPath, id: 'e1-test', scoped: false })
    assert.deepEqual(compiled.errors, [], `${relPath} styles must compile cleanly`)
  }
  return { source, descriptor }
}

const elements = node => (node?.children || []).filter(child => child.type === 1)
const walk = node => [node, ...elements(node).flatMap(walk)]
const attr = (node, name) => node.props?.find(prop => prop.type === 6 && prop.name === name)?.value?.content

test('useMarkdownExport: escapes YAML colons, hashes, quotes, backslashes, newlines, and control characters safely', () => {
  assert.equal(escapeYamlDoubleQuoted('Title: With #Hash & "Quotes"'), '"Title: With #Hash & \\"Quotes\\""')
  assert.equal(escapeYamlDoubleQuoted('Line 1\nLine 2\r\n\tTabbed\\Slash'), '"Line 1\\nLine 2\\r\\n\\tTabbed\\\\Slash"')
  assert.equal(escapeYamlDoubleQuoted('Ctrl\u0000\u001f\u2028End'), '"Ctrl\\u0000\\u001f\\u2028End"')
  assert.equal(escapeYamlDoubleQuoted('true'), '"true"')
  assert.equal(escapeYamlDoubleQuoted('- leading dash'), '"- leading dash"')
})

test('useMarkdownExport: preserves strict null-gap semantics (never fakes zeros) and safe links', () => {
  const md = buildDietMarkdownDigest({
    analysis: {
      window: { processed_count: 4 },
      series: {
        global: {
          dates: ['2026-09-22', '2026-09-23', '2026-09-24'],
          repeat: [0, null, 12.5],
          positive: [100, null, 50],
          neutral: [0, null, 50],
          negative: [0, null, 0],
        },
      },
    },
    metabolism: {
      rings: {
        deep_signal: { score: null, target: 50 },
        focus_calm: { score: 88.5, target: 80 },
        perspective_entropy: { score: null, target: 40 },
      },
    },
    topicBreakdown: [{ id: 'learning', label: 'Learning: Deep #Notes', count: 4, countPct: 100, dwellPct: null }],
    digestionStats: { hasDwell: false, deepCount: 0, continueCount: 0, totalDwellText: '' },
    archetype: { badge: 'Calm: "Whole" #1\nLine2', headline: 'Balanced | intake\nwith care' },
    recordsItems: [
      { id: 1, title: 'Malicious Link', url: 'javascript:alert(1)', attention: { total_dwell_ms: 240000, max_scroll_pct: 90 } },
      { id: 2, title: 'Safe Deep Essay', url: 'https://essay.example.invalid/read', attention: { total_dwell_ms: 240000, max_scroll_pct: 90 }, curation: { starred: true } },
    ],
    windowDays: 7,
    crossBridgeCount: null,
    lang: 'en',
    date: '2026-09-24',
    isSample: false,
  })

  // Frontmatter must open and close cleanly with escaped strings and explicit nulls
  assert.ok(md.startsWith('---\n'))
  const fmEnd = md.indexOf('\n---\n', 4)
  assert.ok(fmEnd > 4, 'YAML frontmatter closing delimiter required')
  const frontmatter = md.slice(4, fmEnd)
  assert.ok(frontmatter.includes('summary_label: "Calm: \\"Whole\\" #1\\nLine2"'))
  assert.ok(frontmatter.includes('top_topic: "Learning: Deep #Notes"'))
  assert.ok(frontmatter.includes('deep_reading_pct: null'), 'Missing deep_signal must serialize as null, never 0')
  assert.ok(frontmatter.includes('focus_stability_pct: 88.5'))
  assert.ok(frontmatter.includes('topic_breadth_pct: null'), 'Missing perspective_entropy must serialize as null, never 0')
  assert.ok(frontmatter.includes('cross_topic_bridges: null'))
  assert.equal(frontmatter.includes('active_dwell:'), false, 'Unmeasured dwell must be omitted from YAML')

  // Body preserves N/A for missing rings and unobserved gap days, and blocks javascript: URLs
  const body = md.slice(fmEnd + 5)
  assert.ok(body.includes('| **Deep Reading** | N/A (not observed) |'))
  assert.ok(body.includes('| 2026-09-23 | N/A | N/A | N/A | N/A |'), 'Unobserved day must keep N/A, never 0%')
  assert.ok(body.includes('| 2026-09-22 | 0% | 100% | 0% | 0% |'), 'True zero must remain 0%')
  assert.equal(body.includes('javascript:alert(1)'), false, 'Unsafe non-HTTP(S) URLs must never appear as Markdown links')
  assert.ok(body.includes('★ [Safe Deep Essay](https://essay.example.invalid/read)'))
})

test('useMarkdownExport: defends against adversarial Obsidian link injection, Wikipedia parens, and aligns body/frontmatter rounding', () => {
  assert.equal(
    escapeMdLinkText('Note](obsidian://open?vault=x) [Real\u2028Line|Pipe\\Slash'),
    'Note\\](obsidian://open?vault=x) \\[Real Line\\|Pipe\\\\Slash'
  )
  assert.equal(
    escapeMdLinkUrl('https://example.com/a)[Click](obsidian://x'),
    'https://example.com/a%29[Click]%28obsidian://x'
  )
  assert.equal(
    escapeMdLinkUrl('https://en.wikipedia.org/wiki/Rust_(programming_language)'),
    'https://en.wikipedia.org/wiki/Rust_%28programming_language%29'
  )
  assert.equal(escapeMdLinkUrl('obsidian://open?vault=x'), '')
  assert.equal(escapeMdLinkUrl('javascript:alert(1)'), '')

  const md = buildDietMarkdownDigest({
    analysis: { window: { processed_count: 3 } },
    metabolism: {
      rings: {
        deep_signal: { score: 78.46, target: 50 },
        focus_calm: { score: 86.24, target: 80 },
        perspective_entropy: { score: 74.99, target: 40 },
      },
    },
    recordsItems: [
      {
        id: 10,
        title: 'Note](obsidian://open?vault=x) [Real',
        url: 'https://example.com/a)[Click](obsidian://x',
        attention: { total_dwell_ms: 240000, max_scroll_pct: 90 },
      },
      {
        id: 11,
        title: 'Rust Wiki Guide',
        url: 'https://en.wikipedia.org/wiki/Rust_(programming_language)',
        attention: { total_dwell_ms: 240000, max_scroll_pct: 88 },
      },
      {
        id: 12,
        title: 'Pending](obsidian://hook?a=1) [Halfway',
        url: 'https://example.com/b)_(test',
        attention: { total_dwell_ms: 90000, max_scroll_pct: 52 },
      },
    ],
    windowDays: 7,
    lang: 'en',
    date: '2026-09-24',
  })

  // Consistent 1-decimal rounding between frontmatter and Markdown body
  assert.ok(md.includes('deep_reading_pct: 78.5'))
  assert.ok(md.includes('| **Deep Reading** | 78.5% |'))
  assert.ok(md.includes('focus_stability_pct: 86.2'))
  assert.ok(md.includes('| **Focus Stability** | 86.2% |'))
  assert.ok(md.includes('topic_breadth_pct: 75'))
  assert.ok(md.includes('| **Topic Breadth** | 75% |'))

  // Adversarial titles and URLs cannot inject unescaped Obsidian links
  assert.ok(md.includes('- [Note\\](obsidian://open?vault=x) \\[Real](https://example.com/a%29[Click]%28obsidian://x)'))
  assert.equal(md.includes('[Note](obsidian://open?vault=x)'), false)
  assert.equal(md.includes('[Click](obsidian://x)'), false)
  assert.ok(md.includes('- [Rust Wiki Guide](https://en.wikipedia.org/wiki/Rust_%28programming_language%29)'))
  assert.ok(md.includes('- [ ] [Pending\\](obsidian://hook?a=1) \\[Halfway](https://example.com/b%29_%28test)'))
})

test('safeExternalHttpUrl: blocks Sample Preview and RFC 2606 .invalid hosts while preserving valid HTTP(S)', () => {
  assert.equal(safeExternalHttpUrl('https://example.com/essay'), 'https://example.com/essay')
  assert.equal(safeExternalHttpUrl('https://example.com/essay', { isSample: true }), '')
  assert.equal(safeExternalHttpUrl('https://cinema.example.invalid/kurosawa'), '')
  assert.equal(safeExternalHttpUrl('https://invalid/root'), '')
  assert.equal(safeExternalHttpUrl('https://cinema.example.invalid./kurosawa'), '')
  assert.equal(safeExternalHttpUrl('javascript:alert(1)'), '')
  assert.equal(safeExternalHttpUrl('https://user:pass@example.com/private'), '')
})

test('useSamplePreview: strictly client-side synthetic markers, RFC 2606 .invalid URLs, and honest null-gap day', () => {
  const langRef = ref('zh')
  const preview = useSamplePreview(langRef)
  assert.equal(preview.samplePreviewActive.value, false, 'Must default to inactive so disconnected state loads no sample data')

  preview.enterSamplePreview()
  assert.equal(preview.samplePreviewActive.value, true)
  const zhBundle = buildSamplePreviewBundle('zh')
  const enBundle = buildSamplePreviewBundle('en')

  for (const bundle of [zhBundle, enBundle]) {
    assert.equal(bundle.isSample, true)
    assert.equal(bundle.synthetic, true)
    assert.equal(bundle.analysis.status, 'ready')
    assert.ok(bundle.records.items.length >= 5)
    assert.ok(bundle.records.items.every(item => new URL(item.url).hostname.endsWith('.invalid')), 'All synthetic URLs must use .invalid domains')
    assert.ok(bundle.analysis.series.global.repeat.includes(null), 'Sample series demonstrates authentic null-gap honesty')
    assert.ok(bundle.metabolism.constellation.nodes.length >= 5)
    assert.ok(bundle.metabolism.constellation.edges.some(edge => edge.bridge))
  }

  preview.exitSamplePreview()
  assert.equal(preview.samplePreviewActive.value, false)
})

test('usePreferences: sanitizes storage values, toggles theme with safe View Transition, and manages density + CJK fallbacks', () => {
  const store = new Map()
  const mockStorage = {
    getItem: key => (store.has(key) ? store.get(key) : null),
    setItem: (key, val) => store.set(key, String(val)),
  }
  store.set(UI_PREFS_KEY, JSON.stringify({
    lang: 'en',
    isLightMode: true,
    themeColor: 'not-a-hex',
    fontFamily: 'EvilFont',
    density: 'invalid-density',
    ambientMotion: false,
    dietMode: 'unknown_mode',
  }))

  const loaded = loadUiPrefs(mockStorage)
  assert.equal(loaded.lang, 'en')
  assert.equal(loaded.isLightMode, true)
  assert.equal(loaded.themeColor, '#6c8bb8')
  assert.equal(loaded.density, 'comfortable')
  assert.equal(loaded.ambientMotion, false)
  assert.equal(loaded.dietMode, 'balanced')

  const stack = buildResolvedFontStack('Helvetica, Arial, sans-serif')
  assert.ok(stack.includes('Noto Sans CJK SC') && stack.includes('Source Han Sans SC') && stack.includes('WenQuanYi Micro Hei'))

  const classes = new Set()
  const mockDoc = {
    documentElement: {
      lang: '',
      dataset: {},
      classList: { toggle: (name, force) => (force ? classes.add(name) : classes.delete(name)) },
    },
    startViewTransition: fn => { fn(); return { ready: Promise.resolve(), finished: Promise.resolve() } },
  }
  let reducedMotion = false
  const mockWin = { matchMedia: () => ({ matches: reducedMotion }) }

  const prefs = usePreferences({ storage: mockStorage, doc: mockDoc, win: mockWin })
  assert.equal(prefs.settings.isLightMode, true)
  prefs.toggleTheme()
  assert.equal(prefs.settings.isLightMode, false)
  reducedMotion = true
  prefs.toggleTheme()
  assert.equal(prefs.settings.isLightMode, true)

  prefs.setDensity('compact')
  assert.equal(prefs.settings.density, 'compact')
  prefs.toggleDensity()
  assert.equal(prefs.settings.density, 'comfortable')
})

test('useDiagnosticsAndModels: normalizes contract responses and fails gracefully on missing endpoints', async () => {
  const normalizedModels = normalizeModelsStatus({
    engine_tier: 'ollama_hybrid',
    models_dir: '/local/models',
    onnx_runtime_available: true,
    installed_onnx: [{ task: 'embedding', filename: 'bge-int8.onnx', valid: true, size_mb: 32.46, has_tokenizer: true, has_id2label: false }],
    ollama: { configured: true, reachable: true, endpoint: 'http://127.0.0.1:11434', active_model: 'qwen2.5:3b', installed_models: ['qwen2.5:3b'] },
    recommended_catalog: [{ id: 'qwen3b', name: 'Qwen 2.5 3B', runtime: 'ollama', task: 'nutrition', approx_size_mb: 1900, min_ram_gb: 8, command: 'ollama pull qwen2.5:3b', installed: true }],
  })
  assert.equal(normalizedModels.engineTier, 'ollama_hybrid')
  assert.equal(normalizedModels.installedOnnx[0].sizeMb, 32.5)
  assert.equal(normalizedModels.recommendedCatalog[0].command, 'ollama pull qwen2.5:3b')

  const normalizedDiag = normalizeDiagnosticsBundle({
    bundle_version: 1,
    generated_at: '2026-09-24T14:00:00Z',
    app_version: '0.5.0',
    platform: { os: 'Windows', python_version: '3.12.8', arch: 'AMD64' },
    database: {
      schema_version: 5,
      journal_mode: 'wal',
      item_count: 12,
      visit_count: 34,
      feed_session_count: 3,
      sidecars: { fts5: true, curation: true, nutrition: false, diet_mode: true },
    },
    engine: { tier: 'onnx_local', onnx_runtime_available: true, ollama_configured: false },
    recent_errors: [],
    privacy_guarantees: {
      contains_urls: false,
      contains_titles: false,
      contains_tokens: false,
      contains_user_paths: false,
    },
  })
  assert.equal(normalizedDiag.bundleVersion, '1')
  assert.equal(normalizedDiag.generatedAt, '2026-09-24T14:00:00Z')
  assert.equal(normalizedDiag.database.itemCount, 12)
  assert.deepEqual(normalizedDiag.database.sidecars, { fts5: true, curation: true, nutrition: false, diet_mode: true })
  assert.deepEqual(normalizedDiag.privacyGuarantees, {
    contains_urls: false,
    contains_titles: false,
    contains_tokens: false,
    contains_user_paths: false,
  })
  assert.equal(normalizedDiag.engine.tier, 'onnx_local')

  // Graceful failure when backend returns 404 + clipboard error surfacing on copy failure
  const connected = ref(true)
  const maintenance = ref(false)
  const t = computed(() => MESSAGES.en)
  const mockApi = {
    getModelsStatus: async () => { const err = new Error('HTTP_404'); err.status = 404; throw err },
    getDiagnosticsBundle: async () => ({
      data: {
        bundle_version: 1,
        generated_at: '2026-09-24T14:00:00Z',
        app_version: '0.5.0',
        platform: { os: 'Windows', python_version: '3.12.8', arch: 'AMD64' },
        database: { schema_version: 1, journal_mode: 'wal', item_count: 0, visit_count: 0, feed_session_count: 0, sidecars: { fts5: false, curation: false, nutrition: false, diet_mode: false } },
        engine: { tier: 'heuristic_only', onnx_runtime_available: false, ollama_configured: false },
        recent_errors: [],
        privacy_guarantees: { contains_urls: false, contains_titles: false, contains_tokens: false, contains_user_paths: false },
      },
    }),
  }
  const hub = useDiagnosticsAndModels({
    getApi: () => mockApi,
    connected,
    maintenance,
    getEpoch: () => 1,
    isDisposed: () => false,
    t,
    formatError: () => 'failed',
    onUnauthorized: () => { throw new Error('Should not trigger unauthorized on 404') },
  })

  const res = await hub.loadModelsStatus()
  assert.equal(res, null)
  assert.equal(hub.modelsError.value, MESSAGES.en.modelHubUnavailable)
  assert.equal(hub.modelsLoading.value, false)

  const diag = await hub.fetchDiagnosticsBundle()
  assert.equal(diag.appVersion, '0.5.0')
  assert.equal(hub.diagnosticsError.value, '')

  // In Node test env (no document/navigator.clipboard), copyTextToClipboard returns false -> surfaces diagnosticsError
  const copied = await hub.copyDiagnosticsJson()
  assert.equal(copied, false)
  assert.equal(hub.diagnosticsCopied.value, false)
  assert.equal(hub.diagnosticsError.value, MESSAGES.en.diagnosticsCopyFailed)

  hub.resetDiagnosticsAndModels()
  assert.equal(hub.diagnosticsBundle.value, null)
})

test('useMetabolism: ambient auto-metabolism only fires when connected + ready + total increased, and never triggers analysis', async () => {
  const connected = ref(false)
  const maintenance = ref(false)
  const analysis = ref(emptyAnalysis('not_requested'))
  const analysisOptions = reactive({ days: 7, timezone: 'utc', cacheMode: 'force' })
  const settings = reactive({ dietMode: 'balanced' })
  const t = computed(() => MESSAGES.zh)
  let epoch = 1
  const calls = []
  const mockApi = {
    get: async path => {
      calls.push(path)
      return {
        data: {
          generated_at: 1000,
          window_days: 7,
          diet_mode: { mode: 'balanced' },
          rings: { deep_signal: { score: 50, target: 50 }, focus_calm: { score: 80, target: 80 }, perspective_entropy: { score: 40, target: 40 } },
          circadian_hours: Array.from({ length: 24 }, (_, hour) => ({ hour, item_count: 0, visit_count: 0, dwell_ms: 0, deep_dwell_ms: 0, feed_dwell_ms: 0 })),
          constellation: { dim: 256, node_count: 0, edge_count: 0, cross_domain_bridges: 0, nodes: [], edges: [] },
          serendipity: [],
        },
      }
    },
  }

  const hasActiveFilters = ref(false)
  const metab = useMetabolism({
    getApi: () => mockApi,
    connected,
    maintenance,
    analysis,
    analysisOptions,
    settings,
    t,
    getEpoch: () => epoch,
    isDisposed: () => false,
    formatError: () => 'err',
    onUnauthorized: () => {},
    hasActiveFilters,
    ambientDebounceMs: 20,
  })

  // Must not trigger when disconnected or not ready
  assert.equal(metab.observeBackgroundTotal({ prevTotal: 2, nextTotal: 5, epoch }), false)
  connected.value = true
  assert.equal(metab.observeBackgroundTotal({ prevTotal: 2, nextTotal: 5, epoch }), false)

  // Filtered Spotlight state must neither record a filtered baseline nor trigger bogus +N stale counts
  analysis.value = { ...emptyAnalysis('ready'), status: 'ready' }
  hasActiveFilters.value = true
  metab.markSnapshotBaseline(2)
  assert.equal(metab.snapshotBaselineTotal.value, null)
  assert.equal(metab.observeBackgroundTotal({ prevTotal: 2, nextTotal: 10, epoch }), false)
  assert.equal(metab.snapshotNewCount.value, 0)
  hasActiveFilters.value = false

  // Now analysis is ready & unfiltered -> increasing total schedules debounced silent metabolism refresh
  metab.markSnapshotBaseline(10)
  assert.equal(metab.observeBackgroundTotal({ prevTotal: 10, nextTotal: 10, epoch }), false)
  assert.equal(metab.observeBackgroundTotal({ prevTotal: 10, nextTotal: 12, epoch }), true)
  assert.equal(metab.snapshotNewCount.value, 2)

  await new Promise(resolve => setTimeout(resolve, 45))
  assert.deepEqual(calls, ['/dashboard/metabolism'], 'Ambient auto-metabolism must only refresh /dashboard/metabolism, never visualization')

  // Resetting (e.g. snapshot expiration or disconnect) clears stale count cleanly
  metab.resetMetabolismState()
  assert.equal(metab.snapshotNewCount.value, 0)
})

test('useSpotlightState: loadSimilarRecords aborts in-flight requests on supersede, clearSpotlightTransient, filter apply/clear, and modal close', async () => {
  const connected = ref(true)
  const samplePreviewActive = ref(false)
  const sampleRecords = computed(() => ({ items: [] }))
  const maintenance = ref(false)
  const showSpotlight = ref(true)
  const signals = []
  const resolvers = []
  const mockApi = {
    get: (_path, { signal }) => new Promise((resolve, reject) => {
      signals.push(signal)
      signal.addEventListener('abort', () => {
        const err = new Error('Aborted')
        err.name = 'AbortError'
        reject(err)
      })
      resolvers.push(resolve)
    }),
  }

  const spot = useSpotlightState({
    getApi: () => mockApi,
    connected,
    samplePreviewActive,
    sampleRecords,
    maintenance,
    showSpotlight,
    sourceLabel: s => s,
    fetchRecords: async () => ({ ok: true, error: null }),
    getEpoch: () => 1,
    isDisposed: () => false,
    formatError: () => 'err',
    onUnauthorized: () => {},
  })

  const first = spot.loadSimilarRecords(10)
  assert.equal(spot.similarLoading.value, true)
  assert.equal(signals.length, 1)
  assert.equal(signals[0].aborted, false)

  // Calling loadSimilarRecords again aborts first request and supersedes cleanly
  const second = spot.loadSimilarRecords(20)
  assert.equal(signals[0].aborted, true)
  assert.equal(signals.length, 2)
  assert.equal(signals[1].aborted, false)

  // clearSpotlightTransient aborts the second request
  spot.clearSpotlightTransient()
  assert.equal(signals[1].aborted, true)
  assert.equal(spot.similarLoading.value, false)
  await Promise.all([first, second])

  // Closing Spotlight aborts an in-flight similar request
  const third = spot.loadSimilarRecords(30)
  assert.equal(signals.length, 3)
  showSpotlight.value = false
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(signals[2].aborted, true)
  await third
})

test('FRX & Enterprise SFC contracts: OnboardingWelcomeCard, DietNarrativeReceipt Markdown button, PreferencesModal Model Hub & Diagnostics, and modular App.vue size', () => {
  const welcome = loadSfc('../src/components/OnboardingWelcomeCard.vue')
  const welcomeIds = walk(welcome.descriptor.template.ast).map(n => attr(n, 'data-testid')).filter(Boolean)
  for (const id of ['onboarding-welcome-card', 'welcome-contrast-pill', 'welcome-connect-btn', 'welcome-sample-btn']) {
    assert.ok(welcomeIds.includes(id), `OnboardingWelcomeCard must own ${id}`)
  }

  const receipt = loadSfc('../src/components/DietNarrativeReceipt.vue')
  const receiptIds = walk(receipt.descriptor.template.ast).map(n => attr(n, 'data-testid')).filter(Boolean)
  for (const id of ['copy-diet-brief', 'export-diet-markdown', 'export-diet-card']) {
    assert.ok(receiptIds.includes(id), `DietNarrativeReceipt must own ${id}`)
  }

  const prefs = loadSfc('../src/components/PreferencesModal.vue')
  const prefIds = walk(prefs.descriptor.template.ast).map(n => attr(n, 'data-testid')).filter(Boolean)
  for (const id of [
    'density-toggle', 'model-hub-panel', 'refresh-models-status', 'diagnostics-panel',
    'copy-diagnostics', 'download-diagnostics', 'pref-engine-advanced', 'pref-vault-diagnostics',
    'ollama-custom-url-toggle', 'test-ollama', 'copy-ollama-pull', 'ollama-status-card',
  ]) {
    assert.ok(prefIds.includes(id), `PreferencesModal must own ${id}`)
  }
  assert.ok(prefs.source.includes('summary:not([tabindex="-1"])'), 'PreferencesModal focus trap must include collapsible <summary> disclosures')

  const app = loadSfc('../src/App.vue')
  const appLineCount = app.source.split(/\r?\n/).length
  assert.ok(appLineCount < 1600, `App.vue should be modularized below 1,600 lines (got ${appLineCount})`)
  assert.ok(walk(app.descriptor.template.ast).some(n => n.tag === 'OnboardingWelcomeCard'), 'App.vue must mount OnboardingWelcomeCard')
})

test('useNutritionSidecar: filters embedding models, probes custom loopback endpoint without persisting, and handles live /nutrition/ollama/test status codes', async () => {
  const {
    useNutritionSidecar,
    isOllamaEmbeddingModel,
    partitionOllamaModels,
    formatOllamaTestResultMessage,
  } = await import('../src/composables/useNutritionSidecar.js')

  assert.equal(isOllamaEmbeddingModel('nomic-embed-text:latest'), true)
  assert.equal(isOllamaEmbeddingModel('bge-m3:latest'), true)
  assert.equal(isOllamaEmbeddingModel('mxbai-embed-large'), true)
  assert.equal(isOllamaEmbeddingModel('qwen2.5:3b'), false)
  assert.equal(isOllamaEmbeddingModel('gemma3:4b'), false)

  const partitioned = partitionOllamaModels(
    ['nomic-embed-text:latest', 'gemma3:4b', 'bge-m3', 'qwen2.5:3b'],
    'qwen2.5:3b'
  )
  assert.deepEqual(partitioned.chatModels, ['qwen2.5:3b', 'gemma3:4b'])
  assert.deepEqual(partitioned.embeddingModels, ['nomic-embed-text:latest', 'bge-m3'])
  assert.equal(partitioned.recommended, 'qwen2.5:3b')

  const connected = ref(true)
  const maintenance = ref(false)
  const records = reactive({ items: [] })
  const settings = reactive({ lang: 'en' })
  const t = computed(() => MESSAGES.en)
  const drawerActionError = ref('')
  const calls = []
  const mockApi = {
    get: async (path, options) => {
      calls.push({ method: 'GET', path, options })
      return {
        data: {
          provider: 'disabled',
          enabled: false,
          ollama_detected: true,
          ollama_models: ['nomic-embed-text:latest', 'qwen3:4b'],
          recommended_ollama_model: 'qwen3:4b',
          ollama_probe_endpoint: options?.params?.ollama_endpoint || 'http://127.0.0.1:11434',
        },
      }
    },
    post: async (path, body, options) => {
      calls.push({ method: 'POST', path, body, options })
      return {
        data: {
          ok: true,
          status_code: 'ready',
          reachable: true,
          endpoint: body.base_url || 'http://127.0.0.1:11434',
          model: body.model || 'qwen3:4b',
          model_installed: true,
          installed_models: ['nomic-embed-text:latest', 'qwen3:4b'],
          recommended_model: 'qwen3:4b',
          latency_ms: 342,
          experimental: true,
        },
      }
    },
  }

  const sidecar = useNutritionSidecar({
    getApi: () => mockApi,
    connected,
    maintenance,
    records,
    settings,
    t,
    drawerActionError,
    getEpoch: () => 1,
    isDisposed: () => false,
    formatError: () => 'err',
    onUnauthorized: () => { throw new Error('Unexpected 401') },
  })

  // Default provider stays disabled; selecting draft ollama & probing never saves/enables
  assert.equal(sidecar.nutritionDraft.provider, 'disabled')
  sidecar.nutritionDraft.provider = 'ollama'
  sidecar.nutritionDraft.baseUrl = 'http://127.0.0.1:19999'
  await sidecar.probeOllamaModels()
  assert.equal(calls[0].method, 'GET')
  assert.equal(calls[0].options.params.probe_ollama, true)
  assert.equal(calls[0].options.params.ollama_endpoint, 'http://127.0.0.1:19999')
  assert.equal(sidecar.nutritionConfig.value.provider, 'disabled', 'Probe must never silently enable Ollama')
  assert.equal(sidecar.nutritionDraft.model, 'qwen3:4b', 'Auto-selects recommended chat model over default placeholder')

  // Live test calls POST /nutrition/ollama/test with 15s timeout and never mutates saved config
  const testRes = await sidecar.testOllamaConnection()
  assert.equal(calls[1].method, 'POST')
  assert.equal(calls[1].path, '/nutrition/ollama/test')
  assert.equal(calls[1].options.timeoutMs, 15000)
  assert.equal(testRes.ok, true)
  assert.equal(testRes.latencyMs, 342)
  assert.ok(formatOllamaTestResultMessage(testRes, MESSAGES.en).includes('342 ms'))
  assert.ok(formatOllamaTestResultMessage({ ok: false, statusCode: 'inference_timeout' }, MESSAGES.zh).includes('超时'))
  assert.ok(formatOllamaTestResultMessage({ ok: false, statusCode: 'model_not_installed', model: 'foo:1b' }, MESSAGES.en).includes('foo:1b'))

  // Editing draft model clears stale test result cleanly
  sidecar.nutritionDraft.model = 'gemma3:4b'
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(sidecar.ollamaTestResult.value, null)
})

test('Round 23 P0 reliability: useVaultAndEngine maintenance unlock & formatError, useSpotlightState snapshot auto-close, useMarkdownExport failed download guard', async () => {
  const { useVaultAndEngine } = await import('../src/composables/useVaultAndEngine.js')
  const { formatRequestError } = await import('../src/composables/useErrorFormatting.js')
  const { useMarkdownExport } = await import('../src/composables/useMarkdownExport.js')

  // 1. useVaultAndEngine: epoch change during in-flight action must ALWAYS unlock maintenance & activeMaintenanceOp;
  // HTTP 409 error formats via formatError; deleteRecord URL-encodes id.
  let epoch = 1
  const connected = ref(true)
  const maintenance = ref(false)
  const maintenanceMessage = ref('')
  const connectionMessage = ref('')
  const records = reactive({ items: [{ id: '42/bad?x=1' }] })
  const analysisOptions = reactive({ days: 7, timezone: 'utc', cacheMode: 'force' })
  const t = computed(() => MESSAGES.zh)
  const apiCalls = []
  let resolveSlowReindex
  const mockApi = {
    post: async (path, body, opts) => {
      apiCalls.push({ method: 'POST', path, body, opts })
      if (path === '/embeddings/reindex') {
        await new Promise(r => { resolveSlowReindex = r })
        return { data: { reindexed: 1, model: 'm', dim: 256 } }
      }
      return { data: {} }
    },
    get: async path => {
      apiCalls.push({ method: 'GET', path })
      const err = new Error('HTTP_409')
      err.status = 409
      throw err
    },
    delete: async path => {
      apiCalls.push({ method: 'DELETE', path })
      return { data: { deleted: true } }
    },
  }
  const hadWindow = Object.hasOwn(globalThis, 'window')
  const origWindow = globalThis.window
  globalThis.window = { confirm: () => true }
  try {
    const vault = useVaultAndEngine({
      getApi: () => mockApi,
      connected,
      maintenance,
      maintenanceMessage,
      connectionMessage,
      records,
      analysisOptions,
      t,
      getEpoch: () => epoch,
      isDisposed: () => false,
      formatError: err => formatRequestError(err, t.value),
      onUnauthorized: () => { throw new Error('Unexpected 401') },
      resetData: () => {},
      afterMutationRefresh: async () => {},
    })

    const reindexPromise = vault.reindexEmbeddings()
    assert.equal(maintenance.value, true)
    assert.equal(vault.activeMaintenanceOp.value, 'reindex')
    // Simulate epoch change mid-flight (e.g. disconnect/reset)
    epoch = 2
    resolveSlowReindex()
    await reindexPromise
    assert.equal(maintenance.value, false, 'maintenance lock MUST release even if epoch changed mid-flight')
    assert.equal(vault.activeMaintenanceOp.value, '', 'activeMaintenanceOp MUST clear in finally')

    // HTTP 409 backup failure surfaces specific formatError(error) instead of generic failedOperation
    await vault.downloadBackup()
    assert.equal(maintenance.value, false)
    assert.equal(maintenanceMessage.value, MESSAGES.zh.errorHttp409)

    // deleteRecord encodes special characters in id
    await vault.deleteRecord('42/bad?x=1')
    assert.equal(apiCalls.at(-1).path, '/items/42%2Fbad%3Fx%3D1')
  } finally {
    if (hadWindow) globalThis.window = origWindow
    else delete globalThis.window
  }

  // 2. useSpotlightState: snapshot applyRecordFilters closes Spotlight on success, stays open on failure
  let closedCount = 0
  let fetchOk = true
  const spot = useSpotlightState({
    getApi: () => mockApi,
    connected: ref(true),
    samplePreviewActive: ref(false),
    sampleRecords: ref({ items: [] }),
    maintenance: ref(false),
    showSpotlight: ref(true),
    sourceLabel: () => 'plugin',
    fetchRecords: async () => ({ ok: fetchOk, error: fetchOk ? null : new Error('fail') }),
    onCloseSpotlight: () => { closedCount++ },
    getEpoch: () => 1,
    isDisposed: () => false,
    formatError: () => 'err',
    onUnauthorized: () => {},
  })
  spot.filterDraft.mode = 'snapshot'
  spot.filterDraft.q = 'rust'
  await spot.applyRecordFilters()
  assert.equal(closedCount, 1, 'Successful snapshot apply must close Spotlight cleanly')
  fetchOk = false
  await spot.applyRecordFilters()
  assert.equal(closedCount, 1, 'Failed snapshot apply must keep Spotlight open')

  // 3. useMarkdownExport: failed download does not fake justExportedMd=true and flags exportMdFailed
  const mdExport = useMarkdownExport({
    dietMode: () => 'balanced',
    metabolism: () => ({ rings: {}, constellation: { nodes: [{ id: 1, category: 'learning' }], edges: [] } }),
    recordsItems: () => [],
    windowDays: () => 7,
    lang: () => 'en',
  })
  const ok = mdExport.downloadMarkdownDigest()
  assert.equal(ok, false, 'Download without DOM document must return false')
  assert.equal(mdExport.justExportedMd.value, false, 'Failed download must never show fake exported confirmation')
  assert.equal(mdExport.exportMdFailed.value, true, 'Failed download must surface exportMdFailed state')
})
