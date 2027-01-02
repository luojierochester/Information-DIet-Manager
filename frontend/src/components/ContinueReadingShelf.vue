<template>
  <section
    v-if="shelfItems.length > 0 || actionError"
    class="continue-shelf tonal-card spotlight-card"
    data-testid="continue-reading-shelf"
    :aria-label="t.continueShelfTitle"
    @mousemove="onPointerMove"
  >
    <div class="shelf-head">
      <div class="shelf-title-wrap">
        <h2 class="shelf-title">{{ t.continueShelfTitle }}</h2>
        <span class="shelf-sub">{{ t.continueShelfSub }}</span>
      </div>
      <span class="shelf-cap-pill" data-testid="continue-shelf-count">
        {{ t.continueShelfCount.replace('{n}', String(shelfItems.length)) }}
      </span>
    </div>

    <div v-if="actionError" class="shelf-alert" role="alert" data-testid="continue-shelf-error">
      <span>{{ actionError }}</span>
      <button type="button" class="shelf-alert-dismiss" @click="$emit('dismiss-error')">
        {{ t.drawerDismissError }}
      </button>
    </div>

    <transition-group v-if="shelfItems.length > 0" name="shelf-item" tag="div" class="continue-grid">
      <article
        v-for="entry in shelfItems"
        :key="entry.id"
        class="continue-card"
        data-testid="continue-card"
      >
        <div class="card-domain-row">
          <span class="domain-monogram" :style="monogramStyle(entry.host)" aria-hidden="true">{{ entry.monogram }}</span>
          <span class="domain-host" :title="entry.host">{{ entry.host || t.unknown }}</span>
          <button
            type="button"
            class="card-dismiss-btn"
            :disabled="disabled || isPending(entry.id)"
            :title="t.continueDismissBtnTitle"
            :aria-label="`${t.continueDismissBtnTitle}: ${entry.title || t.untitled}`"
            data-testid="continue-dismiss-btn"
            @click="$emit('dismiss-item', { item_id: entry.id, digestion_override: 'dismissed' })"
          >
            <svg viewBox="0 0 16 16" width="12" height="12" stroke="currentColor" stroke-width="1.8" fill="none" aria-hidden="true">
              <path d="M4 4l8 8M12 4l-8 8"></path>
            </svg>
          </button>
        </div>

        <h3 class="card-title" :title="entry.title || t.untitled">
          {{ entry.title || t.untitled }}
        </h3>

        <div class="card-progress-block">
          <div class="progress-track" aria-hidden="true">
            <span
              class="progress-fill"
              :style="{ width: `${entry.scrollPct}%` }"
            ></span>
          </div>
          <p class="card-stats">
            <span>{{ t.continueProgressStat.replace('{pct}', String(entry.scrollPct)) }}</span>
            <template v-if="entry.dwellLabel">
              <span class="stat-sep" aria-hidden="true">·</span>
              <span>{{ t.continueDwellStat.replace('{dur}', entry.dwellLabel) }}</span>
            </template>
          </p>
        </div>

        <div class="card-actions">
          <button
            type="button"
            class="shelf-btn shelf-btn-primary"
            :title="openButtonTitle(entry)"
            :aria-label="`${t.continueOpenBtn}: ${entry.title || t.untitled}`"
            data-testid="continue-open-btn"
            @click="onContinueClick(entry)"
          >
            <span>{{ t.continueOpenBtn }}</span>
            <span class="btn-arrow" aria-hidden="true">{{ actionMode(entry) === 'external' ? '↗' : '→' }}</span>
          </button>

          <button
            type="button"
            class="shelf-btn shelf-btn-ghost"
            :disabled="disabled || isPending(entry.id)"
            :aria-label="`${t.continueMarkDoneBtn}: ${entry.title || t.untitled}`"
            data-testid="continue-done-btn"
            @click="$emit('mark-done', { item_id: entry.id, digestion_override: 'deep' })"
          >
            {{ isPending(entry.id) ? t.loading : t.continueMarkDoneBtn }}
          </button>
        </div>
      </article>
    </transition-group>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import {
  selectContinueReadingItems,
  resolveContinueTarget,
} from '../composables/useReadingSignature.js'

const props = defineProps({
  recordsItems: { type: Array, default: () => [] },
  categoryMap: { type: Object, default: null },
  isLightMode: { type: Boolean, default: false },
  isSample: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
  pendingIds: { type: [Array, Set], default: () => [] },
  actionError: { type: String, default: '' },
  t: { type: Object, required: true },
})

const emit = defineEmits(['mark-done', 'dismiss-item', 'inspect-item', 'dismiss-error'])

const shelfItems = computed(() => selectContinueReadingItems(props.recordsItems, { categoryMap: props.categoryMap }))

const MONOGRAM_TONES = [
  { bg: 'rgba(104, 159, 135, 0.15)', fg: '#6bb395', lightFg: '#2a6f55' },
  { bg: 'rgba(94, 158, 245, 0.15)', fg: '#78aef8', lightFg: '#255bb5' },
  { bg: 'rgba(194, 160, 104, 0.16)', fg: '#d4ae72', lightFg: '#825d21' },
  { bg: 'rgba(144, 130, 178, 0.16)', fg: '#a99ac9', lightFg: '#56457d' },
  { bg: 'rgba(171, 132, 137, 0.16)', fg: '#c4979c', lightFg: '#7a494f' },
  { bg: 'rgba(90, 150, 160, 0.16)', fg: '#72adb6', lightFg: '#26616a' },
]

function hashHost(str) {
  let h = 0
  for (let i = 0; i < str.length; i++) h = ((h << 5) - h + str.charCodeAt(i)) | 0
  return Math.abs(h) % MONOGRAM_TONES.length
}

function monogramStyle(host) {
  const tone = MONOGRAM_TONES[hashHost(host || 'archive')]
  return {
    backgroundColor: tone.bg,
    color: props.isLightMode ? tone.lightFg : tone.fg,
  }
}

function isPending(id) {
  if (props.pendingIds instanceof Set) {
    return props.pendingIds.has(id) || props.pendingIds.has(String(id))
  }
  if (Array.isArray(props.pendingIds)) {
    return props.pendingIds.some(pid => String(pid) === String(id))
  }
  return false
}

function actionMode(entry) {
  return resolveContinueTarget(entry.url, { isSample: props.isSample }).mode
}

function openButtonTitle(entry) {
  if (actionMode(entry) === 'external') return entry.host || entry.url
  return props.isSample ? props.t.continueOpenSampleDrawerTitle : props.t.continueOpenDrawerTitle
}

function onContinueClick(entry) {
  const target = resolveContinueTarget(entry.url, { isSample: props.isSample })
  if (target.mode === 'external' && target.url) {
    window.open(target.url, '_blank', 'noopener,noreferrer')
    return
  }
  emit('inspect-item', entry.id)
}

function onPointerMove(event) {
  const card = event.currentTarget
  if (!card) return
  const rect = card.getBoundingClientRect()
  card.style.setProperty('--spot-x', `${Math.round(event.clientX - rect.left)}px`)
  card.style.setProperty('--spot-y', `${Math.round(event.clientY - rect.top)}px`)
}
</script>

<style scoped>
.continue-shelf {
  padding: 20px 24px 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

:global(.spatial-shell[data-density="compact"] .continue-shelf) {
  padding: 16px 20px 18px;
  gap: 12px;
}

.shelf-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.shelf-title-wrap {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
}

.shelf-title {
  margin: 0;
  font-size: var(--type-card-head);
  font-weight: 600;
  letter-spacing: -0.015em;
  line-height: 1.35;
  color: var(--text-primary);
}

.shelf-sub {
  font-size: var(--type-secondary);
  color: var(--text-tertiary);
}

.shelf-cap-pill {
  font-size: var(--type-caption);
  font-weight: 520;
  font-variant-numeric: tabular-nums lining-nums;
  color: var(--text-tertiary);
  white-space: nowrap;
}

.shelf-alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 12px;
  border-radius: var(--radius-md, 10px);
  border: 1px solid rgba(248, 113, 113, 0.36);
  background: rgba(248, 113, 113, 0.1);
  color: var(--text-primary);
  font-size: var(--type-secondary);
  line-height: 1.45;
}

.shelf-alert-dismiss {
  border: 1px solid var(--hairline-strong);
  border-radius: var(--radius-pill);
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: var(--type-caption);
  padding: 3px 10px;
  cursor: pointer;
  flex-shrink: 0;
}
.shelf-alert-dismiss:hover {
  background: var(--glass-bg-hover);
}

.continue-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.continue-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--hairline);
  background: #16181d;
  min-width: 0;
  transition: border-color 0.2s ease, background-color 0.2s ease, opacity 0.22s var(--spring-out), transform 0.22s var(--spring-out);
}
:global(.spatial-shell.light-mode .continue-shelf .continue-card) {
  background: #f7f6f3;
}
.continue-card:hover {
  border-color: var(--hairline-strong);
}

.card-domain-row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.domain-monogram {
  width: 24px;
  height: 24px;
  border-radius: 7px;
  border: none;
  font-size: var(--type-caption);
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.domain-host {
  font-size: var(--type-caption);
  font-weight: 500;
  color: var(--text-tertiary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
  flex: 1 1 auto;
}

.card-dismiss-btn {
  margin-left: auto;
  width: 26px;
  height: 26px;
  min-width: 26px;
  min-height: 26px;
  padding: 0;
  border-radius: 999px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-tertiary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  cursor: pointer;
  transition: background-color 0.16s ease, border-color 0.16s ease, color 0.16s ease, opacity 0.16s ease;
}
.card-dismiss-btn:hover:not(:disabled) {
  background: var(--glass-bg-hover);
  border-color: var(--hairline);
  color: var(--text-primary);
}
.card-dismiss-btn:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}
.card-dismiss-btn:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}

.card-title {
  margin: 0;
  font-size: var(--type-body);
  font-weight: 540;
  line-height: 1.46;
  color: var(--text-primary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  min-height: 2.52em;
}

.card-progress-block {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin-top: auto;
}

.progress-track {
  width: 100%;
  height: 4px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.08);
  overflow: hidden;
}
:global(.spatial-shell.light-mode .continue-shelf .progress-track) {
  background: rgba(17, 19, 24, 0.08);
}

.progress-fill {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: #5b9bd5;
  transition: width 0.45s var(--spring-out);
}
:global(.spatial-shell.light-mode .continue-shelf .progress-fill) {
  background: #2f78be;
}

.card-stats {
  margin: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  font-size: var(--type-secondary);
  font-variant-numeric: tabular-nums lining-nums;
  color: var(--text-secondary);
}

.stat-sep {
  color: var(--text-tertiary);
}

.card-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding-top: 2px;
}

.shelf-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 32px;
  padding: 0 13px;
  border-radius: var(--radius-pill);
  font: inherit;
  font-size: var(--type-secondary);
  font-weight: 520;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 0.16s ease, border-color 0.16s ease, color 0.16s ease, opacity 0.16s ease, transform 0.18s var(--spring-snappy);
}
.shelf-btn:active:not(:disabled) {
  transform: scale(0.985);
}
.shelf-btn:disabled {
  opacity: 0.48;
  cursor: not-allowed;
}

.shelf-btn-primary {
  border: 1px solid color-mix(in srgb, var(--primary-color) 42%, var(--hairline-strong));
  background: color-mix(in srgb, var(--primary-color) 16%, var(--surface-card));
  color: var(--text-primary);
}
.shelf-btn-primary:hover:not(:disabled) {
  background: color-mix(in srgb, var(--primary-color) 24%, var(--surface-card));
  border-color: color-mix(in srgb, var(--primary-color) 56%, var(--hairline-strong));
}

.shelf-btn-ghost {
  border: 1px solid var(--hairline-strong);
  background: transparent;
  color: var(--text-secondary);
}
.shelf-btn-ghost:hover:not(:disabled) {
  background: var(--glass-bg-hover);
  border-color: var(--hairline-strong);
  color: var(--text-primary);
}

.btn-arrow {
  font-size: var(--type-caption);
  line-height: 1;
}

/* Smooth glide when an article is marked done */
.shelf-item-leave-active {
  transition: opacity 0.22s var(--spring-out), transform 0.22s var(--spring-out);
}
.shelf-item-leave-to {
  opacity: 0;
  transform: translateY(-4px) scale(0.98);
}

@media (forced-colors: active) {
  .continue-shelf,
  .continue-card,
  .domain-monogram,
  .card-dismiss-btn,
  .shelf-btn,
  .shelf-alert,
  .shelf-alert-dismiss {
    background: Canvas !important;
    color: CanvasText !important;
    border: 1px solid ButtonBorder !important;
  }
  .shelf-btn:disabled,
  .card-dismiss-btn:disabled {
    color: GrayText !important;
    border-color: GrayText !important;
  }
  .progress-track {
    border: 1px solid ButtonBorder;
    background: Canvas;
  }
  .progress-fill {
    forced-color-adjust: none;
    background: Highlight !important;
  }
}

@media (prefers-reduced-motion: reduce) {
  .continue-card,
  .card-dismiss-btn,
  .progress-fill,
  .shelf-btn,
  .shelf-item-leave-active {
    transition-duration: 0.01ms !important;
  }
  .shelf-item-leave-to {
    transform: none !important;
  }
}

@media (max-width: 840px) {
  .continue-grid {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
  }
}

@media (max-width: 600px) {
  .continue-shelf {
    padding: 18px;
    gap: 14px;
  }
  .card-title {
    min-height: 0;
  }
}
</style>
