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

test('Round 23 chart legibility & interaction: roam=move, outlier compression, >=12px fonts, containLabel, clip=false, fallback categoryKey', () => {
  const analysis = ready()
  analysis.counts = { learning: 4, news: 2 }
  const constellation = {
    nodes: [
      { id: 1, title: 'Cluster A', category: 'learning', x: -0.2, y: 0.1, dwell_ms: 180000 },
      { id: 2, title: 'Cluster B', category: 'learning', x: 0.0, y: 0.0, dwell_ms: 160000 },
      { id: 3, title: 'Cluster C', category: 'learning', x: 0.2, y: -0.1, dwell_ms: 140000 },
      { id: 4, title: 'Cluster D', category: 'news', x: 0.1, y: 0.2, dwell_ms: 120000 },
      { id: 5, title: 'Far Outlier', category: 'news', x: 25, y: -18, dwell_ms: 90000 },
    ],
    edges: [{ source: 1, target: 4, similarity: 0.72, bridge: true, cross_topic: true }],
  }
  const charts = buildCyberChartOptions({ analysis, category: 'global', settings, labels, constellation })
  const graphSeries = charts.graph.series[0]
  assert.equal(graphSeries.roam, 'move', 'Constellation must use roam: move so mouse wheel never hijacks page scroll')
  assert.deepEqual(graphSeries.labelLayout, { hideOverlap: true, moveOverlap: 'shiftY' })

  // Robust outlier compression prevents a single extreme coordinate from crushing clustered nodes
  const xs = graphSeries.data.map(n => n.x)
  const clusterXs = xs.slice(0, 4)
  const clusterSpan = Math.max(...clusterXs) - Math.min(...clusterXs)
  const totalSpan = Math.max(...xs) - Math.min(...xs)
  assert.ok(clusterSpan / totalSpan > 0.15, `Clustered stars should retain readable spatial spread (got ${(clusterSpan / totalSpan).toFixed(3)})`)

  // Repetition & sentiment grid containLabel + clip: false on line series + >= 12px axis/legend fonts
  assert.equal(charts.repetition.grid.containLabel, true)
  assert.equal(charts.repetition.series[0].clip, false)
  assert.ok(charts.repetition.xAxis.axisLabel.fontSize >= 12)
  assert.ok(charts.repetition.yAxis.axisLabel.fontSize >= 12)
  assert.equal(charts.sentiment.grid.containLabel, true)
  assert.ok(charts.sentiment.legend.textStyle.fontSize >= 12)
  assert.ok(charts.sentiment.series.every(s => s.clip === false))

  // Fallback graph exposes categoryKey on category nodes for click drilldown
  const fallback = buildCyberChartOptions({ analysis, category: 'global', settings, labels, constellation: null })
  const catNodes = fallback.graph.series[0].data.slice(1)
  assert.ok(catNodes.every(n => typeof n.categoryKey === 'string' && n.categoryKey.length > 0))
})

test('Round 23.1 Constellation perimeter landmarks avoid sibling node collisions in dense clusters', () => {
  const analysis = ready()
  analysis.counts = { learning: 14, tools: 4, news: 4, social: 4 }
  // Mirrors dense top-center cluster + bottom pair + far-right outlier layout
  const nodes = [
    { id: 1, title: 'Interior Hub Note', category: 'learning', x: 0.0, y: 0.0, dwell_ms: 480000 },
    { id: 2, title: 'Cluster Neighbor A', category: 'learning', x: 0.08, y: 0.02, dwell_ms: 210000 },
    { id: 3, title: 'Cluster Neighbor B', category: 'learning', x: 0.14, y: -0.02, dwell_ms: 190000 },
    { id: 4, title: 'Cluster Neighbor C', category: 'learning', x: -0.06, y: 0.05, dwell_ms: 180000 },
    { id: 5, title: 'Cluster Neighbor D', category: 'tools', x: 0.04, y: -0.08, dwell_ms: 170000 },
    { id: 6, title: 'Cluster Neighbor E', category: 'tools', x: 0.12, y: 0.09, dwell_ms: 160000 },
    { id: 7, title: 'Cluster Neighbor F', category: 'news', x: -0.10, y: -0.06, dwell_ms: 150000 },
    { id: 8, title: 'Top-Left Perimeter Essay', category: 'learning', x: -0.45, y: -0.35, dwell_ms: 260000 },
    { id: 9, title: 'Right Perimeter Guide', category: 'tools', x: 0.35, y: 0.15, dwell_ms: 240000 },
    { id: 10, title: 'Bottom Isolated Essay', category: 'social', x: -0.05, y: 0.78, dwell_ms: 220000 },
    { id: 11, title: 'Bottom Sibling Essay', category: 'social', x: -0.09, y: 0.82, dwell_ms: 110000 },
    { id: 12, title: 'Far Right Outlier', category: 'news', x: 0.98, y: -0.18, dwell_ms: 95000 },
  ]
  const edges = [
    { source: 1, target: 2, similarity: 0.82, bridge: false },
    { source: 1, target: 3, similarity: 0.78, bridge: false },
    { source: 1, target: 4, similarity: 0.76, bridge: false },
    { source: 1, target: 5, similarity: 0.74, bridge: true, cross_topic: true },
    { source: 8, target: 9, similarity: 0.68, bridge: true, cross_topic: true },
  ]
  const charts = buildCyberChartOptions({
    analysis,
    category: 'global',
    settings,
    labels,
    constellation: { nodes, edges },
  })
  const data = charts.graph.series[0].data
  const labeled = data.filter(n => n.label.show)
  assert.ok(labeled.length >= 3 && labeled.length <= 4, `Expected 3–4 clear landmarks (got ${labeled.length})`)
  // Interior hub surrounded on all sides must NOT be chosen ahead of clear perimeter landmarks
  const interiorHub = data.find(n => n.itemId === 1)
  assert.equal(interiorHub.label.show, false, 'Buried interior hub should yield to zero-collision perimeter landmarks')
  // Every displayed label points into a collision-free direction relative to normalized siblings
  const xs = data.map(n => n.x)
  const ys = data.map(n => n.y)
  const minX = Math.min(...xs), maxX = Math.max(...xs)
  const minY = Math.min(...ys), maxY = Math.max(...ys)
  for (const lm of labeled) {
    const nx = (lm.x - minX) / (maxX - minX)
    const ny = (lm.y - minY) / (maxY - minY)
    const dir = lm.label.position
    assert.ok(['left', 'right', 'top', 'bottom'].includes(dir))
    const box = dir === 'right'
      ? { x0: nx + 0.042, x1: nx + 0.352, y0: ny - 0.06, y1: ny + 0.06 }
      : dir === 'left'
        ? { x0: nx - 0.352, x1: nx - 0.042, y0: ny - 0.06, y1: ny + 0.06 }
        : dir === 'top'
          ? { x0: nx - 0.155, x1: nx + 0.155, y0: ny - 0.162, y1: ny - 0.042 }
          : { x0: nx - 0.155, x1: nx + 0.155, y0: ny + 0.042, y1: ny + 0.162 }
    const hits = data.filter(other => {
      if (other.itemId === lm.itemId) return false
      const ox = (other.x - minX) / (maxX - minX)
      const oy = (other.y - minY) / (maxY - minY)
      return ox >= box.x0 - 0.048 && ox <= box.x1 + 0.048 && oy >= box.y0 - 0.048 && oy <= box.y1 + 0.048
    })
    assert.equal(hits.length, 0, `Landmark "${lm.name}" (${dir}) collided with ${hits.length} sibling node(s)`)
  }

  // Square/letterboxed graph (aspect ~1.0): upper-left CJK landmark points LEFT into open whitespace instead of crossing sibling dots to its right
  const squareNodes = [
    { id: 101, title: 'Sub-Quadratic Sequence Modeling', category: 'learning', x: 0.0, y: 0.0, dwell_ms: 280000 },
    { id: 102, title: '深夜热议：某品牌发布会现场参数争议全记录', category: 'news', x: 0.04, y: 0.18, dwell_ms: 260000 },
    { id: 103, title: 'Upper Blue Sibling', category: 'news', x: 0.38, y: 0.16, dwell_ms: 140000 },
    { id: 104, title: 'Center Green Sibling', category: 'learning', x: 0.50, y: 0.24, dwell_ms: 150000 },
    { id: 105, title: 'Cluster Core A', category: 'tools', x: 0.52, y: 0.38, dwell_ms: 130000 },
    { id: 106, title: 'Cluster Core B', category: 'tools', x: 0.60, y: 0.44, dwell_ms: 120000 },
    { id: 107, title: '川西秋季徒步轻量化装备复盘清单', category: 'social', x: 0.46, y: 0.58, dwell_ms: 240000 },
    { id: 108, title: '分享一套极简 Windows 窗口管理方案', category: 'learning', x: 0.42, y: 0.96, dwell_ms: 230000 },
    { id: 109, title: 'Far Right Dot', category: 'social', x: 0.98, y: 0.20, dwell_ms: 80000 },
  ]
  const squareCharts = buildCyberChartOptions({
    analysis,
    category: 'global',
    settings,
    labels,
    constellation: { nodes: squareNodes, edges: [] },
  })
  const cjkUpperLeft = squareCharts.graph.series[0].data.find(n => n.itemId === 102)
  if (cjkUpperLeft.label.show) {
    assert.notEqual(cjkUpperLeft.label.position, 'right', 'Upper-left CJK landmark in letterboxed graph must not point right across sibling dots')
  }
})
