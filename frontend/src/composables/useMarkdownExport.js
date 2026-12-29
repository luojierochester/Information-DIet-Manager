// Obsidian & Journal-friendly Daily Information Diet Markdown Exporter.
// Enforces bullet-proof double-quoted YAML frontmatter escaping and strict null-gap honesty
// (missing measurements become YAML null or omitted / Markdown N/A — never fabricated zeros).
import { ref, onUnmounted, getCurrentInstance } from 'vue'
import { formatDwellDuration, safeHttpUrl, classifyDigestionTier } from '../dashboard-data.js'
import { triggerBrowserDownload, copyTextToClipboard, localIsoDate } from './useErrorFormatting.js'

/**
 * Safely escape and wrap an arbitrary string as a YAML 1.2 double-quoted scalar.
 * Prevents Obsidian frontmatter breakage on `:`, `#`, quotes, brackets,
 * leading YAML indicators, newlines, tabs, and control characters.
 *
 * @param {unknown} value
 * @returns {string}
 */
export function escapeYamlDoubleQuoted(value) {
  const str = String(value ?? '')
  let escaped = ''
  for (const ch of str) {
    const code = ch.charCodeAt(0)
    if (ch === '\\') escaped += '\\\\'
    else if (ch === '"') escaped += '\\"'
    else if (ch === '\n') escaped += '\\n'
    else if (ch === '\r') escaped += '\\r'
    else if (ch === '\t') escaped += '\\t'
    else if (code === 0x08) escaped += '\\b'
    else if (code === 0x0c) escaped += '\\f'
    else if ((code >= 0x00 && code <= 0x1f) || (code >= 0x7f && code <= 0x9f)) {
      escaped += `\\u${code.toString(16).padStart(4, '0')}`
    } else if (code === 0x2028 || code === 0x2029) {
      escaped += `\\u${code.toString(16).padStart(4, '0')}`
    } else {
      escaped += ch
    }
  }
  return `"${escaped}"`
}

/**
 * Format a finite numeric metric consistently to at most 1 decimal place.
 *
 * @param {unknown} value
 * @returns {string | null}
 */
function formatRoundedMetric(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null
  return String(Number(value.toFixed(1)))
}

/**
 * Format a numeric metric for YAML frontmatter without ever inventing zeros for missing values.
 *
 * @param {unknown} value
 * @returns {string}
 */
function yamlNullableNumber(value) {
  return formatRoundedMetric(value) ?? 'null'
}

/**
 * Escape Markdown inline pipes/newlines cleanly for table cells & titles.
 *
 * @param {unknown} value
 * @returns {string}
 */
function cleanInlineMd(value) {
  return String(value ?? '')
    .replace(/[\r\n\u2028\u2029]+/g, ' ')
    .replace(/\|/g, '\\|')
    .trim()
}

/**
 * Escape Markdown link text so adversarial brackets, pipes, backslashes, or
 * Unicode line breaks cannot break out into injected Obsidian / URI links.
 *
 * @param {unknown} value
 * @returns {string}
 */
export function escapeMdLinkText(value) {
  return String(value ?? '')
    .replace(/[\r\n\u2028\u2029]+/g, ' ')
    .replace(/([\\[\]|])/g, '\\$1')
    .trim()
}

/**
 * Validate an HTTP(S) URL via safeHttpUrl and percent-encode characters that
 * can break Markdown inline link destinations or inject extra links.
 *
 * @param {unknown} rawUrl
 * @returns {string}
 */
export function escapeMdLinkUrl(rawUrl) {
  const safe = safeHttpUrl(rawUrl)
  if (!safe) return ''
  return safe
    .replace(/\\/g, '%5C')
    .replace(/ /g, '%20')
    .replace(/\(/g, '%28')
    .replace(/\)/g, '%29')
    .replace(/</g, '%3C')
    .replace(/>/g, '%3E')
}

/**
 * Build a clean, Obsidian-ready Daily Information Diet Markdown digest with natural headings.
 *
 * @param {Object} params
 * @param {Object | null} [params.analysis]
 * @param {Object | null} [params.metabolism]
 * @param {Array<Object>} [params.topicBreakdown]
 * @param {Object | null} [params.digestionStats]
 * @param {{ badge?: string, headline?: string } | null} [params.archetype]
 * @param {{ cleanLabel?: string, peakLabel?: string } | null} [params.echoMeta]
 * @param {{ deepDomains?: Array<{host: string, dwellLabel: string}>, skimDomains?: Array<{host: string, avgSec: number}> } | null} [params.domainNutrition]
 * @param {Array<Object>} [params.recordsItems]
 * @param {number | null} [params.windowDays]
 * @param {string} [params.activeCategory]
 * @param {string} [params.activeTopicLabel]
 * @param {number | null} [params.crossBridgeCount]
 * @param {string} [params.dietMode]
 * @param {'zh'|'en'} [params.lang]
 * @param {string} [params.date]
 * @param {boolean} [params.isSample]
 * @returns {string}
 */
export function buildDietMarkdownDigest({
  analysis = null,
  metabolism = null,
  topicBreakdown = [],
  digestionStats = null,
  archetype = null,
  echoMeta = null,
  domainNutrition = null,
  recordsItems = [],
  windowDays = null,
  activeCategory = 'global',
  activeTopicLabel = '',
  crossBridgeCount = null,
  dietMode = 'balanced',
  lang = 'zh',
  date = localIsoDate(),
  isSample = false,
} = {}) {
  const isZh = lang !== 'en'
  const naText = isZh ? 'N/A（暂无观测）' : 'N/A (not observed)'

  const deepScore = typeof metabolism?.rings?.deep_signal?.score === 'number' && Number.isFinite(metabolism.rings.deep_signal.score)
    ? metabolism.rings.deep_signal.score
    : null
  const calmScore = typeof metabolism?.rings?.focus_calm?.score === 'number' && Number.isFinite(metabolism.rings.focus_calm.score)
    ? metabolism.rings.focus_calm.score
    : null
  const entropyScore = typeof metabolism?.rings?.perspective_entropy?.score === 'number' && Number.isFinite(metabolism.rings.perspective_entropy.score)
    ? metabolism.rings.perspective_entropy.score
    : null

  const processedRaw = analysis?.window?.processed_count ?? analysis?.coverage?.record_count
  const archivedPages = typeof processedRaw === 'number' && Number.isSafeInteger(processedRaw) && processedRaw >= 0
    ? processedRaw
    : null

  const safeWindowDays = typeof windowDays === 'number' && Number.isFinite(windowDays) && windowDays > 0
    ? Math.round(windowDays)
    : null

  const safeBridges = typeof crossBridgeCount === 'number' && Number.isSafeInteger(crossBridgeCount) && crossBridgeCount >= 0
    ? crossBridgeCount
    : null

  const topTopic = Array.isArray(topicBreakdown) && topicBreakdown.length > 0 ? topicBreakdown[0] : null
  const activeDwell = digestionStats?.hasDwell && digestionStats?.totalDwellText
    ? String(digestionStats.totalDwellText)
    : null
  const scopeStr = activeCategory && activeCategory !== 'global'
    ? (activeTopicLabel || activeCategory)
    : (isZh ? '全部主题' : 'all-topics')
  const archetypeTitle = archetype?.badge || (isZh ? '信息饮食日报' : 'Daily Information Diet')
  const archetypeQuote = archetype?.headline || ''

  const tagList = ['information-diet', 'reading-rhythm']
  if (isSample) tagList.push('sample-preview')
  if (activeCategory && activeCategory !== 'global') tagList.push(`topic-${activeCategory}`)

  // 1. Bulletproof YAML Frontmatter (every string double-quoted & escaped; nulls stay null)
  const yamlLines = [
    '---',
    `type: ${escapeYamlDoubleQuoted('information-diet-digest')}`,
    `date: ${escapeYamlDoubleQuoted(date)}`,
    `window_days: ${safeWindowDays !== null ? safeWindowDays : 'null'}`,
    `scope: ${escapeYamlDoubleQuoted(scopeStr)}`,
    `summary_label: ${escapeYamlDoubleQuoted(archetypeTitle)}`,
    `diet_mode: ${escapeYamlDoubleQuoted(dietMode || 'balanced')}`,
    `archived_pages: ${archivedPages !== null ? archivedPages : 'null'}`,
    `deep_reading_pct: ${yamlNullableNumber(deepScore)}`,
    `focus_stability_pct: ${yamlNullableNumber(calmScore)}`,
    `topic_breadth_pct: ${yamlNullableNumber(entropyScore)}`,
  ]
  if (activeDwell !== null) {
    yamlLines.push(`active_dwell: ${escapeYamlDoubleQuoted(activeDwell)}`)
  }
  if (topTopic?.label) {
    yamlLines.push(`top_topic: ${escapeYamlDoubleQuoted(topTopic.label)}`)
  }
  yamlLines.push(`cross_topic_bridges: ${safeBridges !== null ? safeBridges : 'null'}`)
  yamlLines.push(`experimental_metrics: true`)
  yamlLines.push(`sample_preview: ${isSample ? 'true' : 'false'}`)
  yamlLines.push('tags:')
  for (const tag of tagList) {
    yamlLines.push(`  - ${escapeYamlDoubleQuoted(tag)}`)
  }
  yamlLines.push('---')

  // 2. Clean, Natural Markdown Body
  const validItems = Array.isArray(recordsItems) ? recordsItems.filter(it => it && typeof it === 'object') : []
  const deepReads = validItems.filter(it => classifyDigestionTier({
    url: it.url || '',
    dwellMs: Number(it?.attention?.total_dwell_ms || 0),
    scrollPct: typeof it?.attention?.max_scroll_pct === 'number' ? it.attention.max_scroll_pct : null,
    digestionOverride: it?.curation?.digestion_override || null,
  }) === 'deep').slice(0, 6)
  const continueReads = validItems.filter(it => classifyDigestionTier({
    url: it.url || '',
    dwellMs: Number(it?.attention?.total_dwell_ms || 0),
    scrollPct: typeof it?.attention?.max_scroll_pct === 'number' ? it.attention.max_scroll_pct : null,
    digestionOverride: it?.curation?.digestion_override || null,
  }) === 'continue').slice(0, 4)

  const body = []
  if (isZh) {
    body.push(`# 信息饮食日报 · ${cleanInlineMd(date)}`)
    if (isSample) {
      body.push(`> [!info] 示例预览 · 非个人数据（内置演示内容）`)
    }
    body.push(`> [!note] ${cleanInlineMd(archetypeTitle)}`)
    if (archetypeQuote) body.push(`> ${cleanInlineMd(archetypeQuote)}`)

    body.push('')
    body.push('## 今日阅读概览')
    body.push('| 指标 | 数值 | 说明 |')
    body.push('| --- | --- | --- |')
    body.push(`| **深层精读** | ${deepScore !== null ? `${formatRoundedMetric(deepScore)}%` : naText} | 深读时长占比（启发式）${activeDwell ? `，累计可见阅读 ${cleanInlineMd(activeDwell)}` : ''} |`)
    body.push(`| **专注定力** | ${calmScore !== null ? `${formatRoundedMetric(calmScore)}%` : naText} | 非短促秒关与刷流占比（启发式） |`)
    body.push(`| **题材跨度** | ${entropyScore !== null ? `${formatRoundedMetric(entropyScore)}%` : naText} | 256 维语义分布多样性（实验） |`)
    body.push(`| **纳入归档** | ${archivedPages !== null ? `${archivedPages} 篇` : naText} | ${echoMeta?.cleanLabel ? cleanInlineMd(echoMeta.cleanLabel) : '按有效观测记录统计'} |`)

    if (Array.isArray(topicBreakdown) && topicBreakdown.length > 0) {
      body.push('')
      body.push('## 主题配比')
      for (const topic of topicBreakdown) {
        const dwellPart = topic.dwellPct != null ? ` · 实测时长 ${topic.dwellPct}%` : ''
        body.push(`- **${cleanInlineMd(topic.label)}**：${topic.count} 篇（${topic.countPct}%${dwellPart}）`)
      }
    }

    if (deepReads.length > 0) {
      body.push('')
      body.push('## 深度阅读')
      for (const item of deepReads) {
        const title = escapeMdLinkText(item.title || '未命名页面') || '未命名页面'
        const href = escapeMdLinkUrl(item.url)
        const star = item?.curation?.starred ? '★ ' : ''
        const dur = formatDwellDuration(Number(item?.attention?.total_dwell_ms || 0))
        const sc = typeof item?.attention?.max_scroll_pct === 'number' && Number.isFinite(item.attention.max_scroll_pct)
          ? `${Math.round(item.attention.max_scroll_pct)}%`
          : null
        const metaParts = [dur, sc ? `完读 ${sc}` : null].filter(Boolean)
        const suffix = metaParts.length ? ` — ${metaParts.join(' · ')}` : ''
        body.push(href ? `- ${star}[${title}](${href})${suffix}` : `- ${star}${title}${suffix}`)
      }
    }

    body.push('')
    body.push('## 跨主题发现')
    body.push(`- 跨主题共鸣连接：${safeBridges !== null ? `${safeBridges} 处` : naText}`)
    if (domainNutrition?.deepDomains?.length) {
      body.push(`- 深读主要站点：${domainNutrition.deepDomains.map(d => `${cleanInlineMd(d.host)} (${cleanInlineMd(d.dwellLabel)})`).join(' · ')}`)
    }
    const feedMs = Number(metabolism?.feed_snacking?.total_dwell_ms)
    if (Number.isFinite(feedMs) && feedMs > 0) {
      body.push(`- 信息流浏览：${formatDwellDuration(feedMs)}（仅计停留节律，未收入正文库）`)
    }

    body.push('')
    body.push('## 节律提示')
    if (continueReads.length > 0) {
      body.push('### 待续读页面')
      for (const item of continueReads) {
        const title = escapeMdLinkText(item.title || '未命名页面') || '未命名页面'
        const href = escapeMdLinkUrl(item.url)
        const sc = typeof item?.attention?.max_scroll_pct === 'number' && Number.isFinite(item.attention.max_scroll_pct)
          ? `（读至 ${Math.round(item.attention.max_scroll_pct)}%）`
          : ''
        body.push(href ? `- [ ] [${title}](${href})${sc}` : `- [ ] ${title}${sc}`)
      }
    }
    if (echoMeta?.peakLabel) {
      body.push(`- 重复度观察：${cleanInlineMd(echoMeta.peakLabel)}`)
    }

    const series = analysis?.series?.[activeCategory] || analysis?.series?.global
    if (series && Array.isArray(series.dates) && series.dates.length > 0) {
      body.push('')
      body.push('### 日度观测记录（无观测日保留 N/A）')
      body.push('| 日期 | 重复度 | 积极 | 中性 | 消极 |')
      body.push('| --- | --- | --- | --- | --- |')
      series.dates.forEach((dayStr, i) => {
        const fmtPct = arr => (typeof arr?.[i] === 'number' && Number.isFinite(arr[i]) ? `${arr[i]}%` : 'N/A')
        body.push(`| ${cleanInlineMd(dayStr)} | ${fmtPct(series.repeat)} | ${fmtPct(series.positive)} | ${fmtPct(series.neutral)} | ${fmtPct(series.negative)} |`)
      })
    }

    body.push('')
    body.push('---')
    body.push('*由 Information Diet Manager 本地生成 · 实验性指标仅供个人阅读回顾，不作为医疗或效率评估依据。*')
  } else {
    body.push(`# Daily Information Diet · ${cleanInlineMd(date)}`)
    if (isSample) {
      body.push(`> [!info] Interactive Preview · Built-in Sample Data (Not Personal Archive)`)
    }
    body.push(`> [!note] ${cleanInlineMd(archetypeTitle)}`)
    if (archetypeQuote) body.push(`> ${cleanInlineMd(archetypeQuote)}`)

    body.push('')
    body.push('## Daily Reading Overview')
    body.push('| Metric | Value | Notes |')
    body.push('| --- | --- | --- |')
    body.push(`| **Deep Reading** | ${deepScore !== null ? `${formatRoundedMetric(deepScore)}%` : naText} | Heuristic deep-read share${activeDwell ? ` (${cleanInlineMd(activeDwell)} active dwell)` : ''} |`)
    body.push(`| **Focus Stability** | ${calmScore !== null ? `${formatRoundedMetric(calmScore)}%` : naText} | Heuristic share outside <15s bounces & feed sessions |`)
    body.push(`| **Topic Breadth** | ${entropyScore !== null ? `${formatRoundedMetric(entropyScore)}%` : naText} | Experimental 256-d semantic diversity |`)
    body.push(`| **Archived Pages** | ${archivedPages !== null ? `${archivedPages} pages` : naText} | ${echoMeta?.cleanLabel ? cleanInlineMd(echoMeta.cleanLabel) : 'Observed sessions only'} |`)

    if (Array.isArray(topicBreakdown) && topicBreakdown.length > 0) {
      body.push('')
      body.push('## Topic Balance')
      for (const topic of topicBreakdown) {
        const dwellPart = topic.dwellPct != null ? ` · ${topic.dwellPct}% active dwell` : ''
        body.push(`- **${cleanInlineMd(topic.label)}**: ${topic.count} pages (${topic.countPct}%${dwellPart})`)
      }
    }

    if (deepReads.length > 0) {
      body.push('')
      body.push('## Deep Reads')
      for (const item of deepReads) {
        const title = escapeMdLinkText(item.title || 'Untitled page') || 'Untitled page'
        const href = escapeMdLinkUrl(item.url)
        const star = item?.curation?.starred ? '★ ' : ''
        const dur = formatDwellDuration(Number(item?.attention?.total_dwell_ms || 0))
        const sc = typeof item?.attention?.max_scroll_pct === 'number' && Number.isFinite(item.attention.max_scroll_pct)
          ? `${Math.round(item.attention.max_scroll_pct)}% read`
          : null
        const metaParts = [dur, sc].filter(Boolean)
        const suffix = metaParts.length ? ` — ${metaParts.join(' · ')}` : ''
        body.push(href ? `- ${star}[${title}](${href})${suffix}` : `- ${star}${title}${suffix}`)
      }
    }

    body.push('')
    body.push('## Cross-Topic Bridges')
    body.push(`- Cross-topic connections: ${safeBridges !== null ? safeBridges : naText}`)
    if (domainNutrition?.deepDomains?.length) {
      body.push(`- Deep-read domains: ${domainNutrition.deepDomains.map(d => `${cleanInlineMd(d.host)} (${cleanInlineMd(d.dwellLabel)})`).join(' · ')}`)
    }
    const feedMs = Number(metabolism?.feed_snacking?.total_dwell_ms)
    if (Number.isFinite(feedMs) && feedMs > 0) {
      body.push(`- Feed browsing: ${formatDwellDuration(feedMs)} (dwell rhythm only; not stored in text archive)`)
    }

    body.push('')
    body.push('## Rhythm Notes')
    if (continueReads.length > 0) {
      body.push('### Continue Reading')
      for (const item of continueReads) {
        const title = escapeMdLinkText(item.title || 'Untitled page') || 'Untitled page'
        const href = escapeMdLinkUrl(item.url)
        const sc = typeof item?.attention?.max_scroll_pct === 'number' && Number.isFinite(item.attention.max_scroll_pct)
          ? ` (${Math.round(item.attention.max_scroll_pct)}% read)`
          : ''
        body.push(href ? `- [ ] [${title}](${href})${sc}` : `- [ ] ${title}${sc}`)
      }
    }
    if (echoMeta?.peakLabel) {
      body.push(`- Repetition note: ${cleanInlineMd(echoMeta.peakLabel)}`)
    }

    const series = analysis?.series?.[activeCategory] || analysis?.series?.global
    if (series && Array.isArray(series.dates) && series.dates.length > 0) {
      body.push('')
      body.push('### Daily Observations (Unobserved Days Marked N/A)')
      body.push('| Date | Repetition | Positive | Neutral | Negative |')
      body.push('| --- | --- | --- | --- | --- |')
      series.dates.forEach((dayStr, i) => {
        const fmtPct = arr => (typeof arr?.[i] === 'number' && Number.isFinite(arr[i]) ? `${arr[i]}%` : 'N/A')
        body.push(`| ${cleanInlineMd(dayStr)} | ${fmtPct(series.repeat)} | ${fmtPct(series.positive)} | ${fmtPct(series.neutral)} | ${fmtPct(series.negative)} |`)
      })
    }

    body.push('')
    body.push('---')
    body.push('*Generated locally by Information Diet Manager · Experimental personal reflection metrics only.*')
  }

  return `${yamlLines.join('\n')}\n\n${body.join('\n')}\n`
}

/**
 * Vue composable wrapping Daily Information Diet Markdown download & clipboard copy.
 */
export function useMarkdownExport() {
  const justExportedMd = ref(false)
  const justCopiedMd = ref(false)
  let exportTimer = null
  let copyTimer = null
  let unmounted = false
  let copySeq = 0

  if (getCurrentInstance()) {
    onUnmounted(() => {
      unmounted = true
      copySeq++
      clearTimeout(exportTimer)
      clearTimeout(copyTimer)
    })
  }

  function downloadMarkdownDigest(payload, filename) {
    const markdown = buildDietMarkdownDigest(payload)
    const resolvedName = filename || `information-diet-digest-${payload?.date || localIsoDate()}.md`
    const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' })
    triggerBrowserDownload(blob, resolvedName)
    if (unmounted) return markdown
    justExportedMd.value = true
    clearTimeout(exportTimer)
    exportTimer = setTimeout(() => {
      if (!unmounted) justExportedMd.value = false
    }, 1800)
    return markdown
  }

  async function copyMarkdownDigest(payload) {
    if (unmounted) return false
    const seq = ++copySeq
    const markdown = buildDietMarkdownDigest(payload)
    const copied = await copyTextToClipboard(markdown)
    if (unmounted || seq !== copySeq || !copied) return false
    justCopiedMd.value = true
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => {
      if (!unmounted && seq === copySeq) justCopiedMd.value = false
    }, 1800)
    return true
  }

  return {
    justExportedMd,
    justCopiedMd,
    buildDietMarkdownDigest,
    downloadMarkdownDigest,
    copyMarkdownDigest,
  }
}
