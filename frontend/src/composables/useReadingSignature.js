// Pure helpers for Signature Features:
// 1. 4-Axis Reading Balance Compass (ReadingBalanceCompass.vue)
// 2. Anti-Hoarding Continue Reading Shelf (ContinueReadingShelf.vue)
// Strictly preserves missing-data semantics (null never becomes fake 0) and safe HTTP(S) URLs.
import { safeHttpUrl, formatDwellDuration, classifyDigestionTier } from '../dashboard-data.js'
import { safeExternalHttpUrl } from './useErrorFormatting.js'

export { safeExternalHttpUrl }

export const CONTINUE_SHELF_MAX_ITEMS = 3
export const CONTINUE_MIN_SCROLL_PCT = 15
export const CONTINUE_MAX_SCROLL_PCT = 70
export const CONTINUE_PREFERRED_DWELL_MS = 30_000
export const COMPASS_MIN_REVISIT_RECORDS = 3

function readFinitePct(value) {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0 || value > 100) return null
  return Math.round(value)
}

function readPositiveMs(value) {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : 0
}

function readFiniteScrollPct(item) {
  const candidates = [
    item?.attention?.max_scroll_pct,
    item?.max_scroll_pct,
    item?.scroll_pct,
  ]
  for (const val of candidates) {
    if (typeof val === 'number' && Number.isFinite(val) && val >= 0 && val <= 100) {
      return val
    }
  }
  return null
}

function readVisitCount(item) {
  const candidates = [
    item?.attention?.visit_count,
    item?.attention?.visits,
    item?.visit_count,
  ]
  for (const val of candidates) {
    if (typeof val === 'number' && Number.isFinite(val) && val >= 0) return val
  }
  return 0
}

/**
 * Compute the 4 real measured axes for the Reading Balance Compass.
 * Unmeasured axes remain strictly null so the UI never fabricates 0%.
 *
 * @param {Record<string, any> | null | undefined} metabolism
 * @param {Array<Record<string, any>>} [recordsItems=[]]
 */
export function computeReadingBalance(metabolism, recordsItems = []) {
  const rings = metabolism?.rings || {}
  const depth = readFinitePct(rings.deep_signal?.score ?? rings.deep_ratio_pct)
  const pace = readFinitePct(rings.focus_calm?.score ?? rings.calm_ratio_pct)
  const variety = readFinitePct(rings.perspective_entropy?.score ?? rings.diversity_pct)

  const validRecords = Array.isArray(recordsItems)
    ? recordsItems.filter(it => it && typeof it === 'object' && !Array.isArray(it))
    : []

  let revisit = null
  if (validRecords.length >= COMPASS_MIN_REVISIT_RECORDS) {
    const serendipityList = [
      ...(Array.isArray(metabolism?.serendipity) ? metabolism.serendipity : []),
      ...(Array.isArray(metabolism?.serendipity_gems) ? metabolism.serendipity_gems : []),
    ]
    const serendipityIds = new Set(
      serendipityList
        .filter(gem => gem && typeof gem === 'object' && gem.id !== null && gem.id !== undefined)
        .map(gem => String(gem.id))
    )

    let matched = 0
    for (const item of validRecords) {
      const visits = readVisitCount(item)
      const starred = Boolean(item?.curation?.starred || item?.starred)
      const serendipityMatch = Boolean(item?.is_serendipity_match)
        || (item?.id !== null && item?.id !== undefined && serendipityIds.has(String(item.id)))
      if (visits >= 2 || starred || serendipityMatch) {
        matched += 1
      }
    }
    revisit = Math.max(0, Math.min(100, Math.round((matched / validRecords.length) * 100)))
  }

  const axes = [
    { id: 'depth', score: depth, measured: depth !== null },
    { id: 'pace', score: pace, measured: pace !== null },
    { id: 'variety', score: variety, measured: variety !== null },
    { id: 'revisit', score: revisit, measured: revisit !== null },
  ]
  const measuredCount = axes.filter(a => a.measured).length
  const hasPolygon = measuredCount >= 3

  let summaryKey = 'compassSummaryForming'
  if (hasPolygon) {
    if (depth !== null && depth < 25 && variety !== null && variety < 25) {
      summaryKey = 'compassSummaryForming'
    } else if (pace !== null && pace < 55) {
      summaryKey = 'compassSummaryFastPace'
    } else if (depth !== null && depth >= 60 && (pace === null || pace >= 65) && (variety === null || variety >= 50)) {
      summaryKey = 'compassSummarySteadyBroad'
    } else if (depth !== null && depth >= 65 && variety !== null && variety < 40) {
      summaryKey = 'compassSummaryDeepNarrow'
    } else if (revisit !== null && revisit >= 30 && depth !== null && depth >= 50) {
      summaryKey = 'compassSummaryRevisitStrong'
    } else if (variety !== null && variety >= 65 && depth !== null && depth < 45) {
      summaryKey = 'compassSummaryBroadLight'
    } else {
      summaryKey = 'compassSummaryBalanced'
    }
  }

  return {
    axes,
    scores: { depth, pace, variety, revisit },
    measuredCount,
    hasPolygon,
    summaryKey,
  }
}

/**
 * Compute pure-SVG diamond coordinates for the 4 compass axes.
 * Order: top (depth), right (pace), bottom (variety), left (revisit).
 *
 * @param {Array<{ id: string, score: number | null, measured: boolean }>} axes
 * @param {{ size?: number, radius?: number }} [options]
 */
export function computeCompassGeometry(axes, { size = 128, radius = 46 } = {}) {
  const cx = size / 2
  const cy = size / 2
  const dirs = [
    { dx: 0, dy: -1 }, // top: depth
    { dx: 1, dy: 0 },  // right: pace
    { dx: 0, dy: 1 },  // bottom: variety
    { dx: -1, dy: 0 }, // left: revisit
  ]

  const fmt = n => Number(n.toFixed(2))
  const diamondAt = ratio => dirs
    .map(d => `${fmt(cx + d.dx * radius * ratio)},${fmt(cy + d.dy * radius * ratio)}`)
    .join(' ')

  const vertices = axes.slice(0, 4).map((axis, idx) => {
    const d = dirs[idx]
    const tipX = fmt(cx + d.dx * radius)
    const tipY = fmt(cy + d.dy * radius)
    if (!axis.measured || axis.score === null) {
      return { ...axis, tipX, tipY, pointX: null, pointY: null }
    }
    const r = (Math.max(0, Math.min(100, axis.score)) / 100) * radius
    return {
      ...axis,
      tipX,
      tipY,
      pointX: fmt(cx + d.dx * r),
      pointY: fmt(cy + d.dy * r),
    }
  })

  const measuredVertices = vertices.filter(v => v.pointX !== null && v.pointY !== null)
  const hasPolygon = measuredVertices.length >= 3
  const polygonPoints = hasPolygon
    ? measuredVertices.map(v => `${v.pointX},${v.pointY}`).join(' ')
    : ''

  return {
    size,
    cx,
    cy,
    radius,
    outerDiamondPoints: diamondAt(1),
    midDiamondPoints: diamondAt(0.5),
    axisLines: [
      { x1: cx, y1: fmt(cy - radius), x2: cx, y2: fmt(cy + radius) },
      { x1: fmt(cx - radius), y1: cy, x2: fmt(cx + radius), y2: cy },
    ],
    vertices,
    hasPolygon,
    polygonPoints,
  }
}

/**
 * Determine whether an item has already been marked finished/dismissed via curation.
 * Supports both backend string overrides ('deep' | 'dismissed') and numeric overrides (>= 90).
 *
 * @param {Record<string, any> | null | undefined} item
 * @returns {boolean}
 */
export function isDigestionMarkedDone(item) {
  const override = item?.curation?.digestion_override ?? item?.digestion_override ?? null
  if (override === 'deep' || override === 'dismissed') return true
  if (typeof override === 'number' && Number.isFinite(override) && override >= 90) return true
  return false
}

/**
 * Extract safe hostname and surrogate-safe domain monogram from an HTTP(S) URL.
 *
 * @param {string | null | undefined} rawUrl
 * @returns {{ host: string, monogram: string }}
 */
export function extractDomainMeta(rawUrl) {
  const safe = safeHttpUrl(rawUrl)
  if (!safe) return { host: '', monogram: '·' }
  try {
    const host = new URL(safe).hostname.toLowerCase().replace(/^www\./, '')
    const firstChar = Array.from(host)[0]
    return { host, monogram: firstChar ? firstChar.toUpperCase() : '·' }
  } catch {
    return { host: '', monogram: '·' }
  }
}

/**
 * Resolve how the "Continue" action should open an article safely.
 * Strictly allows only http:/https: without credentials; redirects sample/RFC 2606 .invalid
 * or unsafe URLs to the local detail drawer instead of window.open.
 *
 * @param {string | null | undefined} rawUrl
 * @param {{ isSample?: boolean }} [options]
 * @returns {{ mode: 'external' | 'drawer', url: string | null }}
 */
export function resolveContinueTarget(rawUrl, { isSample = false } = {}) {
  const url = safeExternalHttpUrl(rawUrl, { isSample })
  return url ? { mode: 'external', url } : { mode: 'drawer', url: null }
}

/**
 * Select at most 3 half-read articles for the anti-hoarding Continue Reading shelf.
 * Strictly aligned with classifyDigestionTier(...) === 'continue' so DietNarrativeReceipt,
 * ContinueReadingShelf, and RecordsDrawer always agree 100% (15 <= scroll < 70, dwell >= 30s,
 * excludes deep reads, media URLs, <30s skims, and marked-done overrides).
 *
 * @param {Array<Record<string, any>>} recordsItems
 * @param {{ maxItems?: number }} [options]
 */
export function selectContinueReadingItems(recordsItems, { maxItems = CONTINUE_SHELF_MAX_ITEMS } = {}) {
  if (!Array.isArray(recordsItems) || !recordsItems.length) return []
  const cap = Math.max(0, Math.min(CONTINUE_SHELF_MAX_ITEMS, Math.floor(Number(maxItems) || CONTINUE_SHELF_MAX_ITEMS)))
  if (cap === 0) return []

  const eligible = []
  for (const item of recordsItems) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) continue
    if (item.id === null || item.id === undefined || item.id === '') continue
    if (isDigestionMarkedDone(item)) continue

    const scrollPct = readFiniteScrollPct(item)
    const dwellMs = readPositiveMs(
      item?.attention?.total_dwell_ms
      ?? item?.attention?.active_dwell_ms
      ?? item?.active_dwell_ms
      ?? item?.dwell_ms
    )
    const rawOverride = item?.curation?.digestion_override ?? item?.digestion_override ?? null
    const digestionOverride = typeof rawOverride === 'string' ? rawOverride : null
    const url = typeof item.url === 'string' ? item.url : ''

    if (
      scrollPct === null
      || classifyDigestionTier({ url, dwellMs, scrollPct, digestionOverride }) !== 'continue'
    ) {
      continue
    }

    const ts = typeof item.ts === 'number' && Number.isFinite(item.ts) ? item.ts : 0
    const { host, monogram } = extractDomainMeta(url)

    eligible.push({
      id: item.id,
      title: typeof item.title === 'string' ? item.title.trim() : '',
      url,
      host,
      monogram,
      scrollPct: Math.round(scrollPct),
      rawScrollPct: scrollPct,
      dwellMs,
      dwellLabel: formatDwellDuration(dwellMs),
      hasPreferredDwell: dwellMs >= CONTINUE_PREFERRED_DWELL_MS,
      ts,
      item,
    })
  }

  eligible.sort((a, b) => (
    (Number(b.hasPreferredDwell) - Number(a.hasPreferredDwell))
    || (b.rawScrollPct - a.rawScrollPct)
    || (b.dwellMs - a.dwellMs)
    || (b.ts - a.ts)
    || (Number(b.id) - Number(a.id))
  ))

  return eligible.slice(0, cap)
}
