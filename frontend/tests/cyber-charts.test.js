import test from 'node:test'
import assert from 'node:assert/strict'
import { buildCyberChartOptions, statisticalStructure, escapeRichText, isCrossTopicBridge } from '../src/cyber-charts.js'
import { CATEGORY_KEYS, emptyAnalysis } from '../src/dashboard-data.js'

const settings = { isLightMode: false, themeColor: '#00f3ff', fontFamily: 'Test Font', lang: 'zh' }
const labels = { categoryName: key => `类别 ${key}`, noData: '无数据', missingMetric: '缺少指标', returnGlobal: '返回全局', sent: ['积极', '中性', '消极'], graphRoot: '本次样本' }
const series = () => ({
  dates: ['2026-09-22', '2026-09-23', '2026-09-24'], repeat: [0, null, 25],
  positive: [100, null, 0], neutral: [0, null, 100], negative: [0, null, 0],
})
const ready = () => ({ status: 'ready', counts: { learning: 4 }, series: { global: series(), learning: series() } })
const options = (analysis, category = 'global') => buildCyberChartOptions({ analysis, category, settings, labels })

test('non-ready snapshots clear every chart even when stale values remain in the input', () => {
  for (const status of ['not_requested', 'loading', 'failed', 'unavailable', 'empty', 'insufficient_data', 'request_error']) {
    const charts = options({ ...ready(), status })
    for (const chart of Object.values(charts)) {
      assert.deepEqual(chart.series, [], status)
      assert.equal(chart.graphic[0].style.text, labels.noData)
    }
  }
  for (const chart of Object.values(options(emptyAnalysis()))) assert.deepEqual(chart.series, [])
})

test('seven real categories remain separate in the ring and statistical structure', () => {
  const analysis = ready()
  analysis.counts = Object.fromEntries(CATEGORY_KEYS.map((key, index) => [key, index + 1]))
  const charts = options(analysis)
  assert.deepEqual(charts.pie.series[0].data.map(item => item.id), CATEGORY_KEYS)
  assert.deepEqual(charts.pie.series[0].data.map(item => item.value), [1, 2, 3, 4, 5, 6, 7])
  const graph = charts.graph.series[0]
  assert.equal(graph.data[0].name, labels.graphRoot)
  assert.equal(graph.data[0].value, 28)
  assert.deepEqual(graph.data.slice(1).map(node => node.id), CATEGORY_KEYS.map(key => `category:${key}`))
  assert.equal(graph.links.length, 7)
  assert.ok(graph.links.every(link => link.source === 'sample-root'))
})

test('daily charts retain actual dates, zero percentages and null gaps', () => {
  const charts = options(ready(), 'learning')
  assert.deepEqual(charts.repetition.xAxis.data, series().dates)
  assert.deepEqual(charts.repetition.series[0].data, [0, null, 25])
  assert.equal(charts.repetition.series[0].connectNulls, false)
  assert.deepEqual(charts.sentiment.series.map(item => item.data), [[100, null, 0], [0, null, 100], [0, null, 0]])
  assert.ok(charts.sentiment.series.every(item => item.connectNulls === false))
  const structure = statisticalStructure({ analysis: ready(), category: 'learning', settings, labels })
  assert.deepEqual(structure.nodes.slice(1).map(node => [node.id, node.name, node.value]), [
    ['date:2026-09-22', '2026-09-22\n0%', 0], ['date:2026-09-24', '2026-09-24\n25%', 25],
  ])
  assert.equal(structure.links.length, 2)
})

test('missing category metrics never fall back to global values and zero counts create no nodes', () => {
  const analysis = ready()
  analysis.counts.other = 0
  const charts = options(analysis, 'other')
  assert.deepEqual(charts.pie.series[0].data.map(item => item.id), ['learning'])
  for (const key of ['graph', 'repetition', 'sentiment']) {
    assert.deepEqual(charts[key].series, [])
    assert.equal(charts[key].graphic[0].style.text, labels.missingMetric)
  }
  analysis.counts = { other: 0 }
  assert.deepEqual(statisticalStructure({ analysis, category: 'global', settings, labels }), { nodes: [], links: [] })
})

test('isolated 0% and 100% observations remain visible without connecting null gaps', () => {
  const charts = options(ready())
  for (const line of charts.sentiment.series) {
    assert.equal(line.connectNulls, false)
    assert.equal(line.showSymbol, true)
    assert.equal(line.showAllSymbol, true, 'Sparse observations must not depend on axis-label thinning')
    assert.deepEqual(line.data.map((value, dataIndex) => line.symbolSize(value, { dataIndex })), [6, 0, 6])
  }
  assert.deepEqual(charts.sentiment.series[0].data, [100, null, 0])
  const repeat = charts.repetition.series[0]
  assert.deepEqual(repeat.data, [0, null, 25])
  assert.equal(repeat.connectNulls, false)
  assert.equal(repeat.showSymbol, true)
  assert.equal(repeat.showAllSymbol, true)
  assert.ok(repeat.symbolSize > 0)

  const connected = ready()
  connected.series.global.positive = [100, 50, 0]
  const line = options(connected).sentiment.series[0]
  assert.deepEqual(line.data.map((value, dataIndex) => line.symbolSize(value, { dataIndex })), [0, 0, 0], 'Connected sentiment curves keep the original marker-free design')
})

test('the approved chart appearance and theme survive the data adapter', () => {
  const charts = options(ready(), 'learning')
  assert.deepEqual(charts.pie.series[0].radius, ['45%', '75%'])
  assert.deepEqual(charts.pie.series[0].center, ['50%', '45%'])
  assert.deepEqual(charts.graph.series[0].force, { repulsion: 200, edgeLength: 60 })
  assert.equal(charts.graph.series[0].lineStyle.curveness, 0.3)
  assert.equal(charts.repetition.series[0].lineStyle.shadowBlur, 15)
  assert.equal(charts.repetition.series[0].lineStyle.color, settings.themeColor)
  assert.equal(charts.repetition.series[0].areaStyle.color.colorStops[0].color, '#00f3ff90')
  for (const chart of Object.values(charts)) {
    assert.equal(chart.tooltip.renderMode, 'richText')
    assert.equal(chart.textStyle.fontFamily, settings.fontFamily)
  }
  const light = buildCyberChartOptions({ analysis: ready(), settings: { ...settings, isLightMode: true, themeColor: '#123456' }, labels })
  assert.equal(light.pie.series[0].itemStyle.borderColor, '#fff')
  assert.equal(light.repetition.series[0].lineStyle.color, '#123456')
  assert.equal(light.graph.series[0].lineStyle.color, 'rgba(0,0,0,0.1)')
})

test('return-to-global invokes the provided selection callback without inventing analysis', () => {
  const selected = []
  const state = { analysis: ready(), category: 'learning', settings, labels }
  const before = JSON.stringify(state)
  const charts = buildCyberChartOptions(state, key => selected.push(key))
  charts.pie.graphic[0].onclick()
  assert.deepEqual(selected, ['global'])
  assert.equal(JSON.stringify(state), before)
})

test('256-d semantic constellation illuminates global graph when ready and clears when non-ready', () => {
  const constellation = {
    nodes: [
      { id: 1, title: 'SQLite WAL', channel: 'edu', x: -0.6, y: 0.4, dwell_ms: 120000 },
      { id: 2, title: '数据库索引', channel: 'edu', x: -0.5, y: 0.35, dwell_ms: 60000 },
      { id: 3, title: 'Macro Policy', channel: 'news', x: 0.8, y: -0.5, dwell_ms: 15000 },
    ],
    edges: [{ source: 1, target: 2, similarity: 0.82, bridge: true }],
  }
  const live = buildCyberChartOptions({ analysis: ready(), category: 'global', settings, labels, constellation })
  assert.equal(live.graph.series[0].layout, 'none')
  assert.equal(live.graph.series[0].data.length, 3)
  assert.equal(live.graph.series[0].links[0].lineStyle.type, 'dashed')

  const cleared = buildCyberChartOptions({ analysis: emptyAnalysis(), category: 'global', settings, labels, constellation })
  assert.deepEqual(cleared.graph.series, [])
})

test('256-d semantic constellation focuses on drilled category stars and bridges instead of reverting to spider', () => {
  const analysis = ready()
  analysis.counts = { learning: 2, tools: 1, news: 1, other: 0 }
  const constellation = {
    nodes: [
      { id: 1, title: 'SQLite WAL', category: 'learning', channel: 'edu', x: -0.6, y: 0.4, dwell_ms: 120000 },
      { id: 2, title: 'Rust Async', category: 'learning', channel: 'edu', x: -0.5, y: 0.35, dwell_ms: 60000 },
      { id: 3, title: 'CLI Benchmark', category: 'tools', channel: 'other', x: -0.2, y: 0.1, dwell_ms: 45000 },
      { id: 4, title: 'Macro Policy', category: 'news', channel: 'news', x: 0.8, y: -0.5, dwell_ms: 15000 },
    ],
    edges: [
      { source: 1, target: 2, similarity: 0.88, bridge: false },
      { source: 2, target: 3, similarity: 0.74, bridge: true },
      { source: 3, target: 4, similarity: 0.41, bridge: true },
    ],
  }
  const focused = buildCyberChartOptions({ analysis, category: 'learning', settings, labels, constellation })
  const series = focused.graph.series[0]
  assert.equal(series.layout, 'none')
  assert.equal(series.labelLayout.hideOverlap, true)
  assert.equal(series.data.length, 4)

  const byId = Object.fromEntries(series.data.map(n => [n.itemId, n]))
  assert.equal(byId[1].itemStyle.opacity, 1)
  assert.equal(byId[1].label.show, true)
  assert.equal(byId[2].itemStyle.opacity, 1)
  // Direct cross-domain bridge neighbor (tools) stays semi-illuminated
  assert.ok(byId[3].itemStyle.opacity > 0.5 && byId[3].itemStyle.opacity < 0.7)
  assert.equal(byId[3].label.show, false)
  // Unconnected background star (news) dims into subtle context starfield
  assert.ok(byId[4].itemStyle.opacity < 0.2)
  assert.equal(byId[4].label.show, false)

  // Intra-category edge is solid; cross-category bridge is dashed
  assert.equal(series.links[0].lineStyle.type, 'solid')
  assert.equal(series.links[1].lineStyle.type, 'dashed')

  // Zero-count missing category still clears to missingMetric (never fabricates metrics)
  const missing = buildCyberChartOptions({ analysis, category: 'other', settings, labels, constellation })
  assert.deepEqual(missing.graph.series, [])
  assert.equal(missing.graph.graphic[0].style.text, labels.missingMetric)
})

test('dual-ring dwell halo, bridge-only spotlight, adaptive echo ceiling, and spectrum bars preserve strict gaps', () => {
  const analysis = ready()
  analysis.counts = { learning: 2, tools: 1, entertainment: 1 }
  const constellation = {
    nodes: [
      { id: 1, title: 'SQLite WAL', category: 'learning', x: -0.6, y: 0.4, dwell_ms: 300000 },
      { id: 2, title: 'Rust Async', category: 'learning', x: -0.5, y: 0.3, dwell_ms: 180000 },
      { id: 3, title: 'CLI Regex', category: 'tools', x: 0.2, y: 0.1, dwell_ms: 90000 },
      { id: 4, title: 'Funny Clip', category: 'entertainment', x: 0.8, y: -0.6, dwell_ms: 8000 },
    ],
    edges: [
      { source: 1, target: 2, similarity: 0.88, bridge: false },
      { source: 2, target: 3, similarity: 0.72, bridge: true },
    ],
  }
  const charts = buildCyberChartOptions({
    analysis,
    category: 'global',
    settings,
    labels,
    constellation,
    bridgeOnly: true,
    sentimentMode: 'bar',
  })

  // 1. Concentric inner page-count ring + outer active-dwell ring
  assert.equal(charts.pie.series.length, 2)
  assert.deepEqual(charts.pie.series[0].radius, ['45%', '75%'])
  assert.deepEqual(charts.pie.series[1].radius, ['80%', '86%'])

  // 2. Bridge spotlight highlights cross-category bridge endpoints (2 & 3) and dims isolated nodes (1 & 4)
  const starById = Object.fromEntries(charts.graph.series[0].data.map(n => [n.itemId, n]))
  assert.equal(starById[2].itemStyle.opacity, 1)
  assert.equal(starById[3].itemStyle.opacity, 1)
  assert.ok(starById[1].itemStyle.opacity < 0.2)
  assert.ok(starById[4].itemStyle.opacity < 0.2)

  // 3. Adaptive repetition ceiling calibrates to 50% when max repeat <= 38%, with 35% echo alert line
  assert.equal(charts.repetition.yAxis.max, 50)
  assert.equal(charts.repetition.series[0].markLine.data[0].yAxis, 35)

  // 4. Stacked spectrum bar mode retains exact null gaps without fabricating zero bars
  assert.equal(charts.sentiment.series.length, 3)
  assert.ok(charts.sentiment.series.every(s => s.type === 'bar' && s.stack === 'affect-spectrum'))
  assert.deepEqual(charts.sentiment.series[0].data, [100, null, 0])
})

test('constellation pads edges with left-placed rightmost labels and forced-colors uses high-contrast ink', () => {
  const analysis = ready()
  analysis.counts = { learning: 2, social: 1 }
  const constellation = {
    nodes: [
      { id: 1, title: 'Left Landmark', category: 'learning', x: -0.9, y: 0.1, dwell_ms: 120000 },
      { id: 2, title: 'Middle Landmark', category: 'learning', x: -0.1, y: 0.2, dwell_ms: 90000 },
      { id: 3, title: 'Outrage Thread Right', category: 'social', x: 0.95, y: 0.3, dwell_ms: 80000 },
    ],
    edges: [{ source: 1, target: 3, similarity: 0.52, bridge: true }],
  }
  const forcedColors = {
    canvas: 'rgb(255, 255, 255)',
    canvasText: 'rgb(0, 0, 0)',
    highlight: 'rgb(55, 0, 110)',
    buttonBorder: 'rgb(0, 0, 0)',
    isLightCanvas: true,
  }
  const charts = buildCyberChartOptions({
    analysis,
    category: 'global',
    settings: { ...settings, isLightMode: false, forcedColors },
    labels,
    constellation,
  })
  const graphSeries = charts.graph.series[0]
  assert.equal(graphSeries.preserveAspect, 'contain')
  assert.equal(graphSeries.left, '11%')
  assert.equal(graphSeries.right, '11%')
  const byId = Object.fromEntries(graphSeries.data.map(n => [n.itemId, n]))
  assert.equal(byId[1].label.position, 'right')
  assert.equal(byId[3].label.position, 'left')
  assert.equal(byId[3].label.color, forcedColors.canvasText)
  // Forced-colors overrides dark-mode light ink on Donut center and 35% alert badge
  assert.equal(charts.pie.graphic[0].children[0].style.fill, forcedColors.canvasText)
  assert.equal(charts.pie.graphic[0].children[1].style.fill, forcedColors.canvasText)
  const alertLabel = charts.repetition.series[0].markLine.data[0].label
  assert.equal(alertLabel.color, forcedColors.canvasText)
  assert.equal(alertLabel.backgroundColor, forcedColors.canvas)
  assert.equal(alertLabel.borderColor, forcedColors.canvasText)
})

test('C3 & C5: richText brace escaping, wrapped constellation tooltips, donut center overflow, responsive horizon standby, and malformed nodes', () => {
  assert.equal(escapeRichText('Normal Title'), 'Normal Title')
  assert.equal(escapeRichText('CSS {red|danger} & {bold|title}'), 'CSS {\u200Bred|danger} & {\u200Bbold|title}')

  const analysis = ready()
  analysis.counts = { entertainment: 3, learning: 2 }
  const longTitle = 'A very long article title with {danger|richText} tags that should wrap cleanly across two lines without overflowing off the chart viewport'
  const constellation = {
    nodes: [
      null,
      { id: 1, title: longTitle, category: 'entertainment', x: -0.5, y: 0.2, dwell_ms: 120000 },
      { id: 2, title: '{foo|bar} Essay', category: 'learning', x: 0.4, y: -0.3, dwell_ms: NaN },
      { id: 3, title: 'Valid Third', category: 'entertainment', x: 0.1, y: 0.6, dwell_ms: 45000 },
      { id: 4, title: 'Bad Coord', category: 'learning', x: NaN, y: 0.2, dwell_ms: 5000 },
    ],
    edges: [
      null,
      { source: 1, target: 2, similarity: 0.8, bridge: true },
      { source: 1, target: 4, similarity: 0.9, bridge: false },
    ],
  }

  const charts = buildCyberChartOptions({
    analysis,
    category: 'entertainment',
    settings,
    labels: { ...labels, categoryName: key => key === 'entertainment' ? 'Entertainment' : key, returnGlobal: 'All topics' },
    constellation,
  })

  // Malformed nodes/edges filtered out cleanly without throwing
  const graphSeries = charts.graph.series[0]
  assert.equal(graphSeries.data.length, 3)
  assert.equal(graphSeries.links.length, 1)

  // Tooltip escapes {style|...} richText syntax and wraps/truncates long titles cleanly
  const formattedTooltip = graphSeries.tooltip.formatter({ dataType: 'node', data: graphSeries.data[0] })
  assert.equal(/\{[a-zA-Z0-9_]+\|/.test(formattedTooltip), false, 'Tooltip must escape ECharts richText tags')
  assert.ok(formattedTooltip.includes('…'), 'Long title must truncate cleanly with ellipsis')
  assert.ok(charts.pie.tooltip.confine === true && charts.graph.tooltip.confine === true)

  // Filtered donut center label wraps onto 2 compact centered lines with width/overflow bounds
  const centerLabel = charts.pie.graphic[0].children[1].style
  assert.ok(centerLabel.text.includes('\n'), 'Filtered donut center splits category and return hint onto two lines')
  assert.equal(centerLabel.overflow, 'truncate')
  assert.ok(centerLabel.width <= 100)

  // Responsive horizon standby lines scale from chartWidths and stay centered
  const standbyNarrow = buildCyberChartOptions({
    analysis: emptyAnalysis(),
    settings,
    labels,
    chartWidths: { repetition: 260, sentiment: 500 },
  })
  assert.equal(standbyNarrow.repetition.graphic[1].left, 'center')
  assert.equal(standbyNarrow.repetition.graphic[1].shape.x2, Math.round(260 * 0.8))
  assert.equal(standbyNarrow.sentiment.graphic[1].shape.x2, Math.round(500 * 0.8))
})

test('R20.1 P2 #11: Entertainment center label fits without premature truncation, statisticalStructure escapes richText, and ready-state missingMetric standby scales to chartWidths', () => {
  const analysis = ready()
  analysis.counts = { entertainment: 4, other: 2 }
  const enCharts = buildCyberChartOptions({
    analysis,
    category: 'entertainment',
    settings,
    labels: { ...labels, categoryName: key => (key === 'entertainment' ? 'Entertainment' : key), returnGlobal: 'All topics' },
    chartWidths: { repetition: 320, sentiment: 410 },
  })
  // 'Entertainment' (13 units) <= 14 visual units must not truncate prematurely
  const centerText = enCharts.pie.graphic[0].children[1].style.text
  assert.equal(centerText, 'Entertainment\nAll topics')
  // Ready-state filtered category without time-series renders missingMetric standby horizon scaled to chartWidths
  assert.equal(enCharts.repetition.series.length, 0)
  assert.equal(enCharts.repetition.graphic[0].style.text, labels.missingMetric)
  assert.equal(enCharts.repetition.graphic[1].shape.x2, Math.round(320 * 0.8))
  assert.equal(enCharts.sentiment.series.length, 0)
  assert.equal(enCharts.sentiment.graphic[1].shape.x2, Math.round(410 * 0.8))

  // statisticalStructure escapes ECharts richText tokens in category names & root label (global + filtered)
  const injectedLabels = {
    ...labels,
    graphRoot: '{danger|Root}',
    categoryName: key => `{red|${key}}`,
  }
  const globalStruct = statisticalStructure({ analysis, category: 'global', settings, labels: injectedLabels })
  assert.equal(/\{[a-zA-Z0-9_]+\|/.test(globalStruct.nodes[0].name), false)
  assert.ok(globalStruct.nodes.slice(1).every(n => !/\{[a-zA-Z0-9_]+\|/.test(n.name)))

  const filteredStruct = statisticalStructure({ analysis: ready(), category: 'learning', settings, labels: injectedLabels })
  assert.equal(/\{[a-zA-Z0-9_]+\|/.test(filteredStruct.nodes[0].name), false)
})

test('Contract C: explicit edge.cross_topic boolean overrides same-category bridge=true across chart links and isCrossTopicBridge', () => {
  const catMap = new Map([[1, 'learning'], [2, 'learning'], [3, 'news']])
  assert.equal(isCrossTopicBridge({ source: 1, target: 2, bridge: true, cross_topic: false }, catMap), false)
  assert.equal(isCrossTopicBridge({ source: 1, target: 3, bridge: true, cross_topic: true }, catMap), true)
  assert.equal(isCrossTopicBridge({ source: 1, target: 3, bridge: false }, catMap), true)
  assert.equal(isCrossTopicBridge({ source: 1, target: 2, bridge: true }, catMap), false)

  const analysis = ready()
  analysis.counts = { learning: 2, news: 1 }
  const constellation = {
    nodes: [
      { id: 1, title: 'SQLite WAL', category: 'learning', x: -0.5, y: 0.2, dwell_ms: 120000 },
      { id: 2, title: 'Simon Willison', category: 'learning', x: -0.3, y: 0.1, dwell_ms: 90000 },
      { id: 3, title: '36kr Local LLM', category: 'news', x: 0.5, y: -0.2, dwell_ms: 85000 },
    ],
    edges: [
      { source: 1, target: 2, similarity: 0.31, bridge: true, cross_topic: false },
      { source: 2, target: 3, similarity: 0.34, bridge: true, cross_topic: true },
    ],
  }
  const charts = buildCyberChartOptions({ analysis, category: 'global', settings, labels, constellation })
  const links = charts.graph.series[0].links
  assert.equal(links[0].lineStyle.type, 'solid', 'Same-category cross_topic=false edge renders solid even when bridge=true')
  assert.equal(links[1].lineStyle.type, 'dashed', 'Cross-topic edge renders dashed')
})
