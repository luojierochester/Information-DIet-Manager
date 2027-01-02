<template>
  <!-- Cold-Start First-Day Onboarding Strip (shown only when unlocked & before snapshot is ready) -->
  <section
    v-if="!isReady && showOnboarding"
    class="diet-receipt onboarding-strip spotlight-card"
    data-testid="cold-start-onboarding"
    @mousemove="onPointerMove"
  >
    <div class="onboarding-body">
      <div class="onboarding-main">
        <div class="onboarding-head">
          <span class="archetype-badge" :class="hasEnoughForSnapshot ? 'tone-emerald' : 'tone-cyan'">
            <span class="archetype-dot"></span>
            <span>{{ onboardingBadge }}</span>
          </span>
          <div v-if="!hasEnoughForSnapshot" class="seed-capsules" aria-hidden="true">
            <span
              v-for="idx in minimumRequired"
              :key="idx"
              class="seed-cap"
              :class="{ filled: idx <= clampedProgressCount }"
            ></span>
          </div>
        </div>
        <p class="onboarding-copy">{{ onboardingCopy }}</p>
      </div>

      <div class="onboarding-actions">
        <button
          v-if="hasEnoughForSnapshot"
          type="button"
          class="receipt-tool-btn primary-cta-pill"
          :disabled="analysis?.status === 'loading'"
          data-testid="onboarding-generate-btn"
          @click="$emit('request-analysis')"
        >
          <span>{{ lang === 'zh' ? '立即点亮饮食图谱 ↗' : 'Generate Diet Snapshot ↗' }}</span>
        </button>
        <button
          v-if="Number(recordsTotal) > 0"
          type="button"
          class="receipt-tool-btn"
          @click="$emit('open-drawer-lens', { lens: 'all', itemId: null })"
        >
          <span>{{ lang === 'zh' ? `查看已收录 (${recordsTotal})` : `View Archive (${recordsTotal})` }}</span>
        </button>
      </div>
    </div>
  </section>

  <section
    v-else-if="isReady"
    class="diet-receipt spotlight-card"
    data-testid="diet-narrative-receipt"
    @mousemove="onPointerMove"
  >
    <!-- Serene Single-Line Editorial Verdict + Ghost Actions -->
    <div class="receipt-header">
      <div class="archetype-cluster">
        <span class="archetype-badge" :class="`tone-${archetype.tone}`" data-testid="diet-archetype-badge">
          <span class="archetype-dot"></span>
          <span>{{ archetype.badge }}</span>
        </span>
        <p class="archetype-headline" data-testid="diet-narrative-prose">
          {{ archetype.headline }}
        </p>
        <button
          v-if="activeCategory !== 'global'"
          type="button"
          class="receipt-reset-pill"
          @click="$emit('select-category', 'global')"
        >
          {{ lang === 'zh' ? '全部 ×' : 'All ×' }}
        </button>
      </div>

      <div class="receipt-actions">
        <button
          type="button"
          class="receipt-tool-btn"
          :class="{ done: justCopied }"
          data-testid="copy-diet-brief"
          @click="copyMarkdownBrief"
        >
          <svg v-if="!justCopied" viewBox="0 0 24 24" width="13" height="13" stroke="currentColor" stroke-width="1.8" fill="none" aria-hidden="true">
            <rect x="9" y="9" width="11" height="11" rx="2"></rect>
            <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path>
          </svg>
          <svg v-else viewBox="0 0 24 24" width="13" height="13" stroke="currentColor" stroke-width="2.1" fill="none" aria-hidden="true">
            <polyline points="20 6 9 17 4 12"></polyline>
          </svg>
          <span>{{ justCopied ? (lang === 'zh' ? '已复制' : 'Copied') : (lang === 'zh' ? '复制周报' : 'Copy') }}</span>
        </button>

        <button
          type="button"
          class="receipt-tool-btn"
          :class="{ done: justExportedMd }"
          data-testid="export-diet-markdown"
          @click="exportMarkdownDigest"
        >
          <svg v-if="!justExportedMd" viewBox="0 0 24 24" width="13" height="13" stroke="currentColor" stroke-width="1.8" fill="none" aria-hidden="true">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
            <polyline points="14 2 14 8 20 8"></polyline>
            <line x1="8" y1="13" x2="16" y2="13"></line>
            <line x1="8" y1="17" x2="13" y2="17"></line>
          </svg>
          <svg v-else viewBox="0 0 24 24" width="13" height="13" stroke="currentColor" stroke-width="2.1" fill="none" aria-hidden="true">
            <polyline points="20 6 9 17 4 12"></polyline>
          </svg>
          <span>{{ justExportedMd ? t.exportMarkdownDone : t.exportMarkdownBtn }}</span>
        </button>

        <button
          type="button"
          class="receipt-tool-btn"
          :class="{ done: justExportedPng }"
          data-testid="export-diet-card"
          @click="exportShareCardPng"
        >
          <svg viewBox="0 0 24 24" width="13" height="13" stroke="currentColor" stroke-width="1.8" fill="none" aria-hidden="true">
            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path>
            <polyline points="7 10 12 15 17 10"></polyline>
            <line x1="12" y1="15" x2="12" y2="3"></line>
          </svg>
          <span>{{ justExportedPng ? (lang === 'zh' ? '已存' : 'Saved') : (lang === 'zh' ? '分享卡片' : 'Share card') }}</span>
        </button>
      </div>
    </div>

    <div v-if="receiptError" class="receipt-alert" role="alert" data-testid="receipt-action-error">
      <span>{{ receiptError }}</span>
      <button type="button" class="receipt-alert-dismiss" @click="receiptError = ''">
        {{ t.drawerDismissError }}
      </button>
    </div>

    <!-- Unified 3-Row Tabular Auto-Fit Stubs Row -->
    <div class="receipt-stubs-grid">
      <!-- Stub 1: Deep Reading Investment -->
      <button
        type="button"
        class="receipt-stub interactive-stub"
        data-testid="narrative-open-deep"
        @click="$emit('open-drawer-lens', { lens: 'deep', itemId: null })"
      >
        <div class="stub-kicker">
          <span>{{ lang === 'zh' ? '深读沉淀' : 'Deep reads' }}</span>
          <span class="stub-arrow" aria-hidden="true">↗</span>
        </div>
        <div class="stub-primary-row">
          <strong class="stub-metric">
            {{ digestionStats.hasDwell ? digestionStats.deepCount : '—' }}
          </strong>
          <span v-if="digestionStats.hasDwell" class="stub-unit">{{ lang === 'zh' ? '篇' : 'pages' }}</span>
          <span v-if="digestionStats.totalDwellText" class="stub-inline-meta">
            {{ digestionStats.totalDwellText }}
          </span>
        </div>
        <span class="stub-caption truncate-1">{{ deepStubCaption }}</span>
      </button>

      <!-- Stub 2: 1-Click Unfinished Resume Launcher (or Topic Pillar when 0 unfinished) -->
      <button
        v-if="digestionStats.continueCount > 0"
        type="button"
        class="receipt-stub interactive-stub"
        data-testid="narrative-open-continue"
        @click="$emit('open-drawer-lens', { lens: 'continue', itemId: null })"
      >
        <div class="stub-kicker">
          <span>{{ lang === 'zh' ? '待续读' : 'Continue' }}</span>
          <span class="stub-arrow" aria-hidden="true">↗</span>
        </div>
        <div class="stub-primary-row">
          <strong class="stub-metric">{{ digestionStats.continueCount }}</strong>
          <span class="stub-unit">{{ lang === 'zh' ? '篇未读完' : 'unfinished' }}</span>
        </div>
        <span class="stub-caption truncate-1">
          {{ digestionStats.topContinuePct > 0
            ? (lang === 'zh' ? `最高读至 ${digestionStats.topContinuePct}%` : `Up to ${digestionStats.topContinuePct}% read`)
            : (lang === 'zh' ? '在右侧抽屉续读' : 'Resume in reading trace') }}
        </span>
      </button>

      <button
        v-else
        type="button"
        class="receipt-stub interactive-stub"
        data-testid="narrative-top-topic"
        @click="topTopicTie ? $emit('select-category', 'global') : (topTopic && $emit('select-category', activeCategory === topTopic.id ? 'global' : topTopic.id))"
      >
        <div class="stub-kicker">
          <span>{{ lang === 'zh' ? '占比最高' : 'Top topic' }}</span>
          <span class="stub-arrow" aria-hidden="true">↗</span>
        </div>
        <div class="stub-primary-row">
          <strong class="stub-metric">
            {{ topTopicTie
              ? (topTopicTie.isAllBalanced
                ? (lang === 'zh' ? '各主题均衡' : 'Balanced')
                : (lang === 'zh' ? `${topTopicTie.count} 项并列` : `${topTopicTie.count} tied`))
              : (topTopic ? topTopic.label : '—') }}
          </strong>
          <span v-if="topTopicTie" class="stub-inline-meta">{{ topTopicTie.pct }}%</span>
          <span v-else-if="topTopic" class="stub-inline-meta">{{ topTopic.countPct }}%</span>
        </div>
        <span class="stub-caption">
          <template v-if="topTopicTie">
            {{ topTopicTie.isAllBalanced
              ? (lang === 'zh' ? `各占 ${topTopicTie.pct}%` : `${topTopicTie.pct}% each`)
              : (lang === 'zh' ? `${topTopicTie.count} 项各占 ${topTopicTie.pct}%` : `${topTopicTie.count} tied at ${topTopicTie.pct}%`) }}
          </template>
          <template v-else>
            {{ topTopic?.dwellPct != null
              ? (lang === 'zh' ? `${topTopic.dwellPct}% 实测阅读时长` : `${topTopic.dwellPct}% active dwell`)
              : (lang === 'zh' ? '点击筛选图表' : 'Click to filter') }}
          </template>
        </span>
      </button>

      <!-- Stub 3: Cross-Domain Semantic Bridges Spotlight -->
      <button
        type="button"
        class="receipt-stub"
        :class="{ 'interactive-stub': crossBridgeCount > 0 }"
        :disabled="crossBridgeCount <= 0"
        data-testid="narrative-spotlight-bridges"
        @click="crossBridgeCount > 0 && $emit('spotlight-bridges')"
      >
        <div class="stub-kicker">
          <span>{{ lang === 'zh' ? '跨界共鸣' : 'Bridges' }}</span>
          <span v-if="crossBridgeCount > 0" class="stub-arrow" aria-hidden="true">↗</span>
        </div>
        <div class="stub-primary-row">
          <strong class="stub-metric" :class="{ 'is-muted-zero': crossBridgeCount <= 0 }">{{ crossBridgeCount }}</strong>
          <span class="stub-unit" :class="{ 'is-muted-zero': crossBridgeCount <= 0 }">{{ lang === 'zh' ? '座跨主题连接' : 'bridges' }}</span>
        </div>
        <span class="stub-caption truncate-1">
          {{ topBridgePairText }}
        </span>
      </button>

      <!-- Stub 4: Domain Nutrition Ratio (no duplicate peak hour tag) -->
      <div class="receipt-stub static-stub">
        <div class="stub-kicker">
          <span>{{ lang === 'zh' ? '站点流向' : 'Sources' }}</span>
        </div>
        <div v-if="domainNutrition.deepDomains.length || topFeedHost" class="domain-bars">
          <div v-if="domainNutrition.deepDomains.length" class="dom-row">
            <span class="dom-dot emerald-bg"></span>
            <span class="dom-name truncate-1">{{ domainNutrition.deepDomains[0].host }}</span>
            <strong class="dom-val">{{ domainNutrition.deepDomains[0].dwellLabel }}</strong>
          </div>
          <div v-if="topFeedHost" class="dom-row" data-testid="receipt-feed-host">
            <span class="dom-dot amber-bg"></span>
            <span class="dom-name truncate-1">{{ topFeedHost.host }}</span>
            <span class="dom-skim">{{ lang === 'zh' ? `刷流 ${topFeedHost.dwellLabel}` : `feed ${topFeedHost.dwellLabel}` }}</span>
          </div>
          <div v-else-if="domainNutrition.skimDomains.length" class="dom-row">
            <span class="dom-dot amber-bg"></span>
            <span class="dom-name truncate-1">{{ domainNutrition.skimDomains[0].host }}</span>
            <span class="dom-skim">{{ lang === 'zh' ? `均停 ${domainNutrition.skimDomains[0].avgSec}s` : `${domainNutrition.skimDomains[0].avgSec}s avg` }}</span>
          </div>
          <div v-else-if="domainNutrition.deepDomains[1]" class="dom-row">
            <span class="dom-dot sky-bg"></span>
            <span class="dom-name truncate-1">{{ domainNutrition.deepDomains[1].host }}</span>
            <strong class="dom-val">{{ domainNutrition.deepDomains[1].dwellLabel }}</strong>
          </div>
        </div>
        <span v-else class="stub-caption">
          {{ echoMeta?.cleanLabel || (lang === 'zh' ? '等待站点停留明细' : 'Awaiting site dwell') }}
        </span>
      </div>
    </div>
  </section>
</template>

<script setup>
import { ref, computed, onUnmounted } from 'vue'
import { formatDwellDuration, classifyRecordDigestionTier } from '../dashboard-data.js'
import { resolveStarCategory, isCrossTopicBridge } from '../cyber-charts.js'
import { useMarkdownExport } from '../composables/useMarkdownExport.js'
import { copyTextToClipboard, localIsoDate } from '../composables/useErrorFormatting.js'

const props = defineProps({
  connected: { type: Boolean, default: false },
  recordsTotal: { type: Number, default: null },
  hasActiveFilters: { type: Boolean, default: false },
  isSample: { type: Boolean, default: false },
  dietMode: { type: String, default: 'balanced' },
  analysis: { type: Object, required: true },
  metabolism: { type: Object, default: null },
  recordsItems: { type: Array, default: () => [] },
  categoryMap: { type: Object, default: null },
  topicBreakdown: { type: Array, default: () => [] },
  activeCategory: { type: String, default: 'global' },
  activeTopicLabel: { type: String, default: '' },
  crossBridgeCount: { type: Number, default: 0 },
  echoMeta: { type: Object, default: null },
  isLightMode: { type: Boolean, default: false },
  themeColor: { type: String, default: '#6c8bb8' },
  windowDays: { type: Number, default: 7 },
  lang: { type: String, default: 'zh' },
  t: { type: Object, required: true },
})

defineEmits(['select-category', 'open-drawer-lens', 'spotlight-bridges', 'request-analysis'])

const justCopied = ref(false)
const justExportedPng = ref(false)
const receiptError = ref('')
const { justExportedMd, downloadMarkdownDigest } = useMarkdownExport()
let copyTimer = null
let pngTimer = null
let unmounted = false
let copySeq = 0
onUnmounted(() => {
  unmounted = true
  copySeq++
  clearTimeout(copyTimer)
  clearTimeout(pngTimer)
})

function exportMarkdownDigest() {
  receiptError.value = ''
  const ok = downloadMarkdownDigest({
    analysis: props.analysis,
    metabolism: props.metabolism,
    topicBreakdown: props.topicBreakdown,
    digestionStats: digestionStats.value,
    archetype: archetype.value,
    echoMeta: props.echoMeta,
    domainNutrition: domainNutrition.value,
    recordsItems: props.recordsItems,
    windowDays: effectiveWindowDays.value,
    activeCategory: props.activeCategory,
    activeTopicLabel: props.activeTopicLabel,
    crossBridgeCount: props.crossBridgeCount,
    dietMode: props.dietMode,
    lang: props.lang,
    date: localIsoDate(),
    isSample: props.isSample,
  })
  if (!ok && !unmounted) {
    receiptError.value = props.t.exportMdFailedMsg
  }
}

function onPointerMove(event) {
  const card = event.currentTarget
  if (!card) return
  const rect = card.getBoundingClientRect()
  card.style.setProperty('--spot-x', `${Math.round(event.clientX - rect.left)}px`)
  card.style.setProperty('--spot-y', `${Math.round(event.clientY - rect.top)}px`)
}

const isReady = computed(() => props.analysis?.status === 'ready')
const minimumRequired = computed(() => Math.max(5, Number(props.analysis?.minimumRecords || 5)))
const showOnboarding = computed(() => (
  Boolean(props.connected)
  && props.recordsTotal !== null
  && ['not_requested', 'empty', 'insufficient_data'].includes(props.analysis?.status || 'not_requested')
))
const clampedProgressCount = computed(() => (
  Math.max(0, Math.min(minimumRequired.value, Number(props.recordsTotal || 0)))
))
const hasEnoughForSnapshot = computed(() => Number(props.recordsTotal || 0) >= minimumRequired.value)
const onboardingBadge = computed(() => {
  const n = Number(props.recordsTotal || 0)
  if (hasEnoughForSnapshot.value) {
    return props.lang === 'zh' ? `归档已就绪 · 共 ${n} 篇` : `Ready · ${n} pages`
  }
  return props.lang === 'zh'
    ? `建立阅读基线 · ${n} / ${minimumRequired.value} 篇`
    : `Reading Baseline · ${n} / ${minimumRequired.value}`
})
const onboardingCopy = computed(() => {
  const n = Number(props.recordsTotal || 0)
  const rem = Math.max(1, minimumRequired.value - n)
  if (hasEnoughForSnapshot.value) {
    return props.lang === 'zh'
      ? `本地归档已满足统计门槛，点击右侧按钮生成近 ${props.windowDays} 天主题配比与语义星图。`
      : `Your archive is ready to generate ${props.windowDays}-day topic balance and semantic map.`
  }
  if (n === 0) {
    return props.lang === 'zh'
      ? `开启 Chrome 扩展后正常阅读文章或观看视频（搜索页与信息流首页自动跳过），满 ${minimumRequired.value} 篇即可生成完整图谱。`
      : `Enable the Chrome extension and read naturally (search & feed lobbies are skipped). Collect ${minimumRequired.value} pages to unlock charts.`
  }
  return props.lang === 'zh'
    ? `已收录 ${n} 篇内容，再正常浏览 ${rem} 篇即可达到 ${minimumRequired.value} 篇门槛并生成完整图谱。`
    : `${n} pages archived — read ${rem} more to reach the ${minimumRequired.value}-page threshold for charts.`
})

const processedCount = computed(() => (
  Number(props.analysis?.window?.processed_count || props.analysis?.coverage?.record_count || 0)
))

const effectiveWindowDays = computed(() => {
  if (props.analysis?.status === 'ready') {
    const explicit = Number(props.analysis?.window?.days)
    if (Number.isFinite(explicit) && explicit > 0) return Math.round(explicit)
    const fromTs = props.analysis?.window?.from_ts
    const toTs = props.analysis?.window?.to_ts
    if (Number.isFinite(fromTs) && Number.isFinite(toTs) && toTs > fromTs) {
      return Math.max(1, Math.round((toTs - fromTs) / 86400000))
    }
  }
  const metaDays = Number(props.metabolism?.windowDays)
  if (Number.isFinite(metaDays) && metaDays > 0) return Math.round(metaDays)
  const fallback = Number(props.windowDays)
  return Number.isFinite(fallback) && fallback > 0 ? Math.round(fallback) : 7
})

const topTopic = computed(() => (props.topicBreakdown.length ? props.topicBreakdown[0] : null))
const topTopicTie = computed(() => {
  const list = props.topicBreakdown
  if (list.length < 2) return null
  const maxCount = list[0].count
  const tied = list.filter(item => item.count === maxCount)
  if (tied.length < 2) return null
  return {
    count: tied.length,
    pct: list[0].countPct,
    isAllBalanced: tied.length === list.length,
  }
})
const activeTopicObj = computed(() => (
  props.topicBreakdown.find(item => item.id === props.activeCategory) || null
))
const scopedCount = computed(() => (
  props.activeCategory === 'global' ? processedCount.value : (activeTopicObj.value?.count || 0)
))

const scopedStars = computed(() => {
  const nodes = props.metabolism?.constellation?.nodes
  if (!Array.isArray(nodes)) return []
  const validNodes = nodes.filter(s => s && typeof s === 'object' && !Array.isArray(s))
  if (props.activeCategory === 'global') return validNodes
  return validNodes.filter(s => resolveStarCategory(s) === props.activeCategory)
})

const resolvedCategoryMap = computed(() => {
  if (props.categoryMap instanceof Map) return props.categoryMap
  const nodes = props.metabolism?.constellation?.nodes
  if (!Array.isArray(nodes) || !nodes.length) return null
  const map = new Map()
  for (const s of nodes) {
    if (s && typeof s === 'object' && s.id !== null && s.id !== undefined) {
      map.set(String(s.id), resolveStarCategory(s))
    }
  }
  return map
})

// Aligns 1:1 with RecordsDrawer digestionTier when global so opened drawer tab count matches;
// scopes cleanly to constellation category stars when a specific topic is selected.
const digestionStats = computed(() => {
  if (props.activeCategory === 'global' && props.recordsItems.length > 0) {
    let deepCount = 0
    let continueCount = 0
    let totalMs = 0
    let topContinue = null
    let topContinueDwell = -1

    for (const item of props.recordsItems) {
      if (!item || typeof item !== 'object') continue
      const rawMs = Number(item?.attention?.total_dwell_ms)
      const ms = Number.isFinite(rawMs) && rawMs > 0 ? rawMs : 0
      totalMs += ms
      const tier = classifyRecordDigestionTier(item, { categoryMap: resolvedCategoryMap.value })
      if (tier === 'deep') {
        deepCount++
      } else if (tier === 'continue') {
        continueCount++
        if (ms > topContinueDwell) {
          topContinueDwell = ms
          topContinue = item
        }
      }
    }
    const loadedCount = props.recordsItems.length
    const totalRecs = Number(props.recordsTotal)
    const isPartialDrawerPage = Number.isFinite(totalRecs) && totalRecs > loadedCount
    const analyzedCount = processedCount.value
    let scopeText = ''
    if (props.hasActiveFilters) {
      scopeText = isPartialDrawerPage
        ? (props.lang === 'zh' ? `筛选已加载 ${loadedCount}/${totalRecs} 篇` : `filtered ${loadedCount}/${totalRecs}`)
        : (props.lang === 'zh' ? `当前筛选 ${loadedCount} 篇` : `filtered (${loadedCount})`)
    } else if (isPartialDrawerPage) {
      scopeText = props.lang === 'zh'
        ? `已加载 ${loadedCount}/${totalRecs} 篇`
        : `loaded ${loadedCount}/${totalRecs}`
    } else if (analyzedCount > 0 && loadedCount !== analyzedCount) {
      scopeText = props.lang === 'zh'
        ? `归档列表 ${loadedCount} 篇`
        : `archive (${loadedCount})`
    }
    const topRawPct = topContinue?.attention?.max_scroll_pct
    const topPct = topRawPct != null ? Number(topRawPct) : NaN
    return {
      hasDwell: totalMs > 0,
      deepCount,
      continueCount,
      totalMs,
      totalDwellText: totalMs > 0 ? formatDwellDuration(totalMs) : '',
      scopeText,
      topContinue,
      topContinueTitle: topContinue?.title || '',
      topContinuePct: topContinue && Number.isFinite(topPct) ? Math.round(topPct) : 0,
    }
  }

  const recordById = new Map(
    props.recordsItems
      .filter(it => it && typeof it === 'object' && it.id !== null && it.id !== undefined)
      .map(it => [String(it.id), it])
  )
  let deepCount = 0
  let continueCount = 0
  let totalMs = 0
  let topContinue = null
  let topContinueDwell = -1
  for (const s of scopedStars.value) {
    const rawMs = Number(s?.dwell_ms)
    const ms = Number.isFinite(rawMs) && rawMs > 0 ? rawMs : 0
    totalMs += ms
    const rec = s?.id !== null && s?.id !== undefined ? recordById.get(String(s.id)) : null
    const mergedStar = rec
      ? { ...s, curation: rec.curation, nutrition: rec.nutrition }
      : s
    const tier = classifyRecordDigestionTier(mergedStar)
    if (tier === 'deep') {
      deepCount++
    } else if (tier === 'continue') {
      continueCount++
      if (ms > topContinueDwell) {
        topContinueDwell = ms
        topContinue = s
      }
    }
  }
  const topRawPct = topContinue?.scroll_pct
  const topPct = topRawPct != null ? Number(topRawPct) : NaN
  return {
    hasDwell: totalMs > 0,
    deepCount,
    continueCount,
    totalMs,
    totalDwellText: totalMs > 0 ? formatDwellDuration(totalMs) : '',
    scopeText: props.activeCategory === 'global'
      ? (props.lang === 'zh' ? `近 ${effectiveWindowDays.value} 天窗口` : `${effectiveWindowDays.value}d window`)
      : '',
    topContinue,
    topContinueTitle: topContinue?.title || '',
    topContinuePct: topContinue && Number.isFinite(topPct) ? Math.round(topPct) : 0,
  }
})

const bestCircadianHour = computed(() => {
  const hours = props.metabolism?.circadian_hours
  if (!Array.isArray(hours) || hours.length !== 24) return null
  let best = null
  let bestDwell = 0
  let bestItems = 0
  for (const h of hours) {
    if (!h || typeof h !== 'object' || !Number.isInteger(h.hour) || h.hour < 0 || h.hour > 23) continue
    const dwell = Number(h.dwell_ms || 0)
    const items = Number(h.item_count || 0)
    const validDwell = Number.isFinite(dwell) && dwell > 0 ? dwell : 0
    const validItems = Number.isFinite(items) && items > 0 ? items : 0
    if (validDwell > bestDwell || (validDwell > 0 && validDwell === bestDwell && validItems > bestItems)) {
      bestDwell = validDwell
      bestItems = validItems
      best = h
    }
  }
  const hr = best ? Number(best.hour) : null
  return bestDwell > 0 && Number.isFinite(hr) ? hr : null
})

const peakHourTag = computed(() => {
  const hr = bestCircadianHour.value
  if (hr === null) return ''
  const hh = `${String(hr).padStart(2, '0')}:00`
  return props.lang === 'zh' ? `高峰 ${hh}` : `Peak ${hh}`
})

const deepStubCaption = computed(() => {
  if (!digestionStats.value.hasDwell) {
    return props.lang === 'zh' ? '等待扩展采集阅读停留时长' : 'Awaiting active dwell telemetry'
  }
  const scopePrefix = digestionStats.value.scopeText ? `${digestionStats.value.scopeText} · ` : ''
  if (props.activeCategory === 'global' && topTopicTie.value) {
    return props.lang === 'zh'
      ? `${scopePrefix}${topTopicTie.value.isAllBalanced ? `各主题均衡（各 ${topTopicTie.value.pct}%）` : `${topTopicTie.value.count} 项并列居首（各 ${topTopicTie.value.pct}%）`}`
      : `${scopePrefix}${topTopicTie.value.isAllBalanced ? `Balanced (${topTopicTie.value.pct}% each)` : `${topTopicTie.value.count} tied at ${topTopicTie.value.pct}%`}`
  }
  if (props.activeCategory === 'global' && topTopic.value) {
    return props.lang === 'zh'
      ? `${scopePrefix}「${topTopic.value.label}」占 ${topTopic.value.countPct}% 篇数${topTopic.value.dwellPct !== null ? ` · ${topTopic.value.dwellPct}% 时长` : ''}`
      : `${scopePrefix}${topTopic.value.label}: ${topTopic.value.countPct}% pages`
  }
  if (props.echoMeta?.cleanLabel) return `${scopePrefix}${props.echoMeta.cleanLabel}`
  return props.lang === 'zh' ? `${scopePrefix}点击在右侧抽屉浏览深读归档` : `${scopePrefix}Inspect deep reads in trace`
})

const topBridgePairText = computed(() => {
  const c = props.metabolism?.constellation
  const nodes = c?.nodes || []
  const edges = c?.edges || []
  if (!nodes.length || !edges.length || props.crossBridgeCount <= 0) {
    return props.lang === 'zh' ? '当前范围内暂无跨主题共鸣桥' : 'No cross-topic bridges in scope'
  }
  const catById = new Map(nodes.map(s => [s.id, resolveStarCategory(s)]))
  const pairCounts = new Map()
  for (const e of edges) {
    if (!isCrossTopicBridge(e, catById)) continue
    const ca = catById.get(e.source)
    const cb = catById.get(e.target)
    if (!ca || !cb || ca === cb) continue
    if (props.activeCategory !== 'global' && ca !== props.activeCategory && cb !== props.activeCategory) continue
    const [k1, k2] = ca < cb ? [ca, cb] : [cb, ca]
    const key = `${k1}|${k2}`
    pairCounts.set(key, (pairCounts.get(key) || 0) + 1)
  }
  if (!pairCounts.size) {
    return props.lang === 'zh' ? '点击在星图中单独点亮跨界连线' : 'Click to spotlight bridges on map'
  }
  const [bestKey] = [...pairCounts.entries()].sort((a, b) => b[1] - a[1])[0]
  const [a, b] = bestKey.split('|')
  const nameA = props.t?.cats?.[a] || a
  const nameB = props.t?.cats?.[b] || b
  return `${nameA} ↔ ${nameB}`
})

const domainNutrition = computed(() => {
  const stars = scopedStars.value
  if (!stars.length) return { deepDomains: [], skimDomains: [] }
  const byHost = new Map()
  for (const s of stars) {
    const host = String(s?.domain || '').trim().replace(/^www\./i, '')
    if (!host || host.endsWith('.invalid') || host.startsWith('xn--')) continue
    const ms = Math.max(0, Number(s?.dwell_ms || 0))
    const prev = byHost.get(host) || { host, totalMs: 0, count: 0 }
    prev.totalMs += ms
    prev.count += 1
    byHost.set(host, prev)
  }
  const all = [...byHost.values()]
  const deepDomains = all
    .filter(d => d.totalMs >= 45000 && (d.totalMs / d.count) >= 35000)
    .sort((a, b) => b.totalMs - a.totalMs)
    .slice(0, 2)
    .map(d => ({ host: d.host, dwellLabel: formatDwellDuration(d.totalMs) }))

  const deepSet = new Set(deepDomains.map(d => d.host))
  const skimDomains = all
    .filter(d => !deepSet.has(d.host) && d.totalMs > 0 && (d.totalMs / d.count) < 22000)
    .sort((a, b) => (a.totalMs / a.count) - (b.totalMs / b.count))
    .slice(0, 1)
    .map(d => ({ host: d.host, avgSec: Math.max(1, Math.round(d.totalMs / d.count / 1000)) }))

  return { deepDomains, skimDomains }
})

const topFeedHost = computed(() => {
  if (props.activeCategory !== 'global') return null
  const top = props.metabolism?.feed_snacking?.top_hosts?.[0]
  if (!top?.host || !(Number(top.dwell_ms) > 0)) return null
  const dwellLabel = formatDwellDuration(Number(top.dwell_ms))
  return dwellLabel ? { host: String(top.host).replace(/^www\./i, ''), dwellLabel } : null
})

// Dynamic Editorial Archetype Verdict
const archetype = computed(() => {
  const deepScore = props.metabolism?.rings?.deep_signal?.score ?? null
  const calmScore = props.metabolism?.rings?.focus_calm?.score ?? null
  const hr = bestCircadianHour.value
  const periodZh = hr === null
    ? ''
    : (hr >= 19 || hr <= 2 ? '夜间' : (hr >= 5 && hr < 12 ? '晨间' : '日间'))
  const periodEn = hr === null
    ? ''
    : (hr >= 19 || hr <= 2 ? 'Evening' : (hr >= 5 && hr < 12 ? 'Morning' : 'Daytime'))

  if (props.activeCategory !== 'global') {
    const pct = activeTopicObj.value?.countPct ?? 0
    const dwellPct = activeTopicObj.value?.dwellPct
    if (props.lang === 'zh') {
      return {
        tone: 'cyan',
        badge: `${props.activeTopicLabel} · 专题食谱`,
        headline: `本窗口收录 ${scopedCount.value} 篇「${props.activeTopicLabel}」内容（占篇幅 ${pct}%${dwellPct != null ? `、阅读时长 ${dwellPct}%` : ''}），与其他领域形成 ${props.crossBridgeCount} 处跨界呼应。`,
      }
    }
    return {
      tone: 'cyan',
      badge: `${props.activeTopicLabel} Focus`,
      headline: `${scopedCount.value} ${props.activeTopicLabel} pages (${pct}% of archive${dwellPct != null ? `, ${dwellPct}% of reading time` : ''}) with ${props.crossBridgeCount} cross-topic bridges.`,
    }
  }

  if (calmScore !== null && calmScore < 55) {
    return props.lang === 'zh'
      ? {
        tone: 'amber',
        badge: `${periodZh}快刷偏多`,
        headline: `近 ${effectiveWindowDays.value} 天短促秒关连刷占比较高，可切至「深读」或「清淡」模式放慢节奏。`,
      }
      : {
        tone: 'amber',
        badge: `${periodEn || 'Active'} Rapid Skimming`,
        headline: `Frequent <15s rapid skims over the past ${effectiveWindowDays.value} days; switch to Deep or Calm mode to slow down.`,
      }
  }

  if (deepScore !== null && deepScore >= 70) {
    const topStr = topTopicTie.value
      ? (topTopicTie.value.isAllBalanced ? '各主题均衡，' : `${topTopicTie.value.count} 个主题并列，`)
      : (topTopic.value ? `偏爱${topTopic.value.label}，` : '')
    const echoStr = props.echoMeta?.cleanLabel ? `${props.echoMeta.cleanLabel}。` : '跨领域口味均衡。'
    return props.lang === 'zh'
      ? {
        tone: 'emerald',
        badge: `${periodZh}细嚼慢咽`,
        headline: `近 ${effectiveWindowDays.value} 天长篇细读占 ${Math.round(deepScore)}%，${topStr}${echoStr}`,
      }
      : {
        tone: 'emerald',
        badge: `${periodEn || 'Sustained'} deep reading`,
        headline: `${Math.round(deepScore)}% deep reads over ${effectiveWindowDays.value} days${topTopicTie.value ? (topTopicTie.value.isAllBalanced ? ', balanced across topics' : `, ${topTopicTie.value.count} tied`) : (topTopic.value ? `, leaning ${topTopic.value.label}` : '')}.`,
      }
  }

  return props.lang === 'zh'
    ? {
      tone: 'cyan',
      badge: `近 ${effectiveWindowDays.value} 天阅读简报`,
      headline: `共纳入 ${processedCount.value} 篇归档页面${topTopicTie.value ? (topTopicTie.value.isAllBalanced ? `，各主题均衡（各 ${topTopicTie.value.pct}%）` : `，${topTopicTie.value.count} 个主题并列居首（各 ${topTopicTie.value.pct}%）`) : (topTopic.value ? `，「${topTopic.value.label}」占比最高（${topTopic.value.countPct}%）` : '')}。`,
    }
    : {
      tone: 'cyan',
      badge: `${effectiveWindowDays.value}-Day Reading Brief`,
      headline: `${processedCount.value} archived pages analyzed${topTopicTie.value ? (topTopicTie.value.isAllBalanced ? `, balanced across all topics (${topTopicTie.value.pct}% each)` : `, ${topTopicTie.value.count} topics tied at ${topTopicTie.value.pct}%`) : (topTopic.value ? `, led by ${topTopic.value.label} (${topTopic.value.countPct}%)` : '')}.`,
    }
})

function buildMarkdownSummary() {
  const lines = []
  const scopeNote = digestionStats.value.scopeText ? `（${digestionStats.value.scopeText}）` : ''
  const scopeNoteEn = digestionStats.value.scopeText ? ` (${digestionStats.value.scopeText})` : ''
  if (props.lang === 'zh') {
    lines.push(`### ${archetype.value.badge}`)
    lines.push(`> ${archetype.value.headline}`)
    lines.push(`- 有效归档：${scopedCount.value} 篇${digestionStats.value.totalDwellText && !digestionStats.value.scopeText ? `（累计可见阅读 ${digestionStats.value.totalDwellText}）` : ''}`)
    if (digestionStats.value.hasDwell) {
      lines.push(`- 阅读消化${scopeNote}：深读沉淀 ${digestionStats.value.deepCount} 篇 · 待续读 ${digestionStats.value.continueCount} 篇${digestionStats.value.totalDwellText && digestionStats.value.scopeText ? ` · 累计 ${digestionStats.value.totalDwellText}` : ''}`)
    }
    if (props.crossBridgeCount > 0) {
      lines.push(`- 跨界连接：${props.crossBridgeCount} 座跨主题共鸣桥（${topBridgePairText.value.replace('（点击透视）', '')}）`)
    }
    if (domainNutrition.value.deepDomains.length) {
      lines.push(`- 深读站点：${domainNutrition.value.deepDomains.map(d => `${d.host} (${d.dwellLabel})`).join(' · ')}`)
    }
    const feedMs = Number(props.metabolism?.feed_snacking?.total_dwell_ms || 0)
    if (feedMs > 0) {
      lines.push(`- 瀑布流零嘴：${formatDwellDuration(feedMs)}（仅计停留节律，未抓取入正文库）`)
    }
  } else {
    lines.push(`### ${archetype.value.badge}`)
    lines.push(`> ${archetype.value.headline}`)
    lines.push(`- Pages: ${scopedCount.value}${digestionStats.value.totalDwellText && !digestionStats.value.scopeText ? ` (${digestionStats.value.totalDwellText})` : ''}`)
    if (digestionStats.value.hasDwell) {
      lines.push(`- Digestion${scopeNoteEn}: ${digestionStats.value.deepCount} deep · ${digestionStats.value.continueCount} unfinished${digestionStats.value.totalDwellText && digestionStats.value.scopeText ? ` (${digestionStats.value.totalDwellText})` : ''}`)
    }
    lines.push(`- Cross-topic bridges: ${props.crossBridgeCount}`)
    const feedMs = Number(props.metabolism?.feed_snacking?.total_dwell_ms || 0)
    if (feedMs > 0) {
      lines.push(`- Portal feed snacking: ${formatDwellDuration(feedMs)} (dwell rhythm only)`)
    }
  }
  return lines.join('\n')
}

async function copyMarkdownBrief() {
  if (unmounted) return
  receiptError.value = ''
  const seq = ++copySeq
  const md = buildMarkdownSummary()
  const copied = await copyTextToClipboard(md)
  if (unmounted || seq !== copySeq) return
  if (!copied) {
    justCopied.value = false
    receiptError.value = props.t.copyFailedMsg
    return
  }
  justCopied.value = true
  clearTimeout(copyTimer)
  copyTimer = setTimeout(() => {
    if (!unmounted && seq === copySeq) justCopied.value = false
  }, 1800)
}

function drawRoundedRect(ctx, x, y, w, h, r) {
  if (typeof ctx.roundRect === 'function') {
    ctx.roundRect(x, y, w, h, r)
    return
  }
  const radius = Math.min(r, w / 2, h / 2)
  ctx.moveTo(x + radius, y)
  ctx.arcTo(x + w, y, x + w, y + h, radius)
  ctx.arcTo(x + w, y + h, x, y + h, radius)
  ctx.arcTo(x, y + h, x, y, radius)
  ctx.arcTo(x, y, x + w, y, radius)
  ctx.closePath()
}

const LIGHT_SHARE_COLORS = {
  '#10b981': '#0e7a56',
  '#38bdf8': '#1d5fa7',
  '#f59e0b': '#8a5308',
  '#a78bfa': '#6645b0',
  '#818cf8': '#4b46b5',
}
function resolveShareTopicColor(rawColor, light) {
  const key = String(rawColor || '').toLowerCase()
  if (light) return LIGHT_SHARE_COLORS[key] || '#4b46b5'
  return rawColor || '#818cf8'
}

function fitCanvasText(ctx, text, maxWidth) {
  const str = String(text ?? '')
  if (!str || ctx.measureText(str).width <= maxWidth) return str
  const chars = Array.from(str)
  while (chars.length > 0 && ctx.measureText(`${chars.join('')}…`).width > maxWidth) {
    chars.pop()
  }
  return chars.length ? `${chars.join('')}…` : '…'
}

// Local-only 2x Retina Studio Share Card PNG generator (zero private article URLs, zero external calls)
function exportShareCardPng() {
  receiptError.value = ''
  try {
    const scale = 2
    const w = 680
    const h = 340
    const canvas = document.createElement('canvas')
    canvas.width = w * scale
    canvas.height = h * scale
    const ctx = canvas.getContext('2d')
    if (!ctx) {
      receiptError.value = props.t.exportPngFailedMsg
      return
    }
    ctx.scale(scale, scale)

    const light = props.isLightMode
    const bgGrad = ctx.createLinearGradient(0, 0, w, h)
    if (light) {
      bgGrad.addColorStop(0, '#f8fafc')
      bgGrad.addColorStop(1, '#eef2ff')
    } else {
      bgGrad.addColorStop(0, '#090e1a')
      bgGrad.addColorStop(1, '#111a2e')
    }
    ctx.fillStyle = bgGrad
    ctx.beginPath()
    drawRoundedRect(ctx, 0, 0, w, h, 22)
    ctx.fill()

    // Subtle aurora accent orb
    const orb = ctx.createRadialGradient(w - 90, 60, 8, w - 90, 60, 180)
    orb.addColorStop(0, `${props.themeColor}30`)
    orb.addColorStop(1, 'transparent')
    ctx.fillStyle = orb
    ctx.fillRect(0, 0, w, h)

    // Border frame
    ctx.strokeStyle = light ? 'rgba(15,23,42,0.10)' : 'rgba(148,163,184,0.18)'
    ctx.lineWidth = 1.5
    ctx.beginPath()
    drawRoundedRect(ctx, 1, 1, w - 2, h - 2, 21)
    ctx.stroke()

    const fontStack = "-apple-system, BlinkMacSystemFont, 'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', 'Source Han Sans SC', 'WenQuanYi Micro Hei', 'Microsoft YaHei', 'Segoe UI', sans-serif"
    ctx.fillStyle = light ? '#1e5f8c' : props.themeColor
    ctx.font = `600 12px ${fontStack}`
    ctx.fillText(fitCanvasText(ctx, 'INFORMATION DIET MANAGER · LOCAL-FIRST BRIEF', w - 68), 34, 42)

    ctx.fillStyle = light ? '#0f172a' : '#f8fafc'
    ctx.font = `700 24px ${fontStack}`
    ctx.fillText(fitCanvasText(ctx, archetype.value.badge, w - 68), 34, 80)

    ctx.fillStyle = light ? '#475569' : '#94a3b8'
    ctx.font = `400 13.5px ${fontStack}`
    const maxHeadlineW = w - 68
    const headlineLines = []
    let remainingChars = Array.from(String(archetype.value.headline || ''))
    while (remainingChars.length > 0 && headlineLines.length < 2) {
      const remaining = remainingChars.join('')
      if (ctx.measureText(remaining).width <= maxHeadlineW) {
        headlineLines.push(remaining)
        remainingChars = []
        break
      }
      let cut = remainingChars.length
      while (cut > 1 && ctx.measureText(remainingChars.slice(0, cut).join('')).width > maxHeadlineW) cut--
      const spaceIdx = remainingChars.slice(0, cut).lastIndexOf(' ')
      if (spaceIdx > Math.floor(cut * 0.5)) cut = spaceIdx
      if (headlineLines.length === 1) {
        let ellChars = remainingChars.slice(0, cut)
        while (ellChars.length > 0 && ellChars[ellChars.length - 1].trim() === '') ellChars.pop()
        while (ellChars.length > 1 && ctx.measureText(`${ellChars.join('')}…`).width > maxHeadlineW) {
          ellChars.pop()
          while (ellChars.length > 0 && ellChars[ellChars.length - 1].trim() === '') ellChars.pop()
        }
        headlineLines.push(`${ellChars.join('')}…`)
        remainingChars = []
      } else {
        const lineChars = remainingChars.slice(0, cut)
        while (lineChars.length > 0 && lineChars[lineChars.length - 1].trim() === '') lineChars.pop()
        headlineLines.push(lineChars.join(''))
        remainingChars = remainingChars.slice(cut)
        while (remainingChars.length > 0 && remainingChars[0].trim() === '') remainingChars.shift()
      }
    }
    headlineLines.forEach((ln, idx) => ctx.fillText(fitCanvasText(ctx, ln, maxHeadlineW), 34, 112 + idx * 22))

    // Perforated divider
    ctx.save()
    ctx.setLineDash([4, 5])
    ctx.strokeStyle = light ? 'rgba(15,23,42,0.12)' : 'rgba(148,163,184,0.18)'
    ctx.beginPath()
    ctx.moveTo(34, 162)
    ctx.lineTo(w - 34, 162)
    ctx.stroke()
    ctx.restore()

    // 4 Stat Columns (Aggregate-only, privacy-safe)
    const deepSubBase = !digestionStats.value.hasDwell
      ? (props.lang === 'zh' ? '待采集停留时长' : 'Awaiting dwell data')
      : digestionStats.value.continueCount > 0
        ? (props.lang === 'zh' ? `${digestionStats.value.continueCount} 篇待续读` : `${digestionStats.value.continueCount} to resume`)
        : digestionStats.value.deepCount > 0
          ? (props.lang === 'zh' ? '高完读吸收' : 'High completion')
          : (props.lang === 'zh' ? '无待续读记录' : 'No items to resume')
    const deepSubWithScope = digestionStats.value.scopeText
      ? `${digestionStats.value.scopeText}${digestionStats.value.hasDwell ? ` · ${deepSubBase}` : ''}`
      : deepSubBase
    const cols = [
      {
        k: props.lang === 'zh' ? '纳入归档' : 'Archived',
        v: `${scopedCount.value}`,
        s: (!digestionStats.value.scopeText && digestionStats.value.totalDwellText)
          || (props.lang === 'zh' ? `近 ${effectiveWindowDays.value} 天` : `${effectiveWindowDays.value}d`),
        c: light ? '#0e7a56' : '#10b981',
      },
      {
        k: props.lang === 'zh' ? '深读沉淀' : 'Deep Reads',
        v: digestionStats.value.hasDwell ? `${digestionStats.value.deepCount}` : '—',
        s: deepSubWithScope,
        c: light ? '#1d5fa7' : '#38bdf8',
      },
      {
        k: props.lang === 'zh' ? '占比最高主题' : 'Top Share',
        v: topTopicTie.value
          ? (topTopicTie.value.isAllBalanced
            ? (props.lang === 'zh' ? '各主题均衡' : 'Balanced')
            : (props.lang === 'zh' ? `${topTopicTie.value.count} 项并列` : `${topTopicTie.value.count} tied`))
          : (topTopic.value ? topTopic.value.label : '—'),
        s: topTopicTie.value ? `${topTopicTie.value.pct}%` : (topTopic.value ? `${topTopic.value.countPct}%` : ''),
        c: topTopicTie.value
          ? (light ? '#4b46b5' : '#38bdf8')
          : resolveShareTopicColor(topTopic.value?.color, light),
      },
      {
        k: props.lang === 'zh' ? '跨界共鸣桥' : 'Bridges',
        v: `${props.crossBridgeCount}`,
        s: peakHourTag.value || '256D Vector',
        c: light ? '#6645b0' : '#a78bfa',
      },
    ]

    const colW = (w - 68) / 4
    const maxColW = colW - 14
    cols.forEach((col, i) => {
      const x = 34 + i * colW
      ctx.fillStyle = light ? '#475569' : '#94a3b8'
      ctx.font = `500 12px ${fontStack}`
      ctx.fillText(fitCanvasText(ctx, col.k, maxColW), x, 198)

      ctx.fillStyle = col.c
      ctx.font = `700 28px ${fontStack}`
      ctx.fillText(fitCanvasText(ctx, col.v, maxColW), x, 236)

      ctx.fillStyle = light ? '#334155' : '#cbd5e1'
      ctx.font = `500 12px ${fontStack}`
      ctx.fillText(fitCanvasText(ctx, col.s, maxColW), x, 260)
    })

    ctx.fillStyle = light ? '#525c6b' : '#94a3b8'
    ctx.font = `500 12px ${fontStack}`
    ctx.fillText(
      fitCanvasText(
        ctx,
        props.lang === 'zh'
          ? '100% 本地统计生成 · 不含私人网址与正文 · 实验性指标仅供个人阅读回顾'
          : 'Generated 100% locally · Zero URLs exposed · Experimental personal metrics',
        w - 68
      ),
      34,
      312
    )

    const link = document.createElement('a')
    link.download = `information-diet-brief-${localIsoDate()}.png`
    link.href = canvas.toDataURL('image/png')
    link.style.display = 'none'
    document.body.appendChild(link)
    try {
      link.click()
    } finally {
      link.remove()
    }

    justExportedPng.value = true
    clearTimeout(pngTimer)
    pngTimer = setTimeout(() => { justExportedPng.value = false }, 1800)
  } catch {
    receiptError.value = props.t.exportPngFailedMsg
  }
}
</script>

<style scoped>
.diet-receipt {
  padding: 20px 24px 22px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  background: var(--surface-card, #121316);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-xl);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.065), var(--glass-card-shadow);
  position: relative;
}
:global(.spatial-shell.light-mode .diet-receipt) {
  background: var(--surface-card, #ffffff);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.92), var(--glass-card-shadow);
}

.receipt-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px 16px;
  flex-wrap: wrap;
}

.archetype-cluster {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
  flex: 1 1 320px;
}

.archetype-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0;
  border: none;
  background: transparent;
  font-size: var(--type-secondary);
  font-weight: 600;
  letter-spacing: -0.005em;
  white-space: nowrap;
  color: var(--text-secondary);
}
.archetype-dot {
  width: 6.5px;
  height: 6.5px;
  border-radius: 50%;
  background: currentColor;
}
.archetype-badge.tone-emerald {
  color: #6bc4a0;
}
:global(.spatial-shell.light-mode .diet-receipt .archetype-badge.tone-emerald) {
  color: #177352;
}
.archetype-badge.tone-cyan {
  color: var(--text-secondary);
}
.archetype-badge.tone-amber {
  color: #d4a66a;
}
:global(.spatial-shell.light-mode .diet-receipt .archetype-badge.tone-amber) {
  color: #8f6324;
}
.archetype-badge::after {
  content: '·';
  margin-left: 4px;
  color: var(--text-tertiary);
  opacity: 0.55;
}

.archetype-headline {
  margin: 0;
  font-size: var(--type-body);
  font-weight: 480;
  color: var(--text-primary);
  line-height: 1.5;
}

.receipt-reset-pill {
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 500;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--hairline);
  background: var(--glass-bg-subtle);
  color: var(--text-secondary);
  cursor: pointer;
}
.receipt-reset-pill:hover {
  color: var(--text-primary);
  background: var(--glass-bg-hover);
}

.receipt-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  flex-shrink: 0;
}

.receipt-tool-btn {
  font: inherit;
  font-size: var(--type-secondary);
  font-weight: 500;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 11px;
  border-radius: 999px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  white-space: nowrap;
  transition: color 0.16s ease, background-color 0.16s ease, transform 0.18s var(--spring-snappy);
}
.receipt-tool-btn:active {
  transform: scale(0.985);
}
.receipt-tool-btn:hover {
  background: var(--glass-bg-subtle);
  color: var(--text-primary);
}
.receipt-tool-btn.done {
  color: #6bc4a0;
}
:global(.spatial-shell.light-mode .diet-receipt .receipt-tool-btn.done),
:global(.spatial-shell.light-mode .diet-receipt .receipt-tool-btn.done:hover) {
  color: #177352;
}

.receipt-alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 12px;
  border-radius: var(--radius-md);
  border: 1px solid color-mix(in srgb, var(--ink-rose) 38%, transparent);
  background: color-mix(in srgb, var(--ink-rose) 10%, transparent);
  color: var(--ink-rose);
  font-size: var(--type-secondary);
  line-height: 1.45;
}
.receipt-alert-dismiss {
  border: 1px solid color-mix(in srgb, var(--ink-rose) 42%, transparent);
  border-radius: 999px;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 560;
  padding: 2px 9px;
  cursor: pointer;
  flex-shrink: 0;
}
.receipt-alert-dismiss:hover {
  background: color-mix(in srgb, var(--ink-rose) 14%, transparent);
}

.receipt-stubs-grid {
  padding-top: 10px;
  border-top: 1px solid var(--hairline);
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
  gap: 0;
}

.receipt-stub {
  font: inherit;
  text-align: left;
  padding: 10px 18px 8px;
  border: none;
  border-radius: 8px;
  background: transparent;
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  color: var(--text-primary);
}
.receipt-stub + .receipt-stub {
  border-left: 1px solid rgba(255, 255, 255, 0.06);
  border-radius: 0;
}
:global(.spatial-shell.light-mode .diet-receipt .receipt-stub + .receipt-stub) {
  border-left-color: rgba(15, 23, 42, 0.065);
}
.receipt-stub:first-child {
  padding-left: 2px;
}
.receipt-stub:last-child {
  padding-right: 2px;
}
.interactive-stub {
  cursor: pointer;
  transition: background-color 0.16s ease;
}
.interactive-stub:hover {
  background: rgba(255, 255, 255, 0.032);
}
:global(.spatial-shell.light-mode .diet-receipt .interactive-stub:hover) {
  background: rgba(15, 23, 42, 0.028);
}
.receipt-stub:disabled {
  color: var(--text-secondary);
  opacity: 1;
  cursor: default;
}

.stub-kicker {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  font-size: var(--type-caption);
  font-weight: 560;
  color: var(--text-tertiary);
}
.stub-arrow {
  font-size: var(--type-caption);
  color: var(--text-tertiary);
  opacity: 0.72;
  transition: transform 0.16s ease, color 0.16s ease, opacity 0.16s ease;
}
.interactive-stub:hover .stub-arrow {
  color: var(--text-primary);
  opacity: 1;
  transform: translate(1px, -1px);
}

.stub-primary-row {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  font-variant-numeric: tabular-nums;
}
.stub-metric {
  font-size: var(--type-metric);
  font-weight: 600;
  letter-spacing: -0.025em;
  line-height: 1.2;
  color: var(--text-primary);
}
.stub-metric.is-muted-zero {
  color: var(--text-tertiary);
  font-weight: 500;
}
.stub-unit {
  font-size: var(--type-secondary);
  color: var(--text-tertiary);
}
.stub-unit.is-muted-zero {
  color: var(--text-tertiary);
  opacity: 1;
}
.stub-inline-meta {
  margin-left: auto;
  font-size: var(--type-secondary);
  font-weight: 500;
  color: var(--text-secondary);
}

.stub-caption {
  font-size: var(--type-caption);
  font-weight: 480;
  color: var(--text-tertiary);
  line-height: 1.42;
}
.truncate-1 {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.domain-bars {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 2px;
  font-size: var(--type-secondary);
  font-variant-numeric: tabular-nums;
}
.dom-row {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.dom-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}
.emerald-bg { background: #3fa882; }
.amber-bg { background: #d4a66a; }
.sky-bg { background: #5b9bd5; }
.dom-name {
  color: var(--text-secondary);
  flex: 1;
}
.dom-val {
  font-weight: 600;
  color: var(--text-primary);
}
.dom-skim {
  font-size: var(--type-caption);
  font-weight: 500;
  color: var(--text-tertiary);
}

.onboarding-strip .archetype-badge::after {
  display: none;
}
.onboarding-body {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}
.onboarding-main {
  flex: 1;
  min-width: 240px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.onboarding-head {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.seed-capsules {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.seed-cap {
  width: 16px;
  height: 4px;
  border-radius: 999px;
  background: var(--hairline-strong);
  transition: background 0.25s ease;
}
.seed-cap.filled {
  background: var(--primary-color);
}
.onboarding-copy {
  margin: 0;
  font-size: var(--type-control);
  line-height: 1.55;
  color: var(--text-secondary);
}
.onboarding-actions {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  flex-shrink: 0;
}
.primary-cta-pill {
  background: color-mix(in srgb, var(--primary-color) 16%, transparent);
  color: var(--text-primary);
  font-weight: 560;
}
.primary-cta-pill:hover:not(:disabled) {
  background: color-mix(in srgb, var(--primary-color) 24%, transparent);
}

@media (forced-colors: active) {
  .diet-receipt {
    background: Canvas !important;
    color: CanvasText !important;
    border-color: ButtonBorder !important;
  }
  .seed-cap {
    background: Canvas;
    border: 1px solid ButtonBorder;
  }
  .seed-cap.filled {
    forced-color-adjust: none;
    background: Highlight;
    border-color: Highlight;
  }
}

@media (max-width: 1080px) {
  .receipt-stubs-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .receipt-stub:nth-child(odd) {
    border-left: none;
    padding-left: 2px;
  }
  .receipt-stub:nth-child(n + 3) {
    border-top: 1px solid rgba(255, 255, 255, 0.05);
    padding-top: 12px;
    margin-top: 6px;
  }
  :global(.spatial-shell.light-mode .diet-receipt .receipt-stub:nth-child(n + 3)) {
    border-top-color: rgba(15, 23, 42, 0.055);
  }
}
@media (max-width: 600px) {
  .diet-receipt {
    padding: 16px 18px 18px;
  }
  .receipt-header {
    flex-direction: column;
    align-items: stretch;
    gap: 10px;
  }
  .archetype-cluster {
    flex-direction: column;
    align-items: flex-start;
    gap: 4px;
  }
  .archetype-badge::after {
    display: none;
  }
  .receipt-stubs-grid {
    grid-template-columns: 1fr;
  }
  .receipt-stub + .receipt-stub {
    border-left: none;
    border-top: 1px solid rgba(255, 255, 255, 0.05);
  }
  :global(.spatial-shell.light-mode .diet-receipt .receipt-stub + .receipt-stub) {
    border-top-color: rgba(15, 23, 42, 0.055);
  }
  .receipt-stub {
    padding: 12px 2px;
  }
}
</style>
