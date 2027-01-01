import test from 'node:test'
import assert from 'node:assert/strict'
import {
  dailySeries, ratioPercent, analysisSnapshot, emptyAnalysis, recordsPage, mergeRecordsPage, safeHttpUrl,
  librarySummary, analysisHistory, importAcknowledgement, parseTimezoneOffsetMinutes,
  formatDwellDuration, attentionSummary, rankedSearchResults, similarItemsList,
  inferenceEngineStatus, reindexAcknowledgement, pendingPairingsList,
  cognitiveMetabolismSnapshot, isMediaConsumptionUrl, classifyDigestionTier,
} from '../src/dashboard-data.js'

const day = (date, values = {}) => ({ date, count: 5, repeat_ratio: 0, positive_ratio: 1, negative_ratio: 0, neutral_ratio: 0, ...values })
const ready = () => ({ analysis_status: 'ready', window: { input_count: 5, processed_count: 5, available_count: 5 }, minimum_records: 5, generated_at: 1000, category_counts: { tools: 3, shopping: 2 }, global: { time_series: [day('2026-09-24')] }, categories: { tools: { time_series: [day('2026-09-24')] } } })

test('100% positive stays 100/0/0; actual zeroes are preserved', () => {
  const data = dailySeries([day('2026-09-24')])
  assert.deepEqual([data.positive, data.neutral, data.negative, data.repeat], [[100], [0], [0], [0]])
})
test('missing and invalid sentiment are unknown, not neutral or a default percentage', () => {
  for (const invalid of [undefined, null, -1, 2, '0', NaN]) {
    const result = dailySeries([day('2026-09-24', { negative_ratio: invalid })])
    assert.deepEqual([result.positive, result.neutral, result.negative], [[null], [null], [null]])
  }
  assert.deepEqual(dailySeries([day('2026-09-24', { neutral_ratio: 0.5 })]).positive, [null])
  assert.deepEqual(dailySeries([day('2026-09-24', { count: 0 })]).positive, [null])
})
test('aligns actual UTC dates and leaves missing dates blank', () => {
  const data = dailySeries([day('2026-09-24')], { from_ts: Date.parse('2026-09-22T23:30Z'), to_ts: Date.parse('2026-09-24T01:00Z') })
  assert.deepEqual(data.dates, ['2026-09-22', '2026-09-23', '2026-09-24'])
  assert.deepEqual(data.positive, [null, null, 100])
  assert.deepEqual(data.repeat, [null, null, 0])
})
test('sorts dates and rejects impossible dates without fabricating points', () => {
  assert.deepEqual(dailySeries([day('2026-02-30')]).dates, [])
  const data = dailySeries([day('2026-09-24'), day('2026-09-22')])
  assert.deepEqual(data.positive, [100, null, 100])
  assert.equal(ratioPercent(null), null)
})
test('tools and shopping remain separate categories from the same analysis', () => {
  assert.deepEqual(analysisSnapshot(ready()).counts, { tools: 3, shopping: 2 })
})

test('metric coverage preserves independent valid counts while legacy responses stay unknown', () => {
  const coverage = { record_count: 5, timestamp_count: 4, category_count: 3, comparison_count: 2, sentiment_count: 1 }
  assert.deepEqual(analysisSnapshot({ ...ready(), coverage }).coverage, coverage)
  assert.equal(analysisSnapshot(ready()).coverage, null)
  assert.equal(emptyAnalysis().coverage, null)
  const zeros = Object.fromEntries(Object.keys(coverage).map(key => [key, 0]))
  assert.deepEqual(analysisSnapshot({ ...ready(), coverage: zeros }).coverage, zeros)
})

test('invalid metric coverage cannot produce a successful-looking snapshot', () => {
  const coverage = { record_count: 5, timestamp_count: 5, category_count: 5, comparison_count: 4, sentiment_count: 5 }
  for (const invalid of [null, [], {}, { ...coverage, record_count: '5' }, { ...coverage, timestamp_count: 6 },
    { ...coverage, category_count: -1 }, { ...coverage, comparison_count: 5 }, { ...coverage, sentiment_count: 0.5 },
    { ...coverage, record_count: Number.MAX_SAFE_INTEGER + 1 }, { ...coverage, sentiment_count: undefined }]) {
    assert.throws(() => analysisSnapshot({ ...ready(), coverage: invalid }), /Invalid analysis coverage/)
  }
})
test('new snapshots replace absent categories rather than retaining stale series', () => {
  let state = analysisSnapshot(ready())
  assert.ok(state.series.tools)
  const next = ready(); next.categories = {}; next.category_counts = { other: 5 }
  state = analysisSnapshot(next)
  assert.equal(state.series.tools, undefined)
  state = analysisSnapshot({ ...next, analysis_status: 'empty' })
  assert.deepEqual(state.series, {})
  assert.deepEqual(state.counts, {})
})
test('failure, insufficient data and warnings never provide chart values', () => {
  for (const status of ['failed', 'unavailable', 'insufficient_data', 'empty']) {
    const state = analysisSnapshot({ ...ready(), analysis_status: status })
    assert.deepEqual(state.counts, {})
    assert.deepEqual(state.series, {})
  }
  assert.equal(analysisSnapshot({ ...ready(), pipeline_warning: 'dependency missing' }).status, 'failed')
  assert.equal(emptyAnalysis().status, 'not_requested')
})
test('incompatible responses fail visibly instead of being interpreted as empty', () => {
  assert.throws(() => analysisSnapshot({ global: { time_series: [] } }))
  assert.throws(() => analysisSnapshot({ ...ready(), category_counts: { tools: -1 } }))
  assert.throws(() => recordsPage({ items: [], total: null }))
})
test('cursor pagination preserves the supplied total, page size and empty snapshot', () => {
  const page = recordsPage({ pagination: 'cursor', items: [{ id: 2 }, { id: 1 }], page: 2, page_size: 50, total: 52, has_more: false, next_cursor: null, snapshot_at: 1000 })
  assert.equal(page.total, 52)
  assert.equal(page.page, 2)
  assert.equal(page.pageSize, 50)
  assert.equal(recordsPage({ pagination: 'cursor', items: [], total: 0, page: 1, page_size: 50, has_more: false, next_cursor: null, snapshot_at: 1000 }).total, 0)
})

const firstRecords = () => recordsPage({ pagination: 'cursor', items: [{ id: 4 }, { id: 3 }], page: 1,
  page_size: 2, total: 4, has_more: true, next_cursor: 'synthetic-next', snapshot_at: 1000 })
const lastRecords = () => recordsPage({ pagination: 'cursor', items: [{ id: 2 }, { id: 1 }], page: 2,
  page_size: 2, total: 4, has_more: false, next_cursor: null, snapshot_at: 1000 })

test('cursor pages retain snapshot identity and terminate only on the server final page', () => {
  const first = firstRecords()
  assert.equal(first.nextCursor, 'synthetic-next')
  assert.equal(first.hasMore, true)
  const complete = mergeRecordsPage(first, lastRecords())
  assert.deepEqual(complete.items.map(item => item.id), [4, 3, 2, 1])
  assert.equal(complete.total, 4)
  assert.equal(complete.snapshotAt, first.snapshotAt)
  assert.equal(complete.hasMore, false)
  assert.equal(complete.nextCursor, null)
})

test('incompatible, malformed and incomplete pagination cannot look like a complete snapshot', () => {
  const valid = { pagination: 'cursor', items: [{ id: 2 }], total: 2, page: 1, page_size: 1,
    has_more: true, next_cursor: 'synthetic-next', snapshot_at: 1000 }
  for (const change of [{ pagination: undefined }, { next_cursor: null }, { next_cursor: '' },
    { has_more: false }, { snapshot_at: Infinity }, { items: [] }, { items: [{ id: null }] },
    { page_size: 201 }, { items: [{ id: 1 }, { id: 2 }], page_size: 2, has_more: false, next_cursor: null },
    { items: [{ id: 2 }, { id: 2 }], page_size: 2, has_more: false, next_cursor: null }]) {
    assert.throws(() => recordsPage({ ...valid, ...change }))
  }
})

test('append rejects different snapshots, skipped pages and duplicate boundaries instead of hiding missing rows', () => {
  for (const change of [{ total: 5 }, { snapshotAt: 2000 }, { pageSize: 3 }, { page: 3 }, { items: [{ id: 3 }, { id: 1 }] }]) {
    assert.throws(() => mergeRecordsPage(firstRecords(), { ...lastRecords(), ...change }))
  }
  assert.throws(() => mergeRecordsPage({ ...firstRecords(), hasMore: false }, lastRecords()))
})
test('raw record links are restricted to HTTP(S)', () => {
  for (const value of ['javascript:alert(1)', 'data:text/html,x', 'file:///c:/test', '/relative', null]) assert.equal(safeHttpUrl(value), null)
  assert.equal(safeHttpUrl('https://example.invalid/page'), 'https://example.invalid/page')
})

test('timezone-aware dailySeries and library/history/import adapters validate contracts strictly', () => {
  assert.equal(parseTimezoneOffsetMinutes('UTC+08:00'), 480)
  assert.equal(parseTimezoneOffsetMinutes('UTC-05:30'), -330)
  const localSeries = dailySeries(
    [day('2026-09-25')],
    { from_ts: Date.parse('2026-09-24T20:00:00Z'), to_ts: Date.parse('2026-09-24T21:00:00Z') },
    'UTC+08:00',
  )
  assert.deepEqual(localSeries.dates, ['2026-09-25'])
  assert.deepEqual(localSeries.positive, [100])

  const summary = librarySummary({
    total_count: 10, repeat_sample_count: 10, repeat_ratio: 0.25,
    channel_counts: { ent: 2, edu: 5, news: 1, soc: 0, other: 2 }, cached: true, generated_at: 2000,
  })
  assert.equal(summary.repeatPercent, 25)
  assert.equal(summary.channels.edu, 5)
  assert.throws(() => librarySummary({ total_count: -1 }))

  const history = analysisHistory({
    total: 1, runs: [{ id: 7, day: '2026-09-25', total_count: 10, repeat_ratio: 0.5, cached: false, created_at: 3000 }],
  })
  assert.equal(history.runs[0].repeatPercent, 50)
  assert.deepEqual(importAcknowledgement({ inserted: 3, duplicates: 1, failed: 0 }), { inserted: 3, duplicates: 1, failed: 0 })
  assert.throws(() => importAcknowledgement({ inserted: -1, duplicates: 0, failed: 0 }))
})

test('attentionSummary, formatDwellDuration, rankedSearchResults and similarItemsList preserve missing semantics', () => {
  assert.equal(formatDwellDuration(0), null)
  assert.equal(formatDwellDuration(null), null)
  assert.equal(formatDwellDuration(42000), '42s')
  assert.equal(formatDwellDuration(135000), '2m 15s')
  assert.equal(formatDwellDuration(3900000), '1h 5m')

  const att = attentionSummary({
    totals: {
      unique_pages: 4, total_visits: 7, revisit_pages: 2, total_dwell_ms: 240000,
      measured_visits: 4, avg_dwell_ms: 60000, deep_visits: 1, skim_visits: 1,
      deep_visit_ratio: 0.25, rapid_switch_pairs: 2, rapid_switch_ratio: 0.333333,
    },
    channel_dwell_ms: { ent: 0, edu: 200000, news: 40000, soc: 0, other: 0 },
    top_pages: [{ id: 1, title: 'Paper' }],
  })
  assert.equal(att.deepPercent, 25)
  assert.equal(att.channelDwell.edu, 200000)
  assert.throws(() => attentionSummary({ totals: { unique_pages: -1 } }))

  const ranked = rankedSearchResults({ query: 'rust', mode: 'hybrid', total: 1, items: [{ id: 1, title: 'Rust' }] })
  assert.equal(ranked.total, 1)
  const sim = similarItemsList({ item_id: 1, items: [{ id: 2, title: 'Tokio', similarity_score: 0.81 }] })
  assert.equal(sim.items.length, 1)

  const inf = inferenceEngineStatus({
    onnxruntime_installed: true,
    embedding: { backend: 'onnxruntime', model: 'onnx:bge-micro-zh-int8:64', dim: 64, total_items: 10, indexed_active_model: 8, needs_reindex: 2 },
    analysis: { classifier_backend: 'onnxruntime', sentiment_backend: 'onnxruntime', experimental: true },
  })
  assert.equal(inf.onnxInstalled, true)
  assert.equal(inf.needsReindex, 2)
  assert.throws(() => inferenceEngineStatus({ onnxruntime_installed: 'yes' }))

  const reidx = reindexAcknowledgement({ reindexed: 2, remaining: 0, model: 'hybrid-concept-v2', dim: 256 })
  assert.equal(reidx.reindexed, 2)

  const pending = pendingPairingsList({
    pending: [{ request_id: 'req_abc1234567890123', client_name: 'IDM Chrome Extension', verification_code: '482-917', expires_in: 115 }],
  })
  assert.equal(pending.length, 1)
  assert.equal(pending[0].verificationCode, '482-917')
  assert.throws(() => pendingPairingsList({ pending: 'bad' }))
})

test('dual-modal digestion classifier distinguishes video/podcast watch pages from text articles honestly', () => {
  assert.equal(isMediaConsumptionUrl('https://www.bilibili.com/video/BV1xx411c7mD/'), true)
  assert.equal(isMediaConsumptionUrl('https://www.youtube.com/watch?v=dQw4w9WgXcQ'), true)
  assert.equal(isMediaConsumptionUrl('https://www.xiaoyuzhoufm.com/episode/66a1b2c3'), true)
  assert.equal(isMediaConsumptionUrl('https://zhuanlan.zhihu.com/p/123456'), false)
  assert.equal(isMediaConsumptionUrl('https://www.youtube.com/watch'), false)

  // 15-minute video watched at 25% viewport scroll (above comment fold) is 'deep', never false 'continue'
  assert.equal(
    classifyDigestionTier({ url: 'https://www.bilibili.com/video/BV1xx411c7mD', dwellMs: 900_000, scrollPct: 25 }),
    'deep'
  )
  // 60s short video clip at 20% scroll is 'steady', not false 'continue'
  assert.equal(
    classifyDigestionTier({ url: 'https://www.youtube.com/watch?v=abc12345', dwellMs: 60_000, scrollPct: 20 }),
    'steady'
  )
  // 8s rapid video swipe is 'skim'
  assert.equal(
    classifyDigestionTier({ url: 'https://www.bilibili.com/video/BV1short', dwellMs: 8_000, scrollPct: 10 }),
    'skim'
  )
  // Text article paused at 45% after 90s is genuinely 'continue'
  assert.equal(
    classifyDigestionTier({ url: 'https://zhuanlan.zhihu.com/p/123456', dwellMs: 90_000, scrollPct: 45 }),
    'continue'
  )
  // Long text article read for 6 minutes with 52% scroll (tall comment footer) is 'deep'
  assert.equal(
    classifyDigestionTier({ url: 'https://arxiv.org/html/2604.0001', dwellMs: 360_000, scrollPct: 52 }),
    'deep'
  )
  // Human digestion_override promotes unfinished article to 'deep' or dismisses it to 'steady'
  assert.equal(
    classifyDigestionTier({ url: 'https://zhuanlan.zhihu.com/p/123456', dwellMs: 90_000, scrollPct: 45, digestionOverride: 'deep' }),
    'deep'
  )
  assert.equal(
    classifyDigestionTier({ url: 'https://zhuanlan.zhihu.com/p/123456', dwellMs: 90_000, scrollPct: 45, digestionOverride: 'dismissed' }),
    'steady'
  )
})

test('cognitiveMetabolismSnapshot preserves dual-ledger feed_snacking and window_delta honestly', () => {
  const snap = cognitiveMetabolismSnapshot({
    generated_at: 1700000000000,
    window_days: 7,
    diet_mode: { mode: 'deep_work' },
    rings: {
      deep_signal: { score: 74.24, target: 50 },
      focus_calm: { score: 81.5, target: 80 },
      perspective_entropy: { score: null, target: 40 },
    },
    circadian_hours: Array.from({ length: 24 }, (_, hour) => ({
      hour, item_count: 0, visit_count: 0, dwell_ms: 0, deep_dwell_ms: 0, feed_dwell_ms: hour === 22 ? 240000 : 0,
    })),
    constellation: { dim: 256, node_count: 5, edge_count: 3, cross_domain_bridges: 1, nodes: [], edges: [] },
    serendipity: [],
    feed_snacking: {
      total_dwell_ms: 240000,
      session_count: 2,
      scroll_bursts: 14,
      top_hosts: [{ host: 'weibo.com', dwell_ms: 240000, session_count: 2 }],
    },
    window_delta: {
      has_baseline: true,
      deep_pct_delta: 12.4,
      focus_calm_delta: -3.2,
      feed_dwell_delta_ms: -60000,
      prev_measured_visits: 9,
    },
  })
  assert.equal(snap.rings.deep_signal.score, 74.2)
  assert.equal(snap.rings.perspective_entropy.score, null)
  assert.equal(snap.feed_snacking.total_dwell_ms, 240000)
  assert.equal(snap.feed_snacking.top_hosts[0].host, 'weibo.com')
  assert.equal(snap.window_delta.has_baseline, true)
  assert.equal(snap.window_delta.deep_pct_delta, 12.4)
  assert.equal(snap.window_delta.focus_calm_delta, -3.2)
})

test('P1-1: analysisSnapshot and librarySummary harden categories, prototype keys, global override, and own-property reads', () => {
  for (const invalidCategories of [null, [], 'tools', 42, new Date()]) {
    assert.throws(() => analysisSnapshot({ ...ready(), categories: invalidCategories }), /Invalid analysis categories/)
  }

  const poisonedCategories = JSON.parse(
    '{"__proto__":{"time_series":[{"date":"2026-09-24","count":5,"repeat_ratio":0.9,"positive_ratio":0,"neutral_ratio":0,"negative_ratio":1}]},"constructor":{"time_series":[]},"prototype":{"time_series":[]},"global":{"time_series":[{"date":"2026-09-24","count":5,"repeat_ratio":0.9,"positive_ratio":0,"neutral_ratio":0,"negative_ratio":1}]},"badNull":null,"badStr":"x","badArr":[],"missingSeries":{},"tools":{"time_series":[{"date":"2026-09-24","count":5,"repeat_ratio":0.2,"positive_ratio":0.5,"neutral_ratio":0.5,"negative_ratio":0}]}}'
  )
  const poisonedCounts = JSON.parse('{"__proto__":99,"constructor":1,"prototype":2,"tools":3}')
  const snap = analysisSnapshot({ ...ready(), category_counts: poisonedCounts, categories: poisonedCategories })

  assert.deepEqual(snap.counts, { tools: 3 })
  assert.equal(Object.hasOwn(snap.counts, '__proto__'), false)
  assert.equal(Object.hasOwn(snap.series, '__proto__'), false)
  assert.equal(Object.hasOwn(snap.series, 'constructor'), false)
  assert.equal(Object.hasOwn(snap.series, 'prototype'), false)
  assert.equal(snap.series.badNull, undefined)
  assert.equal(snap.series.badStr, undefined)
  assert.equal(snap.series.badArr, undefined)
  assert.equal(snap.series.missingSeries, undefined)
  assert.deepEqual(snap.series.global.repeat, [0])
  assert.deepEqual(snap.series.global.positive, [100])
  assert.deepEqual(snap.series.tools.repeat, [20])
  assert.equal(({}).polluted, undefined)

  const customProtoHist = Object.create({ '0.0-0.2': 99 })
  customProtoHist['0.2-0.4'] = 4
  const customProtoSent = Object.create({ positive: 0.99 })
  customProtoSent.neutral = 0.5
  const customProtoSnap = analysisSnapshot({
    ...ready(),
    global: {
      time_series: [day('2026-09-24')],
      similarity_histogram: customProtoHist,
      sentiment_distribution: customProtoSent,
    },
  })
  assert.deepEqual(customProtoSnap.similarityHistogram, {})
  assert.deepEqual(customProtoSnap.sentimentDistribution, {})

  Object.defineProperty(Object.prototype, '0.0-0.2', { value: 99, configurable: true, writable: true })
  Object.defineProperty(Object.prototype, 'positive', { value: 0.99, configurable: true, writable: true })
  Object.defineProperty(Object.prototype, 'edu', { value: 999, configurable: true, writable: true })
  try {
    const plainProtoSnap = analysisSnapshot({
      ...ready(),
      global: {
        time_series: [day('2026-09-24')],
        similarity_histogram: { '0.2-0.4': 4 },
        sentiment_distribution: { neutral: 0.5 },
      },
    })
    assert.deepEqual(plainProtoSnap.similarityHistogram, { '0.2-0.4': 4 })
    // C1: Partial sentiment_distribution must never inherit Object.prototype keys or fabricate missing labels
    assert.deepEqual(plainProtoSnap.sentimentDistribution, {})

    const completeSentSnap = analysisSnapshot({
      ...ready(),
      global: {
        time_series: [day('2026-09-24')],
        sentiment_distribution: { positive: 0.25, neutral: 0.5, negative: 0.25 },
      },
    })
    assert.deepEqual(completeSentSnap.sentimentDistribution, { positive: 25, neutral: 50, negative: 25 })

    const sum = librarySummary({
      total_count: 2, repeat_sample_count: 2, repeat_ratio: 0,
      channel_counts: { news: 2 }, cached: false, generated_at: 1000,
    })
    assert.deepEqual(sum.channels, { ent: 0, edu: 0, news: 2, soc: 0, other: 0 })
  } finally {
    delete Object.prototype['0.0-0.2']
    delete Object.prototype.positive
    delete Object.prototype.edu
  }

  const inheritedChannels = Object.create({ edu: 999, ent: 888 })
  inheritedChannels.news = 2
  const sumInherited = librarySummary({
    total_count: 2, repeat_sample_count: 2, repeat_ratio: 0,
    channel_counts: inheritedChannels, cached: false, generated_at: 1000,
  })
  assert.deepEqual(sumInherited.channels, { ent: 0, edu: 0, news: 2, soc: 0, other: 0 })
})

test('P1-6: isMediaConsumptionUrl enforces HTTP(S) and strict YouTube /watch?v= parsing', () => {
  for (const rejected of [
    'javascript://bilibili.com/%0a/video/BV1xx411c7mD',
    'ftp://bilibili.com/video/BV1xx411c7mD',
    'data:text/html,https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    'https://www.youtube.com/watch',
    'https://www.youtube.com/watch/',
    'https://www.youtube.com/watch?v=',
    'https://www.youtube.com/watch/?v=%20%20',
    'https://www.youtube.com/watch?list=PL1234',
    'https://www.youtube.com/watchlater',
    'https://www.youtube.com/watch/extra?v=abc',
  ]) {
    assert.equal(isMediaConsumptionUrl(rejected), false, `expected false for ${rejected}`)
  }
  for (const accepted of [
    'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    'https://www.youtube.com/watch/?v=dQw4w9WgXcQ',
    'http://www.youtube.com/WATCH/?v=abc123',
    'https://www.youtube.com/shorts/abc123',
    'https://www.bilibili.com/video/BV1xx411c7mD',
  ]) {
    assert.equal(isMediaConsumptionUrl(accepted), true, `expected true for ${accepted}`)
  }
})

test('P2: ratioPercent(-0), dailySeries null rows, timezone bounds, array window/counts, and URL credentials', () => {
  assert.equal(Object.is(ratioPercent(-0), 0), true)
  assert.equal(ratioPercent(-1e-9), null)

  const ds = dailySeries([null, undefined, 'bad', 123, day('2026-09-24')])
  assert.deepEqual(ds.dates, ['2026-09-24'])
  assert.deepEqual(ds.positive, [100])

  for (const badTz of ['UTC+99:99', 'UTC+14:30', 'UTC+14:01', 'UTC+08:60', 'UTC-15:00']) {
    assert.equal(analysisSnapshot({ ...ready(), date_timezone: badTz }).dateTimezone, 'UTC')
    assert.equal(parseTimezoneOffsetMinutes(badTz), 0)
  }
  assert.equal(analysisSnapshot({ ...ready(), date_timezone: 'UTC+14:00' }).dateTimezone, 'UTC+14:00')
  assert.equal(analysisSnapshot({ ...ready(), date_timezone: 'UTC-05:30' }).dateTimezone, 'UTC-05:30')

  assert.throws(() => analysisSnapshot({ ...ready(), window: [] }), /Unsupported analysis response/)
  assert.throws(() => analysisSnapshot({ ...ready(), category_counts: [] }), /Incomplete analysis response/)

  for (const credUrl of [
    'https://user:pass@example.invalid/page',
    'https://user@example.invalid/page',
    'https://:pass@example.invalid/page',
  ]) {
    assert.equal(safeHttpUrl(credUrl), null)
  }
})

test('C1 & C3: sentiment_distribution rejects incomplete/corrupt sums while honoring complete backend subsets; constellation/serendipity/similar drop malformed entries', () => {
  // Incomplete sums, unknown keys, non-finite values, or negative ratios stay empty instead of fabricating 0%
  for (const badDist of [
    {},
    { positive: 0.6 },
    { positive: 0.5, neutral: 0.2 },
    { positive: 0.5, neutral: 0.5, negative: 0.5 },
    { positive: 0.5, neutral: NaN, negative: 0.5 },
    { positive: 1, neutral: 0, negative: -0.1 },
    { positive: 0.3, neutral: 0.3, negative: 0.2 },
    { positive: 0.6, unknown: 0.4 },
  ]) {
    const snap = analysisSnapshot({
      ...ready(),
      global: { time_series: [day('2026-09-24')], sentiment_distribution: badDist },
    })
    assert.deepEqual(snap.sentimentDistribution, {})
  }
  // Backend omits 0-count labels when total sums to 1.0 (proven 0% remaining class)
  const twoClassComplete = analysisSnapshot({
    ...ready(),
    global: { time_series: [day('2026-09-24')], sentiment_distribution: { positive: 0.6, neutral: 0.4 } },
  })
  assert.deepEqual(twoClassComplete.sentimentDistribution, { positive: 60, neutral: 40, negative: 0 })
  const goodDist = analysisSnapshot({
    ...ready(),
    global: { time_series: [day('2026-09-24')], sentiment_distribution: { positive: 0.3333, neutral: 0.3334, negative: 0.3333 } },
  })
  assert.deepEqual(goodDist.sentimentDistribution, { positive: 33.33, neutral: 33.34, negative: 33.33 })

  const metab = cognitiveMetabolismSnapshot({
    generated_at: 1700000000000,
    window_days: 7,
    diet_mode: { mode: 'balanced' },
    rings: {
      deep_signal: { score: 50, target: 50 },
      focus_calm: { score: 80, target: 80 },
      perspective_entropy: { score: 40, target: 40 },
    },
    circadian_hours: Array.from({ length: 24 }, (_, hour) => ({
      hour, item_count: 0, visit_count: 0, dwell_ms: 0, deep_dwell_ms: 0, feed_dwell_ms: 0,
    })),
    constellation: {
      dim: 256,
      node_count: 2,
      edge_count: 1,
      cross_domain_bridges: 0,
      nodes: [
        null,
        'bad',
        { id: 1, title: 'Valid A', x: 0.1, y: 0.2, dwell_ms: 60000, scroll_pct: 80 },
        { id: 2, title: 'Valid B', x: -0.3, y: 0.4, dwell_ms: NaN, scroll_pct: NaN },
        { id: 3, title: 'NonFiniteCoord', x: NaN, y: 0.5, dwell_ms: 1000 },
        { id: null, title: 'NoId', x: 0.1, y: 0.1 },
      ],
      edges: [
        null,
        { source: 1, target: 2, similarity: 0.77, bridge: true },
        { source: 1, target: 3, similarity: 0.8 },
        { source: 1, target: 2, similarity: NaN },
      ],
    },
    serendipity: [
      null,
      42,
      { id: 10, title: 'Gem', dwell_ms: 50000, scroll_pct: NaN, similarity_pct: Infinity },
      { id: null, title: 'Missing ID' },
    ],
    feed_snacking: {
      total_dwell_ms: 10000,
      session_count: 1,
      scroll_bursts: 2,
      top_hosts: [null, { host: '', dwell_ms: 5000 }, { host: 'x.com', dwell_ms: NaN }, { host: 'weibo.com', dwell_ms: 10000 }],
    },
  })
  assert.deepEqual(metab.constellation.nodes.map(n => n.id), [1, 2])
  assert.equal(metab.constellation.nodes[1].dwell_ms, 0)
  assert.equal(metab.constellation.nodes[1].scroll_pct, null)
  assert.equal(metab.constellation.edges.length, 1)
  assert.equal(metab.serendipity.length, 1)
  assert.equal(metab.serendipity[0].scroll_pct, null)
  assert.equal(metab.serendipity[0].similarity_pct, null)
  assert.deepEqual(metab.feed_snacking.top_hosts, [{ host: 'weibo.com', dwell_ms: 10000 }])

  const sim = similarItemsList({
    item_id: 1,
    items: [null, { id: 2, title: 'Ok', similarity_score: NaN }, { id: 3, title: 'Fine', similarity_score: 0.62 }],
  })
  assert.equal(sim.items.length, 2)
  assert.equal(sim.items[0].similarity_score, null)
  assert.equal(sim.items[1].similarity_score, 0.62)
})

test('R20.1 P2 #12: cognitiveMetabolismSnapshot aligns constellation nodeCount/edgeCount with filtered cleanNodes/cleanEdges', () => {
  const metab = cognitiveMetabolismSnapshot({
    generated_at: 1700000000000,
    window_days: 7,
    diet_mode: { mode: 'balanced' },
    rings: {
      deep_signal: { score: 60, target: 50 },
      focus_calm: { score: 82, target: 80 },
      perspective_entropy: { score: 45, target: 40 },
    },
    circadian_hours: Array.from({ length: 24 }, (_, hour) => ({
      hour, item_count: 0, visit_count: 0, dwell_ms: 0, deep_dwell_ms: 0, feed_dwell_ms: 0,
    })),
    constellation: {
      dim: 256,
      node_count: 5,
      edge_count: 4,
      cross_domain_bridges: 1,
      nodes: [
        { id: 1, title: 'Valid 1', x: 0.1, y: 0.2, dwell_ms: 30000 },
        { id: 2, title: 'Valid 2', x: -0.2, y: 0.3, dwell_ms: 40000 },
        { id: 3, title: 'Bad Coord', x: Infinity, y: 0.1 },
        null,
        { id: '', title: 'Empty ID', x: 0.4, y: 0.5 },
      ],
      edges: [
        { source: 1, target: 2, similarity: 0.82, bridge: true },
        { source: 1, target: 3, similarity: 0.75, bridge: false },
        { source: 1, target: 2, similarity: NaN },
        null,
      ],
    },
    serendipity: [],
  })
  assert.equal(metab.constellation.nodes.length, 2)
  assert.equal(metab.constellation.edges.length, 1)
  assert.equal(metab.constellation.nodeCount, 2, 'nodeCount must equal cleanNodes.length so App.vue and cyber-charts.js agree')
  assert.equal(metab.constellation.edgeCount, 1, 'edgeCount must equal cleanEdges.length')
})

test('Contract C & D: cognitiveMetabolismSnapshot preserves crossTopicBridges + edge.cross_topic and isNonReadingUtilityUrl distinguishes shopping/apps from docs', async () => {
  const { isNonReadingUtilityUrl, isExcludedFromContinueReading } = await import('../src/dashboard-data.js')
  const metab = cognitiveMetabolismSnapshot({
    generated_at: 1700000000000,
    window_days: 7,
    diet_mode: { mode: 'balanced' },
    rings: {
      deep_signal: { score: 60, target: 50 },
      focus_calm: { score: 82, target: 80 },
      perspective_entropy: { score: 45, target: 40 },
    },
    circadian_hours: Array.from({ length: 24 }, (_, hour) => ({
      hour, item_count: 0, visit_count: 0, dwell_ms: 0, deep_dwell_ms: 0, feed_dwell_ms: 0,
    })),
    constellation: {
      dim: 256,
      node_count: 2,
      edge_count: 1,
      cross_domain_bridges: 1,
      cross_topic_bridges: 1,
      nodes: [
        { id: 1, title: 'Edge AI', category: 'learning', x: -0.3, y: 0.2, dwell_ms: 120000 },
        { id: 2, title: '36kr Local LLM', category: 'news', x: 0.3, y: -0.2, dwell_ms: 90000 },
      ],
      edges: [
        { source: 1, target: 2, similarity: 0.34, bridge: true, cross_topic: true },
      ],
    },
    serendipity: [],
  })
  assert.equal(metab.constellation.crossTopicBridges, 1)
  assert.equal(metab.constellation.edges[0].cross_topic, true)

  assert.equal(isNonReadingUtilityUrl('https://item.jd.com/1000889911.html'), true)
  assert.equal(isNonReadingUtilityUrl('https://www.amazon.com/dp/B09V3KXJPB'), true)
  assert.equal(isNonReadingUtilityUrl('https://console.aws.amazon.com/ec2/'), true)
  assert.equal(isNonReadingUtilityUrl('https://docs.aws.amazon.com/lambda/latest/dg/welcome.html'), false)
  assert.equal(isNonReadingUtilityUrl('https://book.douban.com/review/16003344/'), false)
  assert.equal(isNonReadingUtilityUrl('https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API'), false)
  assert.equal(isExcludedFromContinueReading({ url: 'https://item.jd.com/1.html', channel: 'web', starred: false }), true)
  assert.equal(isExcludedFromContinueReading({ url: 'https://item.jd.com/1.html', channel: 'web', starred: true }), false)
})
