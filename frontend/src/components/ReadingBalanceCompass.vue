<template>
  <section
    class="balance-compass"
    data-testid="reading-balance-compass"
    aria-labelledby="compass-heading"
  >
    <div class="compass-visual">
      <svg
        viewBox="0 0 128 128"
        class="compass-svg"
        role="img"
        :aria-label="compassAriaLabel"
      >
        <!-- Outer 100% guide diamond -->
        <polygon
          :points="geometry.outerDiamondPoints"
          class="compass-guide-outer"
        />

        <!-- Inner 50% reference guide (dashed when <3 axes are measured) -->
        <polygon
          :points="geometry.midDiamondPoints"
          class="compass-guide-mid"
          :class="{ 'is-forming': !balance.hasPolygon }"
        />

        <!-- Cardinal crosshair axes -->
        <line
          v-for="(axisLine, idx) in geometry.axisLines"
          :key="idx"
          :x1="axisLine.x1"
          :y1="axisLine.y1"
          :x2="axisLine.x2"
          :y2="axisLine.y2"
          class="compass-axis-line"
        />

        <!-- Matte balance polygon (only rendered when >=3 finite axes exist) -->
        <polygon
          v-if="geometry.hasPolygon"
          :points="geometry.polygonPoints"
          class="compass-polygon"
          data-testid="compass-polygon"
        />

        <!-- Vertex markers: solid semantic dot for measured axes, subtle tick for unmeasured -->
        <template v-for="vertex in geometry.vertices" :key="vertex.id">
          <circle
            :cx="vertex.tipX"
            :cy="vertex.tipY"
            r="2"
            class="compass-tip-tick"
          />
          <circle
            v-if="vertex.measured"
            :cx="vertex.pointX"
            :cy="vertex.pointY"
            r="3.6"
            class="compass-vertex-dot"
            :class="`tone-${vertex.id}`"
            :data-testid="`compass-dot-${vertex.id}`"
          />
        </template>
      </svg>
    </div>

    <div class="compass-body">
      <div class="compass-head">
        <div class="compass-title-group">
          <h3 id="compass-heading" class="compass-title">{{ t.compassTitle }}</h3>
          <span class="compass-status-pill" data-testid="compass-status">
            {{ statusBadgeText }}
          </span>
        </div>
        <p class="compass-summary" data-testid="compass-summary">
          {{ summaryText }}
        </p>
      </div>

      <dl class="compass-axes-grid">
        <div
          v-for="axis in axisCards"
          :key="axis.id"
          class="compass-axis-cell"
          :data-testid="`compass-axis-${axis.id}`"
          :title="axis.hint"
        >
          <dt class="axis-label-row">
            <span class="axis-dot" :class="`tone-${axis.id}`" aria-hidden="true"></span>
            <span class="axis-name">{{ axis.label }}</span>
          </dt>
          <dd class="axis-value-wrap">
            <strong class="axis-num" :class="{ 'is-unmeasured': !axis.measured }">
              {{ axis.measured ? `${axis.score}%` : '—' }}
            </strong>
            <div class="axis-track" aria-hidden="true">
              <span
                v-if="axis.measured"
                class="axis-fill"
                :class="`tone-${axis.id}`"
                :style="{ width: `${axis.score}%` }"
              ></span>
            </div>
          </dd>
        </div>
      </dl>
    </div>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { computeReadingBalance, computeCompassGeometry } from '../composables/useReadingSignature.js'

const props = defineProps({
  metabolism: { type: Object, default: null },
  recordsItems: { type: Array, default: () => [] },
  lang: { type: String, default: 'zh' },
  t: { type: Object, required: true },
})

const balance = computed(() => computeReadingBalance(props.metabolism, props.recordsItems))
const geometry = computed(() => computeCompassGeometry(balance.value.axes, { size: 128, radius: 46 }))

const axisMetaMap = computed(() => ({
  depth: { label: props.t.compassAxisDepth, hint: props.t.compassAxisDepthHint },
  pace: { label: props.t.compassAxisPace, hint: props.t.compassAxisPaceHint },
  variety: { label: props.t.compassAxisVariety, hint: props.t.compassAxisVarietyHint },
  revisit: { label: props.t.compassAxisRevisit, hint: props.t.compassAxisRevisitHint },
}))

const axisCards = computed(() => balance.value.axes.map(axis => ({
  ...axis,
  label: axisMetaMap.value[axis.id]?.label || axis.id,
  hint: axisMetaMap.value[axis.id]?.hint || '',
})))

const statusBadgeText = computed(() => (
  balance.value.hasPolygon
    ? props.t.compassMeasuredTag.replace('{n}', String(balance.value.measuredCount))
    : props.t.compassFormingTag
))

const summaryText = computed(() => props.t[balance.value.summaryKey] || props.t.compassSummaryForming)

const compassAriaLabel = computed(() => {
  const sep = props.lang === 'zh' ? '，' : ', '
  const details = axisCards.value
    .map(a => `${a.label} ${a.measured ? `${a.score}%` : props.t.compassUnmeasuredValue}`)
    .join(sep)
  return `${props.t.compassAriaSummary.replace('{details}', details)}${sep}${summaryText.value}`
})
</script>

<style scoped>
.balance-compass {
  --axis-depth: #5b9bd5;
  --axis-pace: #3fa882;
  --axis-variety: #8e86c9;
  --axis-revisit: #c99b59;
  display: grid;
  grid-template-columns: 112px minmax(0, 1fr);
  gap: 24px;
  align-items: center;
  padding-top: 18px;
  border-top: 1px solid var(--hairline);
}

:global(.spatial-shell.light-mode) .balance-compass {
  --axis-depth: #2f78be;
  --axis-pace: #1f8762;
  --axis-variety: #6a5eb8;
  --axis-revisit: #925b10;
}

.compass-visual {
  width: 112px;
  height: 112px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.compass-svg {
  width: 100%;
  height: 100%;
  display: block;
}

.compass-guide-outer {
  fill: rgba(255, 255, 255, 0.015);
  stroke: var(--hairline-strong);
  stroke-width: 1;
}
:global(.spatial-shell.light-mode) .compass-guide-outer {
  fill: rgba(17, 19, 24, 0.015);
}

.compass-guide-mid {
  fill: none;
  stroke: var(--hairline);
  stroke-width: 1;
}
.compass-guide-mid.is-forming {
  stroke-dasharray: 3 3;
  stroke: var(--hairline-strong);
}

.compass-axis-line {
  stroke: var(--hairline);
  stroke-width: 1;
}

.compass-polygon {
  fill: color-mix(in srgb, var(--primary-color) 16%, transparent);
  stroke: color-mix(in srgb, var(--primary-color) 76%, var(--text-primary));
  stroke-width: 1.5;
  stroke-linejoin: round;
  transition: opacity 0.28s var(--spring-out);
}
:global(.spatial-shell.light-mode) .compass-polygon {
  fill: color-mix(in srgb, var(--primary-color) 13%, transparent);
  stroke: color-mix(in srgb, var(--primary-color) 66%, #16181d);
}

.compass-tip-tick {
  fill: var(--hairline-strong);
}

.compass-vertex-dot {
  stroke: var(--surface-card);
  stroke-width: 1.4;
}
.compass-vertex-dot.tone-depth { fill: var(--axis-depth); }
.compass-vertex-dot.tone-pace { fill: var(--axis-pace); }
.compass-vertex-dot.tone-variety { fill: var(--axis-variety); }
.compass-vertex-dot.tone-revisit { fill: var(--axis-revisit); }

.compass-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.compass-head {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.compass-title-group {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.compass-title {
  margin: 0;
  font-size: 0.84rem;
  font-weight: 560;
  color: var(--text-primary);
}

.compass-status-pill {
  font-size: 0.72rem;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary);
}

.compass-summary {
  margin: 0;
  font-size: 0.79rem;
  line-height: 1.45;
  color: var(--text-secondary);
}

.compass-axes-grid {
  margin: 0;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px 18px;
}

.compass-axis-cell {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  cursor: help;
}

.axis-label-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.axis-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}
.axis-dot.tone-depth,
.axis-fill.tone-depth { background-color: var(--axis-depth); }
.axis-dot.tone-pace,
.axis-fill.tone-pace { background-color: var(--axis-pace); }
.axis-dot.tone-variety,
.axis-fill.tone-variety { background-color: var(--axis-variety); }
.axis-dot.tone-revisit,
.axis-fill.tone-revisit { background-color: var(--axis-revisit); }

.axis-name {
  font-size: 0.76rem;
  font-weight: 500;
  color: var(--text-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.axis-value-wrap {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.axis-num {
  font-size: 0.96rem;
  font-weight: 580;
  font-variant-numeric: tabular-nums lining-nums;
  line-height: 1.1;
  color: var(--text-primary);
}
.axis-num.is-unmeasured {
  color: var(--text-tertiary);
  font-weight: 450;
}

.axis-track {
  width: 100%;
  height: 2.5px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.06);
  overflow: hidden;
}
:global(.spatial-shell.light-mode) .axis-track {
  background: rgba(15, 23, 42, 0.065);
}

.axis-fill {
  display: block;
  height: 100%;
  border-radius: 999px;
  transition: width 0.55s var(--spring-out);
}

@media (forced-colors: active) {
  .compass-guide-outer,
  .compass-guide-mid,
  .compass-axis-line {
    stroke: CanvasText;
    fill: none;
  }
  .compass-polygon {
    forced-color-adjust: none;
    fill: Highlight;
    fill-opacity: 0.24;
    stroke: Highlight;
  }
  .compass-vertex-dot {
    forced-color-adjust: none;
    fill: Highlight !important;
    stroke: Canvas !important;
  }
  .compass-tip-tick {
    fill: CanvasText;
  }
  .axis-track {
    border: 1px solid ButtonBorder;
    background: Canvas;
  }
  .axis-fill,
  .axis-dot {
    forced-color-adjust: none;
    background-color: Highlight !important;
  }
}

@media (prefers-reduced-motion: reduce) {
  .compass-polygon,
  .axis-fill {
    transition-duration: 0.01ms !important;
  }
}

@media (max-width: 840px) {
  .compass-axes-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px 16px;
  }
}

@media (max-width: 600px) {
  .balance-compass {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }
  .compass-visual {
    width: 96px;
    height: 96px;
  }
}
</style>
