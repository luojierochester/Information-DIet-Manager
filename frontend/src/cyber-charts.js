import { init as initChart, use as registerECharts, graphic } from 'echarts/core'
import { PieChart, GraphChart, LineChart, BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent, GraphicComponent, MarkLineComponent, MarkAreaComponent } from 'echarts/components'
import { LabelLayout } from 'echarts/features'
import { CanvasRenderer } from 'echarts/renderers'
import { CATEGORY_KEYS } from './dashboard-data.js'

registerECharts([
  PieChart,
  GraphChart,
  LineChart,
  BarChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  GraphicComponent,
  MarkLineComponent,
  MarkAreaComponent,
  LabelLayout,
  CanvasRenderer,
])

// Matte editorial topic palette (harmonious equal visual lightness, zero neon glare)
export const TOPIC_COLORS = {
  learning: '#689f87',      // muted sage
  tools: '#5a96a0',         // cool teal
  news: '#6c8bb8',          // calm slate-blue
  shopping: '#9082b2',      // dusty lavender
  social: '#ab8489',        // dusty rose-stone
  entertainment: '#c2a068', // soft ochre
  other: '#8c8b85',         // warm stone
}
const COLORS = TOPIC_COLORS
const LIGHT_MODE_INK = {
  '#689f87': '#3c6e59',
  '#5a96a0': '#2d636c',
  '#6c8bb8': '#3f5a82',
  '#9082b2': '#5c4e7e',
  '#ab8489': '#784c52',
  '#c2a068': '#85652c',
  '#8c8b85': '#56554f',
}
const lightInk = hex => LIGHT_MODE_INK[String(hex || '').toLowerCase()] || hex

const CHANNEL_TO_CATEGORY = {
  edu: 'learning',
  learning: 'learning',
  ent: 'entertainment',
  entertainment: 'entertainment',
  news: 'news',
  soc: 'social',
  social: 'social',
  tools: 'tools',
  shopping: 'shopping',
  other: 'other',
}

export function resolveStarCategory(star) {
  const rawCat = typeof star?.category === 'string' ? star.category.trim().toLowerCase() : ''
  if (rawCat && Object.hasOwn(COLORS, rawCat)) return rawCat
  const rawCh = typeof star?.channel === 'string' ? star.channel.trim().toLowerCase() : ''
  return rawCh && Object.hasOwn(CHANNEL_TO_CATEGORY, rawCh) ? CHANNEL_TO_CATEGORY[rawCh] : 'other'
}

export function isCrossTopicBridge(edge, catById) {
  if (!edge || typeof edge !== 'object') return false
  if (typeof edge.cross_topic === 'boolean') return edge.cross_topic
  const catA = catById?.get(edge.source)
  const catB = catById?.get(edge.target)
  return Boolean(catA && catB && catA !== catB)
}

const percentage = value => typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100 ? value : null
const colorFor = (key, settings) => Object.hasOwn(COLORS, key) ? COLORS[key] : settings.themeColor
const emptySeries = () => ({ dates: [], repeat: [], positive: [], neutral: [], negative: [] })

const isolatedPointSize = values => (_value, { dataIndex }) => (
  values[dataIndex] !== null
  && (dataIndex === 0 || values[dataIndex - 1] === null)
  && (dataIndex === values.length - 1 || values[dataIndex + 1] === null)
    ? 6 : 0
)

function categoryCounts(analysis) {
  if (analysis?.status !== 'ready') return []
  return Object.entries(analysis.counts || {})
    .filter(([, value]) => Number.isSafeInteger(value) && value > 0)
    .sort(([a], [b]) => {
      const rank = key => CATEGORY_KEYS.includes(key) ? CATEGORY_KEYS.indexOf(key) : CATEGORY_KEYS.length
      return rank(a) - rank(b) || a.localeCompare(b)
    })
}

function selectedSeries(analysis, category) {
  if (analysis?.status !== 'ready') return emptySeries()
  const supplied = analysis.series?.[category]
  if (!Array.isArray(supplied?.dates)) return emptySeries()
  const result = { dates: [...supplied.dates] }
  for (const metric of ['repeat', 'positive', 'neutral', 'negative']) {
    result[metric] = result.dates.map((_, index) => percentage(supplied[metric]?.[index]))
  }
  return result
}

export function statisticalStructure({ analysis, category = 'global', settings, labels }) {
  const nodes = [], links = []
  if (analysis?.status !== 'ready') return { nodes, links }
  if (category === 'global') {
    const counts = categoryCounts(analysis)
    if (!counts.length) return { nodes, links }
    nodes.push({
      id: 'sample-root',
      name: escapeRichText(labels.graphRoot),
      value: counts.reduce((sum, [, count]) => sum + count, 0),
      symbolSize: 40,
      itemStyle: { color: settings.themeColor, shadowBlur: 0 },
    })
    for (const [key, count] of counts) {
      const color = colorFor(key, settings), size = Math.min(Math.max(count * 2, 15), 50)
      const id = `category:${key}`
      nodes.push({ id, categoryKey: key, name: escapeRichText(labels.categoryName(key)), value: count, symbolSize: size, itemStyle: { color, shadowBlur: 0 } })
      links.push({ source: 'sample-root', target: id, lineStyle: { width: size / 10 } })
    }
  } else {
    const data = selectedSeries(analysis, category)
    if (!data.repeat.some(value => value !== null)) return { nodes, links }
    const color = colorFor(category, settings)
    nodes.push({ id: 'category-root', name: escapeRichText(labels.categoryName(category)), symbolSize: 50, itemStyle: { color, shadowBlur: 0 } })
    data.repeat.forEach((value, index) => {
      if (value === null) return
      const id = `date:${data.dates[index]}`
      nodes.push({
        id,
        name: `${data.dates[index]}\n${value}%`,
        value,
        symbolSize: Math.max(10, value / 3),
        itemStyle: { color: settings.isLightMode ? '#94a3b8' : 'rgba(255,255,255,0.6)' },
      })
      links.push({ source: 'category-root', target: id, lineStyle: { width: 1.5 } })
    })
  }
  return { nodes, links }
}

export function escapeRichText(value) {
  return String(value ?? '').replace(/\{(?=[a-zA-Z0-9_]+\|)/g, '{\u200B')
}

function finiteDwellMs(value) {
  const num = Number(value)
  return Number.isFinite(num) && num > 0 ? num : 0
}

function formatDwellBrief(ms) {
  const sec = Math.round(finiteDwellMs(ms) / 1000)
  if (sec <= 0) return ''
  if (sec < 60) return `${sec}s`
  return `${Math.floor(sec / 60)}m ${sec % 60}s`
}

function stripWww(domain) {
  return String(domain || '').replace(/^www\./i, '')
}

function charVisualUnits(ch) {
  return /[\u3000-\u30ff\u3400-\u9fff\uac00-\ud7af\uff00-\uffef]/.test(ch) ? 1.8 : 1
}

function wrapTooltipTitle(rawInput, maxLineUnits = 30, maxLines = 2) {
  const raw = String(rawInput || '').trim().replace(/\s+/g, ' ')
  if (!raw) return ''
  const chars = Array.from(raw)
  const lines = []
  let cursor = 0
  while (cursor < chars.length && lines.length < maxLines) {
    let units = 0
    let end = cursor
    let lastSpace = -1
    while (end < chars.length) {
      const nextUnits = units + charVisualUnits(chars[end])
      if (nextUnits > maxLineUnits && end > cursor) break
      units = nextUnits
      if (/[\s\-/:·—，、：；,;]/.test(chars[end])) lastSpace = end
      end++
    }
    const isLastAllowedLine = lines.length === maxLines - 1
    if (end < chars.length && isLastAllowedLine) {
      let cut = end
      while (cut > cursor + 1) {
        const candidate = chars.slice(cursor, cut).join('').replace(/[\s\-/:·—，、：；,;]+$/, '')
        const candidateUnits = Array.from(candidate).reduce((sum, ch) => sum + charVisualUnits(ch), 0)
        if (candidateUnits + 1.2 <= maxLineUnits) break
        cut--
      }
      const trimmed = chars.slice(cursor, cut).join('').replace(/[\s\-/:·—，、：；,;]+$/, '')
      lines.push(`${trimmed || chars.slice(cursor, Math.max(cursor + 1, cut)).join('')}…`)
      break
    }
    if (end < chars.length && lastSpace > cursor + 4) {
      end = lastSpace + 1
    }
    const line = chars.slice(cursor, end).join('').trim()
    if (line) lines.push(line)
    cursor = end
    while (cursor < chars.length && chars[cursor] === ' ') cursor++
  }
  return escapeRichText(lines.join('\n'))
}

function truncateCenterLabel(rawInput, maxUnits = 12) {
  const raw = String(rawInput || '').trim()
  if (!raw) return ''
  const chars = Array.from(raw)
  let units = 0
  let cut = 0
  for (; cut < chars.length; cut++) {
    const next = units + charVisualUnits(chars[cut])
    if (next > maxUnits) break
    units = next
  }
  if (cut >= chars.length) return escapeRichText(raw)
  while (cut > 1 && units + 1.2 > maxUnits) {
    cut--
    units -= charVisualUnits(chars[cut])
  }
  return escapeRichText(`${chars.slice(0, Math.max(1, cut)).join('').trim()}…`)
}

function sanitizeConstellation(constellation) {
  if (!constellation || typeof constellation !== 'object') {
    return { dim: null, nodes: [], edges: [] }
  }
  const nodes = Array.isArray(constellation.nodes)
    ? constellation.nodes.filter(star => (
      star && typeof star === 'object' && !Array.isArray(star)
      && star.id !== null && star.id !== undefined && star.id !== ''
      && typeof star.x === 'number' && Number.isFinite(star.x)
      && typeof star.y === 'number' && Number.isFinite(star.y)
    ))
    : []
  const nodeIds = new Set(nodes.map(star => star.id))
  const edges = Array.isArray(constellation.edges)
    ? constellation.edges.filter(edge => (
      edge && typeof edge === 'object' && !Array.isArray(edge)
      && nodeIds.has(edge.source) && nodeIds.has(edge.target)
    ))
    : []
  return {
    ...constellation,
    nodes,
    edges,
  }
}

// Break constellation node labels cleanly at word/punctuation boundaries (never mid-word `l…` or `Write-Ahea…`).
function truncateEditorialLabel(rawInput) {
  const raw = String(rawInput || '').trim()
  if (!raw) return ''
  const cjkCount = (raw.match(/[\u3040-\u30ff\u3400-\u9fff]/g) || []).length
  const maxLen = cjkCount >= raw.length * 0.3 ? 14 : 18
  if (raw.length <= maxLen) return raw

  const minCut = Math.max(4, Math.floor(maxLen * 0.45))
  const boundaryRe = /[\s\-/:·—，、：；,;()[\]]/
  let cut = -1
  for (let i = maxLen; i >= minCut; i--) {
    if (boundaryRe.test(raw[i])) {
      cut = i
      break
    }
  }
  if (cut === -1 && cjkCount === 0) {
    for (let i = minCut - 1; i >= 4; i--) {
      if (boundaryRe.test(raw[i])) {
        cut = i
        break
      }
    }
  }
  const sliced = (cut > 0 ? raw.slice(0, cut) : raw.slice(0, maxLen))
    .replace(/[\s\-/:·—，、：；,;]+$/, '')
  return `${sliced || raw.slice(0, maxLen)}…`
}

function estimateLabelWidthPx(star) {
  const label = truncateEditorialLabel(star?.title || stripWww(star?.domain || '') || `#${star?.id ?? ''}`)
  let px = 16
  for (const ch of label) {
    px += /[\u3000-\u9fff\uff00-\uffef]/.test(ch) ? 12.2 : 7.0
  }
  return Math.max(56, Math.min(216, px))
}

function computeConstellationGeometry(graphAspect) {
  const plotW = 480
  const plotH = 244
  const gutterX = 64
  const safeAspect = Number.isFinite(graphAspect) && graphAspect > 0.05 ? graphAspect : 1.0
  let renderedW = plotW
  let renderedH = plotH
  let extraX = 0
  if (safeAspect < plotW / plotH) {
    renderedH = plotH
    renderedW = Math.max(130, renderedH * safeAspect)
    extraX = Math.max(0, (plotW - renderedW) / 2)
  } else {
    renderedW = plotW
    renderedH = Math.max(84, renderedW / safeAspect)
    extraX = 0
  }
  return {
    renderedW,
    renderedH,
    gutterX,
    extraX,
    nodeRX: Math.max(0.045, 13 / renderedW),
    nodeRY: Math.max(0.045, 13 / renderedH),
    padX: Math.max(0.042, 18 / renderedW),
    padY: Math.max(0.042, 18 / renderedH),
    boxH: Math.max(0.11, Math.min(0.24, 24 / renderedH)),
  }
}

function labelBoxForDirection(nx, ny, dir, labelPx, geom) {
  const boxW = Math.max(0.32, Math.min(0.95, labelPx / geom.renderedW))
  const { boxH, padX, padY } = geom
  if (dir === 'right') return { x0: nx + padX, x1: nx + padX + boxW, y0: ny - boxH / 2, y1: ny + boxH / 2 }
  if (dir === 'left') return { x0: nx - padX - boxW, x1: nx - padX, y0: ny - boxH / 2, y1: ny + boxH / 2 }
  if (dir === 'top') return { x0: nx - boxW / 2, x1: nx + boxW / 2, y0: ny - padY - boxH, y1: ny - padY }
  return { x0: nx - boxW / 2, x1: nx + boxW / 2, y0: ny + padY, y1: ny + padY + boxH }
}

function boxesOverlap(a, b, margin = 0.02) {
  if (!a || !b) return false
  return !(a.x1 + margin < b.x0 || b.x1 + margin < a.x0 || a.y1 + margin < b.y0 || b.y1 + margin < a.y0)
}

function chooseClearLabelPlacement(star, normById, allNormPoints, centroid, geom, takenBoxes = []) {
  const starId = star?.id
  const pt = normById.get(starId)
  if (!pt) return { position: 'right', hits: 0, nodeHits: 0, box: null }
  const { nx, ny } = pt
  const labelPx = estimateLabelWidthPx(star)
  const availLeftPx = geom.gutterX + geom.extraX + nx * geom.renderedW - 14
  const availRightPx = geom.gutterX + geom.extraX + (1 - nx) * geom.renderedW - 14
  const allowLeft = availLeftPx >= labelPx * 0.85
  const allowRight = availRightPx >= labelPx * 0.85
  const allowTop = ny >= 0.16 && availLeftPx >= labelPx * 0.45 && availRightPx >= labelPx * 0.45
  const allowBottom = ny <= 0.84 && availLeftPx >= labelPx * 0.45 && availRightPx >= labelPx * 0.45

  let prefOrder
  if (nx <= 0.24 && !allowLeft) {
    prefOrder = ['right', 'top', 'bottom', 'left']
  } else if (nx >= 0.62 && !allowRight) {
    prefOrder = ['left', 'top', 'bottom', 'right']
  } else if (nx >= 0.62) {
    prefOrder = ['left', 'top', 'bottom', 'right']
  } else {
    const dx = nx - centroid.x
    const dy = ny - centroid.y
    const horiz = dx <= 0 ? ['left', 'right'] : ['right', 'left']
    const vert = dy <= 0 ? ['top', 'bottom'] : ['bottom', 'top']
    prefOrder = Math.abs(dx) >= Math.abs(dy) ? [...horiz, ...vert] : [...vert, ...horiz]
  }
  const allowed = { right: allowRight, left: allowLeft, top: allowTop, bottom: allowBottom }
  const candidates = []
  for (let rank = 0; rank < prefOrder.length; rank++) {
    const dir = prefOrder[rank]
    if (!allowed[dir]) continue
    const box = labelBoxForDirection(nx, ny, dir, labelPx, geom)
    let nodeHits = 0
    for (const other of allNormPoints) {
      if (other.id === starId) continue
      if (
        other.nx >= box.x0 - geom.nodeRX
        && other.nx <= box.x1 + geom.nodeRX
        && other.ny >= box.y0 - geom.nodeRY
        && other.ny <= box.y1 + geom.nodeRY
      ) {
        nodeHits++
      }
    }
    let boxHits = 0
    for (const taken of takenBoxes) {
      if (boxesOverlap(box, taken)) boxHits++
    }
    candidates.push({ position: dir, hits: nodeHits + boxHits * 2, nodeHits, boxHits, rank, box })
  }
  if (!candidates.length) {
    const fallbackPos = availLeftPx > availRightPx ? 'left' : 'right'
    return { position: fallbackPos, hits: 0, nodeHits: 0, box: labelBoxForDirection(nx, ny, fallbackPos, labelPx, geom) }
  }
  candidates.sort((a, b) => a.hits - b.hits || a.rank - b.rank)
  return candidates[0]
}

function selectClusterLandmarks(stars, edges, cap = 6, normById = null, allNormPoints = null, centroid = null, geom = null) {
  const labelPosById = new Map()
  if (!Array.isArray(stars) || !stars.length) {
    return { ids: new Set(), labelPosById }
  }
  const points = allNormPoints || []
  const center = centroid || { x: 0.5, y: 0.5 }
  const boxGeom = geom || computeConstellationGeometry(1.0)
  if (stars.length <= cap) {
    const takenBoxes = []
    for (const s of stars) {
      if (normById) {
        const placement = chooseClearLabelPlacement(s, normById, points, center, boxGeom, takenBoxes)
        labelPosById.set(s.id, placement.position)
        if (placement.box) takenBoxes.push(placement.box)
      }
    }
    return { ids: new Set(stars.map(s => s.id)), labelPosById }
  }
  const degree = new Map()
  for (const e of (edges || [])) {
    degree.set(e.source, (degree.get(e.source) || 0) + 1)
    degree.set(e.target, (degree.get(e.target) || 0) + 1)
  }
  const scored = stars
    .map(s => {
      const pt = normById?.get(s.id) || { nx: Number(s.x || 0), ny: Number(s.y || 0) }
      let localNeighbors = 0
      for (const other of points) {
        if (other.id !== s.id && Math.hypot(pt.nx - other.nx, pt.ny - other.ny) < 0.15) {
          localNeighbors++
        }
      }
      const periphery = Math.hypot(pt.nx - center.x, pt.ny - center.y)
      const initialPlacement = normById
        ? chooseClearLabelPlacement(s, normById, points, center, boxGeom)
        : { position: 'right', hits: 0, nodeHits: 0, box: null }
      return {
        star: s,
        pt,
        cat: resolveStarCategory(s),
        initialNodeHits: initialPlacement.nodeHits,
        score: Math.log1p(finiteDwellMs(s.dwell_ms) / 10000) * 1.35
          + (degree.get(s.id) || 0) * 1.15
          + periphery * 2.4
          - localNeighbors * 0.55,
      }
    })
    .sort((a, b) => (a.initialNodeHits === 0 ? 0 : 1) - (b.initialNodeHits === 0 ? 0 : 1) || b.score - a.score)

  const picked = []
  const pickedIds = new Set()
  const seenCats = new Set()
  const takenBoxes = []

  // Pass 1: Strictly prefer zero-collision perimeter landmarks with spatial breathing room
  for (const item of scored) {
    if (picked.length >= cap) break
    const minDist = seenCats.has(item.cat) ? 0.34 : 0.25
    const farEnough = picked.every(p => Math.hypot(item.pt.nx - p.pt.nx, item.pt.ny - p.pt.ny) >= minDist)
    if (!farEnough) continue
    const placement = normById
      ? chooseClearLabelPlacement(item.star, normById, points, center, boxGeom, takenBoxes)
      : { position: 'right', hits: 0, nodeHits: 0, box: null }
    if (placement.hits > 0) continue
    picked.push(item)
    pickedIds.add(item.star.id)
    seenCats.add(item.cat)
    labelPosById.set(item.star.id, placement.position)
    if (placement.box) takenBoxes.push(placement.box)
  }

  // Pass 2: If fewer than minLandmarks had zero collisions, accept lowest-collision remaining landmarks
  const minLandmarks = Math.min(3, scored.length, cap)
  for (const item of scored) {
    if (picked.length >= minLandmarks) break
    if (pickedIds.has(item.star.id)) continue
    const placement = normById
      ? chooseClearLabelPlacement(item.star, normById, points, center, boxGeom, takenBoxes)
      : { position: 'right', hits: 0, nodeHits: 0, box: null }
    picked.push(item)
    pickedIds.add(item.star.id)
    labelPosById.set(item.star.id, placement.position)
    if (placement.box) takenBoxes.push(placement.box)
  }
  return { ids: pickedIds, labelPosById }
}

function parseCssColorLuminance(colorStr) {
  if (typeof colorStr !== 'string') return null
  const m = /rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)/i.exec(colorStr)
  if (!m) return null
  const toLin = v => {
    const s = Math.max(0, Math.min(255, Number(v))) / 255
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4)
  }
  return 0.2126 * toLin(m[1]) + 0.7152 * toLin(m[2]) + 0.0722 * toLin(m[3])
}

function detectForcedColorsPalette() {
  if (typeof window === 'undefined' || typeof document === 'undefined') return null
  if (!window.matchMedia?.('(forced-colors: active)')?.matches) return null
  try {
    const probe = document.createElement('span')
    probe.style.cssText = 'position:fixed;left:-9999px;top:-9999px;visibility:hidden;background-color:Canvas;color:CanvasText;border-color:Highlight;outline-color:ButtonBorder;'
    document.body.appendChild(probe)
    const cs = window.getComputedStyle(probe)
    const canvas = cs.backgroundColor || '#ffffff'
    const canvasText = cs.color || '#000000'
    const highlight = cs.borderTopColor || '#37006e'
    const buttonBorder = cs.outlineColor || canvasText
    document.body.removeChild(probe)
    const lum = parseCssColorLuminance(canvas)
    const isLightCanvas = lum === null ? true : lum >= 0.5
    return { canvas, canvasText, highlight, buttonBorder, isLightCanvas }
  } catch {
    return null
  }
}

function quantileSorted(sorted, q) {
  if (!sorted.length) return 0
  const pos = (sorted.length - 1) * q
  const lo = Math.floor(pos)
  const hi = Math.ceil(pos)
  if (lo === hi) return sorted[lo]
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo)
}

function buildRobustAxisCompressor(values) {
  if (!Array.isArray(values) || values.length < 5) return v => v
  const sorted = [...values].sort((a, b) => a - b)
  const med = quantileSorted(sorted, 0.5)
  const q1 = quantileSorted(sorted, 0.25)
  const q3 = quantileSorted(sorted, 0.75)
  const iqr = q3 - q1
  if (!(iqr > 1e-6)) return v => v
  const limit = 1.55 * iqr
  const tailScale = 0.58 * iqr
  const compress = v => {
    const d = v - med
    const absD = Math.abs(d)
    if (absD <= limit) return v
    const excess = absD - limit
    return med + Math.sign(d) * (limit + tailScale * Math.tanh(excess / tailScale))
  }
  if (sorted.length < 6) return compress
  const compLo = compress(sorted[0])
  const compHi = compress(sorted[sorted.length - 1])
  const compSpan = compHi - compLo
  if (!(compSpan > 1e-6)) return compress
  return v => {
    const c = compress(v)
    let lo = 0
    let hi = sorted.length - 1
    while (lo < hi) {
      const mid = (lo + hi) >> 1
      if (sorted[mid] < v) lo = mid + 1
      else hi = mid
    }
    const rankCoord = compLo + (lo / Math.max(1, sorted.length - 1)) * compSpan
    return c * 0.84 + rankCoord * 0.16
  }
}

function buildConstellationSeries(constellation, category, settings, ui, labels, bridgeOnly = false) {
  const isFiltered = category !== 'global'
  const starCatMap = new Map()
  const matchedIds = new Set()
  const rawXs = []
  const rawYs = []
  for (const star of constellation.nodes) {
    const sx = Number(star.x || 0)
    const sy = Number(star.y || 0)
    if (Number.isFinite(sx)) rawXs.push(sx)
    if (Number.isFinite(sy)) rawYs.push(sy)
    const c = resolveStarCategory(star)
    starCatMap.set(star.id, c)
    if (!isFiltered || c === category) {
      matchedIds.add(star.id)
    }
  }
  const compressX = buildRobustAxisCompressor(rawXs)
  const compressY = buildRobustAxisCompressor(rawYs)
  const coordById = new Map()
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  for (const star of constellation.nodes) {
    const cx = compressX(Number(star.x || 0))
    const cy = compressY(Number(star.y || 0))
    coordById.set(star.id, { x: cx, y: cy })
    if (Number.isFinite(cx)) {
      if (cx < minX) minX = cx
      if (cx > maxX) maxX = cx
    }
    if (Number.isFinite(cy)) {
      if (cy < minY) minY = cy
      if (cy > maxY) maxY = cy
    }
  }
  const spanX = Number.isFinite(minX) && Number.isFinite(maxX) ? maxX - minX : 0
  const spanY = Number.isFinite(minY) && Number.isFinite(maxY) ? maxY - minY : 0
  const scaledSpanX = spanX * 134
  const scaledSpanY = spanY * 104
  const midX = Number.isFinite(minX) && Number.isFinite(maxX) ? (minX + maxX) * 67 : 0
  const midY = Number.isFinite(minY) && Number.isFinite(maxY) ? (minY + maxY) * 52 : 0
  const hasNonZeroBox = scaledSpanX > 0 && scaledSpanY > 0
  const isNearDegenerate = hasNonZeroBox && (
    Math.min(spanX, spanY) / Math.max(spanX, spanY) < 0.15
    || scaledSpanX / scaledSpanY > 6
    || scaledSpanX / scaledSpanY < 0.16
  )
  const targetRatio = 0.18
  const expandX = isNearDegenerate && scaledSpanX < scaledSpanY * targetRatio
    ? (scaledSpanY * targetRatio) / scaledSpanX
    : 1
  const expandY = isNearDegenerate && scaledSpanY < scaledSpanX * targetRatio
    ? (scaledSpanX * targetRatio) / scaledSpanY
    : 1
  const preserveAspect = (scaledSpanX === 0 || scaledSpanY === 0) ? undefined : 'contain'

  const edgesList = constellation.edges || []
  const hasExplicitCrossTopic = edgesList.some(edge => typeof edge.cross_topic === 'boolean')
  const hasCrossTopicEdge = edgesList.some(edge => isCrossTopicBridge(edge, starCatMap))
  const isCrossBridge = edge => (
    (hasExplicitCrossTopic || hasCrossTopicEdge)
      ? isCrossTopicBridge(edge, starCatMap)
      : Boolean(edge.bridge)
  )

  const bridgeNeighborIds = new Set()
  const activeBridgeEndpointIds = new Set()
  for (const edge of (constellation.edges || [])) {
    const srcIn = matchedIds.has(edge.source)
    const dstIn = matchedIds.has(edge.target)
    if (isFiltered) {
      if (srcIn && !dstIn) bridgeNeighborIds.add(edge.target)
      else if (dstIn && !srcIn) bridgeNeighborIds.add(edge.source)
    }
    if (isCrossBridge(edge) && (!isFiltered || srcIn || dstIn)) {
      activeBridgeEndpointIds.add(edge.source)
      activeBridgeEndpointIds.add(edge.target)
    }
  }

  const normById = new Map()
  const allNormPoints = []
  const normXs = []
  const normYs = []
  for (const star of constellation.nodes) {
    const c = coordById.get(star.id) || { x: Number(star.x || 0), y: Number(star.y || 0) }
    const nx = spanX > 1e-6 ? (c.x - minX) / spanX : 0.5
    const ny = spanY > 1e-6 ? (c.y - minY) / spanY : 0.5
    const entry = { id: star.id, nx, ny }
    normById.set(star.id, entry)
    allNormPoints.push(entry)
    normXs.push(nx)
    normYs.push(ny)
  }
  normXs.sort((a, b) => a - b)
  normYs.sort((a, b) => a - b)
  const clusterCentroid = {
    x: quantileSorted(normXs, 0.5),
    y: quantileSorted(normYs, 0.5),
  }

  const graphAspect = (scaledSpanX > 0 && scaledSpanY > 0)
    ? (scaledSpanX * expandX) / (scaledSpanY * expandY)
    : 1.0
  const labelGeom = computeConstellationGeometry(graphAspect)

  const globalSelection = selectClusterLandmarks(constellation.nodes, constellation.edges, 4, normById, allNormPoints, clusterCentroid, labelGeom)
  const matchedStars = constellation.nodes.filter(star => matchedIds.has(star.id))
  const bridgeStars = constellation.nodes.filter(star => activeBridgeEndpointIds.has(star.id))
  const matchedSelection = isFiltered
    ? selectClusterLandmarks(matchedStars, constellation.edges, 4, normById, allNormPoints, clusterCentroid, labelGeom)
    : globalSelection
  const bridgeSelection = bridgeOnly
    ? selectClusterLandmarks(bridgeStars, constellation.edges, 4, normById, allNormPoints, clusterCentroid, labelGeom)
    : globalSelection
  const landmarkIds = globalSelection.ids
  const matchedLandmarkIds = matchedSelection.ids
  const bridgeLandmarkIds = bridgeSelection.ids
  const activeLabelPosById = (bridgeOnly && activeBridgeEndpointIds.size > 0)
    ? bridgeSelection.labelPosById
    : isFiltered
      ? matchedSelection.labelPosById
      : globalSelection.labelPosById
  const smallGraph = constellation.nodes.length <= 4

  const cardSurface = ui.forced ? ui.forced.canvas : (settings.isLightMode ? '#ffffff' : '#121316')

  const nodes = constellation.nodes.map(star => {
    const starCat = starCatMap.get(star.id) || 'other'
    const color = colorFor(starCat, settings)
    const starDwellMs = finiteDwellMs(star.dwell_ms)
    const dwellBoost = Math.min(13, Math.log1p(starDwellMs / 15000) * 4.8)
    const baseSize = Math.round(10 + dwellBoost)
    const isMatch = matchedIds.has(star.id)
    const isNeighbor = isFiltered && bridgeNeighborIds.has(star.id)
    const isLandmark = landmarkIds.has(star.id)
    const inBridgeSpotlight = activeBridgeEndpointIds.has(star.id)

    let symbolSize = baseSize
    let opacity = 1
    let borderWidth = 1.5
    let z = 2
    let showLabel = false

    if (bridgeOnly && activeBridgeEndpointIds.size > 0) {
      if (inBridgeSpotlight) {
        symbolSize = baseSize + 2
        opacity = 1
        borderWidth = 1.5
        z = 4
        showLabel = smallGraph ? true : bridgeLandmarkIds.has(star.id)
      } else {
        symbolSize = Math.max(7, Math.round(baseSize * 0.7))
        opacity = 0.13
        borderWidth = 0
        z = 1
        showLabel = false
      }
    } else if (isFiltered) {
      if (isMatch) {
        symbolSize = baseSize + 3
        opacity = 1
        borderWidth = 1.5
        z = 4
        showLabel = smallGraph ? true : matchedLandmarkIds.has(star.id)
      } else if (isNeighbor) {
        symbolSize = Math.max(9, baseSize - 1)
        opacity = 0.62
        borderWidth = 1.2
        z = 3
        showLabel = false
      } else {
        symbolSize = Math.max(7, Math.round(baseSize * 0.72))
        opacity = 0.13
        borderWidth = 0
        z = 1
        showLabel = false
      }
    } else {
      if (isLandmark) {
        symbolSize = baseSize + 2
        borderWidth = 1.5
        z = 3
      }
      showLabel = smallGraph || isLandmark
    }

    const compressed = coordById.get(star.id) || { x: Number(star.x || 0), y: Number(star.y || 0) }
    const normPt = normById.get(star.id)
    const normX = normPt ? normPt.nx : 0.5
    const labelPos = activeLabelPosById.get(star.id)
      || (normX >= 0.62 ? 'left' : (normX <= 0.24 ? 'right' : (normX < clusterCentroid.x ? 'left' : 'right')))

    const rawPxX = compressed.x * 134
    const rawPxY = compressed.y * 104
    const nodeX = expandX === 1 ? rawPxX : midX + (rawPxX - midX) * expandX
    const nodeY = expandY === 1 ? rawPxY : midY + (rawPxY - midY) * expandY

    return {
      id: `star:${star.id}`,
      itemId: star.id,
      starCategory: starCat,
      isLandmark,
      domain: stripWww(star.domain || ''),
      dwellMs: starDwellMs,
      name: star.title || stripWww(star.domain || '') || `#${star.id}`,
      value: [Number(star.x || 0) * 100, Number(star.y || 0) * 100, starDwellMs],
      x: nodeX,
      y: nodeY,
      symbolSize,
      z,
      itemStyle: {
        color,
        opacity,
        shadowBlur: 0,
        shadowColor: 'transparent',
        borderColor: cardSurface,
        borderWidth: ui.forced ? 1.8 : borderWidth,
      },
      label: {
        show: showLabel,
        position: labelPos,
        distance: 10,
        formatter: params => escapeRichText(truncateEditorialLabel(params.data?.name || '')),
        color: ui.forced ? ui.forced.canvasText : (settings.isLightMode ? '#1e2430' : '#eaecf0'),
        fontSize: 12,
        fontWeight: (isFiltered || isLandmark || bridgeOnly) ? '500' : '400',
        fontFamily: ui.fontFamily,
        backgroundColor: ui.forced ? ui.forced.canvas : (settings.isLightMode ? 'rgba(255,255,255,0.88)' : 'rgba(18,19,22,0.86)'),
        borderColor: ui.forced ? ui.forced.buttonBorder : (settings.isLightMode ? 'rgba(17,19,24,0.08)' : 'rgba(255,255,255,0.08)'),
        borderWidth: ui.forced ? 1 : 0.75,
        borderRadius: 4,
        textBorderWidth: 0,
        padding: [2, 5],
      },
    }
  })

  const activeColor = colorFor(category, settings)
  const links = (constellation.edges || []).map(edge => {
    const cross = isCrossBridge(edge)
    const srcIn = matchedIds.has(edge.source)
    const dstIn = matchedIds.has(edge.target)

    if (bridgeOnly && activeBridgeEndpointIds.size > 0) {
      if (cross && (!isFiltered || srcIn || dstIn)) {
        return {
          source: `star:${edge.source}`,
          target: `star:${edge.target}`,
          value: edge.similarity,
          lineStyle: {
            width: 1.6,
            type: 'dashed',
            color: ui.forced ? ui.forced.highlight : settings.themeColor,
            opacity: 0.65,
            curveness: 0.24,
          },
        }
      }
      return {
        source: `star:${edge.source}`,
        target: `star:${edge.target}`,
        value: edge.similarity,
        lineStyle: {
          width: 0.8,
          type: 'solid',
          color: settings.isLightMode ? '#111318' : '#e5e7eb',
          opacity: 0.05,
          curveness: 0.22,
        },
      }
    }

    if (!isFiltered) {
      const dashed = cross
      return {
        source: `star:${edge.source}`,
        target: `star:${edge.target}`,
        value: edge.similarity,
        lineStyle: {
          width: dashed ? 1.35 : 1.0,
          type: dashed ? 'dashed' : 'solid',
          color: ui.forced ? (dashed ? ui.forced.highlight : ui.forced.buttonBorder) : (dashed ? settings.themeColor : (settings.isLightMode ? '#111318' : '#cbd5e1')),
          opacity: ui.forced ? (dashed ? 0.82 : 0.5) : 0.14,
          curveness: 0.22,
        },
      }
    }
    if (srcIn && dstIn) {
      return {
        source: `star:${edge.source}`,
        target: `star:${edge.target}`,
        value: edge.similarity,
        lineStyle: {
          width: 1.5,
          type: 'solid',
          color: activeColor,
          opacity: 0.42,
          curveness: 0.22,
        },
      }
    }
    if (srcIn || dstIn) {
      return {
        source: `star:${edge.source}`,
        target: `star:${edge.target}`,
        value: edge.similarity,
        lineStyle: {
          width: 1.6,
          type: 'dashed',
          color: ui.forced ? ui.forced.highlight : settings.themeColor,
          opacity: 0.52,
          curveness: 0.22,
        },
      }
    }
    return {
      source: `star:${edge.source}`,
      target: `star:${edge.target}`,
      value: edge.similarity,
      lineStyle: {
        width: 0.8,
        type: 'solid',
        color: settings.isLightMode ? '#111318' : '#cbd5e1',
        opacity: 0.05,
        curveness: 0.22,
      },
    }
  })

  return {
    type: 'graph',
    layout: 'none',
    ...(preserveAspect ? { preserveAspect } : {}),
    left: '11%',
    right: '11%',
    top: '10%',
    bottom: '10%',
    roam: 'move',
    draggable: false,
    data: nodes,
    links,
    labelLayout: {
      hideOverlap: true,
      moveOverlap: 'shiftY',
    },
    tooltip: {
      formatter: params => {
        if (params.dataType === 'edge') {
          const dimLabel = Number.isSafeInteger(constellation.dim) && constellation.dim > 0 ? `${constellation.dim}D Cos` : 'Cos'
          const rawSim = params.data?.value
          const pct = typeof rawSim === 'number' && Number.isFinite(rawSim) ? `${Math.round(rawSim * 100)}%` : '—'
          return `${dimLabel} ${pct}`
        }
        const d = params.data || {}
        const catLabel = typeof labels?.categoryName === 'function' ? labels.categoryName(d.starCategory || 'other') : (d.starCategory || '')
        const dwellText = formatDwellBrief(d.dwellMs)
        const meta = escapeRichText([catLabel, d.domain, dwellText].filter(Boolean).join(' · '))
        const title = wrapTooltipTitle(d.name || '')
        return meta ? `${title}\n${meta}` : title
      },
    },
    emphasis: {
      focus: 'adjacency',
      scale: true,
      label: {
        show: true,
        color: ui.forced ? ui.forced.canvasText : (settings.isLightMode ? '#111318' : '#f3f4f6'),
        fontWeight: '500',
        backgroundColor: ui.forced ? ui.forced.canvas : (settings.isLightMode ? 'rgba(255,255,255,0.95)' : 'rgba(18,19,22,0.92)'),
        borderColor: ui.forced ? ui.forced.canvasText : (settings.isLightMode ? 'rgba(17,19,24,0.12)' : 'rgba(255,255,255,0.14)'),
        borderWidth: 1,
        borderRadius: 6,
        padding: [3, 7],
        textBorderWidth: 0,
      },
      lineStyle: { width: 2.0, opacity: 0.72 },
    },
  }
}

// Standby instrument watermarks: keeps graphic[0] as the exact text label required by contract tests,
// while adding delicate optical instrument geometry so idle viewports never look like blank boxes.
function polarStandbyGraphics(text, ui, isLightMode) {
  const stroke = isLightMode ? 'rgba(15, 23, 42, 0.06)' : 'rgba(148, 163, 184, 0.08)'
  return [
    {
      type: 'text',
      left: 'center',
      top: 'center',
      z: 3,
      style: { text, fill: ui.text, fontFamily: ui.fontFamily, fontSize: 13, fontWeight: '500', opacity: 0.62 },
    },
    {
      type: 'circle',
      left: 'center',
      top: 'middle',
      z: 1,
      silent: true,
      shape: { r: 88 },
      style: { fill: 'none', stroke, lineWidth: 1, lineDash: [3, 5] },
    },
    {
      type: 'circle',
      left: 'center',
      top: 'middle',
      z: 1,
      silent: true,
      shape: { r: 54 },
      style: { fill: 'none', stroke, lineWidth: 1 },
    },
  ]
}

function horizonStandbyGraphics(text, ui, isLightMode, containerWidth = null) {
  const stroke = isLightMode ? 'rgba(15, 23, 42, 0.055)' : 'rgba(148, 163, 184, 0.075)'
  const lineWidth = Number.isFinite(containerWidth) && containerWidth > 0
    ? Math.max(80, Math.round(containerWidth * 0.8))
    : 220
  return [
    {
      type: 'text',
      left: 'center',
      top: 'center',
      z: 3,
      style: { text, fill: ui.text, fontFamily: ui.fontFamily, fontSize: 13, fontWeight: '500', opacity: 0.62 },
    },
    {
      type: 'line',
      left: 'center',
      top: '34%',
      z: 1,
      silent: true,
      shape: { x1: 0, y1: 0, x2: lineWidth, y2: 0 },
      style: { stroke, lineWidth: 1, lineDash: [3, 5] },
    },
    {
      type: 'line',
      left: 'center',
      top: '68%',
      z: 1,
      silent: true,
      shape: { x1: 0, y1: 0, x2: lineWidth, y2: 0 },
      style: { stroke, lineWidth: 1, lineDash: [3, 5] },
    },
  ]
}

export function buildCyberChartOptions(
  { analysis, category = 'global', settings, labels, constellation = null, bridgeOnly = false, sentimentMode = 'line', chartWidths = null },
  onSelect = () => {}
) {
  const cleanConstellation = sanitizeConstellation(constellation)
  const forced = settings.forcedColors || detectForcedColorsPalette()
  const effectiveLight = forced ? forced.isLightCanvas : settings.isLightMode
  const ui = {
    forced,
    text: forced ? forced.canvasText : (settings.isLightMode ? '#4b5563' : '#9ca3af'),
    line: forced ? forced.buttonBorder : (settings.isLightMode ? 'rgba(17, 19, 24, 0.06)' : 'rgba(255, 255, 255, 0.06)'),
    tooltip: forced ? forced.canvas : (settings.isLightMode ? 'rgba(255,255,255,0.96)' : 'rgba(18,19,22,0.96)'),
    tooltipBorder: forced ? forced.canvasText : (settings.isLightMode ? 'rgba(17,19,24,0.10)' : 'rgba(255,255,255,0.12)'),
    fontFamily: settings.fontFamily,
  }
  const textStyle = { fontFamily: ui.fontFamily }
  const tooltip = trigger => ({
    trigger,
    renderMode: 'richText',
    confine: true,
    backgroundColor: ui.tooltip,
    textStyle: { color: forced ? forced.canvasText : (settings.isLightMode ? '#111318' : '#f3f4f6'), fontFamily: ui.fontFamily, fontSize: 13 },
    borderColor: ui.tooltipBorder,
    borderWidth: forced ? 1.5 : 1,
    padding: [10, 14],
  })

  const noMetric = analysis?.status === 'ready' ? labels.missingMetric : labels.noData
  const countsList = categoryCounts(analysis)
  const totalPie = countsList.reduce((sum, [, v]) => sum + v, 0)

  // Aggregate measured foreground dwell per category from constellation nodes when available
  const dwellByCategory = {}
  let totalDwellMs = 0
  if (analysis?.status === 'ready' && cleanConstellation.nodes.length) {
    for (const star of cleanConstellation.nodes) {
      const ms = finiteDwellMs(star.dwell_ms)
      if (ms <= 0) continue
      const catKey = resolveStarCategory(star)
      dwellByCategory[catKey] = (dwellByCategory[catKey] || 0) + ms
      totalDwellMs += ms
    }
  }

  const pieData = countsList.map(([id, value]) => {
    const baseColor = colorFor(id, settings)
    const isSelected = category !== 'global' && category === id
    const isDimmed = category !== 'global' && category !== id
    return {
      id,
      name: labels.categoryName(id),
      value,
      dwellMs: dwellByCategory[id] || 0,
      selected: isSelected,
      itemStyle: {
        color: baseColor,
        opacity: isDimmed ? 0.26 : 1,
      },
    }
  })

  const hasDwellRing = pieData.length > 0 && totalDwellMs > 0
  const dwellPieData = hasDwellRing
    ? countsList
      .filter(([id]) => (dwellByCategory[id] || 0) > 0)
      .map(([id]) => {
        const baseColor = colorFor(id, settings)
        const isDimmed = category !== 'global' && category !== id
        return {
          id,
          ringType: 'dwell',
          name: labels.categoryName(id),
          value: Math.round((dwellByCategory[id] || 0) / 1000),
          dwellMs: dwellByCategory[id] || 0,
          itemStyle: {
            color: baseColor,
            opacity: isDimmed ? 0.18 : 0.82,
          },
        }
      })
    : []

  const pieGraphics = pieData.length ? [] : polarStandbyGraphics(labels.noData, ui, settings.isLightMode)
  if (pieData.length) {
    if (category === 'global') {
      pieGraphics.push({
        type: 'group',
        left: 'center',
        top: '35%',
        silent: true,
        children: [
          {
            type: 'text',
            left: 'center',
            top: 0,
            style: {
              text: String(totalPie),
              fill: forced ? forced.canvasText : (settings.isLightMode ? '#111318' : '#f3f4f6'),
              fontFamily: ui.fontFamily,
              fontSize: 28,
              fontWeight: '600',
            },
          },
          {
            type: 'text',
            left: 'center',
            top: 32,
            style: {
              text: escapeRichText(labels.pieCenterSamples || ''),
              fill: forced ? forced.canvasText : (settings.isLightMode ? '#59606b' : '#9ca3af'),
              fontFamily: ui.fontFamily,
              fontSize: 12,
              fontWeight: '500',
              width: 98,
              overflow: 'truncate',
              ellipsis: '…',
            },
          },
        ],
      })
    } else {
      const catCount = Number(analysis?.counts?.[category] || 0)
      const pctText = totalPie > 0 ? `${Number(((catCount / totalPie) * 100).toFixed(1))}%` : '0%'
      const activeHue = forced ? forced.canvasText : (settings.isLightMode ? lightInk(colorFor(category, settings)) : colorFor(category, settings))
      const centerCategory = truncateCenterLabel(labels.categoryName(category), 14)
      const centerReturn = truncateCenterLabel(labels.returnGlobal, 14)
      pieGraphics.push({
        type: 'group',
        left: 'center',
        top: '32%',
        cursor: 'pointer',
        onclick: () => onSelect('global'),
        children: [
          {
            type: 'text',
            left: 'center',
            top: 0,
            style: {
              text: pctText,
              fill: activeHue,
              fontFamily: ui.fontFamily,
              fontSize: 22,
              fontWeight: '700',
            },
          },
          {
            type: 'text',
            left: 'center',
            top: 26,
            style: {
              text: `${centerCategory}\n${centerReturn}`,
              textAlign: 'center',
              lineHeight: 16,
              width: 98,
              overflow: 'truncate',
              ellipsis: '…',
              fill: forced ? forced.canvasText : (settings.isLightMode ? '#334155' : '#d1d5db'),
              fontFamily: ui.fontFamily,
              fontSize: 12,
              fontWeight: '500',
            },
          },
        ],
      })
    }
  }
  const pieSeries = []
  if (pieData.length) {
    pieSeries.push({
      type: 'pie',
      selectedMode: false,
      selectedOffset: 5,
      radius: ['45%', '75%'],
      center: ['50%', '45%'],
      itemStyle: { borderRadius: 4, borderColor: forced ? forced.canvasText : (settings.isLightMode ? '#fff' : '#121316'), borderWidth: 2 },
      label: { show: false },
      emphasis: { scaleSize: 4, itemStyle: { shadowBlur: 0 } },
      data: pieData,
    })
    if (dwellPieData.length) {
      pieSeries.push({
        type: 'pie',
        radius: ['80%', '86%'],
        center: ['50%', '45%'],
        itemStyle: { borderRadius: 3, borderColor: forced ? forced.canvasText : (settings.isLightMode ? '#fff' : '#121316'), borderWidth: 1.5 },
        label: { show: false },
        emphasis: { scaleSize: 2, itemStyle: { shadowBlur: 0 } },
        data: dwellPieData,
      })
    }
  }
  const pie = {
    textStyle,
    tooltip: {
      ...tooltip('item'),
      formatter: params => {
        const d = params.data || {}
        const safeName = escapeRichText(d.name || '')
        if (d.ringType === 'dwell') {
          const dwellPct = totalDwellMs > 0 ? Number(((d.dwellMs / totalDwellMs) * 100).toFixed(1)) : 0
          return `${safeName}\n${escapeRichText(labels.dwellTooltip || '实测停留')} ${formatDwellBrief(d.dwellMs)} (${dwellPct}%)`
        }
        const countPct = totalPie > 0 ? Number(((Number(d.value || 0) / totalPie) * 100).toFixed(1)) : 0
        const extra = d.dwellMs > 0 && totalDwellMs > 0
          ? `\n${escapeRichText(labels.dwellTooltip || '实测停留')} ${formatDwellBrief(d.dwellMs)} (${Number(((d.dwellMs / totalDwellMs) * 100).toFixed(1))}%)`
          : ''
        return `${safeName} · ${d.value} (${countPct}%)${extra}`
      },
    },
    legend: {
      show: false,
    },
    graphic: pieGraphics,
    series: pieSeries,
  }

  let graph
  const hasCategorySample = category === 'global' || Number(analysis?.counts?.[category]) > 0
  const useLiveConstellation = analysis?.status === 'ready'
    && hasCategorySample
    && cleanConstellation.nodes.length >= 3
    && (category === 'global' || cleanConstellation.nodes.some(star => resolveStarCategory(star) === category))
  if (useLiveConstellation) {
    graph = {
      textStyle,
      tooltip: tooltip('item'),
      graphic: [],
      series: [buildConstellationSeries(cleanConstellation, category, settings, ui, labels, bridgeOnly)],
    }
  } else {
    const structure = statisticalStructure({ analysis, category, settings, labels })
    graph = {
      textStyle,
      tooltip: tooltip('item'),
      graphic: structure.nodes.length ? [] : polarStandbyGraphics(noMetric, ui, settings.isLightMode),
      series: structure.nodes.length ? [{
        type: 'graph',
        layout: 'force',
        data: structure.nodes,
        links: structure.links,
        roam: 'move',
        draggable: true,
        label: { fontFamily: ui.fontFamily, color: ui.text, fontSize: 12 },
        force: { repulsion: 200, edgeLength: 60 },
        lineStyle: { color: settings.isLightMode ? 'rgba(0,0,0,0.1)' : 'rgba(255,255,255,0.2)', curveness: 0.3 },
      }] : [],
    }
  }

  const data = selectedSeries(analysis, category)
  const formatShortDate = val => (
    typeof val === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(val) ? val.slice(5) : val
  )
  const axes = (valid, yMax = 100, xBoundaryGap = ['8%', '8%']) => ({
    xAxis: {
      show: valid,
      type: 'category',
      boundaryGap: xBoundaryGap,
      data: data.dates,
      axisLine: { lineStyle: { color: ui.line } },
      axisTick: { show: false },
      splitLine: { show: false },
      axisLabel: {
        color: ui.text,
        fontFamily: ui.fontFamily,
        fontSize: 12,
        formatter: formatShortDate,
      },
    },
    yAxis: {
      show: valid,
      type: 'value',
      min: 0,
      max: yMax,
      interval: yMax === 50 ? 10 : (yMax === 80 ? 20 : 25),
      splitLine: { lineStyle: { color: ui.line, type: 'solid', width: 1 } },
      axisLabel: { color: ui.text, fontFamily: ui.fontFamily, fontSize: 12, formatter: '{value}%' },
    },
  })
  const validRepeats = data.repeat.filter(value => value !== null)
  const hasRepeat = validRepeats.length > 0
  const maxObservedRepeat = hasRepeat ? Math.max(...validRepeats) : 0
  const repeatCeiling = maxObservedRepeat <= 38 ? 50 : (maxObservedRepeat <= 72 ? 80 : 100)
  const alertText = labels.echoAlertLine
    ? String(labels.echoAlertLine)
      .replace(/连刷/, '')
      .replace(/\s*[（(][^）)]*[）)]\s*/g, '')
      .trim() || '35% 参考线'
    : '35% 参考线'
  const surfaceBorder = forced ? forced.canvasText : (settings.isLightMode ? '#ffffff' : '#121316')
  const repetition = {
    textStyle,
    tooltip: tooltip('axis'),
    grid: { left: 12, right: 16, bottom: 20, top: 34, containLabel: true },
    ...axes(hasRepeat, repeatCeiling),
    graphic: hasRepeat ? [] : horizonStandbyGraphics(noMetric, ui, settings.isLightMode, chartWidths?.repetition),
    series: hasRepeat ? [{
      name: labels.echoSeriesName || '相邻同质度',
      data: data.repeat,
      type: 'line',
      smooth: true,
      smoothMonotone: 'x',
      connectNulls: false,
      clip: false,
      showSymbol: true,
      showAllSymbol: true,
      symbolSize: 6,
      lineStyle: { color: settings.themeColor, width: 1.75, shadowColor: `${settings.themeColor}22`, shadowBlur: settings.isLightMode ? 0 : 15 },
      itemStyle: { color: settings.themeColor, borderWidth: 1.5, borderColor: surfaceBorder },
      areaStyle: { color: new graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: `${settings.themeColor}${settings.isLightMode ? '1a' : '90'}` }, { offset: 1, color: 'transparent' }]) },
      markArea: {
        silent: true,
        data: [
          [
            {
              yAxis: 0,
              itemStyle: {
                color: settings.isLightMode ? 'rgba(30, 135, 98, 0.024)' : 'rgba(63, 182, 139, 0.028)',
              },
            },
            { yAxis: 25 },
          ],
        ],
      },
      markLine: {
        silent: true,
        symbol: ['none', 'none'],
        data: [
          {
            yAxis: 35,
            lineStyle: {
              color: forced ? forced.canvasText : (effectiveLight ? '#8a6220' : '#d4a66a'),
              type: 'dashed',
              width: forced ? 1.5 : 1,
              opacity: forced ? 0.9 : (effectiveLight ? 0.56 : 0.62),
            },
            label: {
              show: true,
              position: 'insideEndTop',
              formatter: alertText,
              color: forced ? forced.canvasText : (effectiveLight ? '#7a5418' : '#d8b077'),
              backgroundColor: forced ? forced.canvas : 'transparent',
              borderColor: forced ? forced.canvasText : 'transparent',
              borderWidth: forced ? 1.5 : 0,
              borderRadius: forced ? 4 : 0,
              padding: forced ? [2, 6] : [0, 2],
              fontSize: 12,
              fontFamily: ui.fontFamily,
              fontWeight: '500',
            },
          },
        ],
      },
    }] : [],
  }
  const hasSentiment = ['positive', 'neutral', 'negative'].some(metric => data[metric].some(value => value !== null))
  const isBarSentiment = sentimentMode === 'bar'
  const posColor = effectiveLight ? '#1e8762' : '#3fb68b'
  const negColor = effectiveLight ? '#c04545' : '#d96868'
  const neutralHue = forced ? (forced.isLightCanvas ? '#cbd5e1' : '#64748b') : (settings.isLightMode ? 'rgba(17, 19, 24, 0.18)' : 'rgba(255, 255, 255, 0.16)')
  const neutralLineHue = forced ? forced.canvasText : (settings.isLightMode ? 'rgba(17, 19, 24, 0.34)' : 'rgba(255, 255, 255, 0.32)')

  const sentimentSeries = !hasSentiment
    ? []
    : isBarSentiment
      ? [
        {
          name: labels.sent[0],
          type: 'bar',
          stack: 'affect-spectrum',
          barMaxWidth: 16,
          barMinWidth: 6,
          data: data.positive,
          itemStyle: { color: posColor, borderRadius: 3, borderColor: surfaceBorder, borderWidth: 1.5 },
        },
        {
          name: labels.sent[1],
          type: 'bar',
          stack: 'affect-spectrum',
          barMaxWidth: 16,
          barMinWidth: 6,
          data: data.neutral,
          itemStyle: { color: neutralHue, borderRadius: 3, borderColor: surfaceBorder, borderWidth: 1.5 },
        },
        {
          name: labels.sent[2],
          type: 'bar',
          stack: 'affect-spectrum',
          barMaxWidth: 16,
          barMinWidth: 6,
          data: data.negative,
          itemStyle: { color: negColor, borderRadius: 3, borderColor: surfaceBorder, borderWidth: 1.5 },
        },
      ]
      : [
        {
          name: labels.sent[0],
          type: 'line',
          smooth: true,
          smoothMonotone: 'x',
          connectNulls: false,
          clip: false,
          data: data.positive,
          itemStyle: { color: posColor },
          lineStyle: { width: 1.75, color: posColor },
          areaStyle: {
            color: new graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: effectiveLight ? 'rgba(30, 135, 98, 0.10)' : 'rgba(63, 182, 139, 0.10)' },
              { offset: 1, color: 'rgba(63, 182, 139, 0)' },
            ]),
          },
          showSymbol: true,
          showAllSymbol: true,
          symbolSize: isolatedPointSize(data.positive),
        },
        {
          name: labels.sent[1],
          type: 'line',
          smooth: true,
          smoothMonotone: 'x',
          connectNulls: false,
          clip: false,
          data: data.neutral,
          itemStyle: { color: neutralLineHue },
          lineStyle: { width: 1.25, type: 'dashed', color: neutralLineHue },
          showSymbol: true,
          showAllSymbol: true,
          symbolSize: isolatedPointSize(data.neutral),
        },
        {
          name: labels.sent[2],
          type: 'line',
          smooth: true,
          smoothMonotone: 'x',
          connectNulls: false,
          clip: false,
          data: data.negative,
          itemStyle: { color: negColor },
          lineStyle: { width: 1.75, color: negColor },
          areaStyle: {
            color: new graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: effectiveLight ? 'rgba(192, 69, 69, 0.09)' : 'rgba(217, 104, 104, 0.10)' },
              { offset: 1, color: 'rgba(217, 104, 104, 0)' },
            ]),
          },
          showSymbol: true,
          showAllSymbol: true,
          symbolSize: isolatedPointSize(data.negative),
        },
      ]

  const sentiment = {
    textStyle,
    tooltip: tooltip('axis'),
    legend: {
      show: hasSentiment,
      top: 0,
      itemGap: 18,
      itemWidth: 10,
      itemHeight: 10,
      textStyle: { color: ui.text, fontFamily: ui.fontFamily, fontSize: 12.5 },
      icon: 'circle',
    },
    grid: { left: 12, right: 16, bottom: 20, top: 36, containLabel: true },
    ...axes(hasSentiment, 100, isBarSentiment ? true : ['8%', '8%']),
    graphic: hasSentiment ? [] : horizonStandbyGraphics(noMetric, ui, settings.isLightMode, chartWidths?.sentiment),
    series: sentimentSeries,
  }
  return { pie, graph, repetition, sentiment }
}

export function createCyberCharts(elements, onSelect = () => {}, onStarClick = null) {
  const names = ['pie', 'graph', 'repetition', 'sentiment']
  for (const name of names) {
    if (!elements[name]) throw new Error(`Missing ${name} chart container`)
  }
  const charts = {}
  try {
    for (const name of names) charts[name] = initChart(elements[name])
  } catch (error) {
    for (const chart of Object.values(charts)) chart.dispose()
    throw error
  }
  let disposed = false, selectableCategories = new Set(), lastState = null, rafId = 0, resizeObserver = null, hasStandbyHorizon = false
  const lastWidths = { pie: 0, graph: 0, repetition: 0, sentiment: 0 }
  const readWidths = () => ({
    pie: charts.pie.getWidth?.() || elements.pie.clientWidth || 0,
    graph: charts.graph.getWidth?.() || elements.graph.clientWidth || 0,
    repetition: charts.repetition.getWidth?.() || elements.repetition.clientWidth || 0,
    sentiment: charts.sentiment.getWidth?.() || elements.sentiment.clientWidth || 0,
  })
  const select = category => {
    if (!disposed && (category === 'global' || selectableCategories.has(category))) onSelect(category)
  }
  charts.pie.on('click', event => {
    if (event.componentType === 'series' && event.data?.id) {
      const activeCat = lastState?.category || 'global'
      select(event.data.id === activeCat ? 'global' : event.data.id)
    }
  })
  charts.graph.on('click', event => {
    if (disposed || event.dataType !== 'node') return
    if (event.data?.itemId && typeof onStarClick === 'function') {
      onStarClick(event.data.itemId)
    } else if (event.data?.categoryKey) {
      const activeCat = lastState?.category || 'global'
      select(event.data.categoryKey === activeCat ? 'global' : event.data.categoryKey)
    } else if (event.data?.id === 'category-root') {
      select('global')
    }
  })
  function renderInternal(state) {
    if (disposed || !state) return
    lastState = state
    selectableCategories = new Set(categoryCounts(state.analysis).map(([key]) => key))
    const chartWidths = readWidths()
    Object.assign(lastWidths, chartWidths)
    const options = buildCyberChartOptions({ ...state, chartWidths }, select)
    hasStandbyHorizon = options.repetition.series.length === 0 || options.sentiment.series.length === 0
    for (const name of names) charts[name].setOption(options[name], { notMerge: true })
  }
  function resizeAll() {
    if (disposed) return
    for (const chart of Object.values(charts)) chart.resize()
    if (lastState && hasStandbyHorizon) {
      const nextWidths = readWidths()
      const repChanged = Math.abs(nextWidths.repetition - lastWidths.repetition) >= 4
      const sentChanged = Math.abs(nextWidths.sentiment - lastWidths.sentiment) >= 4
      if (repChanged || sentChanged) {
        Object.assign(lastWidths, nextWidths)
        const options = buildCyberChartOptions({ ...lastState, chartWidths: nextWidths }, select)
        hasStandbyHorizon = options.repetition.series.length === 0 || options.sentiment.series.length === 0
        if (repChanged && options.repetition.series.length === 0) {
          charts.repetition.setOption(options.repetition, { notMerge: true })
        }
        if (sentChanged && options.sentiment.series.length === 0) {
          charts.sentiment.setOption(options.sentiment, { notMerge: true })
        }
      }
    }
  }
  function scheduleResize() {
    if (disposed || rafId) return
    if (typeof requestAnimationFrame === 'function') {
      rafId = requestAnimationFrame(() => {
        rafId = 0
        resizeAll()
      })
    } else {
      resizeAll()
    }
  }
  if (typeof ResizeObserver === 'function') {
    resizeObserver = new ResizeObserver(scheduleResize)
    for (const name of names) {
      if (elements[name]) resizeObserver.observe(elements[name])
    }
  }
  return {
    render: renderInternal,
    resize: resizeAll,
    dispose() {
      if (disposed) return
      disposed = true
      if (rafId && typeof cancelAnimationFrame === 'function') {
        cancelAnimationFrame(rafId)
        rafId = 0
      }
      if (resizeObserver) {
        resizeObserver.disconnect()
        resizeObserver = null
      }
      for (const chart of Object.values(charts)) chart.dispose()
      selectableCategories.clear()
      lastState = null
    },
  }
}
