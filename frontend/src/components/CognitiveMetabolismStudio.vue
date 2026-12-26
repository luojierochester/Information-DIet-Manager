<template>
  <div class="metabolism-observatory" data-testid="metabolism-studio">
    <!-- Main Observatory Split: Sculpted Chronograph Dial (Focal Point) + Circadian Equalizer -->
    <div class="observatory-split">
      <div class="chronograph-cluster">
        <div class="dial-stage">
          <div class="dial-halo" :style="{ '--halo-color': activeModeHue }"></div>
          <svg viewBox="0 0 212 212" class="chronograph-svg" role="img" :aria-label="t.ringsTitle">
            <defs>
              <linearGradient id="grad-deep" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#38bdf8" />
                <stop offset="100%" stop-color="#818cf8" />
              </linearGradient>
              <linearGradient id="grad-calm" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#10b981" />
                <stop offset="100%" stop-color="#34d399" />
              </linearGradient>
              <linearGradient id="grad-entropy" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="#a78bfa" />
                <stop offset="100%" stop-color="#c084fc" />
              </linearGradient>
              <filter id="dial-bloom" x="-25%" y="-25%" width="150%" height="150%">
                <feGaussianBlur stdDeviation="3" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>

            <!-- Precision 36-tick optical watch bezel -->
            <g class="bezel-ticks">
              <line
                v-for="tick in 36"
                :key="tick"
                x1="106"
                :y1="tick % 3 === 0 ? 6 : 8"
                x2="106"
                :y2="tick % 3 === 0 ? 12 : 11"
                :transform="`rotate(${tick * 10} 106 106)`"
                :class="{ major: tick % 3 === 0 }"
              />
            </g>

            <!-- Concentric Metabolism Rings -->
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
                  :stroke="`url(#grad-${ring.id})`"
                  :stroke-width="ring.width"
                  stroke-linecap="round"
                  :stroke-dasharray="ring.circumference"
                  :stroke-dashoffset="ring.dashOffset"
                  filter="url(#dial-bloom)"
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
            <span class="dial-index-exp">{{ lang === 'zh' ? '实验均值' : 'exp. avg' }}</span>
          </div>
        </div>

        <div class="rings-readouts">
          <div
            v-for="ring in ringSpecs"
            :key="ring.id"
            class="ring-readout-row"
            :data-testid="`ring-${ring.id}`"
          >
            <div class="readout-title-line">
              <span class="readout-pip" :style="{ backgroundColor: ring.solidColor }"></span>
              <span class="readout-name">{{ ring.label }}</span>
              <span
                v-if="ring.deltaText"
                class="ring-delta-chip"
                :class="ring.delta > 0 ? 'delta-up' : 'delta-down'"
                :title="ring.deltaTitle"
                :data-testid="`ring-delta-${ring.id}`"
              >{{ ring.deltaText }}</span>
              <strong class="readout-score">{{ ring.score !== null ? `${ring.score}%` : '—' }}</strong>
            </div>
            <span class="readout-desc">
              {{ ring.score !== null ? `${ring.sub}（${lang === 'zh' ? '目标' : 'Goal'} ${ring.target}%）` : ring.emptyHint }}
            </span>
          </div>
        </div>
      </div>

      <!-- Right: Open Architectural 24h Circadian Equalizer (no inner box-in-box!) -->
      <div class="circadian-equalizer" data-testid="circadian-spectrum">
        <div class="equalizer-head">
          <div>
            <h3 class="equalizer-title">{{ lang === 'zh' ? '24 小时阅读节律光谱' : '24-hour reading rhythm' }}</h3>
            <p class="equalizer-sub">
              {{ lang === 'zh' ? '柱体高度反映各时段活跃度，翠绿亮芯代表长文精读占比' : 'Height shows hourly activity; jade core indicates sustained deep reading' }}
            </p>
          </div>
          <div class="equalizer-badges">
            <span
              v-if="feedSnackingPill"
              class="feed-snack-tag"
              data-testid="feed-snacking-pill"
            >{{ feedSnackingPill }}</span>
            <span v-if="liveEqualizerReadout" class="peak-tag" :class="{ 'is-scrubbing': hoveredHour !== null }">
              {{ liveEqualizerReadout }}
            </span>
            <span v-else class="peak-tag is-awaiting" data-testid="circadian-peak-awaiting">
              {{ t.peakAwaiting }}
            </span>
          </div>
        </div>

        <div v-if="hasCircadianHours" class="equalizer-bars" role="list" @mouseleave="hoveredHour = null">
          <div
            v-for="slot in normalizedHours"
            :key="slot.hour"
            role="listitem"
            class="eq-col"
            :class="{ 'is-hovered': hoveredHour?.hour === slot.hour }"
            :title="slot.tooltip"
            @mouseenter="hoveredHour = slot"
          >
            <div class="eq-track">
              <div
                class="eq-fill"
                :style="{ height: `${slot.heightPct}%`, opacity: slot.missing ? 0.08 : (slot.active ? 0.95 : 0.22) }"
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
          {{ lang === 'zh' ? '等待扩展采集 24 小时阅读节律数据' : 'Awaiting 24-hour reading rhythm telemetry' }}
        </div>
      </div>
    </div>

    <!-- Hairline-Separated Mode Prescription Strip + Mindful Sanctuary Trigger -->
    <div class="prescription-bar">
      <div class="mode-pills" role="radiogroup" :aria-label="t.dietModeLabel" data-testid="diet-mode-dock">
        <button
          v-for="mode in dietModes"
          :key="mode.id"
          type="button"
          role="radio"
          class="mode-pill"
          :class="{ active: activeDietMode === mode.id }"
          :aria-checked="activeDietMode === mode.id"
          :data-testid="`diet-mode-${mode.id}`"
          @click="$emit('select-diet-mode', mode.id)"
        >
          <span class="mode-pip" :style="{ backgroundColor: mode.hue }"></span>
          <span>{{ lang === 'zh' ? mode.zh : mode.en }}</span>
        </button>
      </div>

      <div class="mode-bar-right">
        <span class="mode-summary-copy">{{ currentModeDesc }}</span>
      </div>
    </div>

    <!-- Serendipity Resonance Strip (clean architectural layout, only elevated when gems exist) -->
    <div v-if="serendipity && serendipity.length" class="serendipity-strip" data-testid="serendipity-ribbon">
      <div class="serendipity-title-row">
        <span class="serendipity-heading">{{ t.serendipityTitle }}</span>
        <span class="serendipity-note">{{ t.serendipitySub }}</span>
      </div>
      <div class="gems-row">
        <article
          v-for="gem in serendipity"
          :key="gem.id"
          class="gem-item"
          data-testid="serendipity-gem"
        >
          <div class="gem-meta-top">
            <span class="gem-match" :class="{ 'is-starred-gem': Boolean(gem.starred) }">
              {{ gem.starred ? '★ ' : '' }}{{ t.starResonance }} {{ gem.similarity_pct }}%
            </span>
            <span v-if="gem.domain" class="gem-host">{{ gem.domain }}</span>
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
            <span v-if="gem.scroll_pct != null">{{ t.scrollBadge }} {{ gem.scroll_pct }}%</span>
            <button type="button" class="gem-trace-action" @click="$emit('inspect-item', gem.id)">
              {{ t.locateInTrace }}
            </button>
          </div>
        </article>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { DIET_MODES } from '../i18n/messages.js'
import { safeHttpUrl, formatDwellDuration } from '../dashboard-data.js'

const props = defineProps({
  metabolism: { type: Object, default: null },
  activeDietMode: { type: String, default: 'balanced' },
  lang: { type: String, default: 'zh' },
  t: { type: Object, required: true },
})

defineEmits(['select-diet-mode', 'inspect-item'])

const hoveredHour = ref(null)

const dietModes = DIET_MODES
const safeUrl = url => safeHttpUrl(url)
const formatDwell = ms => formatDwellDuration(ms)

const activeModeObj = computed(() => dietModes.find(m => m.id === props.activeDietMode) || dietModes[0])
const activeModeHue = computed(() => activeModeObj.value.hue)
const currentModeDesc = computed(() => (props.lang === 'zh' ? activeModeObj.value.descZh : activeModeObj.value.descEn))

const ringSpecs = computed(() => {
  const rings = props.metabolism?.rings || {}
  const wDelta = props.metabolism?.window_delta
  const defs = [
    {
      id: 'deep',
      r: 84,
      width: 10,
      solidColor: '#38bdf8',
      label: props.t.ringDeep,
      sub: props.t.ringDeepSub,
      emptyHint: props.t.ringNoVisits,
      raw: rings.deep_signal,
      delta: wDelta?.has_baseline ? wDelta.deep_pct_delta : null,
      defaultTarget: 35,
    },
    {
      id: 'calm',
      r: 67,
      width: 10,
      solidColor: '#10b981',
      label: props.t.ringCalm,
      sub: props.t.ringCalmSub,
      emptyHint: props.t.ringNoVisits,
      raw: rings.focus_calm,
      delta: wDelta?.has_baseline ? wDelta.focus_calm_delta : null,
      defaultTarget: 65,
    },
    {
      id: 'entropy',
      r: 50,
      width: 10,
      solidColor: '#a78bfa',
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
    return {
      ...d,
      score,
      delta: validDelta,
      deltaText: validDelta !== null ? `${signedStr}pp` : '',
      deltaTitle: validDelta !== null ? (props.t.deltaVsPrev || '{val}pp').replace('{val}', signedStr) : '',
      target: d.raw?.target ?? d.defaultTarget,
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

const liveEqualizerReadout = computed(() => {
  if (hoveredHour.value) return hoveredHour.value.tooltip
  return activePeakSlot.value
})

const serendipity = computed(() => props.metabolism?.serendipity || [])
</script>

<style scoped>
.metabolism-observatory {
  display: flex;
  flex-direction: column;
  gap: 22px;
  padding-top: 20px;
  border-top: 1px solid var(--hairline);
}

.observatory-split {
  display: grid;
  grid-template-columns: minmax(320px, 5.2fr) minmax(320px, 6.8fr);
  gap: 32px;
  align-items: center;
}

.chronograph-cluster {
  display: flex;
  align-items: center;
  gap: 24px;
}

.dial-stage {
  position: relative;
  width: 196px;
  height: 196px;
  flex-shrink: 0;
}

.dial-halo {
  position: absolute;
  inset: 18px;
  border-radius: 50%;
  background: radial-gradient(circle, color-mix(in srgb, var(--halo-color, #38bdf8) 22%, transparent) 0%, transparent 72%);
  filter: blur(16px);
  pointer-events: none;
}

.chronograph-svg {
  position: relative;
  z-index: 1;
  width: 100%;
  height: 100%;
}

.bezel-ticks line {
  stroke: var(--hairline-strong);
  stroke-width: 1;
}
.bezel-ticks line.major {
  stroke: color-mix(in srgb, var(--primary-color) 45%, var(--hairline-strong));
  stroke-width: 1.4;
}

.ring-track {
  stroke: var(--hairline);
}
.ring-progress {
  transition: stroke-dashoffset 0.85s var(--spring-out);
}
:global(.spatial-shell.light-mode) .ring-progress {
  filter: none;
}

.dial-center-readout {
  position: absolute;
  inset: 42px;
  border-radius: 50%;
  z-index: 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  pointer-events: auto;
  cursor: help;
}
.dial-index-num {
  font-size: 1.5rem;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.035em;
  line-height: 1.02;
  color: var(--text-primary);
}
.dial-index-label {
  margin-top: 2px;
  font-size: 0.6875rem;
  line-height: 1.12;
  color: var(--text-tertiary);
}
.dial-index-exp {
  margin-top: 1px;
  font-size: 0.6875rem;
  line-height: 1.12;
  color: var(--text-tertiary);
}

.rings-readouts {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 13px;
  min-width: 0;
}
.ring-readout-row {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.readout-title-line {
  display: flex;
  align-items: center;
  gap: 8px;
}
.readout-pip {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.readout-name {
  font-size: 0.86rem;
  font-weight: 600;
  color: var(--text-primary);
}
.readout-score {
  margin-left: auto;
  font-size: 0.96rem;
  font-weight: 680;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}
.ring-delta-chip {
  font-size: 0.72rem;
  font-weight: 620;
  font-variant-numeric: tabular-nums;
  padding: 1px 6px;
  border-radius: 999px;
}
.ring-delta-chip.delta-up {
  color: var(--ink-emerald);
  background: rgba(16, 185, 129, 0.12);
}
.ring-delta-chip.delta-down {
  color: var(--ink-amber);
  background: rgba(245, 158, 11, 0.12);
}
.equalizer-badges {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.feed-snack-tag {
  font-size: 0.72rem;
  font-weight: 560;
  font-variant-numeric: tabular-nums;
  padding: 2px 9px;
  border-radius: 999px;
  color: var(--ink-amber);
  background: rgba(245, 158, 11, 0.11);
  border: 1px solid rgba(245, 158, 11, 0.34);
  white-space: nowrap;
}
.gem-match.is-starred-gem {
  color: var(--ink-amber);
}
.readout-desc {
  font-size: 0.75rem;
  color: var(--text-tertiary);
  padding-left: 16px;
}

/* Open Architectural 24h Equalizer */
.circadian-equalizer {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-left: 28px;
  border-left: 1px solid var(--hairline);
}
.equalizer-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.equalizer-title {
  margin: 0;
  font-size: 0.92rem;
  font-weight: 620;
  color: var(--text-primary);
}
.equalizer-sub {
  margin: 3px 0 0;
  font-size: 0.76rem;
  color: var(--text-tertiary);
}
.peak-tag {
  font-size: 0.74rem;
  font-weight: 560;
  font-variant-numeric: tabular-nums;
  padding: 2px 10px;
  border-radius: 999px;
  color: var(--accent-ink);
  background: color-mix(in srgb, var(--primary-color) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--primary-color) 30%, transparent);
  white-space: nowrap;
  transition: border-color 0.16s ease, color 0.16s ease;
}
.peak-tag.is-awaiting {
  color: var(--text-tertiary);
  background: var(--glass-bg-subtle);
  border-color: var(--hairline);
}
.peak-tag.is-scrubbing {
  color: var(--text-primary);
  border-color: var(--primary-color);
}

.equalizer-bars {
  display: grid;
  grid-template-columns: repeat(24, minmax(0, 1fr));
  gap: 6px;
  height: 108px;
  align-items: end;
}
.equalizer-empty {
  height: 108px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
  border: 1px dashed var(--hairline);
  background: var(--glass-bg-subtle);
  font-size: 0.78rem;
  color: var(--text-tertiary);
}
.eq-col {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}
.eq-col.is-hovered .eq-track {
  border-color: var(--primary-color);
  transform: scaleX(1.16);
}
.eq-track {
  flex: 1;
  width: 100%;
  max-width: 10px;
  border-radius: 999px;
  background: var(--glass-bg-subtle);
  border: 1px solid var(--hairline);
  display: flex;
  align-items: flex-end;
  overflow: hidden;
}
.eq-fill {
  width: 100%;
  border-radius: 999px;
  background: linear-gradient(180deg, var(--primary-color), rgba(129, 140, 248, 0.55));
  display: flex;
  align-items: flex-end;
  transition: height 0.55s var(--spring-out);
}
.eq-jade-core {
  width: 100%;
  border-radius: 999px;
  background: #10b981;
  box-shadow: 0 0 10px rgba(16, 185, 129, 0.7);
}
.eq-hour-label,
.eq-hour-spacer {
  height: 14px;
  font-size: 0.72rem;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary);
}

/* Mode Prescription Bar */
.prescription-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  padding-top: 16px;
  border-top: 1px solid var(--hairline);
}
.mode-pills {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px;
  border-radius: 999px;
  background: var(--input-bg);
  border: 1px solid var(--hairline);
  flex-wrap: wrap;
}
.mode-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 5px 13px;
  border-radius: 999px;
  border: none;
  background: transparent;
  color: var(--text-tertiary);
  font: inherit;
  font-size: 0.8rem;
  font-weight: 540;
  cursor: pointer;
  transition: color 0.2s ease, background-color 0.2s ease;
}
.mode-pill:hover {
  color: var(--text-primary);
}
.mode-pill.active {
  background: color-mix(in srgb, var(--primary-color) 16%, var(--glass-bg-subtle));
  color: var(--text-primary);
  font-weight: 600;
}
.mode-pip {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.mode-bar-right {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}
.mode-summary-copy {
  font-size: 0.79rem;
  color: var(--text-tertiary);
}

/* Serendipity Strip (only shown when gems exist) */
.serendipity-strip {
  padding-top: 16px;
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
  font-size: 0.84rem;
  font-weight: 620;
  color: var(--text-primary);
}
.serendipity-note {
  font-size: 0.76rem;
  color: var(--text-tertiary);
}
.gems-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0;
}
.gem-item {
  padding: 12px 16px;
  border: none;
  border-radius: 0;
  background: transparent;
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: background-color 0.16s ease;
}
.gem-item + .gem-item {
  border-left: 1px solid var(--hairline);
}
.gem-item:hover {
  background: color-mix(in srgb, var(--primary-color) 5%, transparent);
}
.gem-meta-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.gem-match {
  font-size: 0.72rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--ink-violet);
}
.gem-host {
  font-size: 0.72rem;
  color: var(--text-tertiary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.gem-link {
  font-size: 0.86rem;
  font-weight: 580;
  color: var(--text-primary);
  line-height: 1.42;
  cursor: pointer;
}
.gem-link-btn {
  border: none;
  background: transparent;
  padding: 0;
  font: inherit;
  font-size: 0.86rem;
  font-weight: 580;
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
  font-size: 0.73rem;
  color: var(--text-tertiary);
}
.gem-trace-action {
  margin-left: auto;
  border: none;
  background: transparent;
  color: var(--accent-ink);
  font: inherit;
  font-size: 0.74rem;
  font-weight: 560;
  cursor: pointer;
  padding: 0;
}

@media (max-width: 1080px) {
  .observatory-split {
    gap: 24px;
  }
}
@media (max-width: 840px) {
  .observatory-split {
    grid-template-columns: minmax(0, 1fr);
    gap: 22px;
  }
  .circadian-equalizer {
    padding-left: 0;
    border-left: none;
    padding-top: 18px;
    border-top: 1px solid var(--hairline);
  }
  .gems-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .gem-item + .gem-item {
    border-left: none;
    border-top: 1px solid var(--hairline);
  }
  .gem-item {
    padding: 12px 4px;
  }
}
@media (max-width: 600px) {
  .chronograph-cluster {
    flex-direction: column;
    align-items: flex-start;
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
    border-radius: 16px;
    gap: 4px;
    padding: 4px;
  }
  .mode-pill {
    justify-content: center;
    white-space: nowrap;
    padding: 6px 10px;
  }
}
</style>
