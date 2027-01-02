<template>
  <div class="metabolism-observatory" data-testid="metabolism-studio">
    <!-- Main Observatory Split: Sculpted Chronograph Dial (Focal Point) + Circadian Equalizer -->
    <div class="observatory-split">
      <div class="chronograph-cluster">
        <div class="dial-stage">
          <svg viewBox="0 0 212 212" class="chronograph-svg" role="img" :aria-label="t.ringsTitle">
            <!-- Whisper-thin outer optical calibration tick ring (subtle observatory precision, zero glow) -->
            <circle
              cx="106"
              cy="106"
              r="98"
              fill="none"
              class="dial-tick-ring"
              stroke-width="1"
              stroke-dasharray="1 7"
            />
            <!-- Matte Concentric Metabolism Rings (zero glow, zero bezel clutter) -->
            <g transform="rotate(-90 106 106)">
              <template v-for="ring in ringSpecs" :key="ring.id">
                <circle
                  cx="106"
                  cy="106"
                  :r="ring.r"
                  fill="none"
                  class="ring-track"
                  :stroke-width="ring.width"
                />
                <circle
                  v-if="ring.score !== null && ring.score > 0"
                  cx="106"
                  cy="106"
                  :r="ring.r"
                  fill="none"
                  class="ring-progress"
                  :class="`ring-tone-${ring.id}`"
                  :stroke-width="ring.width"
                  stroke-linecap="round"
                  :stroke-dasharray="ring.circumference"
                  :stroke-dashoffset="ring.dashOffset"
                />
              </template>
            </g>
          </svg>

          <div
            class="dial-center-readout"
            :title="compositeIndexTooltip"
          >
            <strong class="dial-index-num">{{ compositeReadinessLabel }}</strong>
            <span class="dial-index-label">{{ lang === 'zh' ? '代谢指数' : 'Index' }}</span>
          </div>
        </div>

        <div class="rings-readouts">
          <div
            v-for="ring in ringSpecs"
            :key="ring.id"
            class="ring-readout-row"
            :data-testid="`ring-${ring.id}`"
            :title="ring.detailTitle"
          >
            <div class="readout-title-line">
              <span class="readout-pip" :class="`ring-tone-${ring.id}`"></span>
              <span class="readout-name">{{ ring.label }}</span>
              <span
                v-if="ring.deltaText"
                class="ring-delta-inline"
                :class="ring.delta > 0 ? 'delta-up' : 'delta-down'"
                :title="ring.deltaTitle"
                :data-testid="`ring-delta-${ring.id}`"
              >{{ ring.deltaText }}</span>
              <strong class="readout-score">{{ ring.score !== null ? `${ring.score}%` : '—' }}</strong>
            </div>
            <div class="ring-micro-bar" aria-hidden="true">
              <div
                class="ring-micro-fill"
                :class="`ring-tone-${ring.id}`"
                :style="{ width: `${ring.score ?? 0}%` }"
              ></div>
            </div>
            <span v-if="ring.score === null" class="readout-desc">{{ ring.emptyHint }}</span>
          </div>

          <!-- 4th Unique Dimension: Revisit (archive-derived companion axis, visually distinct from 3 dial rings) -->
          <div
            v-if="hasCompassContext"
            class="ring-readout-row ring-revisit-companion"
            data-testid="compass-axis-revisit"
            :title="t.compassAxisRevisitHint"
          >
            <div class="readout-title-line">
              <span class="readout-revisit-glyph" aria-hidden="true">↺</span>
              <span class="readout-name">{{ t.compassAxisRevisit }}</span>
              <strong class="readout-score" :class="{ 'is-unmeasured': !revisitAxis.measured }">
                {{ revisitAxis.measured ? `${revisitAxis.score}%` : '—' }}
              </strong>
            </div>
            <div class="ring-micro-bar" aria-hidden="true">
              <div
                v-if="revisitAxis.measured"
                class="ring-micro-fill ring-tone-revisit"
                :style="{ width: `${revisitAxis.score}%` }"
              ></div>
            </div>
            <span v-if="!revisitAxis.measured" class="readout-desc">{{ t.compassRevisitEmptyHint }}</span>
          </div>
        </div>
      </div>

      <!-- Right: Calm 24h Reading Rhythm (matte bars, hairline baseline, 2-dot legend, roving tabindex) -->
      <div class="circadian-equalizer" data-testid="circadian-spectrum">
        <div class="equalizer-head">
          <div class="equalizer-title-group">
            <h3 class="equalizer-title">{{ lang === 'zh' ? '24h 阅读节律' : '24h rhythm' }}</h3>
            <span v-if="hasCircadianHours" class="rhythm-legend" aria-hidden="true">
              <span class="rhythm-legend-item"><span class="rhythm-dot is-deep"></span>{{ t.rhythmLegendDeep }}</span>
              <span class="rhythm-legend-sep">·</span>
              <span class="rhythm-legend-item"><span class="rhythm-dot is-reg"></span>{{ t.rhythmLegendRegular }}</span>
            </span>
          </div>
          <div class="equalizer-readout-line">
            <template v-if="hoveredHour">
              <span class="rhythm-inline-readout is-scrubbing">{{ hoveredHour.tooltip }}</span>
            </template>
            <template v-else-if="activePeakSlot">
              <span class="rhythm-inline-readout">
                {{ activePeakSlot }}<template v-if="feedSnackingPill"> · <span data-testid="feed-snacking-pill">{{ feedSnackingPill }}</span></template>
              </span>
            </template>
            <template v-else>
              <span class="rhythm-inline-readout is-awaiting" data-testid="circadian-peak-awaiting">
                {{ t.peakAwaiting }}<template v-if="feedSnackingPill"> · <span data-testid="feed-snacking-pill">{{ feedSnackingPill }}</span></template>
              </span>
            </template>
          </div>
        </div>

        <div
          v-if="hasCircadianHours"
          ref="eqBarsRef"
          class="equalizer-bars"
          role="list"
          @mouseleave="hoveredHourIndex = null"
          @keydown="onEqualizerKeydown"
        >
          <div
            v-for="slot in normalizedHours"
            :key="slot.hour"
            role="listitem"
            :tabindex="slot.hour === focusedHourIndex ? 0 : -1"
            :data-eq-hour="slot.hour"
            class="eq-col"
            :class="{ 'is-hovered': hoveredHourIndex === slot.hour }"
            :aria-label="slot.tooltip"
            :title="slot.tooltip"
            @mouseenter="hoveredHourIndex = slot.hour"
            @focus="focusedHourIndex = slot.hour; hoveredHourIndex = slot.hour"
            @blur="hoveredHourIndex = null"
          >
            <div class="eq-track">
              <div
                class="eq-fill"
                :class="{ 'is-missing': slot.missing, 'is-idle': !slot.missing && !slot.active }"
                :style="{ height: `${slot.heightPct}%` }"
              >
                <div
                  v-if="slot.deepRatio > 0"
                  class="eq-jade-core"
                  :style="{ height: `${Math.round(slot.deepRatio * 100)}%` }"
                ></div>
              </div>
            </div>
            <span v-if="slot.hour % 6 === 0 || slot.hour === 23" class="eq-hour-label">
              {{ String(slot.hour).padStart(2, '0') }}
            </span>
            <span v-else class="eq-hour-spacer"></span>
          </div>
        </div>
        <div v-else class="equalizer-empty" data-testid="circadian-empty">
          {{ lang === 'zh' ? '等待扩展采集 24h 阅读节律数据' : 'Awaiting 24h reading rhythm telemetry' }}
        </div>
      </div>
    </div>

    <!-- Quiet 1-Line Qualitative Reading Balance Verdict (zero duplicate metrics) -->
    <ReadingBalanceCompass
      v-if="hasCompassContext"
      :metabolism="metabolism"
      :records-items="recordsItems"
      :t="t"
    />

    <!-- Calm Borderless Tonal Mode Strip + Inline Hint -->
    <div class="prescription-bar">
      <div class="mode-pills" role="radiogroup" :aria-label="t.dietModeLabel" data-testid="diet-mode-dock" @keydown="onDietModeKeydown">
        <button
          v-for="mode in dietModes"
          :key="mode.id"
          type="button"
          role="radio"
          class="mode-pill"
          :class="{ active: activeDietMode === mode.id }"
          :aria-checked="activeDietMode === mode.id"
          :tabindex="isTabStopMode(mode.id) ? 0 : -1"
          :title="`${lang === 'zh' ? mode.zh : mode.en} · ${lang === 'zh' ? mode.descZh : mode.descEn}`"
          :data-testid="`diet-mode-${mode.id}`"
          @click="$emit('select-diet-mode', mode.id)"
        >
          <span>{{ lang === 'zh' ? (mode.shortZh || mode.zh) : (mode.shortEn || mode.en) }}</span>
        </button>
      </div>

      <span class="mode-summary-copy">{{ currentModeDesc }}</span>
    </div>

    <!-- Serendipity Resonance Strip (single-item horizontal editorial layout, hairline column dividers) -->
    <div v-if="serendipity && serendipity.length" class="serendipity-strip" data-testid="serendipity-ribbon">
      <div class="serendipity-title-row">
        <span class="serendipity-heading">{{ t.serendipityTitle }}</span>
      </div>
      <div class="gems-row" :class="{ 'is-single': serendipity.length === 1 }">
        <article
          v-for="gem in serendipity"
          :key="gem.id"
          class="gem-item"
          :class="{ 'is-horizontal': serendipity.length === 1 }"
          data-testid="serendipity-gem"
        >
          <template v-if="serendipity.length === 1">
            <div class="gem-primary-col">
              <a
                v-if="safeUrl(gem.url)"
                :href="safeUrl(gem.url)"
                target="_blank"
                rel="noopener noreferrer"
                class="gem-link"
              >{{ gem.title || t.untitled }}</a>
              <button v-else type="button" class="gem-link gem-link-btn" @click="$emit('inspect-item', gem.id)">{{ gem.title || t.untitled }}</button>
              <span v-if="formatDwell(gem.dwell_ms) || hasFiniteScroll(gem)" class="gem-inline-stats">
                <template v-if="formatDwell(gem.dwell_ms)">{{ t.dwellBadge }} {{ formatDwell(gem.dwell_ms) }}</template>
                <template v-if="formatDwell(gem.dwell_ms) && hasFiniteScroll(gem)"> · </template>
                <template v-if="hasFiniteScroll(gem)">{{ t.scrollBadge }} {{ Math.round(gem.scroll_pct) }}%</template>
              </span>
            </div>
            <div class="gem-side-meta">
              <span v-if="gem.domain" class="gem-host">{{ gem.domain }}</span>
              <span v-if="gem.starred" class="gem-star-badge" :title="t.lensStarred" aria-label="Starred">★</span>
              <span v-if="hasSimilarity(gem)" class="gem-match">
                {{ t.starResonance }} {{ gem.similarity_pct }}%
              </span>
              <button type="button" class="gem-trace-action" @click="$emit('inspect-item', gem.id)">
                {{ t.locateInTrace }}
              </button>
            </div>
          </template>
          <template v-else>
            <div class="gem-meta-top">
              <span v-if="hasSimilarity(gem)" class="gem-match">
                {{ t.starResonance }} {{ gem.similarity_pct }}%
              </span>
              <span class="gem-host-cluster">
                <span v-if="gem.domain" class="gem-host">{{ gem.domain }}</span>
                <span v-if="gem.starred" class="gem-star-badge" :title="t.lensStarred" aria-label="Starred">★</span>
              </span>
            </div>
            <a
              v-if="safeUrl(gem.url)"
              :href="safeUrl(gem.url)"
              target="_blank"
              rel="noopener noreferrer"
              class="gem-link"
            >{{ gem.title || t.untitled }}</a>
            <button v-else type="button" class="gem-link gem-link-btn" @click="$emit('inspect-item', gem.id)">{{ gem.title || t.untitled }}</button>
            <div class="gem-meta-foot">
              <span v-if="formatDwell(gem.dwell_ms)">{{ t.dwellBadge }} {{ formatDwell(gem.dwell_ms) }}</span>
              <span v-if="hasFiniteScroll(gem)">{{ t.scrollBadge }} {{ Math.round(gem.scroll_pct) }}%</span>
              <button type="button" class="gem-trace-action" @click="$emit('inspect-item', gem.id)">
                {{ t.locateInTrace }}
              </button>
            </div>
          </template>
        </article>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, nextTick } from 'vue'
import { DIET_MODES } from '../i18n/messages.js'
import { formatDwellDuration } from '../dashboard-data.js'
import { safeExternalHttpUrl } from '../composables/useErrorFormatting.js'
import { computeReadingBalance } from '../composables/useReadingSignature.js'
import ReadingBalanceCompass from './ReadingBalanceCompass.vue'

const props = defineProps({
  metabolism: { type: Object, default: null },
  recordsItems: { type: Array, default: () => [] },
  activeDietMode: { type: String, default: 'balanced' },
  isSample: { type: Boolean, default: false },
  lang: { type: String, default: 'zh' },
  t: { type: Object, required: true },
})

const hasCompassContext = computed(() => (
  Boolean(props.metabolism) || (Array.isArray(props.recordsItems) && props.recordsItems.length > 0)
))

const readingBalance = computed(() => computeReadingBalance(props.metabolism, props.recordsItems))
const revisitAxis = computed(() => (
  readingBalance.value.axes.find(a => a.id === 'revisit') || { id: 'revisit', score: null, measured: false }
))

const emit = defineEmits(['select-diet-mode', 'inspect-item'])

const hoveredHourIndex = ref(null)
const focusedHourIndex = ref(0)
const eqBarsRef = ref(null)

function onEqualizerKeydown(event) {
  const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End']
  if (!keys.includes(event.key) || !normalizedHours.value.length) return
  event.preventDefault()
  const maxIdx = normalizedHours.value.length - 1
  let nextIdx = focusedHourIndex.value
  if (event.key === 'Home') nextIdx = 0
  else if (event.key === 'End') nextIdx = maxIdx
  else if (event.key === 'ArrowRight') nextIdx = (focusedHourIndex.value + 1) % (maxIdx + 1)
  else nextIdx = (focusedHourIndex.value - 1 + (maxIdx + 1)) % (maxIdx + 1)
  const nextSlot = normalizedHours.value[nextIdx]
  if (!nextSlot) return
  focusedHourIndex.value = nextSlot.hour
  hoveredHourIndex.value = nextSlot.hour
  nextTick(() => {
    eqBarsRef.value?.querySelector?.(`[data-eq-hour="${nextSlot.hour}"]`)?.focus()
  })
}

const dietModes = DIET_MODES
const safeUrl = url => safeExternalHttpUrl(url, { isSample: props.isSample })
const formatDwell = ms => formatDwellDuration(ms)
const hasSimilarity = gem => typeof gem?.similarity_pct === 'number' && Number.isFinite(gem.similarity_pct)
const hasFiniteScroll = gem => typeof gem?.scroll_pct === 'number' && Number.isFinite(gem.scroll_pct) && gem.scroll_pct >= 0

function isTabStopMode(modeId) {
  const hasMatch = dietModes.some(m => m.id === props.activeDietMode)
  return hasMatch ? props.activeDietMode === modeId : modeId === dietModes[0]?.id
}

function onDietModeKeydown(event) {
  const keys = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End']
  if (!keys.includes(event.key)) return
  event.preventDefault()
  const groupEl = event.currentTarget
  const currentIdx = Math.max(0, dietModes.findIndex(m => m.id === props.activeDietMode))
  let nextIdx = currentIdx
  if (event.key === 'Home') nextIdx = 0
  else if (event.key === 'End') nextIdx = dietModes.length - 1
  else if (event.key === 'ArrowRight' || event.key === 'ArrowDown') nextIdx = (currentIdx + 1) % dietModes.length
  else nextIdx = (currentIdx - 1 + dietModes.length) % dietModes.length
  const nextMode = dietModes[nextIdx]
  if (!nextMode) return
  emit('select-diet-mode', nextMode.id)
  nextTick(() => {
    groupEl?.querySelector?.(`[data-testid="diet-mode-${nextMode.id}"]`)?.focus()
  })
}

const activeModeObj = computed(() => dietModes.find(m => m.id === props.activeDietMode) || dietModes[0])
const currentModeDesc = computed(() => (props.lang === 'zh' ? activeModeObj.value.descZh : activeModeObj.value.descEn))

const ringSpecs = computed(() => {
  const rings = props.metabolism?.rings || {}
  const wDelta = props.metabolism?.window_delta
  const defs = [
    {
      id: 'deep',
      r: 87,
      width: 8.5,
      solidColor: '#5b9bd5',
      label: props.t.ringDeep,
      sub: props.t.ringDeepSub,
      emptyHint: props.t.ringNoVisits,
      raw: rings.deep_signal,
      delta: wDelta?.has_baseline ? wDelta.deep_pct_delta : null,
      defaultTarget: 35,
    },
    {
      id: 'calm',
      r: 72,
      width: 8.5,
      solidColor: '#3fa882',
      label: props.t.ringCalm,
      sub: props.t.ringCalmSub,
      emptyHint: props.t.ringNoVisits,
      raw: rings.focus_calm,
      delta: wDelta?.has_baseline ? wDelta.focus_calm_delta : null,
      defaultTarget: 65,
    },
    {
      id: 'entropy',
      r: 57,
      width: 8.5,
      solidColor: '#8e86c9',
      label: props.t.ringEntropy,
      sub: props.t.ringEntropySub,
      emptyHint: props.t.ringNoVectors,
      raw: rings.perspective_entropy,
      delta: null,
      defaultTarget: 50,
    },
  ]
  return defs.map(d => {
    const score = typeof d.raw?.score === 'number' && Number.isFinite(d.raw.score)
      ? Math.max(0, Math.min(100, Math.round(d.raw.score)))
      : null
    const circumference = +(2 * Math.PI * d.r).toFixed(2)
    const pct = score !== null && score > 0 ? Math.max(0.025, score / 100) : 0
    const validDelta = typeof d.delta === 'number' && Number.isFinite(d.delta) && Math.abs(d.delta) >= 0.5
      ? Math.round(d.delta * 10) / 10
      : null
    const signedStr = validDelta !== null ? `${validDelta > 0 ? '+' : ''}${validDelta}` : ''
    const target = d.raw?.target ?? d.defaultTarget
    const goalText = props.lang === 'zh' ? `目标 ${target}%` : `Goal ${target}%`
    return {
      ...d,
      score,
      delta: validDelta,
      deltaText: validDelta !== null ? `${signedStr}pp` : '',
      deltaTitle: validDelta !== null ? (props.t.deltaVsPrev || '{val}pp').replace('{val}', signedStr) : '',
      detailTitle: `${d.label} · ${d.sub} (${goalText})${validDelta !== null ? ` · ${(props.t.deltaVsPrev || '{val}pp').replace('{val}', signedStr)}` : ''}`,
      target,
      circumference,
      dashOffset: +(circumference * (1 - pct)).toFixed(2),
    }
  })
})

const compositeReadinessLabel = computed(() => {
  const valid = ringSpecs.value.filter(r => r.score !== null)
  if (!valid.length) return '—'
  return `${Math.round(valid.reduce((acc, r) => acc + r.score, 0) / valid.length)}`
})

const compositeIndexTooltip = computed(() => {
  const valid = ringSpecs.value.filter(r => r.score !== null)
  if (!valid.length) {
    return props.lang === 'zh'
      ? '实验性指标：暂无可用分环数据，不估算复合指数'
      : 'Experimental: no active ring scores available'
  }
  const breakdown = valid.map(r => `${r.label} ${r.score}%`).join(' + ')
  const avg = Math.round(valid.reduce((acc, r) => acc + r.score, 0) / valid.length)
  return props.lang === 'zh'
    ? `实验性未加权均值（非诊断）：(${breakdown}) ÷ ${valid.length} = ${avg}`
    : `Experimental unweighted average: (${breakdown}) / ${valid.length} = ${avg}`
})

const isMissingHourSlot = h => (
  h.item_count === null && h.dwell_ms === null && h.feed_dwell_ms === null
)

const hasCircadianHours = computed(() => {
  const raw = props.metabolism?.circadian_hours
  return Array.isArray(raw)
    && raw.length === 24
    && raw.every(h => h && typeof h === 'object' && Number.isInteger(h.hour) && h.hour >= 0 && h.hour <= 23)
    && new Set(raw.map(h => h.hour)).size === 24
    && raw.some(h => !isMissingHourSlot(h))
})

const normalizedHours = computed(() => {
  if (!hasCircadianHours.value) return []
  const raw = props.metabolism.circadian_hours
  const slots = raw.map(h => {
    if (isMissingHourSlot(h)) {
      return { hour: h.hour, missing: true, itemCount: null, articleMs: null, feedMs: null, deepMs: null, totalSlotMs: 0, weight: 0 }
    }
    const itemCount = typeof h.item_count === 'number' && Number.isFinite(h.item_count) && h.item_count > 0 ? h.item_count : 0
    const dwellMs = typeof h.dwell_ms === 'number' && Number.isFinite(h.dwell_ms) && h.dwell_ms > 0 ? h.dwell_ms : 0
    const feedMs = typeof h.feed_dwell_ms === 'number' && Number.isFinite(h.feed_dwell_ms) && h.feed_dwell_ms > 0 ? h.feed_dwell_ms : 0
    const deepMs = typeof h.deep_dwell_ms === 'number' && Number.isFinite(h.deep_dwell_ms) && h.deep_dwell_ms > 0 ? h.deep_dwell_ms : 0
    const articleMs = typeof h.article_dwell_ms === 'number' && Number.isFinite(h.article_dwell_ms) && h.article_dwell_ms >= 0
      ? h.article_dwell_ms
      : Math.max(0, dwellMs - feedMs)
    const totalSlotMs = articleMs + feedMs
    const weight = (totalSlotMs / 1000) + itemCount * 25
    return { hour: h.hour, missing: false, itemCount, articleMs, feedMs, deepMs, totalSlotMs, weight }
  })
  const maxWeight = Math.max(...slots.map(s => s.weight), 1)

  return slots.map(s => {
    const hrStr = `${String(s.hour).padStart(2, '0')}:00`
    if (s.missing) {
      return { hour: s.hour, missing: true, active: false, itemCount: 0, totalSlotMs: 0, weight: 0, heightPct: 10, deepRatio: 0, tooltip: `${hrStr}：—` }
    }
    const active = s.weight > 0
    const heightPct = active ? Math.max(16, Math.round((s.weight / maxWeight) * 100)) : 10
    const deepRatio = s.totalSlotMs > 0 ? Math.min(1, Math.max(0, s.deepMs / s.totalSlotMs)) : 0
    const dwellLabel = formatDwellDuration(s.articleMs)
    const feedLabel = formatDwellDuration(s.feedMs)
    const tooltip = props.lang === 'zh'
      ? `${hrStr}：归档 ${s.itemCount} 篇${dwellLabel ? `，阅读 ${dwellLabel}` : ''}${feedLabel ? `，刷流 ${feedLabel}` : ''}`
      : `${hrStr}: ${s.itemCount} pages${dwellLabel ? `, ${dwellLabel} read` : ''}${feedLabel ? `, ${feedLabel} feed` : ''}`
    return { hour: s.hour, missing: false, active, itemCount: s.itemCount, totalSlotMs: s.totalSlotMs, weight: s.weight, heightPct, deepRatio, tooltip }
  })
})

const hoveredHour = computed(() => (
  hoveredHourIndex.value === null
    ? null
    : (normalizedHours.value.find(s => s.hour === hoveredHourIndex.value) || null)
))

const feedSnackingPill = computed(() => {
  const ms = Number(props.metabolism?.feed_snacking?.total_dwell_ms || 0)
  const dur = formatDwellDuration(ms)
  if (!dur || !props.t.feedSnackingBadge) return ''
  return props.t.feedSnackingBadge.replace('{dur}', dur)
})

const activePeakSlot = computed(() => {
  const withDwell = normalizedHours.value.filter(s => !s.missing && s.totalSlotMs > 0)
  if (!withDwell.length) return ''
  const best = [...withDwell].sort((a, b) => (
    b.totalSlotMs - a.totalSlotMs || b.itemCount - a.itemCount || a.hour - b.hour
  ))[0]
  return props.t.peakAtHour.replace('{h}', String(best.hour).padStart(2, '0'))
})

const serendipity = computed(() => (
  Array.isArray(props.metabolism?.serendipity)
    ? props.metabolism.serendipity.filter(gem => gem && typeof gem === 'object' && !Array.isArray(gem) && gem.id !== null && gem.id !== undefined)
    : []
))
</script>

<style scoped>
.metabolism-observatory {
  --ring-deep: #5b9bd5;
  --ring-calm: #3fa882;
  --ring-entropy: #8e86c9;
  --ring-revisit: #c99b59;
  display: flex;
  flex-direction: column;
  gap: 20px;
  padding-top: 22px;
  border-top: 1px solid var(--hairline);
}
:global(.spatial-shell.light-mode .metabolism-observatory) {
  --ring-deep: #2f78be;
  --ring-calm: #1f8762;
  --ring-entropy: #6a5eb8;
  --ring-revisit: #925b10;
}

.observatory-split {
  display: grid;
  grid-template-columns: minmax(340px, 5.4fr) minmax(300px, 6.6fr);
  gap: 36px;
  align-items: center;
}

.chronograph-cluster {
  display: flex;
  align-items: center;
  gap: 28px;
}

.dial-stage {
  position: relative;
  width: 208px;
  height: 208px;
  flex-shrink: 0;
}

.chronograph-svg {
  width: 100%;
  height: 100%;
  display: block;
}

.dial-tick-ring {
  stroke: var(--text-primary);
  opacity: 0.14;
}

.ring-track {
  stroke: rgba(255, 255, 255, 0.06);
}
:global(.spatial-shell.light-mode .metabolism-observatory .ring-track) {
  stroke: rgba(15, 23, 42, 0.06);
}
.ring-progress {
  transition: stroke-dashoffset 0.8s var(--spring-out);
}
.ring-progress.ring-tone-deep { stroke: var(--ring-deep); }
.ring-progress.ring-tone-calm { stroke: var(--ring-calm); }
.ring-progress.ring-tone-entropy { stroke: var(--ring-entropy); }
.readout-pip.ring-tone-deep,
.ring-micro-fill.ring-tone-deep { background-color: var(--ring-deep); }
.readout-pip.ring-tone-calm,
.ring-micro-fill.ring-tone-calm { background-color: var(--ring-calm); }
.readout-pip.ring-tone-entropy,
.ring-micro-fill.ring-tone-entropy { background-color: var(--ring-entropy); }
.readout-pip.ring-tone-revisit,
.ring-micro-fill.ring-tone-revisit { background-color: var(--ring-revisit); }

.dial-center-readout {
  position: absolute;
  inset: 52px;
  border-radius: 50%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  cursor: help;
}
.dial-index-num {
  font-size: var(--type-hero-num);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.04em;
  line-height: 1;
  color: var(--text-primary);
}
.dial-index-label {
  margin-top: 6px;
  font-size: var(--type-caption);
  font-weight: 500;
  color: var(--text-tertiary);
}

.rings-readouts {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 11px;
  min-width: 0;
}
.ring-readout-row {
  display: flex;
  flex-direction: column;
  gap: 6px;
  cursor: help;
}
.ring-revisit-companion {
  margin-top: 2px;
  padding-top: 11px;
  border-top: 1px solid var(--hairline);
}
.readout-score.is-unmeasured {
  color: var(--text-tertiary);
  font-weight: 450;
}
.readout-title-line {
  display: flex;
  align-items: center;
  gap: 8px;
}
.readout-pip {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}
.readout-revisit-glyph {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  margin-left: -3px;
  font-size: var(--type-caption);
  font-weight: 600;
  line-height: 1;
  color: var(--ring-revisit);
  flex-shrink: 0;
}
.readout-name {
  font-size: var(--type-control);
  font-weight: 520;
  color: var(--text-secondary);
}
.readout-score {
  margin-left: auto;
  font-size: var(--type-card-head);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}
.ring-delta-inline {
  font-size: var(--type-caption);
  font-weight: 520;
  font-variant-numeric: tabular-nums;
}
.ring-delta-inline.delta-up {
  color: #6bc4a0;
}
:global(.spatial-shell.light-mode .metabolism-observatory .ring-delta-inline.delta-up) {
  color: #177352;
}
.ring-delta-inline.delta-down {
  color: #d4a66a;
}
:global(.spatial-shell.light-mode .metabolism-observatory .ring-delta-inline.delta-down) {
  color: #8f6324;
}
.ring-micro-bar {
  width: 100%;
  height: 4px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.07);
  overflow: hidden;
}
:global(.spatial-shell.light-mode .metabolism-observatory .ring-micro-bar) {
  background: rgba(15, 23, 42, 0.07);
}
.ring-micro-fill {
  height: 100%;
  border-radius: 999px;
  transition: width 0.75s var(--spring-out);
}
.readout-desc {
  font-size: var(--type-caption);
  color: var(--text-tertiary);
}

/* Calm Matte 24h Reading Rhythm */
.circadian-equalizer {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-left: 32px;
  border-left: 1px solid var(--hairline);
}
.equalizer-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px 14px;
  flex-wrap: wrap;
}
.equalizer-title-group {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.equalizer-title {
  margin: 0;
  font-size: 0.9375rem;
  font-weight: 600;
  color: var(--text-primary);
}
.rhythm-legend {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--type-caption);
  font-weight: 500;
  color: var(--text-tertiary);
}
.rhythm-legend-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.rhythm-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}
.rhythm-dot.is-deep {
  background: var(--ring-calm);
}
.rhythm-dot.is-reg {
  background: rgba(148, 163, 184, 0.52);
}
:global(.spatial-shell.light-mode .metabolism-observatory .rhythm-dot.is-reg) {
  background: rgba(15, 23, 42, 0.28);
}
.rhythm-legend-sep {
  opacity: 0.5;
}
.equalizer-readout-line {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
}
.rhythm-inline-readout {
  font-size: var(--type-secondary);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary);
  white-space: nowrap;
  transition: color 0.16s ease;
}
.rhythm-inline-readout.is-scrubbing {
  color: var(--text-primary);
}
.rhythm-inline-readout.is-awaiting {
  color: var(--text-tertiary);
  opacity: 1;
}

.equalizer-bars {
  display: grid;
  grid-template-columns: repeat(24, minmax(0, 1fr));
  gap: 4px;
  height: 118px;
  align-items: end;
}
.equalizer-empty {
  height: 118px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  border: 1px dashed var(--hairline);
  font-size: var(--type-secondary);
  color: var(--text-tertiary);
}
.eq-col {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 2px 1px 0;
  border-radius: 6px;
  cursor: pointer;
  transition: background-color 0.14s ease;
}
.eq-col.is-hovered {
  background: var(--glass-bg-hover);
}
.eq-col:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
  border-radius: 5px;
}
.eq-track {
  flex: 1;
  width: 100%;
  max-width: 7px;
  border: none;
  border-radius: 0;
  background: transparent;
  border-bottom: 1px solid var(--hairline);
  display: flex;
  align-items: flex-end;
  overflow: visible;
  padding-bottom: 1px;
}
.eq-fill {
  width: 100%;
  border-radius: 3px;
  background: rgba(148, 163, 184, 0.38);
  display: flex;
  align-items: flex-end;
  overflow: hidden;
  transition: height 0.5s var(--spring-out), background-color 0.16s ease;
}
:global(.spatial-shell.light-mode .metabolism-observatory .eq-fill) {
  background: rgba(15, 23, 42, 0.2);
}
.eq-fill.is-idle {
  background: rgba(148, 163, 184, 0.16);
}
:global(.spatial-shell.light-mode .metabolism-observatory .eq-fill.is-idle) {
  background: rgba(15, 23, 42, 0.1);
}
.eq-fill.is-missing {
  background: transparent;
  border: 1px dashed rgba(148, 163, 184, 0.38);
  box-sizing: border-box;
}
:global(.spatial-shell.light-mode .metabolism-observatory .eq-fill.is-missing) {
  background: transparent;
  border: 1px dashed rgba(15, 23, 42, 0.36);
}
.eq-col.is-hovered .eq-fill {
  background: rgba(203, 213, 225, 0.62);
}
:global(.spatial-shell.light-mode .metabolism-observatory .eq-col.is-hovered .eq-fill) {
  background: rgba(15, 23, 42, 0.38);
}
.eq-jade-core {
  width: 100%;
  border-radius: 3px;
  background: var(--ring-calm);
}
.eq-hour-label,
.eq-hour-spacer {
  height: 16px;
  font-size: var(--type-caption);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary);
}

/* Calm Borderless Tonal Mode Strip */
.prescription-bar {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 16px;
  flex-wrap: wrap;
  padding-top: 14px;
  border-top: 1px solid var(--hairline);
}
.mode-pills {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border-radius: 999px;
  border: 1px solid var(--hairline);
  background: rgba(255, 255, 255, 0.045);
  flex-wrap: wrap;
}
:global(.spatial-shell.light-mode .metabolism-observatory .mode-pills) {
  background: rgba(15, 23, 42, 0.045);
}
.mode-pill {
  display: inline-flex;
  align-items: center;
  padding: 5px 15px;
  border-radius: 999px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--type-control);
  font-weight: 500;
  cursor: pointer;
  transition: color 0.18s ease, background-color 0.18s ease;
}
.mode-pill:hover {
  color: var(--text-primary);
}
.mode-pill.active {
  background: rgba(255, 255, 255, 0.12);
  color: var(--text-primary);
  font-weight: 580;
}
:global(.spatial-shell.light-mode .metabolism-observatory .mode-pill.active) {
  background: #ffffff;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

.mode-summary-copy {
  font-size: var(--type-secondary);
  color: var(--text-tertiary);
}

/* Serendipity Strip */
.serendipity-strip {
  padding-top: 14px;
  border-top: 1px solid var(--hairline);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.serendipity-title-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}
.serendipity-heading {
  font-size: var(--type-control);
  font-weight: 600;
  color: var(--text-secondary);
}
.gems-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px 0;
}
.gem-item {
  padding: 8px 18px 8px 0;
  border: none;
  background: transparent;
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  transition: opacity 0.16s ease;
}
.gems-row:not(.is-single) .gem-item + .gem-item {
  border-left: 1px solid var(--hairline);
  padding-left: 18px;
}
.gems-row:not(.is-single) .gem-item:last-child {
  padding-right: 0;
}
.gem-item.is-horizontal {
  padding: 6px 0;
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  flex-wrap: wrap;
}
.gem-primary-col {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex: 1;
  min-width: 220px;
  flex-wrap: wrap;
}
.gem-inline-stats {
  font-size: var(--type-caption);
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary);
  white-space: nowrap;
}
.gem-side-meta {
  display: inline-flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}
.gem-meta-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.gem-host-cluster {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
}
.gem-star-badge {
  font-size: var(--type-caption);
  line-height: 1;
  color: #d4a66a;
  flex-shrink: 0;
}
:global(.spatial-shell.light-mode .metabolism-observatory .gem-star-badge) {
  color: #8f6324;
}
.gem-match {
  font-size: var(--type-caption);
  font-weight: 520;
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
  white-space: nowrap;
}
.gem-host {
  font-size: var(--type-caption);
  color: var(--text-tertiary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.gem-link {
  font-size: var(--type-body);
  font-weight: 520;
  color: var(--text-primary);
  line-height: 1.46;
  cursor: pointer;
}
.gem-link-btn {
  border: none;
  background: transparent;
  padding: 0;
  font: inherit;
  font-size: var(--type-body);
  font-weight: 520;
  text-align: left;
}
.gem-link:hover {
  color: var(--accent-ink);
}
.gem-meta-foot {
  margin-top: auto;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--type-caption);
  font-weight: 500;
  color: var(--text-tertiary);
}
.gem-trace-action {
  margin-left: auto;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--type-secondary);
  font-weight: 520;
  cursor: pointer;
  padding: 0;
  white-space: nowrap;
  transition: color 0.16s ease;
}
.gem-trace-action:hover {
  color: var(--text-primary);
}

@media (forced-colors: active) {
  .mode-pills {
    border: 1px solid ButtonBorder;
  }
  .mode-pill.active {
    forced-color-adjust: none;
    background: SelectedItem !important;
    color: SelectedItemText !important;
  }
  .ring-micro-fill {
    forced-color-adjust: none;
    background: Highlight !important;
  }
  .eq-fill.is-missing {
    forced-color-adjust: none;
    background: Canvas !important;
    border: 1px dashed GrayText !important;
  }
}

@media (max-width: 1080px) {
  .observatory-split {
    gap: 24px;
  }
  .circadian-equalizer {
    padding-left: 24px;
  }
}
@media (max-width: 840px) {
  .observatory-split {
    grid-template-columns: minmax(0, 1fr);
    gap: 24px;
  }
  .circadian-equalizer {
    padding-left: 0;
    border-left: none;
    padding-top: 20px;
    border-top: 1px solid var(--hairline);
  }
}
@media (max-width: 600px) {
  .chronograph-cluster {
    flex-direction: column;
    align-items: flex-start;
    gap: 20px;
  }
  .rings-readouts {
    width: 100%;
  }
  .rhythm-inline-readout {
    white-space: normal;
  }
  .equalizer-bars {
    gap: 2px;
  }
  .prescription-bar {
    flex-direction: column;
    align-items: stretch;
    gap: 10px;
  }
  .mode-pills {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    width: 100%;
    border-radius: 14px;
    gap: 4px;
    padding: 4px;
  }
  .mode-pill {
    justify-content: center;
    white-space: nowrap;
    padding: 6px 10px;
  }
  .gem-item {
    padding: 10px 0;
  }
  .gems-row:not(.is-single) .gem-item + .gem-item {
    border-left: none;
    border-top: 1px solid var(--hairline);
    padding-left: 0;
  }
  .gem-item.is-horizontal {
    flex-direction: column;
    align-items: flex-start;
    gap: 8px;
  }
  .gem-side-meta {
    width: 100%;
    justify-content: space-between;
  }
}
</style>
