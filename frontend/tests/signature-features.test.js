import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { ref } from 'vue'
import { parse, compileStyle } from '@vue/compiler-sfc'
import {
  computeReadingBalance,
  computeCompassGeometry,
  isDigestionMarkedDone,
  extractDomainMeta,
  resolveContinueTarget,
  selectContinueReadingItems,
} from '../src/composables/useReadingSignature.js'
import { classifyDigestionTier } from '../src/dashboard-data.js'
import { buildSamplePreviewBundle, useSamplePreview } from '../src/composables/useSamplePreview.js'
import { MESSAGES } from '../src/i18n/messages.js'

function loadSfc(relPath) {
  const source = readFileSync(new URL(relPath, import.meta.url), 'utf8')
  const { descriptor, errors } = parse(source, { filename: relPath })
  assert.deepEqual(errors, [], `${relPath} must parse without SFC errors`)
  const css = descriptor.styles.map(s => s.content).join('\n')
  if (css.trim()) {
    const compiled = compileStyle({ source: css, filename: relPath, id: 'sig-test', scoped: false })
    assert.deepEqual(compiled.errors, [], `${relPath} CSS must compile cleanly`)
  }
  return { source, descriptor }
}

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

test('ReadingBalanceCompass: strict null-axis safety when empty or <3 records (never fakes zero)', () => {
  const empty = computeReadingBalance(null, [])
  assert.deepEqual(empty.scores, { depth: null, pace: null, variety: null, revisit: null })
  assert.equal(empty.measuredCount, 0)
  assert.equal(empty.hasPolygon, false)
  assert.equal(empty.summaryKey, 'compassSummaryForming')

  const emptyGeom = computeCompassGeometry(empty.axes)
  assert.equal(emptyGeom.hasPolygon, false)
  assert.equal(emptyGeom.polygonPoints, '')
  assert.ok(emptyGeom.vertices.every(v => v.pointX === null && v.pointY === null))

  // Fewer than 3 records MUST keep revisit === null even if records are starred/revisited
  const tiny = computeReadingBalance(
    { rings: { deep_signal: { score: 72 }, focus_calm: { score: null }, perspective_entropy: { score: NaN } } },
    [
      { id: 1, attention: { visit_count: 4 }, curation: { starred: true } },
      { id: 2, attention: { visit_count: 3 }, is_serendipity_match: true },
    ]
  )
  assert.equal(tiny.scores.depth, 72)
  assert.equal(tiny.scores.pace, null)
  assert.equal(tiny.scores.variety, null)
  assert.equal(tiny.scores.revisit, null, '<3 records must never fabricate a revisit score')
  assert.equal(tiny.measuredCount, 1)
  assert.equal(tiny.hasPolygon, false)

  const tinyGeom = computeCompassGeometry(tiny.axes)
  assert.equal(tinyGeom.hasPolygon, false)
  assert.equal(tinyGeom.polygonPoints, '')
  assert.ok(tinyGeom.vertices[0].pointX !== null && tinyGeom.vertices[0].pointY !== null)
  assert.equal(tinyGeom.vertices[3].pointX, null)
})

test('ReadingBalanceCompass: valid 4-axis computation with canonical and alias payload fields, plus honest 0% vs null', () => {
  const canonical = computeReadingBalance(
    {
      rings: {
        deep_signal: { score: 78.4 },
        focus_calm: { score: 86.2 },
        perspective_entropy: { score: 74.5 },
      },
      serendipity: [{ id: 103 }],
    },
    [
      { id: 101, attention: { visit_count: 2 }, curation: { starred: true } }, // counted once despite both signals
      { id: 102, attention: { visit_count: 1 }, curation: { starred: true } }, // starred
      { id: 103, attention: { visit_count: 1 }, curation: { starred: false } }, // serendipity match
      { id: 104, attention: { visit_count: 1 }, curation: { starred: false } }, // neither
    ]
  )
  assert.deepEqual(canonical.scores, { depth: 78, pace: 86, variety: 75, revisit: 75 })
  assert.equal(canonical.measuredCount, 4)
  assert.equal(canonical.hasPolygon, true)
  assert.equal(canonical.summaryKey, 'compassSummarySteadyBroad')

  const geom = computeCompassGeometry(canonical.axes)
  assert.equal(geom.hasPolygon, true)
  assert.equal(geom.polygonPoints.split(' ').length, 4)

  // Alias fields (deep_ratio_pct / calm_ratio_pct / diversity_pct / serendipity_gems) + honest 0%
  const aliasRes = computeReadingBalance(
    {
      rings: { deep_ratio_pct: 0, calm_ratio_pct: 52, diversity_pct: 64 },
      serendipity_gems: [{ id: 202 }],
    },
    [
      { id: 201, visit_count: 1 },
      { id: 202, visit_count: 1 },
      { id: 203, visit_count: 1 },
      { id: 204, visit_count: 1 },
    ]
  )
  assert.deepEqual(aliasRes.scores, { depth: 0, pace: 52, variety: 64, revisit: 25 })
  assert.equal(aliasRes.summaryKey, 'compassSummaryFastPace')

  // Exactly 3 measured axes -> 3-point polygon, 4th unmeasured axis omitted rather than faked as 0
  const threeAxes = computeReadingBalance(
    { rings: { deep_signal: { score: 65 }, focus_calm: { score: 70 }, perspective_entropy: { score: 55 } } },
    [{ id: 1 }, { id: 2 }]
  )
  assert.equal(threeAxes.scores.revisit, null)
  assert.equal(threeAxes.hasPolygon, true)
  const threeGeom = computeCompassGeometry(threeAxes.axes)
  assert.equal(threeGeom.hasPolygon, true)
  assert.equal(threeGeom.polygonPoints.split(' ').length, 3)

  // Low-score guard: all-zero or low depth+variety (<25) must never claim balanced breadth
  const allZero = computeReadingBalance(
    { rings: { deep_signal: { score: 0 }, focus_calm: { score: 0 }, perspective_entropy: { score: 0 } } },
    [{ id: 1 }, { id: 2 }, { id: 3 }]
  )
  assert.equal(allZero.summaryKey, 'compassSummaryForming')

  const lowDepthAndVariety = computeReadingBalance(
    { rings: { deep_signal: { score: 15 }, focus_calm: { score: 85 }, perspective_entropy: { score: 20 } } },
    [{ id: 1 }, { id: 2 }, { id: 3 }]
  )
  assert.equal(lowDepthAndVariety.summaryKey, 'compassSummaryForming')

  // Mid-range measured axes fall into softened compassSummaryBalanced
  const steadyMid = computeReadingBalance(
    { rings: { deep_signal: { score: 48 }, focus_calm: { score: 72 }, perspective_entropy: { score: 52 } } },
    [{ id: 1 }, { id: 2 }, { id: 3 }]
  )
  assert.equal(steadyMid.summaryKey, 'compassSummaryBalanced')
})

test('ContinueReadingShelf: aligns strictly with classifyDigestionTier === continue (15 <= scroll < 70, dwell >= 30s, excludes deep/media/overrides) and strict max-3 cap', () => {
  const records = [
    // Excluded: scroll < 15
    { id: 1, url: 'https://a.example.com/1', title: 'Too early', attention: { total_dwell_ms: 90_000, max_scroll_pct: 14 } },
    // Excluded: scroll >= 70 (classifies as deep/steady, never continue)
    { id: 2, url: 'https://a.example.com/2', title: 'Reached 70%', attention: { total_dwell_ms: 120_000, max_scroll_pct: 70 } },
    // Excluded: digestion_override >= 90 (numeric)
    { id: 3, url: 'https://a.example.com/3', title: 'Numeric done', attention: { total_dwell_ms: 90_000, max_scroll_pct: 50 }, curation: { digestion_override: 100 } },
    { id: 4, url: 'https://a.example.com/4', title: 'Numeric 90 done', attention: { total_dwell_ms: 90_000, max_scroll_pct: 55 }, digestion_override: 90 },
    // Excluded: backend string override 'deep' / 'dismissed'
    { id: 5, url: 'https://a.example.com/5', title: 'Deep override', attention: { total_dwell_ms: 90_000, max_scroll_pct: 60 }, curation: { digestion_override: 'deep' } },
    { id: 6, url: 'https://a.example.com/6', title: 'Dismissed override', attention: { total_dwell_ms: 90_000, max_scroll_pct: 60 }, curation: { digestion_override: 'dismissed' } },
    // Excluded: null/missing scroll
    { id: 7, url: 'https://a.example.com/7', title: 'Unmeasured scroll', attention: { total_dwell_ms: 90_000, max_scroll_pct: null } },
    // Excluded: dwell < 30s (classifyDigestionTier excludes < 30s skims)
    { id: 8, url: 'https://lowdwell.example.com/8', title: 'Quick jump 64%', attention: { total_dwell_ms: 12_000, max_scroll_pct: 64 } },
    // Excluded: media URL (YouTube / Bilibili never classify as continue)
    { id: 13, url: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ', title: 'Video essay', attention: { total_dwell_ms: 90_000, max_scroll_pct: 40 } },
    // Excluded: long deep read (>=300s && >=45% classifies as deep, not continue)
    { id: 14, url: 'https://deep.example.com/14', title: 'Deep longform 50%', attention: { total_dwell_ms: 320_000, max_scroll_pct: 50 } },
    // Eligible #1 (dwell >= 30s, scroll 15 boundary)
    { id: 9, url: 'https://b.example.com/9', title: 'Boundary 15%', attention: { total_dwell_ms: 45_000, max_scroll_pct: 15 } },
    // Eligible #2 (dwell >= 30s, scroll 62)
    { id: 10, url: 'https://c.example.com/10', title: 'Mid 62%', attention: { total_dwell_ms: 80_000, max_scroll_pct: 62 }, curation: { digestion_override: 50 } },
    // Eligible #3 (dwell >= 30s, scroll 69 -> top rank)
    { id: 11, url: 'https://d.example.com/11', title: 'High 69%', attention: { total_dwell_ms: 60_000, max_scroll_pct: 69 } },
    // Eligible #4 (dwell >= 30s, scroll 46 -> 3rd rank)
    { id: 12, url: 'https://e.example.com/12', title: 'Mid 46%', attention: { total_dwell_ms: 130_000, max_scroll_pct: 46 } },
  ]

  const picked = selectContinueReadingItems(records)
  assert.equal(picked.length, 3, 'Must strictly cap shelf at 3 items')
  assert.deepEqual(picked.map(it => it.id), [11, 10, 12], 'Selects continue-tier items sorted by highest scroll progress')
  assert.equal(picked[0].scrollPct, 69)
  assert.equal(picked[0].dwellLabel, '1m')
  assert.equal(picked[2].dwellLabel, '2m 10s')

  assert.equal(isDigestionMarkedDone({ curation: { digestion_override: 90 } }), true)
  assert.equal(isDigestionMarkedDone({ curation: { digestion_override: 100 } }), true)
  assert.equal(isDigestionMarkedDone({ curation: { digestion_override: 'deep' } }), true)
  assert.equal(isDigestionMarkedDone({ curation: { digestion_override: 'dismissed' } }), true)
  assert.equal(isDigestionMarkedDone({ curation: { digestion_override: 89 } }), false)
  assert.equal(isDigestionMarkedDone({ curation: { digestion_override: null } }), false)

  // Auto-hide condition: 0 eligible items returns empty array
  assert.deepEqual(selectContinueReadingItems(records.slice(0, 10)), [])
})

test('ContinueReadingShelf: safe http/https URL guard rejects javascript:/data:/credentials and routes sample .invalid to drawer', () => {
  assert.deepEqual(resolveContinueTarget('https://example.com/article?id=1'), {
    mode: 'external',
    url: 'https://example.com/article?id=1',
  })
  assert.deepEqual(resolveContinueTarget('http://localhost:8080/doc'), {
    mode: 'external',
    url: 'http://localhost:8080/doc',
  })

  // Unsafe protocols & embedded credentials strictly rejected (never opened externally)
  for (const unsafe of [
    'javascript:alert(1)',
    'JAVASCRIPT:void(0)',
    'data:text/html,<script>alert(1)</script>',
    'vbscript:msgbox(1)',
    'file:///etc/passwd',
    'https://user:secret@example.com/private',
    'not-a-url',
    '',
    null,
  ]) {
    assert.deepEqual(resolveContinueTarget(unsafe), { mode: 'drawer', url: null }, `Must reject unsafe URL: ${unsafe}`)
  }

  // Sample Preview / RFC 2606 .invalid routes to detail drawer instead of broken external tab
  assert.deepEqual(resolveContinueTarget('https://literature.example.invalid/calvino'), {
    mode: 'drawer',
    url: null,
  })
  assert.deepEqual(resolveContinueTarget('https://example.com/real', { isSample: true }), {
    mode: 'drawer',
    url: null,
  })

  assert.deepEqual(extractDomainMeta('https://www.roastery.example.com/notes'), {
    host: 'roastery.example.com',
    monogram: 'R',
  })
  assert.deepEqual(extractDomainMeta('javascript:alert(1)'), { host: '', monogram: '·' })
})

test('Sample Preview integrates both 4-axis Reading Balance Compass and 3-item Continue Reading Shelf with Mark Done state', () => {
  const langRef = ref('zh')
  const preview = useSamplePreview(langRef)
  preview.enterSamplePreview()

  for (const locale of ['zh', 'en']) {
    const bundle = buildSamplePreviewBundle(locale)
    const compass = computeReadingBalance(bundle.metabolism, bundle.records.items)
    assert.equal(compass.measuredCount, 4, `${locale} sample preview must illuminate all 4 compass axes`)
    assert.equal(compass.hasPolygon, true)
    assert.ok(compass.scores.revisit > 0, `${locale} sample preview must have real revisit signal`)

    const shelf = selectContinueReadingItems(bundle.records.items)
    const drawerContinue = bundle.records.items.filter(it => classifyDigestionTier({
      url: it.url,
      dwellMs: it.attention.total_dwell_ms,
      scrollPct: it.attention.max_scroll_pct,
      digestionOverride: it.curation?.digestion_override || null,
    }) === 'continue')
    assert.equal(shelf.length, 3, `${locale} sample preview must populate 3 half-read shelf items`)
    assert.equal(drawerContinue.length, 3, `${locale} Receipt/Drawer continue tier must match shelf count 100%`)
    assert.deepEqual(
      shelf.map(entry => entry.id).sort((a, b) => a - b),
      drawerContinue.map(it => it.id).sort((a, b) => a - b),
      `${locale} shelf and drawer continue IDs must agree 100%`
    )
    assert.ok(shelf.every(entry => resolveContinueTarget(entry.url, { isSample: true }).mode === 'drawer'))
  }

  // Mark Done removes items from the shelf reactively without mutating base bundle
  const initialShelf = selectContinueReadingItems(preview.sampleRecords.value.items)
  assert.equal(initialShelf.length, 3)

  preview.markSampleItemDone(initialShelf[0].id)
  const afterOne = selectContinueReadingItems(preview.sampleRecords.value.items)
  assert.equal(afterOne.length, 2)
  assert.equal(afterOne.some(e => e.id === initialShelf[0].id), false)

  preview.markSampleItemDone(initialShelf[1].id)
  preview.markSampleItemDone(initialShelf[2].id)
  assert.equal(selectContinueReadingItems(preview.sampleRecords.value.items).length, 0, 'Shelf empties and auto-hides once all 3 are marked done')

  // Exiting and re-entering Sample Preview restores fresh 3-item shelf cleanly
  preview.exitSamplePreview()
  preview.enterSamplePreview()
  assert.equal(selectContinueReadingItems(preview.sampleRecords.value.items).length, 3)
})

test('Signature SFC contracts: clean compilation, a11y/forced-colors/reduced-motion guards, and 100% ZH/EN i18n parity without awkward food puns', () => {
  const studio = loadSfc('../src/components/CognitiveMetabolismStudio.vue')
  assert.ok(studio.source.includes('ReadingBalanceCompass'))
  assert.ok(studio.source.includes('data-testid="compass-axis-revisit"'))

  const compass = loadSfc('../src/components/ReadingBalanceCompass.vue')
  assert.ok(compass.source.includes('id="compass-heading"') && compass.source.includes('aria-labelledby="compass-heading"'))
  assert.ok(compass.source.includes('data-testid="compass-summary"') && compass.source.includes('data-testid="compass-status"'))
  assert.equal(compass.source.includes('<svg'), false, 'Hero must not render redundant diamond SVG alongside Chronograph Dial')
  assert.equal(compass.source.includes('compass-axis-depth'), false, 'Hero must not duplicate depth/pace/variety metrics')
  assert.ok(compass.source.includes('forced-colors: active') && compass.source.includes('CanvasText'))
  assert.ok(compass.source.includes('prefers-reduced-motion: reduce'))

  const shelf = loadSfc('../src/components/ContinueReadingShelf.vue')
  assert.ok(shelf.source.includes("window.open(target.url, '_blank', 'noopener,noreferrer')"))
  assert.ok(shelf.source.includes("digestion_override: 'deep'"))
  assert.ok(shelf.source.includes("digestion_override: 'dismissed'") && shelf.source.includes('data-testid="continue-dismiss-btn"'))
  assert.ok(shelf.source.includes('pendingIds') && shelf.source.includes('actionError') && shelf.source.includes('role="alert"'))
  assert.ok(shelf.source.includes('forced-colors: active') && shelf.source.includes('Highlight') && shelf.source.includes('GrayText'))
  assert.ok(shelf.source.includes('prefers-reduced-motion: reduce'))

  const app = loadSfc('../src/App.vue')
  assert.ok(app.source.includes('ContinueReadingShelf'))
  assert.ok(app.source.includes('@dismiss-item="dismissContinueItem"'))

  // 100% ZH/EN leaf key parity
  const zhKeys = collectLeafKeys(MESSAGES.zh)
  const enKeys = collectLeafKeys(MESSAGES.en)
  const missEn = zhKeys.filter(k => !enKeys.includes(k))
  const missZh = enKeys.filter(k => !zhKeys.includes(k))
  assert.deepEqual({ missEn, missZh }, { missEn: [], missZh: [] })

  // Verify calm non-preachy ring label & standardized cross-surface mode short pills
  assert.equal(MESSAGES.zh.ringCalm, '浏览节奏')
  assert.equal(MESSAGES.en.ringCalm, 'Reading pace')
  assert.equal(MESSAGES.en.sysUi, 'Appearance & Typography')

  // Verify natural everyday copy (zero forced restaurant puns in signature labels)
  const newKeys = zhKeys.filter(k => k.startsWith('compass') || k.startsWith('continue'))
  assert.ok(newKeys.length >= 20)
  for (const key of newKeys) {
    for (const forbidden of ['慢炖', '全食主菜', '回温续嚼', '续嚼']) {
      assert.equal(String(MESSAGES.zh[key]).includes(forbidden), false, `Key ${key} must avoid awkward food pun "${forbidden}"`)
    }
  }
})

test('ContinueReadingShelf hygiene: excludes Shopping & utility Tools (and e-commerce/utility URLs) unless starred or curated, keeping 3 surfaces 100% aligned', () => {
  const mixed = [
    // Shopping via channel (e.g. demo showcase item.jd.com)
    { id: 101, url: 'https://item.jd.com/1000889911.html', channel: 'shopping', title: '4K Monitor', attention: { total_dwell_ms: 65_000, max_scroll_pct: 58 } },
    // Shopping via URL fallback when Chrome extension captures channel='web'
    { id: 102, url: 'https://item.taobao.com/item.htm?id=999', channel: 'web', title: 'Mechanical Keyboard', attention: { total_dwell_ms: 80_000, max_scroll_pct: 55 } },
    { id: 103, url: 'https://www.amazon.com/dp/B09V3KXJPB', channel: 'other', title: 'Headphones', attention: { total_dwell_ms: 70_000, max_scroll_pct: 48 } },
    // Utility web app URL fallback
    { id: 104, url: 'https://mail.google.com/mail/u/0/#inbox', channel: 'web', title: 'Inbox', attention: { total_dwell_ms: 95_000, max_scroll_pct: 42 } },
    // Utility Tools via channel (excluded from Continue Reading, demoted to steady)
    { id: 105, url: 'https://obsidian.md/Canvas', channel: 'tools', title: 'Canvas Tool', attention: { total_dwell_ms: 75_000, max_scroll_pct: 50 } },
    // Deep Tools read MUST still stay 'deep' (hygiene only demotes 'continue' -> 'steady')
    { id: 106, url: 'https://echarts.apache.org/handbook/en/how-to/chart-types/scatter/basic-scatter', channel: 'tools', title: 'Deep Viz Docs', attention: { total_dwell_ms: 210_000, max_scroll_pct: 86 } },
    // Starred Shopping item IS kept because user explicitly starred it
    { id: 107, url: 'https://item.jd.com/2000112233.html', channel: 'shopping', title: 'Starred Espresso Grinder', attention: { total_dwell_ms: 85_000, max_scroll_pct: 54 }, curation: { starred: true } },
    // Priority-0 human curation override 'Learning' overrides shopping URL
    { id: 108, url: 'https://detail.tmall.com/item.htm?id=123', channel: 'shopping', title: 'Curated Study Gear', attention: { total_dwell_ms: 90_000, max_scroll_pct: 49 }, curation: { custom_category: 'Learning' } },
    // Priority-0 human curation override 'Tools' excludes a reading URL
    { id: 109, url: 'https://zhuanlan.zhihu.com/p/999', channel: 'edu', title: 'Curated As Tool', attention: { total_dwell_ms: 90_000, max_scroll_pct: 45 }, curation: { custom_category: 'Tools' } },
    // Docs subdomain on amazon.com is reading, NEVER excluded by shopping fallback
    { id: 110, url: 'https://docs.aws.amazon.com/lambda/latest/dg/welcome.html', channel: 'web', title: 'AWS Lambda Guide', attention: { total_dwell_ms: 110_000, max_scroll_pct: 44 } },
    // Genuine reading article whose categoryMap says 'shopping' -> excluded unless starred
    { id: 111, url: 'https://custom-review.example.com/item/1', channel: 'other', title: 'Mapped Shopping', attention: { total_dwell_ms: 95_000, max_scroll_pct: 51 } },
  ]

  const categoryMap = new Map([['111', 'shopping']])
  const shelf = selectContinueReadingItems(mixed, { categoryMap })
  assert.deepEqual(shelf.map(e => e.id), [107, 108, 110], 'Only starred, curated-as-reading, and real reading/docs pages enter Continue Reading shelf')

  // Verify 100% alignment with classifyDigestionTier / classifyRecordDigestionTier
  assert.equal(classifyDigestionTier({ url: mixed[0].url, dwellMs: 65_000, scrollPct: 58, channel: 'shopping' }), 'steady')
  assert.equal(classifyDigestionTier({ url: mixed[5].url, dwellMs: 210_000, scrollPct: 86, channel: 'tools' }), 'deep')
  assert.equal(classifyDigestionTier({ url: mixed[6].url, dwellMs: 85_000, scrollPct: 54, channel: 'shopping', starred: true }), 'continue')

  // Dismissing a sample item removes it from shelf without turning it into a deep read
  const langRef = ref('zh')
  const preview = useSamplePreview(langRef)
  preview.enterSamplePreview()
  const before = selectContinueReadingItems(preview.sampleRecords.value.items)
  assert.equal(before.length, 3)
  const targetId = before[0].id
  preview.curateSampleItem({ item_id: targetId, digestion_override: 'dismissed' })
  const after = selectContinueReadingItems(preview.sampleRecords.value.items)
  assert.equal(after.length, 2)
  const dismissedRec = preview.sampleRecords.value.items.find(it => it.id === targetId)
  assert.equal(classifyDigestionTier({
    url: dismissedRec.url,
    dwellMs: dismissedRec.attention.total_dwell_ms,
    scrollPct: dismissedRec.attention.max_scroll_pct,
    digestionOverride: dismissedRec.curation.digestion_override,
  }), 'steady', 'Dismissed article becomes steady, never falsely counted as deep')
})

test('DIET_MODES short pill labels match cross-surface parity contract', async () => {
  const { DIET_MODES } = await import('../src/i18n/messages.js')
  assert.deepEqual(DIET_MODES.map(m => m.shortZh), ['均衡', '深读', '漫游', '清淡'])
  assert.deepEqual(DIET_MODES.map(m => m.shortEn), ['Balanced', 'Deep', 'Roam', 'Calm'])
})
