<template>
  <transition name="curtain-reveal">
    <div
      v-if="open"
      class="curtain-backdrop"
      :class="{ 'is-light': isLightMode }"
      @click.self="$emit('close')"
      @wheel.self.prevent
      data-testid="spotlight-backdrop"
    >
      <!-- Hidden Optical Lens Filter (Chromium progressive enhancement for Liquid Glass refraction) -->
      <svg class="liquid-lens-defs" width="0" height="0" aria-hidden="true" focusable="false">
        <defs>
          <filter id="idm-liquid-lens" x="-5%" y="-5%" width="110%" height="110%">
            <feTurbulence type="fractalNoise" baseFrequency="0.012 0.018" numOctaves="2" seed="7" result="lensField" />
            <feGaussianBlur in="lensField" stdDeviation="2.5" result="smoothLens" />
            <feDisplacementMap in="SourceGraphic" in2="smoothLens" scale="4.5" xChannelSelector="R" yChannelSelector="G" />
          </filter>
        </defs>
      </svg>

      <div class="curtain-shell" :class="{ 'is-light': isLightMode }">
        <div class="curtain-glass-bg" aria-hidden="true"></div>
        <div class="curtain-grain-layer" aria-hidden="true"></div>

        <section
          ref="dialogRef"
          class="apple-search-curtain"
          :class="{ 'is-light': isLightMode }"
          role="dialog"
          aria-modal="true"
          :aria-label="t.spotlightTitle"
          tabindex="-1"
          @keydown="onDialogKeydown"
          @keydown.esc="onEscapeKey"
          @keydown.enter="onSectionEnterKey"
          @keydown.down="onArrowKey($event, 1)"
          @keydown.up="onArrowKey($event, -1)"
          data-testid="spotlight-modal"
        >
          <!-- Centered Raycast / Apple Tahoe / Linear Command Palette Container -->
        <div class="curtain-stage">
          <!-- Layer 1: Calm Single-Line Input (Only magnifier/spinner, input, clear icon, Esc keycap) -->
          <div class="curtain-input-row">
            <span v-if="rankedLoading || recordsLoading" class="curtain-loading-ring" aria-hidden="true"></span>
            <svg
              v-else
              class="curtain-magnifier"
              viewBox="0 0 24 24"
              width="17"
              height="17"
              stroke="currentColor"
              stroke-width="1.8"
              fill="none"
              aria-hidden="true"
            >
              <circle cx="11" cy="11" r="7.5"></circle>
              <line x1="20.5" y1="20.5" x2="16.2" y2="16.2"></line>
            </svg>

            <input
              ref="queryInputRef"
              id="records-query"
              class="curtain-display-input"
              type="search"
              :value="filterDraft.q"
              @input="$emit('update-query', $event.target.value)"
              :placeholder="t.searchPlaceholder"
              maxlength="200"
              :disabled="!connected || maintenance"
              @keydown.enter="onEnterKey"
              data-testid="records-query"
            />

            <div class="curtain-inline-actions">
              <button
                type="button"
                class="curtain-clear-icon"
                :class="{ 'is-empty': !filterDraft.q && !filterDraft.source && !hasActiveFilters && !rankedData }"
                @click="$emit('clear-filter')"
                :disabled="!connected || maintenance || recordsLoading || (!hasActiveFilters && !filterDraft.q && !filterDraft.source && !rankedData)"
                :title="t.resetFilterBtn"
                :aria-label="t.resetFilterBtn"
                data-testid="clear-filter"
              >
                <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
                  <circle cx="8" cy="8" r="6" opacity="0.55" />
                  <path d="M5.8 5.8l4.4 4.4M10.2 5.8l-4.4 4.4" stroke-linecap="round" />
                </svg>
              </button>

              <button
                type="button"
                class="curtain-esc-keycap idm-kbd"
                @click="$emit('close')"
                :aria-label="t.close"
                :title="t.close"
                data-testid="spotlight-close"
              >Esc</button>
            </div>
          </div>

          <!-- Layer 2: Precision Optical Segmented Bar + Quiet Source Filter -->
          <div class="curtain-scope-strip">
            <div class="scope-group">
              <select
                class="sr-select-proxy"
                tabindex="-1"
                :value="filterDraft.mode"
                @change="$emit('update-mode', $event.target.value)"
                :aria-label="t.searchModeLabel"
                :disabled="!connected || maintenance || recordsLoading"
                data-testid="search-mode"
              >
                <option value="snapshot">{{ t.searchModes.snapshot }}</option>
                <option value="hybrid">{{ t.searchModes.hybrid }}</option>
                <option value="semantic">{{ t.searchModes.semantic }}</option>
                <option value="fts">{{ t.searchModes.fts }}</option>
              </select>

              <button
                v-for="modeId in ['snapshot', 'hybrid', 'semantic', 'fts']"
                :key="modeId"
                type="button"
                class="scope-tab"
                :class="{ active: filterDraft.mode === modeId }"
                :aria-pressed="filterDraft.mode === modeId"
                :disabled="!connected || maintenance || recordsLoading"
                @click="$emit('update-mode', modeId)"
              >
                {{ t.searchModes[modeId] }}
              </button>
            </div>

            <label class="scope-source-wrap">
              <select
                class="scope-source-select"
                :value="filterDraft.source"
                @change="$emit('update-source', $event.target.value)"
                :aria-label="t.sourceFilterLabel"
                :disabled="!connected || maintenance || recordsLoading"
                data-testid="records-source"
              >
                <option v-for="src in sourceOptions" :key="src.val || 'all'" :value="src.val">
                  {{ src.label }}
                </option>
              </select>
              <svg class="scope-source-caret" viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
                <path d="M4 6l4 4 4-4" />
              </svg>
            </label>
          </div>

          <!-- Layer 3: Scrollable Full-Width Focused Vertical Results List -->
          <div class="curtain-scroll-shell">
          <div
            ref="resultsScrollRef"
            class="curtain-columns-area"
            data-testid="spotlight-scroll-area"
            @scroll.passive="updateBottomFade"
          >
            <p v-if="searchError" class="curtain-error-note" role="alert" data-testid="spotlight-search-error">{{ searchError }}</p>
            <p v-if="similarError" class="curtain-error-note" role="alert" data-testid="spotlight-similar-error">{{ similarError }}</p>
            <p v-if="!connected" class="curtain-quiet-status">{{ t.spotlightDisconnectedNote }}</p>
            <p v-else-if="!items.length && !rankedData" class="curtain-quiet-status">{{ t.spotlightEmptyArchiveNote }}</p>

            <!-- Ranked Hybrid / Semantic Search Hits -->
            <div v-if="rankedData" class="curtain-list-block results-block">
              <h4 class="curtain-eyebrow">{{ t.searchResultsTitle }}</h4>
              <ul class="apple-arrow-list" data-testid="ranked-search-results">
                <li v-if="!rankedData.items.length" class="curtain-empty-note">{{ t.noRecords }}</li>
                <li
                  v-for="(hit, idx) in rankedData.items"
                  :key="hit.id"
                  class="arrow-list-item"
                  :style="{ '--stagger': `${idx * 22}ms` }"
                >
                  <a
                    v-if="safeUrl(hit.url)"
                    :href="safeUrl(hit.url)"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="arrow-row-link"
                    :class="{ 'is-key-selected': activeRowIndex === idx }"
                    :data-key-selected="activeRowIndex === idx ? 'true' : null"
                    @mouseenter="activeRowIndex = idx"
                  >
                    <span class="row-monogram" :style="monogramStyle(hit.url)" aria-hidden="true">{{ monogramChar(hit.url, hit.title) }}</span>
                    <span class="arrow-row-title">
                      <template v-for="(seg, sIdx) in highlightSegments(hit.title || t.untitled)" :key="sIdx">
                        <mark v-if="seg.match" class="match-hl">{{ seg.text }}</mark>
                        <template v-else>{{ seg.text }}</template>
                      </template>
                    </span>
                    <span class="arrow-row-meta" :title="matchScoreTitle(hit)">
                      <span v-if="hostnameOf(hit.url)" class="meta-host">{{ hostnameOf(hit.url) }}</span>
                      <span v-if="matchCueLabel(hit, idx)" class="meta-badge" :class="{ 'is-top': idx === 0 && typeof hit?.search_meta?.score === 'number' }">{{ matchCueLabel(hit, idx) }}</span>
                    </span>
                    <kbd class="idm-kbd row-enter-key" aria-hidden="true">↵</kbd>
                  </a>
                  <button
                    v-else-if="hit.id !== null && hit.id !== undefined"
                    type="button"
                    class="arrow-row-btn"
                    :class="{ 'is-key-selected': activeRowIndex === idx }"
                    :data-key-selected="activeRowIndex === idx ? 'true' : null"
                    @mouseenter="activeRowIndex = idx"
                    @click="$emit('inspect-item', hit.id)"
                  >
                    <span class="row-monogram" :style="monogramStyle(hit.url)" aria-hidden="true">{{ monogramChar(hit.url, hit.title) }}</span>
                    <span class="arrow-row-title">
                      <template v-for="(seg, sIdx) in highlightSegments(hit.title || t.untitled)" :key="sIdx">
                        <mark v-if="seg.match" class="match-hl">{{ seg.text }}</mark>
                        <template v-else>{{ seg.text }}</template>
                      </template>
                    </span>
                    <span class="arrow-row-meta" :title="matchScoreTitle(hit)">
                      <span v-if="hostnameOf(hit.url)" class="meta-host">{{ hostnameOf(hit.url) }}</span>
                      <span v-if="matchCueLabel(hit, idx)" class="meta-badge" :class="{ 'is-top': idx === 0 && typeof hit?.search_meta?.score === 'number' }">{{ matchCueLabel(hit, idx) }}</span>
                    </span>
                    <kbd class="idm-kbd row-enter-key" aria-hidden="true">↵</kbd>
                  </button>
                  <div
                    v-else
                    class="arrow-row-link is-static"
                    :class="{ 'is-key-selected': activeRowIndex === idx }"
                    :data-key-selected="activeRowIndex === idx ? 'true' : null"
                  >
                    <span class="row-monogram" :style="monogramStyle(hit.url)" aria-hidden="true">{{ monogramChar(hit.url, hit.title) }}</span>
                    <span class="arrow-row-title">
                      <template v-for="(seg, sIdx) in highlightSegments(hit.title || t.untitled)" :key="sIdx">
                        <mark v-if="seg.match" class="match-hl">{{ seg.text }}</mark>
                        <template v-else>{{ seg.text }}</template>
                      </template>
                    </span>
                    <span class="arrow-row-meta" :title="matchScoreTitle(hit)">
                      <span v-if="matchCueLabel(hit, idx)" class="meta-badge" :class="{ 'is-top': idx === 0 && typeof hit?.search_meta?.score === 'number' }">{{ matchCueLabel(hit, idx) }}</span>
                    </span>
                    <kbd class="idm-kbd row-enter-key" aria-hidden="true">↵</kbd>
                  </div>
                </li>
              </ul>
            </div>

            <!-- Single-Column Full-Width Recent Archive List (when not viewing search hits) -->
            <div v-else-if="connected && items.length" class="curtain-list-block">
              <h4 class="curtain-eyebrow">{{ t.recentPagesTitle }}</h4>
              <ul class="apple-arrow-list">
                <li
                  v-for="(item, idx) in recentPreviewItems"
                  :key="item.id"
                  class="arrow-list-item"
                  :style="{ '--stagger': `${(idx + 1) * 24}ms` }"
                >
                  <a
                    v-if="safeUrl(item.url)"
                    :href="safeUrl(item.url)"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="arrow-row-link"
                    :class="{ 'is-key-selected': !rankedData && activeRowIndex === idx }"
                    :data-key-selected="!rankedData && activeRowIndex === idx ? 'true' : null"
                    @mouseenter="!rankedData && (activeRowIndex = idx)"
                  >
                    <span class="row-monogram" :style="monogramStyle(item.url)" aria-hidden="true">{{ monogramChar(item.url, item.title) }}</span>
                    <span class="arrow-row-title">{{ item.title || t.untitled }}</span>
                    <span class="arrow-row-meta"><span v-if="hostnameOf(item.url)" class="meta-host">{{ hostnameOf(item.url) }}</span></span>
                    <kbd class="idm-kbd row-enter-key" aria-hidden="true">↵</kbd>
                  </a>
                  <button
                    v-else
                    type="button"
                    class="arrow-row-btn"
                    :class="{ 'is-key-selected': !rankedData && activeRowIndex === idx }"
                    :data-key-selected="!rankedData && activeRowIndex === idx ? 'true' : null"
                    @mouseenter="!rankedData && (activeRowIndex = idx)"
                    @click="item.id !== null && item.id !== undefined ? $emit('inspect-item', item.id) : ($emit('update-query', item.title || ''), $emit('apply-filter'))"
                  >
                    <span class="row-monogram" :style="monogramStyle(item.url)" aria-hidden="true">{{ monogramChar(item.url, item.title) }}</span>
                    <span class="arrow-row-title">{{ item.title || t.untitled }}</span>
                    <span class="arrow-row-meta"><span v-if="hostnameOf(item.url)" class="meta-host">{{ hostnameOf(item.url) }}</span></span>
                    <kbd class="idm-kbd row-enter-key" aria-hidden="true">↵</kbd>
                  </button>
                </li>
              </ul>
            </div>

            <!-- Compact Related Archive Results (shown cleanly full-width when triggered) -->
            <div v-if="connected && similarData" class="curtain-list-block similar-results-block">
              <h4 class="curtain-eyebrow">{{ t.similarSectionTitle }}</h4>
              <ul class="apple-arrow-list" data-testid="similar-records">
                <li v-if="!similarData.items.length" class="curtain-empty-note">{{ t.noSimilar }}</li>
                <li
                  v-for="(sim, idx) in similarData.items"
                  :key="sim.id"
                  class="arrow-list-item"
                  :style="{ '--stagger': `${idx * 22}ms` }"
                >
                  <a
                    v-if="safeUrl(sim.url)"
                    :href="safeUrl(sim.url)"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="arrow-row-link"
                    :class="{ 'is-key-selected': activeRowIndex === similarStartIndex + idx }"
                    :data-key-selected="activeRowIndex === similarStartIndex + idx ? 'true' : null"
                    @mouseenter="activeRowIndex = similarStartIndex + idx"
                  >
                    <span class="row-monogram" :style="monogramStyle(sim.url)" aria-hidden="true">{{ monogramChar(sim.url, sim.title) }}</span>
                    <span class="arrow-row-title">{{ sim.title || t.untitled }}</span>
                    <span class="arrow-row-meta">
                      <span v-if="hostnameOf(sim.url)" class="meta-host">{{ hostnameOf(sim.url) }}</span>
                      <span class="meta-badge">{{ formatSimilarityScore(sim.similarity_score) }}</span>
                    </span>
                    <kbd class="idm-kbd row-enter-key" aria-hidden="true">↵</kbd>
                  </a>
                  <button
                    v-else-if="sim.id !== null && sim.id !== undefined"
                    type="button"
                    class="arrow-row-btn"
                    :class="{ 'is-key-selected': activeRowIndex === similarStartIndex + idx }"
                    :data-key-selected="activeRowIndex === similarStartIndex + idx ? 'true' : null"
                    @mouseenter="activeRowIndex = similarStartIndex + idx"
                    @click="$emit('inspect-item', sim.id)"
                  >
                    <span class="row-monogram" :style="monogramStyle(sim.url)" aria-hidden="true">{{ monogramChar(sim.url, sim.title) }}</span>
                    <span class="arrow-row-title">{{ sim.title || t.untitled }}</span>
                    <span class="arrow-row-meta">
                      <span v-if="hostnameOf(sim.url)" class="meta-host">{{ hostnameOf(sim.url) }}</span>
                      <span class="meta-badge">{{ formatSimilarityScore(sim.similarity_score) }}</span>
                    </span>
                    <kbd class="idm-kbd row-enter-key" aria-hidden="true">↵</kbd>
                  </button>
                  <div
                    v-else
                    class="arrow-row-link is-static"
                    :class="{ 'is-key-selected': activeRowIndex === similarStartIndex + idx }"
                    :data-key-selected="activeRowIndex === similarStartIndex + idx ? 'true' : null"
                  >
                    <span class="row-monogram" :style="monogramStyle(sim.url)" aria-hidden="true">{{ monogramChar(sim.url, sim.title) }}</span>
                    <span class="arrow-row-title">{{ sim.title || t.untitled }}</span>
                    <span class="arrow-row-meta">
                      <span class="meta-badge">{{ formatSimilarityScore(sim.similarity_score) }}</span>
                    </span>
                  </div>
                </li>
              </ul>
            </div>
          </div>
          <div class="curtain-bottom-fade" :class="{ 'is-visible': hasOverflowBelow }" aria-hidden="true"></div>
          </div>

          <!-- Layer 4: Pinned Minimal Ghost Utility Footer with Physical Keycaps -->
          <footer class="curtain-utility-bar">
            <div v-if="connected && items.length" class="curtain-similar-bar">
              <label class="ghost-select-chip">
                <select
                  class="curtain-minimal-select"
                  :value="selectedRecordId"
                  @change="$emit('select-record', $event.target.value)"
                  :aria-label="t.chooseRecord"
                  :disabled="maintenance"
                  data-testid="spotlight-record-select"
                >
                  <option value="">{{ t.spotlightSelectPlaceholder }}</option>
                  <option v-for="item in items" :key="item.id" :value="String(item.id)">
                    #{{ item.id }} {{ item.title || t.untitled }}
                  </option>
                </select>
                <svg class="ghost-select-caret" viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
                  <path d="M4 6l4 4 4-4" />
                </svg>
              </label>
              <button
                type="button"
                class="curtain-inline-action"
                @click="$emit('find-similar', selectedRecordId)"
                :disabled="maintenance || !selectedRecordId || similarLoading"
                data-testid="find-similar"
              >
                <span>{{ similarLoading ? t.loading : t.spotlightFindSimilarShort }}</span>
              </button>
            </div>
            <div class="curtain-footer-keys">
              <span class="footer-key-hint" aria-hidden="true">
                <kbd class="idm-kbd">↑</kbd>
                <kbd class="idm-kbd">↓</kbd>
                <span>{{ isZh ? '选择' : 'Select' }}</span>
              </span>
              <button
                type="button"
                class="footer-submit-btn"
                @click="$emit('apply-filter')"
                :disabled="!connected || maintenance || recordsLoading"
                data-testid="apply-filter"
              >
                <span>{{ recordsLoading ? t.loading : t.filterBtn }}</span>
                <kbd class="idm-kbd">↵</kbd>
              </button>
            </div>
          </footer>
        </div>
        </section>
      </div>
    </div>
  </transition>
</template>

<script setup>
import { ref, computed, watch, nextTick, onUnmounted } from 'vue'
import { safeExternalHttpUrl } from '../composables/useErrorFormatting.js'

const props = defineProps({
  open: { type: Boolean, default: false },
  isLightMode: { type: Boolean, default: false },
  connected: { type: Boolean, default: false },
  isSample: { type: Boolean, default: false },
  maintenance: { type: Boolean, default: false },
  recordsLoading: { type: Boolean, default: false },
  rankedLoading: { type: Boolean, default: false },
  similarLoading: { type: Boolean, default: false },
  hasActiveFilters: { type: Boolean, default: false },
  filterDraft: { type: Object, required: true },
  rankedData: { type: Object, default: null },
  searchError: { type: String, default: '' },
  similarError: { type: String, default: '' },
  similarData: { type: Object, default: null },
  items: { type: Array, default: () => [] },
  selectedRecordId: { type: String, default: '' },
  t: { type: Object, required: true },
})

const emit = defineEmits([
  'close',
  'update-query',
  'update-mode',
  'update-source',
  'apply-filter',
  'clear-filter',
  'select-record',
  'find-similar',
  'inspect-item',
])

const queryInputRef = ref(null)
const dialogRef = ref(null)
const resultsScrollRef = ref(null)
const activeRowIndex = ref(-1)
const hasOverflowBelow = ref(false)
let overflowObserver = null

function updateBottomFade() {
  const el = resultsScrollRef.value
  if (!el) {
    hasOverflowBelow.value = false
    return
  }
  hasOverflowBelow.value = el.scrollHeight - el.scrollTop - el.clientHeight > 4
}

function teardownOverflowObserver() {
  if (overflowObserver) {
    overflowObserver.disconnect()
    overflowObserver = null
  }
}

onUnmounted(() => {
  teardownOverflowObserver()
})

const recentPreviewItems = computed(() => (props.items || []).slice(0, 5))
const primaryNavigableItems = computed(() => {
  if (props.rankedData) return props.rankedData.items || []
  if (props.connected) return recentPreviewItems.value
  return []
})
const similarStartIndex = computed(() => primaryNavigableItems.value.length)
const navigableItems = computed(() => {
  const simItems = props.connected && Array.isArray(props.similarData?.items) ? props.similarData.items : []
  return [...primaryNavigableItems.value, ...simItems]
})

function onEscapeKey(event) {
  if (event.isComposing || event.keyCode === 229) return
  event.stopPropagation()
  event.preventDefault()
  emit('close')
}

function onDialogKeydown(event) {
  if (event.key !== 'Tab' || !dialogRef.value) return
  const selector = 'button:not(:disabled):not([tabindex="-1"]), a[href]:not([tabindex="-1"]), input:not(:disabled):not([tabindex="-1"]), select:not(:disabled):not([tabindex="-1"]), [tabindex="0"]'
  const focusable = [...dialogRef.value.querySelectorAll(selector)].filter(el => {
    if (el.classList.contains('sr-select-proxy') || el.getClientRects().length === 0) return false
    const style = typeof getComputedStyle === 'function' ? getComputedStyle(el) : null
    return !style || (style.visibility !== 'hidden' && style.display !== 'none')
  })
  const first = focusable[0]
  const last = focusable.at(-1)
  if (!first) {
    event.preventDefault()
    dialogRef.value.focus()
    return
  }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === dialogRef.value)) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialogRef.value)) {
    event.preventDefault()
    first.focus()
  }
}

function onArrowKey(event, delta) {
  if (event.isComposing || event.keyCode === 229) return
  const tag = event.target?.tagName
  if (tag === 'SELECT' || tag === 'TEXTAREA') return
  event.preventDefault()
  moveSelection(delta)
}

function moveSelection(delta) {
  const list = navigableItems.value
  if (!list.length) return
  const next = activeRowIndex.value + delta
  if (next < -1) {
    activeRowIndex.value = -1
    queryInputRef.value?.focus()
  } else if (next >= list.length) {
    activeRowIndex.value = 0
  } else {
    activeRowIndex.value = next
    if (next === -1) {
      queryInputRef.value?.focus()
    } else {
      nextTick(() => {
        dialogRef.value?.querySelector('[data-key-selected="true"]')?.scrollIntoView?.({ block: 'nearest' })
      })
    }
  }
}

function onSectionEnterKey(event) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.target === queryInputRef.value) return
  const tag = String(event.target?.tagName || '').toUpperCase()
  if (tag === 'BUTTON' || tag === 'A' || tag === 'SELECT' || tag === 'TEXTAREA') return
  if (activeRowIndex.value >= 0) {
    onEnterKey(event)
  }
}

function onEnterKey(event) {
  if (event?.isComposing || event?.keyCode === 229) return
  event?.preventDefault?.()
  const list = navigableItems.value
  if (activeRowIndex.value >= 0 && list[activeRowIndex.value]) {
    const target = list[activeRowIndex.value]
    const href = safeUrl(target.url)
    if (href) {
      window.open(href, '_blank', 'noopener,noreferrer')
      return
    }
    if (target.id !== null && target.id !== undefined) {
      emit('inspect-item', target.id)
      return
    }
    if (target.title) {
      emit('update-query', target.title)
    }
  }
  emit('apply-filter')
}

watch(
  [() => props.open, () => props.filterDraft.q, () => props.rankedData],
  () => { activeRowIndex.value = -1 }
)

const sourceOptions = computed(() => [
  { val: '', label: props.t.allSources },
  { val: 'plugin', label: props.t.plugin },
  { val: 'import', label: props.t.imported },
])

const isZh = computed(() => /[\u4e00-\u9fff]/.test(props.t?.searchResultsTitle || props.t?.spotlightTitle || ''))

function matchCueLabel(hit, idx) {
  const mode = hit?.search_meta?.match_type || props.rankedData?.mode
  const modeLabel = (mode && props.t?.searchModes?.[mode]) || mode || ''
  if (idx === 0 && typeof hit?.search_meta?.score === 'number' && Number.isFinite(hit.search_meta.score)) {
    return isZh.value ? '最佳匹配' : 'Top match'
  }
  return modeLabel
}

function matchScoreTitle(hit) {
  const score = hit?.search_meta?.score
  if (typeof score !== 'number' || !Number.isFinite(score)) return undefined
  const isRrf = (hit?.search_meta?.match_type || props.rankedData?.mode) === 'hybrid'
  if (isZh.value) {
    return `${isRrf ? '原始 RRF 排序分' : '原始匹配分'}：${score.toFixed(3)}`
  }
  return `${isRrf ? 'Raw RRF score' : 'Raw match score'}: ${score.toFixed(3)}`
}

const safeUrl = url => safeExternalHttpUrl(url, { isSample: props.isSample })
const formatSimilarityScore = score => (
  typeof score === 'number' && Number.isFinite(score) ? `${Math.round(score * 100)}%` : '—'
)
function hostnameOf(value) {
  try { return new URL(value).hostname.replace(/^www\./i, '') } catch { return '' }
}

const MONOGRAM_TONES = [
  { bg: 'rgba(104, 159, 135, 0.14)', fg: '#6bb395', lightFg: '#2a6f55' },
  { bg: 'rgba(94, 158, 245, 0.14)', fg: '#78aef8', lightFg: '#255bb5' },
  { bg: 'rgba(194, 160, 104, 0.15)', fg: '#d4ae72', lightFg: '#825d21' },
  { bg: 'rgba(144, 130, 178, 0.15)', fg: '#a99ac9', lightFg: '#56457d' },
  { bg: 'rgba(171, 132, 137, 0.15)', fg: '#c4979c', lightFg: '#7a494f' },
  { bg: 'rgba(90, 150, 160, 0.15)', fg: '#72adb6', lightFg: '#26616a' },
]

function hashDomain(str) {
  let h = 0
  for (let i = 0; i < str.length; i++) h = ((h << 5) - h + str.charCodeAt(i)) | 0
  return Math.abs(h) % MONOGRAM_TONES.length
}

function monogramChar(url, title) {
  const host = hostnameOf(url)
  const src = host || String(title || '').trim()
  const first = Array.from(src)[0]
  return first ? first.toUpperCase() : '·'
}

function monogramStyle(url) {
  const key = hostnameOf(url) || 'archive'
  const tone = MONOGRAM_TONES[hashDomain(key)]
  return {
    backgroundColor: tone.bg,
    color: props.isLightMode ? tone.lightFg : tone.fg,
  }
}

function escapeRegExp(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function highlightSegments(rawText) {
  const text = String(rawText || '')
  const rawQuery = String(props.filterDraft?.q || '').slice(0, 200).trim()
  if (!rawQuery || !text) return [{ text, match: false }]
  const seen = new Set()
  const tokens = []
  for (const tok of rawQuery.split(/\s+/)) {
    if (!tok) continue
    const key = tok.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    tokens.push(tok)
  }
  tokens.sort((a, b) => b.length - a.length)
  const limited = tokens.slice(0, 8)
  if (!limited.length) return [{ text, match: false }]
  const re = new RegExp(`(${limited.map(escapeRegExp).join('|')})`, 'gi')
  return text
    .split(re)
    .map((part, idx) => ({ text: part, match: idx % 2 === 1 }))
    .filter(seg => seg.text.length > 0)
}

watch(
  [() => props.rankedData, () => props.similarData, () => props.items.length, () => props.searchError, () => props.similarError],
  async () => {
    if (props.open) {
      await nextTick()
      updateBottomFade()
    }
  }
)

watch(
  () => props.open,
  async isOpen => {
    teardownOverflowObserver()
    if (isOpen) {
      await nextTick()
      if (!props.open) return
      if (props.connected && queryInputRef.value) queryInputRef.value.focus()
      else dialogRef.value?.focus()
      updateBottomFade()
      teardownOverflowObserver()
      if (typeof ResizeObserver === 'function' && resultsScrollRef.value) {
        overflowObserver = new ResizeObserver(updateBottomFade)
        overflowObserver.observe(resultsScrollRef.value)
        for (const child of resultsScrollRef.value.children) {
          overflowObserver.observe(child)
        }
      }
    } else {
      hasOverflowBelow.value = false
    }
  }
)
</script>

<style scoped>
/* ==========================================================================
   Centered 640px Apple Tahoe Liquid Glass × Raycast × Linear Command Palette
   ========================================================================== */
.liquid-lens-defs {
  position: fixed;
  width: 0;
  height: 0;
  overflow: hidden;
  pointer-events: none;
}

.curtain-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1100;
  background: rgba(5, 6, 8, 0.42);
  backdrop-filter: blur(4px);
  -webkit-backdrop-filter: blur(4px);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  padding: 13vh 20px 24px;
  box-sizing: border-box;
}

.curtain-backdrop.is-light {
  background: rgba(17, 19, 24, 0.16);
}

.curtain-shell {
  color-scheme: dark;
  --curtain-bg: rgba(19, 20, 24, 0.78);
  --curtain-ink: #f2f3f5;
  --curtain-secondary: #9ca1ab;
  --curtain-muted: #8e94a0;
  --curtain-hover-bg: rgba(255, 255, 255, 0.065);
  --curtain-hairline: rgba(255, 255, 255, 0.075);
  --curtain-track-bg: rgba(0, 0, 0, 0.28);
  --curtain-thumb-bg: rgba(255, 255, 255, 0.11);
  --curtain-outer-shadow:
    0 36px 96px -20px rgba(0, 0, 0, 0.78),
    0 8px 24px -6px rgba(0, 0, 0, 0.42);
  --curtain-inset-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.18),
    inset 0 0 0 0.5px rgba(255, 255, 255, 0.06);
  --curtain-glass-fill: linear-gradient(180deg, rgba(28, 30, 36, 0.84) 0%, var(--curtain-bg) 32%);

  position: relative;
  display: flex;
  flex-direction: column;
  width: min(680px, 100%);
  max-height: 76dvh;
  overflow: hidden;
  box-sizing: border-box;
  border: 1px solid rgba(255, 255, 255, 0.13);
  border-radius: 18px;
  box-shadow: var(--curtain-outer-shadow);
  color: var(--curtain-ink);
}

.curtain-shell.is-light {
  color-scheme: light;
  --curtain-bg: rgba(252, 252, 250, 0.86);
  --curtain-ink: #14161b;
  --curtain-secondary: #4e5561;
  --curtain-muted: #606672;
  --curtain-hover-bg: rgba(17, 19, 24, 0.05);
  --curtain-hairline: rgba(17, 19, 24, 0.075);
  --curtain-track-bg: rgba(17, 19, 24, 0.045);
  --curtain-thumb-bg: #ffffff;
  --curtain-outer-shadow:
    0 32px 84px -20px rgba(17, 19, 24, 0.22),
    0 6px 20px -6px rgba(17, 19, 24, 0.08);
  --curtain-inset-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.92),
    inset 0 0 0 0.5px rgba(255, 255, 255, 0.65);
  --curtain-glass-fill: linear-gradient(180deg, rgba(255, 255, 255, 0.92) 0%, var(--curtain-bg) 38%);
  border-color: rgba(17, 19, 24, 0.11);
}

.curtain-glass-bg {
  position: absolute;
  inset: 0;
  z-index: 0;
  border-radius: inherit;
  pointer-events: none;
  background: var(--curtain-glass-fill);
  box-shadow: var(--curtain-inset-shadow);
  backdrop-filter: blur(32px) saturate(190%);
  -webkit-backdrop-filter: blur(32px) saturate(190%);
}

@supports (corner-shape: squircle) {
  .curtain-shell {
    border-radius: 24px;
    corner-shape: squircle;
  }
  .curtain-glass-bg,
  .curtain-grain-layer {
    corner-shape: inherit;
  }
}

@supports (backdrop-filter: url(#idm-liquid-lens)) {
  .curtain-glass-bg {
    backdrop-filter: blur(26px) saturate(195%) url(#idm-liquid-lens);
  }
}

.apple-search-curtain {
  position: relative;
  z-index: 1;
  flex: 1 1 auto;
  min-height: 0;
  width: 100%;
  max-height: 76dvh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: transparent;
  border: 0;
  border-radius: inherit;
  color: var(--curtain-ink);
  outline: none;
}

.curtain-grain-layer {
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  opacity: 0.028;
  border-radius: inherit;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='140' height='140'%3E%3Cfilter id='g'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.82' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23g)'/%3E%3C/svg%3E");
  mix-blend-mode: overlay;
}

.curtain-stage {
  position: relative;
  z-index: 1;
  flex: 1 1 auto;
  min-height: 0;
  width: 100%;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

/* Layer 1: Pinned Calm Command Input */
.curtain-input-row {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px 16px 14px 18px;
  border-bottom: 1px solid var(--curtain-hairline);
  transition: border-color 0.18s ease, box-shadow 0.18s ease;
}

.curtain-input-row:focus-within {
  border-bottom-color: color-mix(in srgb, var(--focus-ring) 55%, var(--curtain-hairline));
  box-shadow: inset 0 -1px 0 color-mix(in srgb, var(--focus-ring) 32%, transparent);
}

.curtain-magnifier {
  color: var(--curtain-muted);
  flex-shrink: 0;
  transition: color 0.18s ease;
}

.curtain-loading-ring {
  width: 17px;
  height: 17px;
  border-radius: 50%;
  border: 1.8px solid var(--curtain-hairline);
  border-top-color: var(--accent-ink);
  flex-shrink: 0;
  animation: curtain-spin 0.7s linear infinite;
}
@keyframes curtain-spin {
  to { transform: rotate(360deg); }
}

.curtain-input-row:focus-within .curtain-magnifier {
  color: var(--accent-ink);
}

.curtain-display-input {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  color: var(--curtain-ink);
  font: inherit;
  font-size: 1.125rem;
  font-weight: 480;
  letter-spacing: -0.012em;
  line-height: 1.35;
  padding: 2px 0;
  outline: none;
  box-shadow: none;
  caret-color: var(--primary-color);
}

.curtain-display-input:focus,
.curtain-display-input:focus-visible {
  outline: none;
  box-shadow: none;
}

.curtain-display-input::placeholder {
  color: var(--curtain-muted);
  font-weight: 420;
}

.curtain-display-input:disabled {
  opacity: 1;
  color: var(--curtain-muted);
  -webkit-text-fill-color: var(--curtain-muted);
  cursor: default;
}

.curtain-display-input::-webkit-search-cancel-button {
  -webkit-appearance: none;
  appearance: none;
}

.curtain-inline-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.curtain-clear-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 999px;
  border: none;
  background: transparent;
  color: var(--curtain-secondary);
  cursor: pointer;
  transition: color 0.15s ease, background-color 0.15s ease, opacity 0.15s ease;
}
.curtain-clear-icon:hover:not(:disabled) {
  color: var(--curtain-ink);
  background: var(--curtain-hover-bg);
}
.curtain-clear-icon.is-empty,
.curtain-clear-icon:disabled {
  opacity: 0;
  pointer-events: none;
}

.curtain-esc-keycap {
  height: 24px;
  padding: 0 7px;
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease, background-color 0.15s ease;
}
.curtain-esc-keycap:hover {
  color: var(--curtain-ink);
  border-color: rgba(255, 255, 255, 0.22);
}
.is-light .curtain-esc-keycap:hover {
  color: var(--curtain-ink);
  border-color: rgba(17, 19, 24, 0.22);
}

/* Layer 2: Pinned Precision Optical Segmented Bar + Quiet Source Dropdown */
.curtain-scope-strip {
  flex-shrink: 0;
  position: relative;
  padding: 10px 16px;
  display: flex;
  flex-wrap: nowrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-bottom: 1px solid var(--curtain-hairline);
}

.scope-group {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border-radius: 9px;
  background: var(--curtain-track-bg);
  border: 1px solid var(--curtain-hairline);
  min-width: 0;
  overflow-x: auto;
  scrollbar-width: none;
}
.scope-group::-webkit-scrollbar {
  display: none;
}

.scope-source-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
}

.scope-source-select {
  appearance: none;
  -webkit-appearance: none;
  border: 1px solid transparent;
  background: transparent;
  color: var(--curtain-secondary);
  font: inherit;
  font-size: var(--type-secondary);
  font-weight: 500;
  padding: 5px 24px 5px 10px;
  border-radius: 7px;
  cursor: pointer;
  transition: background-color 0.16s ease, color 0.16s ease, border-color 0.16s ease;
}
.scope-source-select:hover:not(:disabled) {
  background: var(--curtain-hover-bg);
  border-color: var(--curtain-hairline);
  color: var(--curtain-ink);
}
.scope-source-select:disabled {
  opacity: 0.45;
  cursor: default;
}
.scope-source-select option {
  background: var(--option-bg, #141519);
  color: var(--curtain-ink);
}
.scope-source-caret {
  position: absolute;
  right: 7px;
  pointer-events: none;
  color: var(--curtain-muted);
}

.sr-select-proxy {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0.01;
  overflow: hidden;
  pointer-events: none;
  border: 0;
  padding: 0;
}

.scope-tab {
  position: relative;
  padding: 5px 11px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--curtain-secondary);
  font: inherit;
  font-size: var(--type-secondary);
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: color 0.16s ease, background-color 0.16s ease, box-shadow 0.16s ease;
}

.scope-tab:hover:not(:disabled) {
  color: var(--curtain-ink);
}

.scope-tab.active {
  color: var(--curtain-ink);
  font-weight: 580;
  background: var(--curtain-thumb-bg);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.24), inset 0 1px 0 rgba(255, 255, 255, 0.14);
}
.is-light .scope-tab.active {
  box-shadow: 0 1px 3px rgba(17, 19, 24, 0.08), inset 0 1px 0 rgba(255, 255, 255, 0.9);
}

.scope-tab:disabled {
  cursor: default;
}

/* Layer 3: Scrollable Results Viewport */
.curtain-scroll-shell {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.curtain-columns-area {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
  scrollbar-width: thin;
  scrollbar-color: color-mix(in srgb, var(--curtain-muted) 45%, transparent) transparent;
  padding: 12px 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.curtain-columns-area::-webkit-scrollbar {
  width: 7px;
}
.curtain-columns-area::-webkit-scrollbar-track {
  background: transparent;
  margin: 8px 0;
}
.curtain-columns-area::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--curtain-muted) 42%, transparent);
  border-radius: 999px;
  border: 2px solid transparent;
  background-clip: padding-box;
}
.curtain-columns-area::-webkit-scrollbar-thumb:hover {
  background: color-mix(in srgb, var(--curtain-secondary) 65%, transparent);
  border: 2px solid transparent;
  background-clip: padding-box;
}

.curtain-quiet-status {
  margin: 4px 6px;
  font-size: var(--type-control);
  color: var(--curtain-muted);
  line-height: 1.55;
}
.curtain-error-note {
  margin: 0 6px;
  font-size: var(--type-control);
  color: var(--ink-rose);
  line-height: 1.5;
}

.curtain-list-block {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.similar-results-block {
  padding-top: 12px;
  border-top: 1px solid var(--curtain-hairline);
}

.curtain-eyebrow {
  margin: 0 0 2px;
  padding: 0 8px;
  font-size: var(--type-caption);
  font-weight: 580;
  letter-spacing: 0.025em;
  color: var(--curtain-muted);
}

.apple-arrow-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.arrow-list-item {
  animation: curtain-item-in 0.28s var(--spring-out) both;
  animation-delay: var(--stagger, 0ms);
}

@keyframes curtain-item-in {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.arrow-row-btn,
.arrow-row-link {
  width: 100%;
  min-height: 44px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 9px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--curtain-ink);
  font: inherit;
  font-size: var(--type-body);
  font-weight: 500;
  text-align: left;
  text-decoration: none;
  cursor: pointer;
  transition: background-color 0.14s ease, border-color 0.14s ease, color 0.14s ease;
}

.arrow-row-btn:hover:not(:disabled),
.arrow-row-link:hover:not(.is-static),
.arrow-row-btn.is-key-selected,
.arrow-row-link.is-key-selected {
  background: var(--curtain-hover-bg);
  border-color: var(--curtain-hairline);
}

.row-monogram {
  width: 26px;
  height: 26px;
  border-radius: 7px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: var(--type-caption);
  font-weight: 600;
  line-height: 1;
  flex-shrink: 0;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.08);
}

.match-hl {
  background: color-mix(in srgb, var(--primary-color) 20%, transparent);
  color: inherit;
  border-radius: 3px;
  padding: 0 2px;
  margin: 0 -1px;
}
.is-light .match-hl {
  background: color-mix(in srgb, var(--primary-color) 18%, transparent);
}

.row-enter-key {
  display: none;
  flex-shrink: 0;
}
.arrow-row-btn:hover:not(:disabled) .row-enter-key,
.arrow-row-link:hover:not(.is-static) .row-enter-key,
.arrow-row-btn.is-key-selected .row-enter-key,
.arrow-row-link.is-key-selected .row-enter-key {
  display: inline-flex;
}

.arrow-row-btn:disabled {
  opacity: 0.48;
  cursor: default;
}

.arrow-row-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.arrow-row-meta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--type-secondary);
  font-weight: 450;
  color: var(--curtain-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.meta-badge {
  padding: 2px 7px;
  border-radius: 5px;
  font-size: var(--type-caption);
  font-weight: 540;
  color: var(--curtain-secondary);
  background: var(--curtain-hover-bg);
}
.meta-badge.is-top {
  color: var(--ink-emerald);
  background: rgba(63, 182, 139, 0.14);
}

.curtain-empty-note {
  font-size: var(--type-control);
  color: var(--curtain-muted);
  padding: 6px 10px;
}

/* Layer 4: Pinned Minimal Ghost Utility Footer with Physical Keycaps */
.curtain-utility-bar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  border-top: 1px solid var(--curtain-hairline);
  background: color-mix(in srgb, var(--curtain-track-bg) 72%, transparent);
}

.curtain-similar-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 1;
  min-width: 0;
}

.ghost-select-chip {
  position: relative;
  display: inline-flex;
  align-items: center;
  min-width: 0;
  max-width: 210px;
}

.curtain-minimal-select {
  appearance: none;
  -webkit-appearance: none;
  width: auto;
  max-width: 210px;
  min-width: 0;
  field-sizing: content;
  padding: 4px 22px 4px 9px;
  border-radius: 7px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--curtain-secondary);
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 500;
  text-overflow: ellipsis;
  overflow: hidden;
  white-space: nowrap;
  cursor: pointer;
  transition: background-color 0.15s ease, color 0.15s ease, border-color 0.15s ease;
}
.curtain-minimal-select:hover:not(:disabled) {
  background: var(--curtain-hover-bg);
  border-color: var(--curtain-hairline);
  color: var(--curtain-ink);
}
.curtain-minimal-select option {
  background: var(--option-bg, #141519);
  color: var(--curtain-ink);
}
.ghost-select-caret {
  position: absolute;
  right: 6px;
  pointer-events: none;
  color: var(--curtain-muted);
}

.curtain-footer-keys {
  display: inline-flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
  margin-left: auto;
}

.footer-key-hint {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: var(--type-caption);
  color: var(--curtain-muted);
  user-select: none;
}

.footer-submit-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 7px 4px 10px;
  border-radius: 7px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--curtain-secondary);
  font: inherit;
  font-size: var(--type-secondary);
  font-weight: 540;
  cursor: pointer;
  white-space: nowrap;
  transition: color 0.15s ease, background-color 0.15s ease, border-color 0.15s ease;
}
.footer-submit-btn:hover:not(:disabled) {
  color: var(--curtain-ink);
  background: var(--curtain-hover-bg);
  border-color: var(--curtain-hairline);
}
.footer-submit-btn:disabled {
  opacity: 0.4;
  cursor: default;
}

.curtain-clear-icon:focus-visible,
.curtain-esc-keycap:focus-visible,
.footer-submit-btn:focus-visible,
.scope-tab:focus-visible,
.scope-source-select:focus-visible,
.arrow-row-btn:focus-visible,
.arrow-row-link:focus-visible,
.curtain-inline-action:focus-visible,
.curtain-minimal-select:focus-visible {
  outline: 2px solid var(--focus-ring, #5e9ef5);
  outline-offset: 2px;
}

.curtain-inline-action {
  padding: 4px 9px;
  border-radius: 7px;
  border: none;
  background: transparent;
  color: var(--curtain-secondary);
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 520;
  cursor: pointer;
  white-space: nowrap;
  transition: color 0.15s ease, background-color 0.15s ease;
}

.curtain-inline-action:hover:not(:disabled) {
  color: var(--curtain-ink);
  background: var(--curtain-hover-bg);
}

.curtain-inline-action:disabled {
  opacity: 0.36;
  cursor: default;
}

.curtain-bottom-fade {
  position: absolute;
  bottom: 0;
  left: 0;
  right: 7px;
  height: 26px;
  pointer-events: none;
  background: linear-gradient(to bottom, transparent, var(--curtain-bg));
  opacity: 0;
  transition: opacity 0.2s ease;
}

.curtain-bottom-fade.is-visible {
  opacity: 1;
}

/* Raycast Floating Dialog Reveal Choreography */
.curtain-reveal-enter-active,
.curtain-reveal-leave-active {
  transition: opacity 0.2s var(--spring-out);
}

.curtain-reveal-enter-active .curtain-shell,
.curtain-reveal-leave-active .curtain-shell {
  transition: transform 0.22s var(--spring-out), opacity 0.2s var(--spring-out);
}

.curtain-reveal-enter-from,
.curtain-reveal-leave-to {
  opacity: 0;
}

.curtain-reveal-enter-from .curtain-shell,
.curtain-reveal-leave-to .curtain-shell {
  transform: scale(0.98) translateY(-10px);
  opacity: 0;
}

@media (prefers-reduced-transparency: reduce) {
  .curtain-backdrop {
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    background: rgba(6, 7, 9, 0.74) !important;
  }
  .curtain-backdrop.is-light {
    background: rgba(17, 19, 24, 0.44) !important;
  }
  .curtain-glass-bg {
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    background: #141519 !important;
  }
  .curtain-shell.is-light .curtain-glass-bg {
    background: #ffffff !important;
  }
  .apple-search-curtain {
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
  }
  .curtain-grain-layer {
    display: none;
  }
}

@media (forced-colors: active) {
  .curtain-backdrop,
  .curtain-backdrop.is-light {
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    background: Canvas !important;
  }
  .curtain-shell {
    background: Canvas !important;
    border: 2px solid CanvasText !important;
    box-shadow: none !important;
  }
  .curtain-glass-bg,
  .curtain-grain-layer,
  .curtain-bottom-fade {
    display: none;
  }
  .apple-search-curtain {
    background: transparent !important;
    border: 0 !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
  }
  .arrow-row-link.is-key-selected,
  .arrow-row-btn.is-key-selected {
    forced-color-adjust: none;
    background: SelectedItem !important;
    color: SelectedItemText !important;
    border-color: Highlight !important;
    outline: 2px solid Highlight;
    outline-offset: -2px;
  }
  .arrow-row-link.is-key-selected *,
  .arrow-row-btn.is-key-selected * {
    forced-color-adjust: none;
    color: SelectedItemText !important;
  }
  .arrow-row-link.is-key-selected .row-monogram,
  .arrow-row-btn.is-key-selected .row-monogram,
  .arrow-row-link.is-key-selected .meta-badge,
  .arrow-row-btn.is-key-selected .meta-badge {
    background: transparent !important;
    border: 1px solid SelectedItemText;
  }
  .arrow-row-link.is-key-selected .match-hl,
  .arrow-row-btn.is-key-selected .match-hl {
    background: transparent !important;
    outline: 1px solid SelectedItemText;
  }
  .curtain-input-row:focus-within {
    outline: 2px solid Highlight;
    outline-offset: -2px;
    box-shadow: none;
  }
  .match-hl {
    outline: 1px solid Highlight;
  }
}

@media (prefers-reduced-motion: reduce) {
  .arrow-list-item,
  .curtain-loading-ring {
    animation: none !important;
  }
  .curtain-reveal-enter-active .curtain-shell,
  .curtain-reveal-leave-active .curtain-shell {
    transition: none !important;
  }
}

@media (max-width: 600px) {
  .curtain-backdrop {
    padding: 8vh 12px 16px;
  }
  .curtain-scope-strip {
    flex-wrap: wrap;
    gap: 6px;
  }
  .arrow-row-meta {
    max-width: 48%;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .meta-host {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .meta-badge {
    flex-shrink: 0;
  }
  .curtain-utility-bar {
    flex-direction: column;
    align-items: stretch;
  }
  .ghost-select-chip {
    max-width: none;
    flex: 1;
  }
  .curtain-minimal-select {
    max-width: none;
    width: 100%;
    field-sizing: fixed;
  }
  .curtain-footer-keys {
    margin-left: 0;
    justify-content: space-between;
  }
}
</style>
