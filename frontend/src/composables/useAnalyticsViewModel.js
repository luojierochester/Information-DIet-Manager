// Derived analytics view-model composable for the Quiet Tech Observatory dashboard.
// Preserves strict missing-data semantics (never invents metrics or hides null gaps).
import { computed } from 'vue'
import { resolveStarCategory, TOPIC_COLORS } from '../cyber-charts.js'
import { parseTimezoneOffsetMinutes } from '../dashboard-data.js'

/**
 * Compute reactive dashboard summary labels, topic breakdowns, constellation
 * bridge counts, echo diagnostics, and sentiment footers from active snapshot state.
 *
 * @param {Object} deps
 * @param {import('vue').Ref<any>} deps.analysis
 * @param {import('vue').Ref<any>} deps.metabolismData
 * @param {import('vue').Ref<string>} deps.category
 * @param {import('vue').Ref<any>} deps.attentionData
 * @param {Record<string, any>} deps.analysisOptions
 * @param {Record<string, any>} deps.settings
 * @param {import('vue').ComputedRef<string>} deps.lang
 * @param {import('vue').ComputedRef<Record<string, any>>} deps.t
 */
export function useAnalyticsViewModel({
  analysis,
  metabolismData,
  category,
  attentionData,
  analysisOptions,
  settings,
  lang,
  t,
}) {
  const categoryLabel = key => (key === 'global' ? t.value.allCategories : (t.value.cats[key] || key))
  const sourceLabel = source => (
    source === 'plugin' ? t.value.plugin : source === 'import' ? t.value.imported : (source || t.value.unknown)
  )

  const formatTime = value => (
    typeof value === 'number' && Number.isFinite(new Date(value).getTime())
      ? new Date(value).toLocaleString(lang.value === 'zh' ? 'zh-CN' : 'en-GB')
      : t.value.unknown
  )

  const formatZoneTime = (value, tzLabel = 'UTC') => {
    if (typeof value !== 'number' || !Number.isFinite(new Date(value).getTime())) return t.value.unknown
    const offset = parseTimezoneOffsetMinutes(tzLabel)
    return new Date(value + offset * 60000).toISOString().replace('T', ' ').slice(0, 16)
  }

  const isLiveConstellation = computed(() => {
    if (analysis.value.status !== 'ready') return false
    const c = metabolismData.value?.constellation
    if (!c || Number(c.nodeCount || 0) < 3 || !Array.isArray(c.nodes)) return false
    if (category.value === 'global') return true
    if (!(Number(analysis.value.counts?.[category.value]) > 0)) return false
    return c.nodes.some(star => resolveStarCategory(star) === category.value)
  })

  const analysisHeadline = computed(() => {
    const state = analysis.value
    return (t.value.states[state.status] || t.value.states.request_error).replace('{n}', state.minimumRecords ?? '—')
  })

  const analysisCoverageDetail = computed(() => {
    const state = analysis.value
    if (state.status !== 'ready' || !state.coverage) return ''
    const coverage = state.coverage
    const values = {
      n: coverage.record_count,
      categories: coverage.category_count,
      sentiments: coverage.sentiment_count,
      timestamps: coverage.timestamp_count,
      comparisons: coverage.comparison_count,
      pairs: Math.max(0, coverage.record_count - 1),
      tz: state.dateTimezone || 'UTC',
    }
    return t.value.metricCoverage.replace(/\{(\w+)\}/g, (_, key) => values[key])
  })

  const highSimilarityCount = computed(() => {
    const hist = analysis.value.similarityHistogram || {}
    return Object.hasOwn(hist, '0.8-1.0') ? hist['0.8-1.0'] : null
  })

  const cognitiveAgitation = computed(() => {
    const switchPct = attentionData.value?.switchPercent ?? metabolismData.value?.rings?.focus_calm?.rapid_switch_pct
    const highSim = highSimilarityCount.value
    if (typeof switchPct === 'number' && switchPct > 40) return Math.min(1, switchPct / 100)
    if (typeof highSim === 'number' && highSim > 4) return Math.min(0.85, 0.25 + highSim * 0.06)
    return 0.14
  })

  const peakHourLabel = computed(() => {
    const entries = Object.entries(analysis.value.hourlyDistribution || {}).filter(([, count]) => count > 0)
    if (!entries.length) return null
    entries.sort((a, b) => b[1] - a[1] || Number(a[0]) - Number(b[0]))
    const [hour, count] = entries[0]
    return `${String(Number(hour)).padStart(2, '0')}:00 (${count})`
  })

  const validGlobalSentiment = computed(() => {
    const dist = analysis.value.sentimentDistribution || {}
    const pos = dist.positive
    const neu = dist.neutral
    const neg = dist.negative
    if (![pos, neu, neg].every(v => typeof v === 'number' && Number.isFinite(v) && v >= 0)) return null
    return { pos, neu, neg }
  })

  const sentimentMixLabel = computed(() => {
    const vals = validGlobalSentiment.value
    if (!vals) return null
    const fmt = val => Number(val.toFixed(1))
    return `${t.value.positive} ${fmt(vals.pos)}% · ${t.value.neutral} ${fmt(vals.neu)}% · ${t.value.negative} ${fmt(vals.neg)}%`
  })

  const activeCrossBridgeCount = computed(() => {
    if (!isLiveConstellation.value) return 0
    const c = metabolismData.value?.constellation
    const nodes = c?.nodes || []
    const edges = c?.edges || []
    const catById = new Map(nodes.map(s => [s.id, resolveStarCategory(s)]))
    const uniqueCats = new Set(catById.values())
    const isCross = e => (
      uniqueCats.size > 1
        ? catById.get(e.source) !== catById.get(e.target)
        : Boolean(e.bridge)
    )
    if (category.value === 'global') {
      return edges.filter(isCross).length
    }
    return edges.filter(e => (
      isCross(e) && (catById.get(e.source) === category.value || catById.get(e.target) === category.value)
    )).length
  })

  const constellationBadgeText = computed(() => {
    if (!isLiveConstellation.value) return t.value.constellationFallbackBadge
    const c = metabolismData.value?.constellation
    const crossCount = activeCrossBridgeCount.value
    const unit = t.value.constellationUnitPages || ''
    if (category.value === 'global') {
      const nodes = Number(c?.nodeCount || 0)
      const edges = Number(c?.edgeCount || 0)
      return edges > 0
        ? `${nodes} ${unit} · ${edges} ${t.value.constellationLinks} · ${crossCount} ${t.value.constellationBridges}`
        : `${nodes} ${unit}`
    }
    const matchedIds = new Set(
      (c?.nodes || []).filter(s => resolveStarCategory(s) === category.value).map(s => s.id)
    )
    const nodes = matchedIds.size
    const edges = (c?.edges || []).filter(e => matchedIds.has(e.source) || matchedIds.has(e.target)).length
    return edges > 0
      ? `${nodes} ${unit} · ${edges} ${t.value.constellationLinks} · ${crossCount} ${t.value.constellationBridges}`
      : `${nodes} ${unit}`
  })

  const echoDiagnosticBadge = computed(() => {
    if (analysis.value.status !== 'ready') return null
    const pts = (analysis.value.series?.[category.value]?.repeat || []).filter(v => typeof v === 'number' && Number.isFinite(v))
    if (!pts.length) return null
    const mean = Number((pts.reduce((s, v) => s + v, 0) / pts.length).toFixed(1))
    const peak = Number(Math.max(...pts).toFixed(1))
    if (peak >= 35) return { tone: 'amber', label: t.value.echoPeak.replace('{peak}', peak) }
    if (mean <= 15) return { tone: 'emerald', label: t.value.echoDiverse.replace('{mean}', mean) }
    return { tone: 'cyan', label: t.value.echoModerate.replace('{mean}', mean) }
  })

  const hasSentimentSeries = computed(() => {
    if (analysis.value.status !== 'ready') return false
    const s = analysis.value.series?.[category.value]
    if (!s) return false
    return ['positive', 'neutral', 'negative'].some(
      metric => Array.isArray(s[metric]) && s[metric].some(v => typeof v === 'number' && Number.isFinite(v))
    )
  })

  const hasSentimentSummary = computed(() => {
    if (analysis.value.status !== 'ready') return false
    if (category.value === 'global') {
      const vals = validGlobalSentiment.value
      return Boolean(vals && (vals.pos + vals.neu + vals.neg) > 0)
    }
    const s = analysis.value.series?.[category.value]
    if (!s) return false
    const avg = arr => {
      const valid = (arr || []).filter(v => typeof v === 'number' && Number.isFinite(v))
      return valid.length ? valid.reduce((a, b) => a + b, 0) / valid.length : null
    }
    const pos = avg(s.positive)
    const neu = avg(s.neutral)
    const neg = avg(s.negative)
    return pos !== null && neu !== null && neg !== null && (pos + neu + neg) > 0
  })

  const sentimentSummaryValues = computed(() => {
    if (!hasSentimentSummary.value) return null
    if (category.value === 'global') return validGlobalSentiment.value
    const s = analysis.value.series?.[category.value]
    const avg = arr => {
      const valid = (arr || []).filter(v => typeof v === 'number' && Number.isFinite(v))
      return valid.length ? valid.reduce((a, b) => a + b, 0) / valid.length : 0
    }
    return { pos: avg(s.positive), neu: avg(s.neutral), neg: avg(s.negative) }
  })

  const topicBreakdown = computed(() => {
    if (analysis.value.status !== 'ready') return []
    const entries = Object.entries(analysis.value.counts || {})
      .filter(([, v]) => Number.isSafeInteger(v) && v > 0)
    const totalCount = entries.reduce((sum, [, v]) => sum + v, 0)
    if (!totalCount) return []

    const dwellByCat = {}
    let totalDwell = 0
    const stars = metabolismData.value?.constellation?.nodes
    if (Array.isArray(stars)) {
      for (const s of stars) {
        const ms = Math.max(0, Number(s?.dwell_ms || 0))
        if (ms <= 0) continue
        const k = resolveStarCategory(s)
        dwellByCat[k] = (dwellByCat[k] || 0) + ms
        totalDwell += ms
      }
    }

    return entries
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([id, count]) => {
        const countShare = count / totalCount
        const dwellShare = totalDwell > 0 ? (dwellByCat[id] || 0) / totalDwell : null
        return {
          id,
          label: categoryLabel(id),
          count,
          countPct: Number((countShare * 100).toFixed(1)),
          dwellPct: dwellShare !== null ? Math.round(dwellShare * 100) : null,
          isDeepHeavy: dwellShare !== null && (dwellShare - countShare) >= 0.08,
          color: TOPIC_COLORS[id] || settings.themeColor,
        }
      })
  })

  const hasTopicDwellRing = computed(() => topicBreakdown.value.some(item => (item.dwellPct || 0) > 0))

  const snapshotWindowDays = computed(() => {
    if (analysis.value.status === 'ready') {
      const explicit = Number(analysis.value.window?.days)
      if (Number.isFinite(explicit) && explicit > 0) return Math.round(explicit)
      const fromTs = analysis.value.window?.from_ts
      const toTs = analysis.value.window?.to_ts
      if (Number.isFinite(fromTs) && Number.isFinite(toTs) && toTs > fromTs) {
        return Math.max(1, Math.round((toTs - fromTs) / 86400000))
      }
    }
    const metaDays = Number(metabolismData.value?.windowDays)
    if (Number.isFinite(metaDays) && metaDays > 0) return Math.round(metaDays)
    const fallback = Number(analysisOptions.days)
    return Number.isFinite(fallback) && fallback > 0 ? Math.round(fallback) : 7
  })

  const echoFooterMeta = computed(() => {
    if (analysis.value.status !== 'ready') return null
    const s = analysis.value.series?.[category.value]
    if (!s || !Array.isArray(s.dates) || !Array.isArray(s.repeat)) return null
    const pairs = []
    s.repeat.forEach((val, idx) => {
      if (typeof val === 'number' && Number.isFinite(val)) {
        const rawDate = String(s.dates[idx] || '')
        pairs.push({ val, day: /^\d{4}-\d{2}-\d{2}$/.test(rawDate) ? rawDate.slice(5) : rawDate })
      }
    })
    if (!pairs.length) return null
    const cleanCount = pairs.filter(p => p.val < 35).length
    const peakItem = pairs.reduce((best, cur) => (cur.val > best.val ? cur : best), pairs[0])
    return {
      cleanLabel: t.value.echoCleanDays.replace('{clean}', cleanCount).replace('{total}', pairs.length),
      peakLabel: peakItem.val <= 0
        ? t.value.echoNoRepeats.replace('{days}', snapshotWindowDays.value)
        : t.value.echoPeakDay.replace('{peak}', Number(peakItem.val.toFixed(1))).replace('{day}', peakItem.day),
    }
  })

  const sentimentFooterText = computed(() => {
    const vals = sentimentSummaryValues.value
    if (!vals) return null
    const fmt = val => Number((Number(val) || 0).toFixed(1))
    return `${t.value.positive} ${fmt(vals.pos)}% · ${t.value.neutral} ${fmt(vals.neu)}% · ${t.value.negative} ${fmt(vals.neg)}%`
  })

  return {
    categoryLabel,
    sourceLabel,
    formatTime,
    formatZoneTime,
    isLiveConstellation,
    analysisHeadline,
    analysisCoverageDetail,
    highSimilarityCount,
    cognitiveAgitation,
    peakHourLabel,
    validGlobalSentiment,
    sentimentMixLabel,
    activeCrossBridgeCount,
    constellationBadgeText,
    echoDiagnosticBadge,
    hasSentimentSeries,
    hasSentimentSummary,
    sentimentSummaryValues,
    topicBreakdown,
    hasTopicDwellRing,
    snapshotWindowDays,
    echoFooterMeta,
    sentimentFooterText,
  }
}
