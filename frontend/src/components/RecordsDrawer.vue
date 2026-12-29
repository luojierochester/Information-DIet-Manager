<template>
  <transition name="fade">
    <div class="drawer-overlay" v-if="open" @click="$emit('close')"></div>
  </transition>
  <transition name="slide">
    <aside
      ref="dialogRef"
      class="drawer-panel liquid-glass"
      :class="{ 'is-gallery-wide': isGalleryWide }"
      v-if="open"
      :style="{ '--tag-accent': themeColor, '--active-accent-ink': activeAccentInk }"
      role="dialog"
      aria-modal="true"
      aria-labelledby="drawer-title"
      tabindex="-1"
      @keydown="onKeydown"
    >
      <!-- Header: Title, Cumulative Dwell Telemetry, Gallery Width Switch & Close -->
      <div class="drawer-header">
        <div class="drawer-title-cluster">
          <h3 id="drawer-title">{{ hasActiveFilters ? `${t.records}（${t.filteredShort}）` : t.records }}</h3>
          <p v-if="records.total !== null" class="drawer-sub">
            <span>{{ t.loaded.replace('{n}', visibleItems.length).replace('{total}', records.total) }}</span>
            <span v-if="totalLoadedDwellLabel" class="dwell-sum-dot">· {{ t.drawerDwellSum.replace('{dur}', totalLoadedDwellLabel) }}</span>
          </p>
        </div>

        <div class="drawer-head-actions">
          <!-- Placed FIRST in DOM so Tab from dialog focuses drawer-close first (a11y & E2E contract); visual order right via CSS -->
          <button
            type="button"
            class="glass-pill-btn close-btn"
            @click="$emit('close')"
            :title="t.close"
            :aria-label="t.close"
            data-testid="drawer-close"
          >
            <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none">
              <path d="M18 6L6 18M6 6l12 12"></path>
            </svg>
          </button>

          <button
            v-if="records.items.length > 1"
            type="button"
            class="glass-pill-btn gallery-toggle-btn"
            :class="{ active: isGalleryWide }"
            @click="isGalleryWide = !isGalleryWide"
            data-testid="drawer-gallery-toggle"
          >
            <svg viewBox="0 0 24 24" width="13" height="13" stroke="currentColor" stroke-width="1.8" fill="none">
              <rect x="3" y="4" width="7.5" height="16" rx="1.5" />
              <rect x="13.5" y="4" width="7.5" height="16" rx="1.5" />
            </svg>
            <span>{{ isGalleryWide ? t.drawerGalleryCollapse : t.drawerGalleryExpand }}</span>
          </button>
        </div>
      </div>

      <p v-if="recordsError" class="drawer-alert" role="alert">{{ t.recordsError }}</p>
      <div v-if="actionError" class="drawer-alert drawer-action-alert" role="alert" data-testid="drawer-action-error">
        <span>{{ actionError }}</span>
        <button type="button" class="alert-dismiss-btn" @click="$emit('dismiss-error')">{{ t.drawerDismissError }}</button>
      </div>

      <div class="drawer-loading drawer-skeletons" v-if="recordsLoading && !records.items.length" role="status" :aria-label="t.loading">
        <span class="sr-only-text">{{ t.loading }}</span>
        <div v-for="n in 4" :key="n" class="skeleton-row" aria-hidden="true">
          <div class="skel-line skel-meta skeleton-shimmer"></div>
          <div class="skel-line skel-title skeleton-shimmer"></div>
          <div class="skel-line skel-body skeleton-shimmer"></div>
        </div>
      </div>

      <div class="drawer-content" v-else-if="records.items.length">
        <!-- 1. Cognitive Digestion Spectrum Bar + Single-Row Lens Switcher -->
        <div class="digestion-cockpit">
          <div v-if="hasMeasuredDwell" class="digestion-spectrum-bar" aria-hidden="true">
            <span v-if="tierPercents.deep > 0" class="spec-seg deep" :style="{ width: `${tierPercents.deep}%` }"></span>
            <span v-if="tierPercents.steady > 0" class="spec-seg steady" :style="{ width: `${tierPercents.steady}%` }"></span>
            <span v-if="tierPercents.skim > 0" class="spec-seg skim" :style="{ width: `${tierPercents.skim}%` }"></span>
          </div>

          <div class="lens-track" role="tablist" :aria-label="t.digestionLensLabel" @keydown="onLensTablistKeydown">
            <button
              v-for="lens in lensOptions"
              :id="`drawer-lens-tab-${lens.id}`"
              :key="lens.id"
              type="button"
              role="tab"
              class="lens-pill"
              :class="{ active: activeLens === lens.id }"
              :aria-selected="activeLens === lens.id"
              aria-controls="drawer-records-tabpanel"
              :tabindex="activeLens === lens.id ? 0 : -1"
              :data-testid="`drawer-lens-${lens.id}`"
              @click="activeLens = lens.id"
            >
              <span v-if="lens.dot" class="lens-dot" :style="{ background: lens.dot }"></span>
              <span>{{ lens.label }}</span>
              <span class="lens-count">{{ lens.count }}</span>
            </button>
          </div>
        </div>

        <!-- 2. Multi-Select Magnetic Tag Prism -->
        <div class="drawer-section" v-if="tagStats.length">
          <div class="section-head-row">
            <h4 class="section-title">{{ t.kwTitle }}</h4>
            <button
              v-if="selectedTags.length"
              type="button"
              class="tag-reset-btn"
              @click="selectedTags = []"
              data-testid="drawer-clear-tags"
            >
              {{ t.tagsSelectedReset.replace('{n}', selectedTags.length) }}
            </button>
          </div>

          <div class="tags-container">
            <button
              type="button"
              class="cyber-tag"
              v-for="entry in displayedTags"
              :key="entry.name"
              :class="{ 'is-selected': selectedTags.includes(entry.name) }"
              :aria-pressed="selectedTags.includes(entry.name)"
              :style="tagStyle(entry.name)"
              @click="toggleTag(entry.name)"
            >
              <span class="tag-label-text">#{{ entry.name }}</span>
              <span v-if="entry.count > 1" class="tag-freq">{{ entry.count }}</span>
            </button>

            <button
              v-if="tagStats.length > 6"
              type="button"
              class="tag-more-btn"
              @click="showAllTags = !showAllTags"
            >
              {{ showAllTags ? t.tagsCollapse : t.tagsExpandMore.replace('{n}', tagStats.length - 6) }}
            </button>
          </div>
        </div>

        <!-- 3. Nutrition-Weighted Stream / Dual-Column Knowledge Gallery -->
        <div
          id="drawer-records-tabpanel"
          role="tabpanel"
          :aria-labelledby="`drawer-lens-tab-${activeLens}`"
          class="drawer-section timeline-section"
        >
          <p v-if="!visibleItems.length" class="lens-empty-state">{{ t.lensEmptyHint }}</p>

          <ul
            v-else
            class="spatial-timeline"
            :class="{ 'gallery-grid': isGalleryWide }"
          >
            <template v-for="(item, idx) in visibleItems" :key="item.id">
              <!-- Subtle Date Chapter Divider in Single-Column Stream -->
              <li
                v-if="!isGalleryWide && shouldShowDateHeader(item, idx)"
                class="chapter-divider"
                aria-hidden="true"
              >
                <span class="chapter-date">{{ dateChapterLabel(item.ts) }}</span>
                <span class="chapter-line"></span>
              </li>

              <li
                class="stream-item"
                :class="[
                  `tier-${digestionTier(item)}`,
                  {
                    'is-highlighted': highlightedId && Number(item.id) === Number(highlightedId),
                    'is-skim-expanded': expandedSkims[item.id],
                    'is-starred-card': Boolean(item.curation?.starred),
                  },
                ]"
                :data-record-id="item.id"
                data-testid="record-row"
              >
                <div v-if="!isGalleryWide" class="timeline-dot" :class="`dot-${digestionTier(item)}`" aria-hidden="true"></div>

                <div class="timeline-card" @click="onCardBodyClick(item, $event)">
                  <!-- Top Meta Row + Curation & 256-D Resonance Triggers (placed BEFORE <a class='title'> to preserve Shift+Tab focus contract) -->
                  <div class="timeline-meta">
                    <div class="meta-left">
                      <span v-if="hostnameOf(item.url)" class="domain-chip">{{ hostnameOf(item.url) }}</span>
                      <span v-if="compactTelemetry(item)" class="telemetry-readout">
                        <span v-if="hostnameOf(item.url)" class="meta-sep" aria-hidden="true">·</span>{{ compactTelemetry(item) }}
                      </span>
                      <span class="meta-sep" v-if="hostnameOf(item.url) || compactTelemetry(item)" aria-hidden="true">·</span>
                      <time class="time">{{ formatShortTime(item.ts) }}</time>
                      <span v-if="tierBadgeText(item)" class="tier-pill" :class="`pill-${digestionTier(item)}`">
                        {{ tierBadgeText(item) }}
                      </span>
                      <span
                        v-if="curatedCategoryLabel(item)"
                        class="curated-cat-chip"
                        data-testid="curated-cat-badge"
                      >{{ curatedCategoryLabel(item) }}</span>
                    </div>

                    <div class="meta-right">
                      <button
                        v-if="digestionTier(item) === 'continue'"
                        type="button"
                        class="mark-digested-btn row-action-secondary"
                        data-testid="mark-digested-btn"
                        @click.stop="$emit('curate-item', { item_id: item.id, digestion_override: 'deep' })"
                      >{{ t.markDigestedBtn }}</button>
                      <button
                        v-if="digestionTier(item) !== 'skim' && (item.nutrition || nutritionEnabled)"
                        type="button"
                        class="nutrition-spark-btn row-action-secondary"
                        :class="[
                          nutritionQualityClass(item.nutrition),
                          { active: expandedNutritionId === item.id || Boolean(item.nutrition) },
                        ]"
                        @click.stop="onNutritionButtonClick(item)"
                        :title="t.nutriCardTitle"
                        data-testid="nutrition-trigger"
                      >
                        <span class="nutri-dot"></span>
                        <span>{{ nutritionButtonLabel(item) }}</span>
                      </button>
                      <button
                        type="button"
                        class="resonance-spark-btn row-action-secondary"
                        :class="{ active: expandedResonanceId === item.id }"
                        @click.stop="toggleResonance(item.id)"
                        :title="t.resonanceTitle"
                      >
                        <svg viewBox="0 0 24 24" width="11" height="11" stroke="currentColor" stroke-width="2" fill="none">
                          <circle cx="6" cy="12" r="2.2" />
                          <circle cx="18" cy="6" r="2.2" />
                          <circle cx="18" cy="18" r="2.2" />
                          <path d="M8 11l8-4M8 13l8 4" />
                        </svg>
                        <span>{{ resonanceLoadingId === item.id ? t.resonanceLoading : t.resonanceBtn }}</span>
                      </button>
                      <button
                        v-if="digestionTier(item) !== 'skim' || expandedSkims[item.id] || expandedCurationId === item.id"
                        type="button"
                        class="curate-spark-btn row-action-secondary"
                        :class="{ active: expandedCurationId === item.id || hasManualCuration(item) }"
                        :title="t.curateBtn"
                        data-testid="curate-item-toggle"
                        @click.stop="toggleCurationPanel(item)"
                      >{{ t.curateBtn }}</button>
                      <button
                        type="button"
                        class="star-gem-btn row-action-secondary"
                        :class="{ 'is-starred': Boolean(item.curation?.starred) }"
                        :aria-pressed="Boolean(item.curation?.starred)"
                        :title="item.curation?.starred ? t.unstarBtnTitle : t.starBtnTitle"
                        data-testid="star-item-btn"
                        @click.stop="$emit('curate-item', { item_id: item.id, starred: !item.curation?.starred })"
                      >{{ item.curation?.starred ? '★' : '☆' }}</button>
                    </div>
                  </div>

                  <!-- Main Canonical Record Link -->
                  <a
                    v-if="safeUrl(item.url)"
                    :href="safeUrl(item.url)"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="title"
                  >{{ item.title || t.untitled }}</a>
                  <span v-else class="title">{{ item.title || t.untitled }}</span>

                  <p
                    v-if="excerptOf(item) && (digestionTier(item) !== 'skim' || expandedSkims[item.id] || isGalleryWide)"
                    class="record-excerpt"
                  >{{ excerptOf(item) }}</p>

                  <!-- Inline Item Tags -->
                  <div v-if="itemTags(item).length && digestionTier(item) !== 'skim'" class="card-inline-tags">
                    <span
                      v-for="tg in itemTags(item).slice(0, 5)"
                      :key="tg"
                      class="mini-item-tag"
                      :class="{ matched: selectedTags.includes(tg) }"
                    >#{{ tg }}</span>
                  </div>

                  <!-- Inline Human Taste Curation Panel (fully keyboard accessible) -->
                  <div
                    v-if="expandedCurationId === item.id"
                    class="inline-curation-card"
                    data-testid="curation-panel"
                    @click.stop
                  >
                    <div class="curation-head-row">
                      <span class="curation-label">{{ t.curateCatLabel }}</span>
                      <button
                        v-if="digestionTier(item) === 'continue'"
                        type="button"
                        class="curation-digest-action"
                        data-testid="dismiss-continue-btn"
                        @click.stop="$emit('curate-item', { item_id: item.id, digestion_override: 'dismissed' })"
                      >{{ t.dismissContinueBtn }}</button>
                      <button
                        v-else-if="item.curation?.digestion_override"
                        type="button"
                        class="curation-digest-action"
                        data-testid="reset-digestion-btn"
                        @click.stop="$emit('curate-item', { item_id: item.id, clear_digestion_override: true })"
                      >{{ t.resetDigestionBtn }}</button>
                    </div>
                    <div class="curation-cat-pills">
                      <button
                        type="button"
                        class="curation-cat-pill"
                        :class="{ active: !item.curation?.custom_category }"
                        data-testid="curate-cat-auto"
                        @click.stop="$emit('curate-item', { item_id: item.id, clear_custom_category: true })"
                      >{{ t.curateCatAuto }}</button>
                      <button
                        v-for="catKey in CANONICAL_CURATION_CATEGORIES"
                        :key="catKey"
                        type="button"
                        class="curation-cat-pill"
                        :class="{ active: item.curation?.custom_category === catKey }"
                        :data-testid="`curate-cat-${catKey}`"
                        @click.stop="$emit('curate-item', { item_id: item.id, custom_category: catKey })"
                      >{{ t.curateCategories?.[catKey] || catKey }}</button>
                    </div>
                    <div class="curation-tags-row">
                      <input
                        v-model="curationTagsDraft"
                        type="text"
                        class="curation-tags-input"
                        :placeholder="t.curateTagsPlaceholder"
                        data-testid="curate-tags-input"
                        @keydown.enter="onCurationTagsEnter($event, item)"
                      />
                      <button
                        type="button"
                        class="curation-tags-save"
                        data-testid="curate-tags-save"
                        @click.stop="submitCustomTags(item)"
                      >{{ t.curateSaveTags }}</button>
                    </div>
                  </div>

                  <!-- Signature FDA × Apple App Privacy Information Nutrition Facts Label -->
                  <div
                    v-if="expandedNutritionId === item.id && item.nutrition"
                    class="inline-nutrition-card"
                    data-testid="nutrition-facts-card"
                    @click.stop
                  >
                    <div class="nutri-card-head">
                      <div class="nutri-title-group">
                        <strong class="nutri-heading">{{ t.nutriCardTitle }}</strong>
                        <span class="nutri-exp-pill">{{ item.nutrition.model }}</span>
                      </div>
                      <button
                        v-if="nutritionEnabled"
                        type="button"
                        class="nutri-refresh-btn"
                        :disabled="isNutritionLoading(item.id)"
                        @click.stop="$emit('analyze-nutrition', item.id, true)"
                      >{{ isNutritionLoading(item.id) ? t.nutriTriggerLoading : t.nutriReanalyzeBtn }}</button>
                    </div>

                    <div class="nutri-macro-grid">
                      <p v-if="!hasAttentionMetrics(item)" class="nutri-empty-telemetry">
                        {{ lang === 'zh' ? '导入记录 · 无停留数据' : 'Imported record · no dwell data' }}
                      </p>
                      <template v-else>
                        <div v-if="dwellMsOf(item) > 0" class="nutri-macro-row">
                          <span class="nutri-macro-k">{{ t.nutriMeasuredDwell }}</span>
                          <strong class="nutri-macro-v">{{ formatDwell(dwellMsOf(item)) }}</strong>
                        </div>
                        <div v-if="scrollPctOf(item) !== null" class="nutri-macro-row">
                          <span class="nutri-macro-k">{{ t.nutriScrollDepth }}</span>
                          <strong class="nutri-macro-v">{{ Math.round(scrollPctOf(item)) }}%</strong>
                        </div>
                      </template>
                      <div class="nutri-macro-row nutri-sodium-row">
                        <span class="nutri-macro-k">{{ t.nutriSodiumLabel }}</span>
                        <strong class="nutri-macro-v" :class="sodiumToneClass(item.nutrition.sodium_level)">
                          {{ sodiumSummaryText(item.nutrition.sodium_level) }}
                        </strong>
                      </div>
                      <div v-if="hasFiniteSodium(item.nutrition.sodium_level)" class="nutri-zone-bar" aria-hidden="true">
                        <span class="zone-seg low"></span>
                        <span class="zone-seg mid"></span>
                        <span class="zone-seg high"></span>
                        <span
                          class="zone-marker"
                          :style="{ left: `${Math.max(2, Math.min(98, item.nutrition.sodium_level))}%` }"
                        ></span>
                      </div>
                    </div>

                    <p class="nutri-row">
                      <span class="nutri-k">{{ t.nutriEssenceLabel }}</span>
                      <span class="nutri-v">{{ item.nutrition.one_line_essence }}</span>
                    </p>
                    <p v-if="item.nutrition.digestion_tip" class="nutri-row">
                      <span class="nutri-k">{{ t.nutriTipLabel }}</span>
                      <span class="nutri-v is-tip">{{ item.nutrition.digestion_tip }}</span>
                    </p>

                    <div class="nutri-trust-footer">{{ lang === 'zh' ? '实验性本地 AI 估算' : 'Experimental local AI estimate' }}</div>
                  </div>

                  <!-- Inline 256-D Resonance Unfold Drawer (fully keyboard accessible) -->
                  <div v-if="expandedResonanceId === item.id" class="inline-resonance-drawer" @click.stop>
                    <div class="resonance-head">{{ t.resonanceTitle }}</div>
                    <p v-if="resonanceStatus(item.id) === 'loading'" class="resonance-empty">{{ t.loading }}</p>
                    <p v-else-if="resonanceStatus(item.id) === 'error'" class="resonance-empty resonance-error" role="alert">{{ t.failedOperation }}</p>
                    <p v-else-if="!resonanceItems(item.id).length" class="resonance-empty">{{ t.noSimilar }}</p>
                    <div v-else class="resonance-list">
                      <button
                        v-for="sim in resonanceItems(item.id)"
                        :key="sim.id"
                        type="button"
                        class="resonance-hit-btn"
                        @click="openResonanceHit(sim)"
                      >
                        <span class="res-arrow">→</span>
                        <span class="res-title">{{ sim.title || t.untitled }}</span>
                        <span class="res-score">{{ formatSimilarityScore(sim.similarity_score) }}</span>
                      </button>
                    </div>
                  </div>

                  <!-- 2px Optical Scroll & Dwell Completion Energy Bar -->
                  <div v-if="energyBarWidth(item) > 0" class="energy-bar-track" aria-hidden="true">
                    <span
                      class="energy-bar-fill"
                      :class="`fill-${digestionTier(item)}`"
                      :style="{ width: `${energyBarWidth(item)}%` }"
                    ></span>
                  </div>
                </div>
              </li>
            </template>
          </ul>
        </div>
      </div>

      <div class="drawer-empty" v-else-if="!recordsError">
        <p>{{ t.noRecords }}</p>
        <span class="empty-hint">{{ t.rawHint }}</span>
      </div>

      <div class="pagination" v-if="records.total !== null">
        <button
          v-if="records.hasMore"
          type="button"
          class="glass-pill-btn primary-btn full-width-btn"
          @click="$emit('load-more')"
          :disabled="recordsLoading"
          data-testid="load-more"
        >
          {{ recordsLoading ? t.loading : t.loadMore }}
        </button>
      </div>
    </aside>
  </transition>
</template>

<script setup>
import { ref, reactive, computed, watch, nextTick } from 'vue'
import { formatDwellDuration, isMediaConsumptionUrl, classifyDigestionTier } from '../dashboard-data.js'
import { safeExternalHttpUrl } from '../composables/useErrorFormatting.js'

const props = defineProps({
  open: { type: Boolean, default: false },
  records: { type: Object, required: true },
  isSample: { type: Boolean, default: false },
  recordsLoading: { type: Boolean, default: false },
  recordsError: { type: Boolean, default: false },
  actionError: { type: String, default: '' },
  hasActiveFilters: { type: Boolean, default: false },
  tags: { type: Array, default: () => [] },
  themeColor: { type: String, default: '#38bdf8' },
  highlightedId: { type: [Number, String], default: null },
  initialLens: { type: String, default: 'all' },
  resonanceMap: { type: Object, default: () => ({}) },
  resonanceLoadingId: { type: [Number, String], default: null },
  nutritionEnabled: { type: Boolean, default: false },
  nutritionLoadingId: { type: [Number, String], default: null },
  nutritionLoadingIds: { type: Object, default: () => ({}) },
  lang: { type: String, default: 'zh' },
  t: { type: Object, required: true },
})

const emit = defineEmits(['close', 'load-more', 'find-resonance', 'analyze-nutrition', 'curate-item', 'dismiss-error'])
const dialogRef = ref(null)

const CANONICAL_CURATION_CATEGORIES = ['Learning', 'Entertainment', 'News', 'Social', 'Tools', 'Shopping', 'Other']

const isGalleryWide = ref(false)
const activeLens = ref('all')
const selectedTags = ref([])
const showAllTags = ref(false)
const expandedResonanceId = ref(null)
const expandedNutritionId = ref(null)
const expandedCurationId = ref(null)
const curationTagsDraft = ref('')
const expandedSkims = reactive({})

defineExpose({
  focus() {
    dialogRef.value?.focus()
  },
})

function resetDrawerTransientState() {
  expandedResonanceId.value = null
  expandedNutritionId.value = null
  expandedCurationId.value = null
  curationTagsDraft.value = ''
  for (const key of Object.keys(expandedSkims)) delete expandedSkims[key]
}

watch(
  () => props.open,
  async isOpen => {
    if (isOpen) {
      activeLens.value = props.initialLens || 'all'
      selectedTags.value = []
      showAllTags.value = false
      resetDrawerTransientState()
      isGalleryWide.value = false
      await nextTick()
      scrollToHighlighted()
    } else {
      resetDrawerTransientState()
    }
  }
)

watch(
  () => props.initialLens,
  lens => {
    if (props.open && lens) activeLens.value = lens
  }
)

watch(
  () => [props.highlightedId, props.records.items.length],
  async () => {
    if (props.open && props.highlightedId) {
      await nextTick()
      scrollToHighlighted()
    }
  }
)

function scrollToRecordId(targetId) {
  if (targetId === null || targetId === undefined || !dialogRef.value) return
  const rawId = String(targetId)
  const safeId = typeof CSS !== 'undefined' && typeof CSS.escape === 'function'
    ? CSS.escape(rawId)
    : rawId
      .replace(/\0/g, '\uFFFD')
      .replace(/[\r\n\f]/g, ch => `\\${ch.codePointAt(0).toString(16)} `)
      .replace(/["\\]/g, '\\$&')
  const el = dialogRef.value.querySelector(`[data-record-id="${safeId}"]`)
  el?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
}

function scrollToHighlighted() {
  if (!props.highlightedId) return
  scrollToRecordId(props.highlightedId)
}

const safeUrl = url => safeExternalHttpUrl(url, { isSample: props.isSample })
const formatDwell = ms => formatDwellDuration(ms)
const formatSimilarityScore = score => (
  typeof score === 'number' && Number.isFinite(score) ? `${Math.round(score * 100)}%` : '—'
)
const isNutritionLoading = id => (
  Boolean(props.nutritionLoadingIds?.[id]) || (props.nutritionLoadingId !== null && String(props.nutritionLoadingId) === String(id))
)

async function openResonanceHit(sim) {
  const safe = safeUrl(sim?.url)
  if (safe) {
    window.open(safe, '_blank', 'noopener,noreferrer')
    return
  }
  if (sim?.id === null || sim?.id === undefined) return
  if (!visibleItems.value.some(it => String(it.id) === String(sim.id))) {
    if (props.records.items.some(it => String(it.id) === String(sim.id))) {
      activeLens.value = 'all'
      selectedTags.value = []
      await nextTick()
    }
  }
  scrollToRecordId(sim.id)
}

function itemTags(item) {
  const curated = Array.isArray(item?.curation?.custom_tags) ? item.curation.custom_tags : []
  const base = Array.isArray(item?.tags) ? item.tags : []
  const refined = Array.isArray(item?.nutrition?.refined_tags) ? item.nutrition.refined_tags : []
  const out = []
  const seen = new Set()
  for (const raw of [...curated, ...base, ...refined]) {
    if (typeof raw !== 'string') continue
    const clean = raw.trim()
    if (!clean) continue
    const key = clean.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    out.push(clean)
  }
  return out
}

function curatedCategoryLabel(item) {
  const cat = item?.curation?.custom_category
  if (!cat) return ''
  return props.t.curateCategories?.[cat] || cat
}

function hasManualCuration(item) {
  const c = item?.curation
  if (!c) return false
  return Boolean(c.custom_category || c.digestion_override || (Array.isArray(c.custom_tags) && c.custom_tags.length))
}

function toggleCurationPanel(item) {
  if (expandedCurationId.value === item.id) {
    expandedCurationId.value = null
    curationTagsDraft.value = ''
    return
  }
  expandedCurationId.value = item.id
  const existing = Array.isArray(item?.curation?.custom_tags) ? item.curation.custom_tags : []
  curationTagsDraft.value = existing.join(', ')
}

function onCurationTagsEnter(event, item) {
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  submitCustomTags(item)
}

function submitCustomTags(item) {
  const parsed = curationTagsDraft.value
    .split(/[,，\s#]+/)
    .map(s => s.trim())
    .filter(Boolean)
    .slice(0, 8)
  emit('curate-item', { item_id: item.id, custom_tags: parsed })
}

function nutritionQualityClass(nutrition) {
  if (!nutrition) return 'is-unanalyzed'
  if (nutrition.diet_quality === 'whole_food') return 'is-whole'
  if (nutrition.diet_quality === 'high_sodium') return 'is-sodium'
  return 'is-snack'
}

function nutritionButtonLabel(item) {
  if (isNutritionLoading(item.id)) return props.t.nutriTriggerLoading
  const q = item?.nutrition?.diet_quality
  if (q === 'whole_food') return props.t.nutriWholeFood
  if (q === 'high_sodium') return props.t.nutriHighSodium
  if (q === 'light_snack') return props.t.nutriLightSnack
  return props.t.nutriTriggerBtn
}

function resonanceStatus(id) {
  const entry = props.resonanceMap?.[id]
  if (entry && typeof entry === 'object' && !Array.isArray(entry)) return entry.status || 'idle'
  if (Array.isArray(entry)) return 'ready'
  if (props.resonanceLoadingId === id) return 'loading'
  return 'idle'
}

function resonanceItems(id) {
  const entry = props.resonanceMap?.[id]
  if (Array.isArray(entry)) return entry
  if (entry && typeof entry === 'object' && Array.isArray(entry.items)) return entry.items
  return []
}

function hasFiniteSodium(level) {
  return typeof level === 'number' && Number.isFinite(level) && level >= 0
}

function sodiumToneClass(level) {
  if (!hasFiniteSodium(level)) return 'sodium-unknown'
  if (level >= 60) return 'sodium-high'
  if (level <= 25) return 'sodium-low'
  return 'sodium-mid'
}

function sodiumSummaryText(level) {
  if (!hasFiniteSodium(level)) return '—'
  if (level >= 60) return `${level}/100 · ${props.t.nutriSodiumHigh}`
  if (level <= 25) return `${level}/100 · ${props.t.nutriSodiumLow}`
  return `${level}/100 · ${props.t.nutriSodiumMid}`
}

function onLensTablistKeydown(event) {
  const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End']
  if (!keys.includes(event.key)) return
  event.preventDefault()
  const list = lensOptions.value
  const idx = Math.max(0, list.findIndex(item => item.id === activeLens.value))
  let nextIdx = idx
  if (event.key === 'Home') nextIdx = 0
  else if (event.key === 'End') nextIdx = list.length - 1
  else if (event.key === 'ArrowRight') nextIdx = (idx + 1) % list.length
  else nextIdx = (idx - 1 + list.length) % list.length
  const nextId = list[nextIdx].id
  activeLens.value = nextId
  nextTick(() => {
    dialogRef.value?.querySelector(`[data-testid="drawer-lens-${nextId}"]`)?.focus()
  })
}

function onNutritionButtonClick(item) {
  if (item.nutrition) {
    expandedNutritionId.value = expandedNutritionId.value === item.id ? null : item.id
    return
  }
  expandedNutritionId.value = item.id
  emit('analyze-nutrition', item.id, false)
}

function dwellMsOf(item) {
  const v = Number(item?.attention?.total_dwell_ms)
  return Number.isFinite(v) && v > 0 ? v : 0
}

function scrollPctOf(item) {
  const v = item?.attention?.max_scroll_pct
  return typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : null
}

function visitsOf(item) {
  return Number(item?.attention?.visit_count || 0)
}

function digestionTier(item) {
  return classifyDigestionTier({
    url: item?.url || '',
    dwellMs: dwellMsOf(item),
    scrollPct: scrollPctOf(item),
    digestionOverride: item?.curation?.digestion_override || null,
  })
}

function tierBadgeText(item) {
  const tier = digestionTier(item)
  if (tier === 'continue') {
    const sc = scrollPctOf(item)
    return sc !== null ? props.t.tierContinueTag.replace('{pct}', Math.round(sc)) : ''
  }
  if (tier === 'deep' && isMediaConsumptionUrl(item?.url)) return props.t.tierMediaDeepTag || props.t.tierDeepTag
  return ''
}

function energyBarWidth(item) {
  if (isMediaConsumptionUrl(item?.url)) {
    const ms = dwellMsOf(item)
    if (ms >= 120_000) return 100
    if (ms > 0) return Math.min(85, Math.max(15, Math.round((ms / 120_000) * 100)))
    return 0
  }
  const sc = scrollPctOf(item)
  return sc !== null ? Math.min(100, sc) : 0
}

function hasAttentionMetrics(item) {
  return dwellMsOf(item) > 0 || scrollPctOf(item) !== null
}

function compactTelemetry(item) {
  const parts = []
  const dwell = formatDwell(dwellMsOf(item))
  const scroll = scrollPctOf(item)
  const media = isMediaConsumptionUrl(item?.url)
  const tier = digestionTier(item)
  const hasContinuePct = tier === 'continue' && scroll !== null
  if (dwell) parts.push(dwell)
  if (!hasContinuePct && !dwell && scroll !== null && scroll > 0 && (!media || scroll >= 80)) {
    parts.push(`${Math.round(scroll)}%`)
  }
  if (!parts.length && !hostnameOf(item.url)) {
    parts.push(item?.source === 'plugin' ? props.t.plugin : item?.source === 'import' ? props.t.imported : props.t.unknown)
  }
  return parts.join(' · ')
}

const tagFilteredItems = computed(() => {
  const list = props.records.items || []
  if (!selectedTags.value.length) return list
  return list.filter(it => {
    const tgs = itemTags(it)
    return selectedTags.value.some(sel => tgs.includes(sel))
  })
})

const lensItems = computed(() => {
  const list = props.records.items || []
  if (activeLens.value === 'starred') return list.filter(it => Boolean(it?.curation?.starred))
  if (activeLens.value === 'deep') return list.filter(it => digestionTier(it) === 'deep')
  if (activeLens.value === 'continue') return list.filter(it => digestionTier(it) === 'continue')
  if (activeLens.value === 'skim') return list.filter(it => digestionTier(it) === 'skim')
  if (activeLens.value === 'revisit') return list.filter(it => visitsOf(it) >= 2)
  return list
})

const visibleItems = computed(() => {
  const list = lensItems.value
  if (!selectedTags.value.length) return list
  return list.filter(it => {
    const tgs = itemTags(it)
    return selectedTags.value.some(sel => tgs.includes(sel))
  })
})

const totalLoadedDwellLabel = computed(() => {
  const sum = visibleItems.value.reduce((acc, it) => acc + dwellMsOf(it), 0)
  return sum > 0 ? formatDwell(sum) : ''
})

const hasMeasuredDwell = computed(() => tagFilteredItems.value.some(it => dwellMsOf(it) > 0))

const tierCounts = computed(() => {
  const items = tagFilteredItems.value
  let deep = 0, cont = 0, skim = 0, revisit = 0, steady = 0, starred = 0, unmeasured = 0
  for (const it of items) {
    const tier = digestionTier(it)
    if (tier === 'deep') deep++
    else if (tier === 'skim') skim++
    else if (tier === 'continue') { cont++; steady++ }
    else if (tier === 'steady') steady++
    else unmeasured++
    if (visitsOf(it) >= 2) revisit++
    if (it?.curation?.starred) starred++
  }
  return { all: items.length, starred, deep, continue: cont, skim, revisit, steady, unmeasured }
})

const tierPercents = computed(() => {
  const measuredTotal = tierCounts.value.deep + tierCounts.value.steady + tierCounts.value.skim
  if (measuredTotal <= 0) return { deep: 0, steady: 0, skim: 0 }
  return {
    deep: Math.round((tierCounts.value.deep / measuredTotal) * 100),
    steady: Math.round((tierCounts.value.steady / measuredTotal) * 100),
    skim: Math.round((tierCounts.value.skim / measuredTotal) * 100),
  }
})

const lensOptions = computed(() => {
  const base = [
    { id: 'all', label: props.t.lensAll, count: tierCounts.value.all, dot: null },
    { id: 'deep', label: props.t.lensDeep, count: tierCounts.value.deep, dot: null },
    { id: 'continue', label: props.t.lensContinue, count: tierCounts.value.continue, dot: null },
    { id: 'skim', label: props.t.lensShallow, count: tierCounts.value.skim, dot: null },
    { id: 'revisit', label: props.t.lensRevisit, count: tierCounts.value.revisit, dot: null },
  ]
  if (tierCounts.value.starred > 0 || activeLens.value === 'starred') {
    base.splice(1, 0, { id: 'starred', label: props.t.lensStarred, count: tierCounts.value.starred, dot: null })
  }
  return base
})

const tagStats = computed(() => {
  const counts = new Map()
  for (const it of lensItems.value) {
    for (const tg of new Set(itemTags(it))) {
      counts.set(tg, (counts.get(tg) || 0) + 1)
    }
  }
  if (activeLens.value === 'all') {
    for (const tg of props.tags || []) {
      if (!counts.has(tg)) counts.set(tg, 1)
    }
  }
  return [...counts.entries()]
    .map(([name, count], idx) => ({ name, count, idx }))
    .sort((a, b) => b.count - a.count || a.idx - b.idx)
    .slice(0, 24)
})

watch(activeLens, () => {
  showAllTags.value = false
  const validSet = new Set(tagStats.value.map(entry => entry.name))
  if (selectedTags.value.length) {
    selectedTags.value = selectedTags.value.filter(tg => validSet.has(tg))
  }
})

const displayedTags = computed(() => (
  showAllTags.value ? tagStats.value : tagStats.value.slice(0, 6)
))

function toggleTag(name) {
  const idx = selectedTags.value.indexOf(name)
  if (idx >= 0) selectedTags.value.splice(idx, 1)
  else selectedTags.value.push(name)
}

function contrastInkForHex(hex) {
  const clean = typeof hex === 'string' ? hex.trim().replace(/^#/, '') : ''
  if (!/^[0-9a-fA-F]{6}$/.test(clean)) return '#0f172a'
  const toLinear = v => {
    const c = v / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }
  const r = toLinear(parseInt(clean.slice(0, 2), 16))
  const g = toLinear(parseInt(clean.slice(2, 4), 16))
  const b = toLinear(parseInt(clean.slice(4, 6), 16))
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
  const vsWhite = 1.05 / (lum + 0.05)
  const vsDark = (lum + 0.05) / (0.0088 + 0.05)
  return vsDark >= vsWhite ? '#0f172a' : '#ffffff'
}

const activeAccentInk = computed(() => contrastInkForHex(props.themeColor))

function tagStyle(name) {
  if (!selectedTags.value.includes(name)) return {}
  return {
    color: activeAccentInk.value,
    borderColor: props.themeColor,
    backgroundColor: props.themeColor,
  }
}

function toggleResonance(id) {
  if (expandedResonanceId.value === id) {
    expandedResonanceId.value = null
    return
  }
  expandedResonanceId.value = id
  emit('find-resonance', id)
}

function onCardBodyClick(item, event) {
  if (digestionTier(item) === 'skim' && !event.target.closest('a, button, input')) {
    expandedSkims[item.id] = !expandedSkims[item.id]
  }
}

function hostnameOf(value) {
  try { return new URL(value).hostname.replace(/^www\./i, '') } catch { return '' }
}

function excerptOf(item) {
  const body = typeof item?.text === 'string' ? item.text.trim() : ''
  const title = typeof item?.title === 'string' ? item.title.trim() : ''
  if (!body || body === title) return ''
  return body.length > 220 ? body.slice(0, 220) : body
}

function dayKeyOf(ts) {
  if (typeof ts !== 'number' || !Number.isFinite(ts)) return 'unknown'
  const d = new Date(ts)
  if (!Number.isFinite(d.getTime())) return 'unknown'
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function shouldShowDateHeader(item, idx) {
  if (visibleItems.value.length <= 2) return false
  if (idx === 0) return true
  return dayKeyOf(item.ts) !== dayKeyOf(visibleItems.value[idx - 1].ts)
}

function dateChapterLabel(ts) {
  if (typeof ts !== 'number' || !Number.isFinite(ts)) return props.t.unknown
  const d = new Date(ts)
  if (!Number.isFinite(d.getTime())) return props.t.unknown
  const now = new Date()
  const isToday = dayKeyOf(ts) === dayKeyOf(now.getTime())
  const monthDay = props.lang === 'zh'
    ? `${d.getMonth() + 1}月${d.getDate()}日`
    : d.toLocaleDateString('en-GB', { month: 'short', day: 'numeric' })
  return isToday ? `${props.t.todayChapter} · ${monthDay}` : monthDay
}

function formatShortTime(value) {
  if (typeof value !== 'number' || !Number.isFinite(new Date(value).getTime())) return props.t.unknown
  const d = new Date(value)
  if (visibleItems.value.length > 2) {
    return d.toLocaleTimeString(props.lang === 'zh' ? 'zh-CN' : 'en-GB', { hour: '2-digit', minute: '2-digit' })
  }
  return d.toLocaleString(props.lang === 'zh' ? 'zh-CN' : 'en-GB')
}

function onKeydown(event) {
  if (event.key === 'Escape') {
    if (event.isComposing || event.keyCode === 229) return
    event.preventDefault()
    emit('close')
    return
  }
  if (event.key !== 'Tab' || !dialogRef.value) return
  const selector = 'button:not(:disabled):not([tabindex="-1"]), a[href]:not([tabindex="-1"]), input:not(:disabled):not([tabindex="-1"]), select:not(:disabled):not([tabindex="-1"]), textarea:not(:disabled):not([tabindex="-1"]), [tabindex="0"]'
  const focusable = [...dialogRef.value.querySelectorAll(selector)].filter(el => {
    if (el.getClientRects().length === 0) return false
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
</script>

<style scoped>
.drawer-overlay {
  position: fixed;
  inset: 0;
  background: var(--backdrop-scrim);
  z-index: 1000;
}

.drawer-panel {
  color-scheme: dark;
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  width: 500px;
  max-width: 94vw;
  height: 100dvh;
  box-sizing: border-box;
  z-index: 1001;
  border-radius: 22px 0 0 22px;
  border-left: 1px solid var(--hairline-strong);
  padding: 22px 22px 26px;
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
  scrollbar-width: thin;
  scrollbar-color: color-mix(in srgb, var(--text-tertiary) 45%, transparent) transparent;
  display: flex;
  flex-direction: column;
  gap: 18px;
  background: var(--glass-bg-elevated);
  box-shadow: var(--glass-shadow);
  outline: none;
  transition: width 0.34s var(--spring-out);
}
.light-mode .drawer-panel {
  color-scheme: light;
}
.drawer-panel::-webkit-scrollbar {
  width: 8px;
}
.drawer-panel::-webkit-scrollbar-track {
  background: transparent;
  margin: 6px 0;
}
.drawer-panel::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--text-tertiary) 42%, transparent);
  border-radius: 999px;
  border: 2px solid transparent;
  background-clip: padding-box;
}
.drawer-panel::-webkit-scrollbar-thumb:hover {
  background: color-mix(in srgb, var(--primary-color) 65%, var(--text-secondary));
  border: 2px solid transparent;
  background-clip: padding-box;
}

.drawer-panel.is-gallery-wide {
  width: min(840px, 94vw);
}

.drawer-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--hairline);
}

.drawer-title-cluster h3 {
  margin: 0;
  font-size: 1.08rem;
  font-weight: 660;
  letter-spacing: -0.015em;
  color: var(--text-primary);
}

.drawer-sub {
  margin: 4px 0 0;
  font-size: 0.77rem;
  color: var(--text-tertiary);
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.dwell-sum-dot {
  color: var(--ink-emerald);
  font-weight: 560;
}

.drawer-head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

/* Visually place Gallery Toggle to the left of Close while keeping Close first in DOM Tab order */
.gallery-toggle-btn {
  order: -1;
  padding: 6px 11px;
  font-size: 0.75rem;
}
.gallery-toggle-btn.active {
  color: var(--accent-ink);
  border-color: color-mix(in srgb, var(--primary-color) 48%, transparent);
  background: color-mix(in srgb, var(--primary-color) 12%, transparent);
}

.close-btn {
  width: 32px;
  height: 32px;
  padding: 0;
  justify-content: center;
  border-radius: 50%;
}

/* 1. Cognitive Digestion Cockpit */
.digestion-cockpit {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.digestion-spectrum-bar {
  height: 3px;
  width: 100%;
  border-radius: 999px;
  overflow: hidden;
  display: flex;
  gap: 2px;
  background: var(--glass-bg-subtle);
}

.spec-seg {
  height: 100%;
  transition: width 0.35s var(--spring-out);
}
.spec-seg.deep { background: #3fb68b; }
.spec-seg.steady { background: #6c8bb8; }
.spec-seg.skim { background: #c2a068; }

.lens-track {
  display: flex;
  flex-wrap: nowrap;
  gap: 2px;
  overflow-x: auto;
  scrollbar-width: none;
  border-bottom: 1px solid var(--hairline);
}
.lens-track::-webkit-scrollbar {
  display: none;
}

.lens-pill {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 7px 9px 8px;
  border-radius: 6px 6px 0 0;
  border: none;
  background: transparent;
  color: var(--text-tertiary);
  font: inherit;
  font-size: 0.75rem;
  font-weight: 480;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
  transition: color 0.16s ease, background-color 0.16s ease;
}

.lens-pill:hover {
  color: var(--text-primary);
  background: var(--glass-bg-subtle);
}

.lens-pill.active {
  color: var(--text-primary);
  font-weight: 600;
  background: transparent;
  box-shadow: inset 0 -1.5px 0 var(--text-primary);
}

.lens-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
}

.lens-count {
  font-size: 0.72rem;
  opacity: 0.62;
  font-variant-numeric: tabular-nums;
}

/* 2. Multi-Select Magnetic Tag Prism */
.drawer-section {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.section-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.section-title {
  font-size: 0.77rem;
  font-weight: 620;
  color: var(--text-secondary);
  margin: 0;
}

.tag-reset-btn {
  border: none;
  background: none;
  padding: 2px 6px;
  border-radius: 6px;
  color: var(--accent-ink);
  font: inherit;
  font-size: 0.73rem;
  font-weight: 580;
  cursor: pointer;
}
.tag-reset-btn:hover {
  background: color-mix(in srgb, var(--primary-color) 12%, transparent);
}

.tags-container {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.cyber-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 6px;
  border: 1px solid transparent;
  background: var(--glass-bg-subtle);
  color: var(--text-secondary);
  font: inherit;
  font-size: 0.75rem;
  font-weight: 480;
  line-height: 1.4;
  max-width: 100%;
  box-sizing: border-box;
  overflow-wrap: anywhere;
  text-align: left;
  cursor: pointer;
  transition: color 0.16s ease, border-color 0.16s ease, background-color 0.16s ease;
}

.cyber-tag:hover:not(.is-selected) {
  color: var(--text-primary);
  background: var(--glass-bg-hover);
}

.cyber-tag.is-selected {
  font-weight: 560;
}

.tag-label-text {
  min-width: 0;
  overflow-wrap: anywhere;
}

.tag-freq {
  font-size: 0.72rem;
  font-weight: 650;
  opacity: 0.82;
}

.tag-more-btn {
  padding: 4px 9px;
  border-radius: 8px;
  border: 1px dashed var(--hairline-strong);
  background: transparent;
  color: var(--text-tertiary);
  font: inherit;
  font-size: 0.73rem;
  cursor: pointer;
}
.tag-more-btn:hover {
  color: var(--text-primary);
}

/* 3. Nutrition-Weighted Stream & Dual-Column Gallery */
.drawer-content {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.lens-empty-state {
  margin: 8px 0;
  padding: 18px 14px;
  border-radius: 12px;
  border: 1px dashed var(--hairline-strong);
  color: var(--text-tertiary);
  font-size: 0.81rem;
  text-align: center;
}

.spatial-timeline {
  list-style: none;
  padding: 0;
  margin: 0;
  position: relative;
}

.spatial-timeline.gallery-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.chapter-divider {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 4px 6px;
}

.chapter-date {
  font-size: 0.72rem;
  font-weight: 560;
  letter-spacing: 0.015em;
  color: var(--text-tertiary);
  white-space: nowrap;
}

.chapter-line {
  flex: 1;
  height: 1px;
  background: var(--hairline);
}

.stream-item {
  position: relative;
}

.spatial-timeline:not(.gallery-grid) .stream-item {
  border-bottom: 1px solid var(--hairline);
}
.spatial-timeline:not(.gallery-grid) .stream-item:last-child {
  border-bottom: none;
}

.timeline-dot {
  display: none;
}

.timeline-card {
  position: relative;
  padding: 18px 20px;
  border-radius: 0;
  background: transparent;
  border: none;
  overflow: hidden;
  transition: background-color 0.18s ease, box-shadow 0.18s ease;
}

.spatial-timeline.gallery-grid .timeline-card {
  height: 100%;
  box-sizing: border-box;
  padding: 20px;
  border-radius: 12px;
  border: 1px solid var(--hairline);
  background: var(--glass-bg-subtle);
}

.stream-item.tier-deep .timeline-card {
  box-shadow: inset 2px 0 0 #3fb68b;
}

/* Compact folded skim silhouette so quick distractions stay quiet */
.stream-item.tier-skim:not(.is-skim-expanded) .timeline-card {
  padding-top: 13px;
  padding-bottom: 13px;
  opacity: 0.76;
  cursor: pointer;
}
.stream-item.tier-skim:not(.is-skim-expanded) .timeline-card:hover {
  opacity: 1;
}

.stream-item.is-highlighted .timeline-card {
  background: color-mix(in srgb, var(--primary-color) 6%, transparent);
  box-shadow: inset 2px 0 0 var(--primary-color);
}

.timeline-card:hover {
  background: var(--glass-bg-subtle);
}

.timeline-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
  flex-wrap: wrap;
}

.meta-left,
.meta-right {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
}

.meta-sep {
  color: var(--text-tertiary);
  opacity: 0.48;
  font-size: 0.72rem;
  margin-right: 4px;
}

.row-action-secondary {
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.16s ease, color 0.16s ease, background-color 0.16s ease;
}
.timeline-card:hover .row-action-secondary,
.timeline-card:focus-within .row-action-secondary,
.row-action-secondary:focus-visible,
.row-action-secondary.active,
.row-action-secondary.is-starred {
  opacity: 1;
  pointer-events: auto;
}
@media (hover: none) {
  .row-action-secondary {
    opacity: 0.72;
    pointer-events: auto;
  }
}

.spatial-timeline.gallery-grid .timeline-meta {
  flex-wrap: nowrap;
  min-width: 0;
}
.spatial-timeline.gallery-grid .meta-left {
  flex-wrap: nowrap;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  padding-right: 26px;
}
.spatial-timeline.gallery-grid .meta-left .domain-chip {
  overflow: hidden;
  text-overflow: ellipsis;
}
@media (hover: hover) {
  .spatial-timeline.gallery-grid .meta-right {
    position: absolute;
    top: 12px;
    right: 12px;
    z-index: 2;
    flex-wrap: nowrap;
    padding: 3px 6px;
    border-radius: 999px;
    background: transparent;
    border: 1px solid transparent;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.16s ease, background-color 0.16s ease, border-color 0.16s ease;
  }
  .spatial-timeline.gallery-grid .meta-right:has(.is-starred) {
    opacity: 1;
    pointer-events: none;
    padding: 2px;
  }
  .spatial-timeline.gallery-grid .timeline-card:not(:hover):not(:focus-within) .meta-right .row-action-secondary:not(.is-starred) {
    opacity: 0;
    pointer-events: none;
  }
  .spatial-timeline.gallery-grid .timeline-card:hover .meta-right .row-action-secondary,
  .spatial-timeline.gallery-grid .timeline-card:focus-within .meta-right .row-action-secondary,
  .spatial-timeline.gallery-grid .meta-right .row-action-secondary:focus-visible {
    opacity: 1;
    pointer-events: auto;
  }
  .spatial-timeline.gallery-grid .timeline-card:hover .meta-right,
  .spatial-timeline.gallery-grid .timeline-card:focus-within .meta-right {
    opacity: 1;
    pointer-events: auto;
    padding: 3px 6px;
    background: var(--glass-bg-elevated);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border-color: var(--hairline-strong);
    box-shadow: 0 4px 12px -4px rgba(0, 0, 0, 0.32);
  }
}

.time,
.domain-chip {
  font-size: 0.72rem;
  color: var(--text-tertiary);
}

.tier-pill {
  font-size: 0.72rem;
  font-weight: 560;
  padding: 1px 6px;
  border-radius: 5px;
  margin-left: 2px;
}
.tier-pill.pill-deep {
  color: var(--ink-emerald);
  background: rgba(63, 182, 139, 0.10);
}
.tier-pill.pill-continue {
  color: var(--text-secondary);
  background: var(--glass-bg-subtle);
}
.tier-pill.pill-skim {
  color: var(--ink-amber);
  background: rgba(194, 160, 104, 0.12);
}

.telemetry-readout {
  font-size: 0.72rem;
  font-weight: 540;
  color: var(--text-tertiary);
  font-variant-numeric: tabular-nums;
}

.resonance-spark-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 6px;
  border-radius: var(--radius-sm);
  border: none;
  background: transparent;
  color: var(--text-tertiary);
  font: inherit;
  font-size: 0.72rem;
  font-weight: 540;
  cursor: pointer;
  transition: color 0.16s ease, background-color 0.16s ease;
}

.resonance-spark-btn:hover,
.resonance-spark-btn.active {
  color: var(--accent-ink);
  background: color-mix(in srgb, var(--primary-color) 11%, transparent);
}

/* Inline 256-D Semantic Resonance Sub-Drawer */
.inline-resonance-drawer {
  margin: 6px 0 8px;
  padding: 8px 10px;
  border-radius: 9px;
  background: var(--glass-bg-subtle);
  border: 1px solid color-mix(in srgb, var(--primary-color) 30%, var(--hairline));
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.resonance-head {
  font-size: 0.72rem;
  font-weight: 630;
  color: var(--accent-ink);
}

.resonance-empty {
  margin: 0;
  font-size: 0.73rem;
  color: var(--text-tertiary);
}

.resonance-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.resonance-hit-btn {
  display: flex;
  align-items: baseline;
  gap: 6px;
  width: 100%;
  padding: 4px 6px;
  margin-left: -6px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-primary);
  font: inherit;
  font-size: 0.76rem;
  text-align: left;
  cursor: pointer;
}
.resonance-hit-btn:hover {
  background: var(--glass-bg-subtle);
  color: var(--accent-ink);
}
.res-arrow {
  color: var(--accent-ink);
  font-size: 0.74rem;
}
.res-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.res-score {
  font-size: 0.72rem;
  color: var(--text-tertiary);
  flex-shrink: 0;
}

.title {
  display: block;
  font-size: 0.92rem;
  font-weight: 500;
  line-height: 1.48;
  text-wrap: balance;
  color: var(--text-primary);
  text-decoration: none;
  overflow-wrap: anywhere;
}
a.title:hover {
  color: var(--accent-ink);
}

.record-excerpt {
  margin: 6px 0 0;
  font-size: 0.8125rem;
  line-height: 1.62;
  color: var(--text-secondary);
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  overflow: hidden;
}

.card-inline-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 9px;
}

.mini-item-tag {
  font-size: 0.72rem;
  padding: 0;
  border-radius: 0;
  color: var(--text-tertiary);
  background: transparent;
  max-width: 100%;
  box-sizing: border-box;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mini-item-tag.matched {
  color: var(--accent-ink);
  font-weight: 580;
  background: transparent;
}

/* Whisper Optical Completion Energy Bar */
.energy-bar-track {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 1.5px;
  background: transparent;
}

.energy-bar-fill {
  display: block;
  height: 100%;
  opacity: 0.52;
  border-radius: 0 2px 2px 0;
  background: #6c8bb8;
}
.energy-bar-fill.fill-deep {
  background: #3fb68b;
}
.energy-bar-fill.fill-skim {
  background: #c2a068;
}

.drawer-alert {
  margin: 0;
  padding: 11px 14px;
  border-radius: var(--radius-md);
  border: 1px solid color-mix(in srgb, var(--ink-rose) 42%, transparent);
  background: color-mix(in srgb, var(--ink-rose) 10%, transparent);
  color: var(--ink-rose);
  font-size: 0.83rem;
}
.drawer-action-alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.alert-dismiss-btn {
  border: none;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 0.76rem;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  padding: 2px 6px;
}
.alert-dismiss-btn:hover {
  text-decoration: underline;
}

.drawer-loading,
.drawer-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 48px 18px;
  text-align: center;
  color: var(--text-secondary);
}
.drawer-skeletons {
  align-items: stretch;
  justify-content: flex-start;
  padding: 4px 0;
  gap: 12px;
  text-align: left;
}
.sr-only-text {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
}
.skeleton-row {
  padding: 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--hairline);
  background: var(--input-bg);
  display: flex;
  flex-direction: column;
  gap: 9px;
}
.skel-line {
  border-radius: var(--radius-sm);
}
.skel-meta {
  width: 42%;
  height: 10px;
}
.skel-title {
  width: 82%;
  height: 14px;
}
.skel-body {
  width: 68%;
  height: 10px;
}

.empty-hint {
  font-size: 0.78rem;
  color: var(--text-tertiary);
}

.orbital-spinner {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  border: 2px solid var(--hairline-strong);
  border-top-color: var(--primary-color);
  animation: spin 0.85s linear infinite;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

.full-width-btn {
  width: 100%;
  justify-content: center;
  padding: 10px 16px;
}

.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.26s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}

.slide-enter-active,
.slide-leave-active {
  transition: transform 0.32s cubic-bezier(0.22, 1, 0.36, 1);
}
.slide-enter-from,
.slide-leave-to {
  transform: translateX(100%);
}

.lens-pill:focus-visible,
.cyber-tag:focus-visible,
.tag-more-btn:focus-visible,
.tag-reset-btn:focus-visible,
.resonance-spark-btn:focus-visible,
.nutrition-spark-btn:focus-visible,
.resonance-hit-btn:focus-visible,
a.title:focus-visible {
  outline: 2px solid var(--primary-color);
  outline-offset: 2px;
}

.nutrition-spark-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 7px;
  border-radius: 999px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: 0.72rem;
  font-weight: 580;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.16s ease, color 0.16s ease;
}
.nutrition-spark-btn .nutri-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
}
.nutrition-spark-btn.is-whole {
  background: rgba(63, 182, 139, 0.10);
  color: var(--ink-emerald);
}
.nutrition-spark-btn.is-snack {
  background: rgba(108, 139, 184, 0.12);
  color: var(--text-secondary);
}
.nutrition-spark-btn.is-sodium {
  background: rgba(217, 104, 104, 0.12);
  color: #d96868;
}
.light-mode .nutrition-spark-btn.is-sodium {
  color: #c04545;
}
.nutrition-spark-btn:hover,
.nutrition-spark-btn.active {
  background: var(--glass-bg-hover);
  color: var(--text-primary);
}

/* Clean Editorial Information Nutrition Facts Label */
.inline-nutrition-card {
  margin-top: 12px;
  padding: 12px 14px 10px;
  border-radius: 0 0 8px 8px;
  background: var(--glass-bg-subtle);
  border: none;
  border-top: 2px solid var(--text-primary);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.nutri-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--hairline-strong);
}
.nutri-title-group {
  display: inline-flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
}
.nutri-heading {
  font-size: 0.82rem;
  font-weight: 680;
  letter-spacing: -0.01em;
  color: var(--text-primary);
}
.nutri-exp-pill {
  font-size: 0.72rem;
  color: var(--text-tertiary);
}
.nutri-empty-telemetry {
  margin: 0;
  padding-bottom: 4px;
  font-size: 0.73rem;
  color: var(--text-tertiary);
  border-bottom: 1px solid var(--hairline);
}
.nutri-macro-grid {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding-bottom: 7px;
  border-bottom: 1px solid var(--hairline);
}
.nutri-macro-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  font-size: 0.75rem;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--hairline);
}
.nutri-sodium-row {
  border-bottom: none;
  padding-bottom: 0;
}
.nutri-macro-k {
  color: var(--text-secondary);
}
.nutri-macro-v {
  font-weight: 620;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}
.nutri-macro-v.sodium-low {
  color: #3fb68b;
}
.light-mode .nutri-macro-v.sodium-low {
  color: #177352;
}
.nutri-macro-v.sodium-mid {
  color: #c2a068;
}
.light-mode .nutri-macro-v.sodium-mid {
  color: #8a6b32;
}
.nutri-macro-v.sodium-high {
  color: #d96868;
}
.light-mode .nutri-macro-v.sodium-high {
  color: #c04545;
}
.nutri-macro-v.sodium-unknown {
  color: var(--text-tertiary);
}
.nutri-zone-bar {
  position: relative;
  display: grid;
  grid-template-columns: 25fr 35fr 40fr;
  gap: 2px;
  height: 5px;
  border-radius: 999px;
  overflow: visible;
  margin-top: 3px;
}
.zone-seg {
  height: 100%;
  border-radius: 999px;
}
.zone-seg.low { background: rgba(63, 182, 139, 0.52); }
.zone-seg.mid { background: rgba(194, 160, 104, 0.52); }
.zone-seg.high { background: rgba(217, 104, 104, 0.58); }
.zone-marker {
  position: absolute;
  top: 50%;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  transform: translate(-50%, -50%);
  background: var(--text-primary);
  border: 2px solid var(--glass-bg-elevated);
}
.resonance-error {
  color: var(--ink-rose);
}
.nutri-refresh-btn {
  border: 1px solid var(--hairline-strong);
  background: transparent;
  color: var(--text-secondary);
  border-radius: 999px;
  padding: 2px 8px;
  font: inherit;
  font-size: 0.72rem;
  cursor: pointer;
}
.nutri-refresh-btn:hover:not(:disabled) {
  border-color: var(--primary-color);
  color: var(--text-primary);
}
.nutri-row {
  margin: 0;
  font-size: 0.77rem;
  line-height: 1.5;
  color: var(--text-primary);
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  column-gap: 8px;
  align-items: baseline;
}
.nutri-k {
  flex-shrink: 0;
  font-size: 0.72rem;
  font-weight: 640;
  color: var(--text-secondary);
}
.nutri-v.is-tip {
  color: var(--text-secondary);
}
.nutri-trust-footer {
  padding-top: 6px;
  border-top: 1px solid var(--hairline);
  font-size: 0.72rem;
  color: var(--text-tertiary);
}

.stream-item.is-starred-card .timeline-card {
  box-shadow: inset 2px 0 0 #c2a068;
}

.curated-cat-chip {
  font-size: 0.72rem;
  font-weight: 560;
  padding: 1px 6px;
  border-radius: 5px;
  color: var(--accent-ink);
  background: color-mix(in srgb, var(--primary-color) 11%, transparent);
}

.mark-digested-btn,
.curate-spark-btn,
.star-gem-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 2px 5px;
  border-radius: var(--radius-sm);
  border: none;
  background: transparent;
  color: var(--text-tertiary);
  font: inherit;
  font-size: 0.72rem;
  font-weight: 500;
  cursor: pointer;
  transition: opacity 0.18s ease, color 0.16s ease, background-color 0.16s ease;
}

.mark-digested-btn {
  color: var(--text-tertiary);
  background: transparent;
}
.mark-digested-btn:hover {
  color: var(--ink-emerald);
  background: rgba(63, 182, 139, 0.10);
}

.curate-spark-btn:hover,
.curate-spark-btn.active {
  color: var(--accent-ink);
  background: color-mix(in srgb, var(--primary-color) 11%, transparent);
}

.star-gem-btn {
  padding: 2px 5px;
  font-size: 0.8rem;
  line-height: 1.1;
}
.star-gem-btn:hover {
  color: var(--ink-amber);
  background: rgba(251, 191, 36, 0.1);
}
.star-gem-btn.is-starred {
  color: var(--ink-amber);
  background: rgba(251, 191, 36, 0.13);
}

.mark-digested-btn:focus-visible,
.curate-spark-btn:focus-visible,
.star-gem-btn:focus-visible {
  outline: 2px solid var(--primary-color);
  outline-offset: 2px;
}

.inline-curation-card {
  margin-top: 8px;
  padding: 9px 11px;
  border-radius: 10px;
  background: var(--glass-bg-subtle);
  border: 1px solid color-mix(in srgb, var(--primary-color) 28%, var(--hairline));
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.curation-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.curation-label {
  font-size: 0.72rem;
  font-weight: 620;
  color: var(--text-secondary);
}

.curation-digest-action {
  border: 1px solid var(--hairline-strong);
  background: transparent;
  color: var(--text-secondary);
  border-radius: 999px;
  padding: 1px 8px;
  font: inherit;
  font-size: 0.72rem;
  cursor: pointer;
}
.curation-digest-action:hover {
  color: var(--accent-ink);
  border-color: var(--primary-color);
}

.curation-cat-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.curation-cat-pill {
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--hairline);
  background: var(--input-bg);
  color: var(--text-secondary);
  font: inherit;
  font-size: 0.72rem;
  font-weight: 540;
  cursor: pointer;
  transition: all 0.15s ease;
}
.curation-cat-pill:hover {
  color: var(--text-primary);
  border-color: var(--hairline-strong);
}
.curation-cat-pill.active {
  color: var(--active-accent-ink, #0f172a);
  font-weight: 620;
  background: var(--primary-color);
  border-color: var(--primary-color);
}

.curation-tags-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.curation-tags-input {
  flex: 1;
  min-width: 0;
  padding: 4px 8px;
  border-radius: 7px;
  border: 1px solid var(--hairline-strong);
  background: var(--input-bg);
  color: var(--text-primary);
  font: inherit;
  font-size: 0.74rem;
}

.curation-tags-save {
  padding: 4px 9px;
  border-radius: 7px;
  border: 1px solid color-mix(in srgb, var(--primary-color) 42%, transparent);
  background: color-mix(in srgb, var(--primary-color) 14%, transparent);
  color: var(--accent-ink);
  font: inherit;
  font-size: 0.72rem;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.curation-tags-save:hover {
  background: color-mix(in srgb, var(--primary-color) 22%, transparent);
}

@media (max-width: 840px) {
  .drawer-panel.is-gallery-wide {
    width: min(760px, 96vw);
  }
}
@media (max-width: 600px) {
  .spatial-timeline.gallery-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .gallery-toggle-btn {
    display: none;
  }
}
</style>
