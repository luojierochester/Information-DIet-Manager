<template>
  <section
    class="balance-verdict-strip"
    data-testid="reading-balance-compass"
    aria-labelledby="compass-heading"
  >
    <div class="verdict-main">
      <h3 id="compass-heading" class="verdict-title">{{ t.compassTitle }}</h3>
      <span class="verdict-sep" aria-hidden="true">·</span>
      <p class="compass-summary" data-testid="compass-summary">
        {{ summaryText }}
      </p>
    </div>
    <span class="compass-status-pill" data-testid="compass-status">
      {{ statusBadgeText }}
    </span>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { computeReadingBalance } from '../composables/useReadingSignature.js'

const props = defineProps({
  metabolism: { type: Object, default: null },
  recordsItems: { type: Array, default: () => [] },
  lang: { type: String, default: 'zh' },
  t: { type: Object, required: true },
})

const balance = computed(() => computeReadingBalance(props.metabolism, props.recordsItems))

const statusBadgeText = computed(() => (
  balance.value.hasPolygon
    ? props.t.compassMeasuredTag.replace('{n}', String(balance.value.measuredCount))
    : props.t.compassFormingTag
))

const summaryText = computed(() => props.t[balance.value.summaryKey] || props.t.compassSummaryForming)
</script>

<style scoped>
.balance-verdict-strip {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px 18px;
  flex-wrap: wrap;
  padding-top: 14px;
  border-top: 1px solid var(--hairline);
}

.verdict-main {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
  min-width: 0;
  flex: 1 1 220px;
}

.verdict-title {
  margin: 0;
  font-size: 0.79rem;
  font-weight: 560;
  color: var(--text-primary);
  white-space: nowrap;
}

.verdict-sep {
  color: var(--text-tertiary);
}

.compass-summary {
  margin: 0;
  font-size: 0.8rem;
  line-height: 1.48;
  color: var(--text-secondary);
}

.compass-status-pill {
  font-size: 0.72rem;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary);
  white-space: nowrap;
}

@media (forced-colors: active) {
  .balance-verdict-strip {
    border-top-color: CanvasText;
  }
  .verdict-title,
  .compass-summary,
  .compass-status-pill {
    color: CanvasText;
  }
}

@media (prefers-reduced-motion: reduce) {
  .balance-verdict-strip {
    transition-duration: 0.01ms !important;
  }
}
</style>
