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
      <div v-if="showCrossPageNotice" class="drawer-notice" role="status" data-testid="drawer-crosspage-notice">
        <span>{{ t.crossPageNotFound }}</span>
      </div>

      <!-- Pinned Cognitive Digestion Spectrum Bar + Single-Row Lens Switcher -->
      <div v-if="records.items.length" class="digestion-cockpit">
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

      <!-- Dedicated Scrollable Body (keeps header, lens tabs, pagination, and glass bevel rim pinned) -->
      <div ref="scrollBodyRef" class="drawer-scroll-body" data-testid="drawer-scroll-body">
        <div class="drawer-loading drawer-skeletons" v-if="recordsLoading && !records.items.length" role="status" :aria-label="t.loading">
          <span class="sr-only-text">{{ t.loading }}</span>
          <div v-for="n in 4" :key="n" class="skeleton-row" aria-hidden="true">
            <div class="skel-line skel-meta skeleton-shimmer"></div>
            <div class="skel-line skel-title skeleton-shimmer"></div>
            <div class="skel-line skel-body skeleton-shimmer"></div>
          </div>
        </div>

        <div class="drawer-content" v-else-if="records.items.length">
          <!-- Multi-Select Magnetic Tag Prism (heading omitted unless tags are actively selected) -->
          <div class="drawer-section" v-if="tagStats.length">
            <div v-if="selectedTags.length" class="section-head-row">
              <h4 class="section-title">{{ t.kwTitle }}</h4>
              <button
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

          <!-- Nutrition-Weighted Stream / Dual-Column Knowledge Gallery -->
          <div
            id="drawer-records-tabpanel"
            role="tabpanel"
            :aria-labelledby="`drawer-lens-tab-${activeLens}`"
            class="drawer-section timeline-section"
          >
            <p v-if="!visibleEntries.length" class="lens-empty-state">{{ t.lensEmptyHint }}</p>

            <ul
              v-else
              class="spatial-timeline"
              :class="{ 'gallery-grid': isGalleryWide }"
            >
              <template v-for="(row, idx) in visibleEntries" :key="row.item.id">
                <!-- Subtle Date Chapter Divider in Single-Column Stream -->
                <li
                  v-if="!isGalleryWide && shouldShowDateHeader(row.item, idx)"
                  class="chapter-divider"
                  aria-hidden="true"
                >
                  <span class="chapter-date">{{ dateChapterLabel(row.item.ts) }}</span>
                  <span class="chapter-line"></span>
                </li>

                <li
                  class="stream-item"
                  :class="[
                    `tier-${row.tier}`,
                    {
                      'is-highlighted': highlightedId && Number(row.item.id) === Number(highlightedId),
                      'is-skim-expanded': expandedSkims[row.item.id],
                      'is-starred-card': Boolean(row.item.curation?.starred),
                    },
                  ]"
                  :data-record-id="row.item.id"
                  data-testid="record-row"
                >
                  <div v-if="!isGalleryWide" class="timeline-dot" :class="`dot-${row.tier}`" aria-hidden="true"></div>

                  <div class="timeline-card" @click="onCardBodyClick(row, $event)">
                    <!-- 1. Top Meta Row (Domain, Dwell/Scroll, Time, Status Pill) -->
                    <div class="timeline-meta">
                      <div class="meta-left">
                        <span v-if="row.hostname" class="domain-chip">{{ row.hostname }}</span>
                        <span v-if="row.telemetry" class="telemetry-readout">
                          <span v-if="row.hostname" class="meta-sep" aria-hidden="true">·</span>{{ row.telemetry }}
                        </span>
                        <span class="meta-sep" v-if="row.hostname || row.telemetry" aria-hidden="true">·</span>
                        <time class="time">{{ formatShortTime(row.item.ts) }}</time>
                        <span v-if="row.tierBadge" class="tier-pill" :class="`pill-${row.tier}`">
                          {{ row.tierBadge }}
                        </span>
                        <span
                          v-if="row.curatedCategory"
                          class="curated-cat-chip"
                          data-testid="curated-cat-badge"
                        >{{ row.curatedCategory }}</span>
                      </div>
                    </div>

                    <!-- 2. Main Canonical Record Title (Leads Visual Hierarchy) -->
                    <a
                      v-if="row.safeHref"
                      :href="row.safeHref"
                      target="_blank"
                      rel="noopener noreferrer"
                      class="title"
                    >{{ row.item.title || t.untitled }}</a>
                    <span v-else class="title">{{ row.item.title || t.untitled }}</span>

                    <!-- 3. Excerpt -->
                    <p
                      v-if="row.excerpt && (row.tier !== 'skim' || expandedSkims[row.item.id] || isGalleryWide)"
                      class="record-excerpt"
                    >{{ row.excerpt }}</p>

                    <!-- 4. Inline Item Tags -->
                    <div v-if="row.tags.length && row.tier !== 'skim'" class="card-inline-tags">
                      <span
                        v-for="tg in row.tags.slice(0, 5)"
                        :key="tg"
                        class="mini-item-tag"
                        :class="{ matched: selectedTags.includes(tg) }"
                      >#{{ tg }}</span>
                    </div>

                    <!-- 5. Dedicated Static Card Footer Actions (Always Clickable, Zero Overlap) -->
                    <div class="meta-right card-footer-actions">
                      <button
                        v-if="row.tier === 'continue'"
                        type="button"
                        class="mark-digested-btn row-action-secondary"
                        :disabled="maintenance || isCurating(row.item.id)"
                        data-testid="mark-digested-btn"
                        @click.stop="$emit('curate-item', { item_id: row.item.id, digestion_override: 'deep' })"
                      >{{ isCurating(row.item.id) ? t.curateSavingBtn : t.markDigestedBtn }}</button>
                      <button
                        v-if="row.tier !== 'skim' && (row.item.nutrition || nutritionEnabled)"
                        type="button"
                        class="nutrition-spark-btn row-action-secondary"
                        :class="[
                          nutritionQualityClass(row.item.nutrition),
                          { active: expandedNutritionId === row.item.id || Boolean(row.item.nutrition) },
                        ]"
                        :disabled="maintenance"
                        @click.stop="onNutritionButtonClick(row.item)"
                        :title="t.nutriCardTitle"
                        data-testid="nutrition-trigger"
                      >
                        <span class="nutri-dot"></span>
                        <span>{{ nutritionButtonLabel(row.item) }}</span>
                      </button>
                      <button
                        type="button"
                        class="resonance-spark-btn row-action-secondary"
                        :class="{ active: expandedResonanceId === row.item.id }"
                        :disabled="maintenance"
                        @click.stop="toggleResonance(row.item.id)"
                        :title="t.resonanceTitle"
                      >
                        <svg viewBox="0 0 24 24" width="12" height="12" stroke="currentColor" stroke-width="2" fill="none">
                          <circle cx="6" cy="12" r="2.2" />
                          <circle cx="18" cy="6" r="2.2" />
                          <circle cx="18" cy="18" r="2.2" />
                          <path d="M8 11l8-4M8 13l8 4" />
                        </svg>
                        <span>{{ isResonanceLoading(row.item.id) ? t.resonanceLoading : t.resonanceBtn }}</span>
                      </button>
                      <button
                        v-if="row.tier !== 'skim' || expandedSkims[row.item.id] || expandedCurationId === row.item.id"
                        type="button"
                        class="curate-spark-btn row-action-secondary"
                        :class="{ active: expandedCurationId === row.item.id || row.hasManualCuration }"
                        :disabled="maintenance"
                        :title="t.curateBtn"
                        data-testid="curate-item-toggle"
                        @click.stop="toggleCurationPanel(row.item)"
                      >{{ t.curateBtn }}</button>
                      <button
                        type="button"
                        class="star-gem-btn row-action-secondary"
                        :class="{ 'is-starred': Boolean(row.item.curation?.starred) }"
                        :disabled="maintenance || isCurating(row.item.id)"
                        :aria-pressed="Boolean(row.item.curation?.starred)"
                        :title="row.item.curation?.starred ? t.unstarBtnTitle : t.starBtnTitle"
                        data-testid="star-item-btn"
                        @click.stop="$emit('curate-item', { item_id: row.item.id, starred: !row.item.curation?.starred })"
                      >{{ row.item.curation?.starred ? '★' : '☆' }}</button>
                    </div>

                    <!-- Inline Human Taste Curation Panel (fully keyboard accessible) -->
                    <div
                      v-if="expandedCurationId === row.item.id"
                      class="inline-curation-card"
                      data-testid="curation-panel"
                      @click.stop
                    >
                      <div class="curation-head-row">
                        <span class="curation-label">{{ t.curateCatLabel }}</span>
                        <span v-if="isCurateSaved(row.item.id)" class="curation-saved-chip" role="status" data-testid="curation-saved-msg">
                          ✓ {{ t.curateSavedMsg }}
                        </span>
                        <button
                          v-if="row.tier === 'continue'"
                          type="button"
                          class="curation-digest-action"
                          :disabled="maintenance || isCurating(row.item.id)"
                          data-testid="dismiss-continue-btn"
                          @click.stop="$emit('curate-item', { item_id: row.item.id, digestion_override: 'dismissed' })"
                        >{{ t.dismissContinueBtn }}</button>
                        <button
                          v-else-if="row.item.curation?.digestion_override"
                          type="button"
                          class="curation-digest-action"
                          :disabled="maintenance || isCurating(row.item.id)"
                          data-testid="reset-digestion-btn"
                          @click.stop="$emit('curate-item', { item_id: row.item.id, clear_digestion_override: true })"
                        >{{ t.resetDigestionBtn }}</button>
                      </div>
                      <div class="curation-cat-pills">
                        <button
                          type="button"
                          class="curation-cat-pill"
                          :class="{ active: !row.item.curation?.custom_category }"
                          :disabled="maintenance || isCurating(row.item.id)"
                          data-testid="curate-cat-auto"
                          @click.stop="$emit('curate-item', { item_id: row.item.id, clear_custom_category: true })"
                        >{{ t.curateCatAuto }}</button>
                        <button
                          v-for="catKey in CANONICAL_CURATION_CATEGORIES"
                          :key="catKey"
                          type="button"
                          class="curation-cat-pill"
                          :class="{ active: row.item.curation?.custom_category === catKey }"
                          :disabled="maintenance || isCurating(row.item.id)"
                          :data-testid="`curate-cat-${catKey}`"
                          @click.stop="$emit('curate-item', { item_id: row.item.id, custom_category: catKey })"
                        >{{ t.curateCategories?.[catKey] || catKey }}</button>
                      </div>
                      <div class="curation-tags-row">
                        <input
                          v-model="curationTagsDraft"
                          type="text"
                          class="curation-tags-input"
                          :disabled="maintenance || isCurating(row.item.id)"
                          :placeholder="t.curateTagsPlaceholder"
                          data-testid="curate-tags-input"
                          @keydown.enter="onCurationTagsEnter($event, row.item)"
                        />
                        <button
                          type="button"
                          class="curation-tags-save"
                          :disabled="maintenance || isCurating(row.item.id)"
                          data-testid="curate-tags-save"
                          @click.stop="submitCustomTags(row.item)"
                        >{{ isCurating(row.item.id) ? t.curateSavingBtn : t.curateSaveTags }}</button>
                      </div>
                    </div>

                    <!-- Signature FDA × Apple App Privacy Information Nutrition Facts Label -->
                    <div
                      v-if="expandedNutritionId === row.item.id && row.item.nutrition"
                      class="inline-nutrition-card"
                      data-testid="nutrition-facts-card"
                      @click.stop
                    >
                      <div class="nutri-card-head">
                        <div class="nutri-title-group">
                          <strong class="nutri-heading">{{ t.nutriCardTitle }}</strong>
                          <span class="nutri-exp-pill">{{ formatNutritionModelLabel(row.item.nutrition.model) }}</span>
                        </div>
                        <button
                          v-if="nutritionEnabled"
                          type="button"
                          class="nutri-refresh-btn"
                          :disabled="maintenance || isNutritionLoading(row.item.id)"
                          @click.stop="$emit('analyze-nutrition', row.item.id, true)"
                        >{{ isNutritionLoading(row.item.id) ? t.nutriTriggerLoading : t.nutriReanalyzeBtn }}</button>
                      </div>

                      <div class="nutri-macro-grid">
                        <p v-if="!row.hasAttention" class="nutri-empty-telemetry">
                          {{ lang === 'zh' ? '导入记录 · 无停留数据' : 'Imported record · no dwell data' }}
                        </p>
                        <template v-else>
                          <div v-if="row.dwellMs > 0" class="nutri-macro-row">
                            <span class="nutri-macro-k">{{ t.nutriMeasuredDwell }}</span>
                            <strong class="nutri-macro-v">{{ formatDwell(row.dwellMs) }}</strong>
                          </div>
                          <div v-if="row.scrollPct !== null" class="nutri-macro-row">
                            <span class="nutri-macro-k">{{ t.nutriScrollDepth }}</span>
                            <strong class="nutri-macro-v">{{ Math.round(row.scrollPct) }}%</strong>
                          </div>
                        </template>
                        <div class="nutri-macro-row nutri-sodium-row">
                          <span class="nutri-macro-k">{{ t.nutriSodiumLabel }}</span>
                          <strong class="nutri-macro-v" :class="sodiumToneClass(row.item.nutrition.sodium_level)">
                            {{ sodiumSummaryText(row.item.nutrition.sodium_level) }}
                          </strong>
                        </div>
                        <div v-if="hasFiniteSodium(row.item.nutrition.sodium_level)" class="nutri-zone-bar" aria-hidden="true">
                          <span class="zone-seg low"></span>
                          <span class="zone-seg mid"></span>
                          <span class="zone-seg high"></span>
                          <span
                            class="zone-marker"
                            :style="{ left: `${Math.max(2, Math.min(98, row.item.nutrition.sodium_level))}%` }"
                          ></span>
                        </div>
                      </div>

                      <p class="nutri-row">
                        <span class="nutri-k">{{ t.nutriEssenceLabel }}</span>
                        <span class="nutri-v">{{ row.item.nutrition.one_line_essence }}</span>
                      </p>
                      <p v-if="row.item.nutrition.digestion_tip" class="nutri-row">
                        <span class="nutri-k">{{ t.nutriTipLabel }}</span>
                        <span class="nutri-v is-tip">{{ row.item.nutrition.digestion_tip }}</span>
                      </p>

                      <div class="nutri-trust-footer">{{ lang === 'zh' ? '实验性本地 AI 估算' : 'Experimental local AI estimate' }}</div>
                    </div>

                    <!-- Inline 256-D Resonance Unfold Drawer (fully keyboard accessible, with inline Retry) -->
                    <div v-if="expandedResonanceId === row.item.id" class="inline-resonance-drawer" @click.stop>
                      <div class="resonance-head">{{ t.resonanceTitle }}</div>
                      <p v-if="resonanceStatus(row.item.id) === 'loading'" class="resonance-empty">{{ t.loading }}</p>
                      <div v-else-if="resonanceStatus(row.item.id) === 'error'" class="resonance-error-row" role="alert">
                        <span class="resonance-empty resonance-error">{{ t.failedOperation }}</span>
                        <button
                          type="button"
                          class="resonance-retry-btn"
                          :disabled="maintenance || isResonanceLoading(row.item.id)"
                          data-testid="resonance-retry-btn"
                          @click.stop="$emit('find-resonance', row.item.id, { force: true })"
                        >{{ t.retryBtn }}</button>
                      </div>
                      <p v-else-if="!resonanceItems(row.item.id).length" class="resonance-empty">{{ t.noSimilar }}</p>
                      <div v-else class="resonance-list">
                        <button
                          v-for="sim in resonanceItems(row.item.id)"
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
                    <div v-if="row.energyWidth > 0" class="energy-bar-track" aria-hidden="true">
                      <span
                        class="energy-bar-fill"
                        :class="`fill-${row.tier}`"
                        :style="{ width: `${row.energyWidth}%` }"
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
        </div>
      </div>

      <div class="pagination" v-if="records.total !== null && records.hasMore">
        <button
          type="button"
          class="glass-pill-btn primary-btn full-width-btn"
          @click="$emit('load-more')"
          :disabled="recordsLoading || maintenance"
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
import { formatDwellDuration, isMediaConsumptionUrl, classifyRecordDigestionTier } from '../dashboard-data.js'
import { safeExternalHttpUrl } from '../composables/useErrorFormatting.js'

const props = defineProps({
  open: { type: Boolean, default: false },
  records: { type: Object, required: true },
  categoryMap: { type: Object, default: null },
  isSample: { type: Boolean, default: false },
  recordsLoading: { type: Boolean, default: false },
  recordsError: { type: Boolean, default: false },
  maintenance: { type: Boolean, default: false },
  actionError: { type: String, default: '' },
  hasActiveFilters: { type: Boolean, default: false },
  tags: { type: Array, default: () => [] },
  themeColor: { type: String, default: '#6c8bb8' },
  highlightedId: { type: [Number, String], default: null },
  initialLens: { type: String, default: 'all' },
  resonanceMap: { type: Object, default: () => ({}) },
  resonanceLoadingId: { type: [Number, String], default: null },
  resonanceLoadingIds: { type: Object, default: () => ({}) },
  curatingIds: { type: Object, default: () => ({}) },
  curateSavedId: { type: [Number, String], default: null },
  nutritionEnabled: { type: Boolean, default: false },
  nutritionLoadingId: { type: [Number, String], default: null },
  nutritionLoadingIds: { type: Object, default: () => ({}) },
  lang: { type: String, default: 'zh' },
  t: { type: Object, required: true },
})

const emit = defineEmits(['close', 'load-more', 'find-resonance', 'analyze-nutrition', 'curate-item', 'dismiss-error'])
const dialogRef = ref(null)
const scrollBodyRef = ref(null)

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
const isResonanceLoading = id => (
  Boolean(props.resonanceLoadingIds?.[id])
  || (props.resonanceLoadingId !== null && String(props.resonanceLoadingId) === String(id))
  || resonanceStatus(id) === 'loading'
)
const isCurating = id => Boolean(props.curatingIds?.[String(id)] || props.curatingIds?.[id])
const isCurateSaved = id => props.curateSavedId !== null && String(props.curateSavedId) === String(id)

function formatNutritionModelLabel(rawModel) {
  const clean = typeof rawModel === 'string' ? rawModel.trim() : ''
  if (!clean || /^sample[-_]/i.test(clean)) return props.t.sampleNutritionModelTag
  return clean.length > 24 ? `${clean.slice(0, 22)}…` : clean
}

const showCrossPageNotice = computed(() => {
  if (!props.open || props.highlightedId === null || props.highlightedId === undefined) return false
  if (props.recordsLoading || !props.records.items.length) return false
  return !props.records.items.some(it => String(it.id) === String(props.highlightedId))
})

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
  return classifyRecordDigestionTier(item, { categoryMap: props.categoryMap })
}

const enrichedItems = computed(() => {
  const list = props.records.items || []
  return list.map(item => {
    const tier = digestionTier(item)
    const hostname = hostnameOf(item.url)
    const dwellMs = dwellMsOf(item)
    const scrollPct = scrollPctOf(item)
    const visits = visitsOf(item)
    const tags = itemTags(item)
    const media = isMediaConsumptionUrl(item?.url)
    let tierBadge = ''
    if (tier === 'continue') {
      tierBadge = scrollPct !== null ? props.t.tierContinueTag.replace('{pct}', Math.round(scrollPct)) : ''
    } else if (tier === 'deep' && media) {
      tierBadge = props.t.tierMediaDeepTag || props.t.tierDeepTag
    }
    let energyWidth = 0
    if (media) {
      if (dwellMs >= 120_000) energyWidth = 100
      else if (dwellMs > 0) energyWidth = Math.min(85, Math.max(15, Math.round((dwellMs / 120_000) * 100)))
    } else if (scrollPct !== null) {
      energyWidth = Math.min(100, scrollPct)
    }
    const telemetryParts = []
    const dwellText = formatDwell(dwellMs)
    const hasContinuePct = tier === 'continue' && scrollPct !== null
    if (dwellText) telemetryParts.push(dwellText)
    if (!hasContinuePct && !dwellText && scrollPct !== null && scrollPct > 0 && (!media || scrollPct >= 80)) {
      telemetryParts.push(`${Math.round(scrollPct)}%`)
    }
    if (!telemetryParts.length && !hostname) {
      telemetryParts.push(item?.source === 'plugin' ? props.t.plugin : item?.source === 'import' ? props.t.imported : props.t.unknown)
    }
    return {
      item,
      tier,
      hostname,
      dwellMs,
      scrollPct,
      visits,
      tags,
      tierBadge,
      energyWidth,
      telemetry: telemetryParts.join(' · '),
      safeHref: safeUrl(item.url),
      excerpt: excerptOf(item),
      curatedCategory: curatedCategoryLabel(item),
      hasManualCuration: hasManualCuration(item),
      hasAttention: dwellMs > 0 || scrollPct !== null,
    }
  })
})

const tagFilteredEntries = computed(() => {
  if (!selectedTags.value.length) return enrichedItems.value
  return enrichedItems.value.filter(row => selectedTags.value.some(sel => row.tags.includes(sel)))
})

const lensEntries = computed(() => {
  const list = enrichedItems.value
  if (activeLens.value === 'starred') return list.filter(row => Boolean(row.item?.curation?.starred))
  if (activeLens.value === 'deep') return list.filter(row => row.tier === 'deep')
  if (activeLens.value === 'continue') return list.filter(row => row.tier === 'continue')
  if (activeLens.value === 'skim') return list.filter(row => row.tier === 'skim')
  if (activeLens.value === 'revisit') return list.filter(row => row.visits >= 2)
  return list
})

const visibleEntries = computed(() => {
  const list = lensEntries.value
  if (!selectedTags.value.length) return list
  return list.filter(row => selectedTags.value.some(sel => row.tags.includes(sel)))
})

const visibleItems = computed(() => visibleEntries.value.map(row => row.item))

const totalLoadedDwellLabel = computed(() => {
  const sum = visibleEntries.value.reduce((acc, row) => acc + row.dwellMs, 0)
  return sum > 0 ? formatDwell(sum) : ''
})

const hasMeasuredDwell = computed(() => tagFilteredEntries.value.some(row => row.dwellMs > 0))

const tierCounts = computed(() => {
  const rows = tagFilteredEntries.value
  let deep = 0, cont = 0, skim = 0, revisit = 0, steady = 0, starred = 0, unmeasured = 0
  for (const row of rows) {
    const tier = row.tier
    if (tier === 'deep') deep++
    else if (tier === 'skim') skim++
    else if (tier === 'continue') { cont++; steady++ }
    else if (tier === 'steady') steady++
    else unmeasured++
    if (row.visits >= 2) revisit++
    if (row.item?.curation?.starred) starred++
  }
  return { all: rows.length, starred, deep, continue: cont, skim, revisit, steady, unmeasured }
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
  for (const row of lensEntries.value) {
    for (const tg of new Set(row.tags)) {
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

function onCardBodyClick(row, event) {
  if (row.tier === 'skim' && !event.target.closest('a, button, input')) {
    expandedSkims[row.item.id] = !expandedSkims[row.item.id]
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
  width: 544px;
  max-width: 94vw;
  height: 100dvh;
  box-sizing: border-box;
  z-index: 1001;
  border-radius: 22px 0 0 22px;
  border-left: 1px solid var(--hairline-strong);
  padding: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  background: var(--glass-bg-elevated);
  box-shadow: var(--glass-shadow);
  outline: none;
  transition: width 0.34s var(--spring-out);
}
.light-mode .drawer-panel {
  color-scheme: light;
}

.drawer-panel.is-gallery-wide {
  width: min(860px, 94vw);
}

.drawer-header {
  flex-shrink: 0;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding: 20px 22px 14px;
  border-bottom: 1px solid var(--hairline);
}

.drawer-title-cluster h3 {
  margin: 0;
  font-size: var(--type-title);
  font-weight: 660;
  letter-spacing: -0.015em;
  color: var(--text-primary);
}

.drawer-sub {
  margin: 4px 0 0;
  font-size: var(--type-secondary);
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
  padding: 6px 12px;
  font-size: var(--type-secondary);
}
.gallery-toggle-btn.active {
  color: var(--accent-ink);
  border-color: color-mix(in srgb, var(--primary-color) 48%, transparent);
  background: color-mix(in srgb, var(--primary-color) 12%, transparent);
}

.close-btn {
  width: 34px;
  height: 34px;
  padding: 0;
  justify-content: center;
  border-radius: 50%;
}

/* 1. Pinned Cognitive Digestion Cockpit */
.digestion-cockpit {
  position: relative;
  z-index: 2;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 20px 0;
  background: var(--glass-bg-elevated);
  border-bottom: 1px solid var(--hairline-strong);
  box-shadow: 0 6px 14px -10px rgba(0, 0, 0, 0.46);
}
.light-mode .digestion-cockpit {
  box-shadow: 0 6px 14px -10px rgba(17, 19, 24, 0.14);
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
  gap: 4px;
  overflow-x: auto;
  scrollbar-width: none;
}
.lens-track::-webkit-scrollbar {
  display: none;
}

.lens-pill {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 8px 10px 9px;
  border-radius: 6px 6px 0 0;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--type-secondary);
  font-weight: 500;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
  transition: color 0.16s ease, background-color 0.16s ease;
}

.drawer-panel:not(.is-gallery-wide) .lens-track {
  gap: 4px;
}
.drawer-panel:not(.is-gallery-wide) .lens-pill {
  padding: 8px 6px 9px;
  gap: 4px;
  font-size: 0.78125rem;
}

.lens-pill:hover {
  color: var(--text-primary);
  background: var(--glass-bg-subtle);
}

.lens-pill.active {
  color: var(--text-primary);
  font-weight: 600;
  background: transparent;
  box-shadow: inset 0 -2px 0 var(--text-primary);
}

.lens-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
}

.lens-count {
  font-size: var(--type-caption);
  color: var(--text-tertiary);
  font-variant-numeric: tabular-nums;
}

/* Dedicated Scroll Body */
.drawer-scroll-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
  scrollbar-width: thin;
  scrollbar-color: color-mix(in srgb, var(--text-tertiary) 45%, transparent) transparent;
  padding: 12px 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.drawer-scroll-body::-webkit-scrollbar {
  width: 8px;
}
.drawer-scroll-body::-webkit-scrollbar-track {
  background: transparent;
  margin: 6px 0;
}
.drawer-scroll-body::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--text-tertiary) 42%, transparent);
  border-radius: 999px;
  border: 2px solid transparent;
  background-clip: padding-box;
}
.drawer-scroll-body::-webkit-scrollbar-thumb:hover {
  background: color-mix(in srgb, var(--primary-color) 65%, var(--text-secondary));
  border: 2px solid transparent;
  background-clip: padding-box;
}

/* 2. Multi-Select Magnetic Tag Prism */
.drawer-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.section-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.section-title {
  font-size: var(--type-secondary);
  font-weight: 600;
  color: var(--text-secondary);
  margin: 0;
}

.tag-reset-btn {
  border: none;
  background: none;
  padding: 3px 8px;
  border-radius: 6px;
  color: var(--accent-ink);
  font: inherit;
  font-size: var(--type-caption);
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
  padding: 4px 10px;
  border-radius: 6px;
  border: 1px solid transparent;
  background: var(--glass-bg-subtle);
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--type-secondary);
  font-weight: 500;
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
  font-weight: 580;
}

.tag-label-text {
  min-width: 0;
  overflow-wrap: anywhere;
}

.tag-freq {
  font-size: var(--type-caption);
  font-weight: 650;
  opacity: 0.85;
}

.tag-more-btn {
  padding: 4px 10px;
  border-radius: 8px;
  border: 1px dashed var(--hairline-strong);
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 500;
  cursor: pointer;
}
.tag-more-btn:hover {
  color: var(--text-primary);
}

/* 3. Nutrition-Weighted Stream & Dual-Column Gallery */
.drawer-content {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.lens-empty-state {
  margin: 8px 0;
  padding: 18px 14px;
  border-radius: 12px;
  border: 1px dashed var(--hairline-strong);
  color: var(--text-tertiary);
  font-size: var(--type-control);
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
  font-size: var(--type-caption);
  font-weight: 580;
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
  display: flex;
  flex-direction: column;
  padding: 16px 18px;
  border-radius: 0;
  background: transparent;
  border: none;
  overflow: hidden;
  transition: background-color 0.18s ease, box-shadow 0.18s ease;
}

.spatial-timeline.gallery-grid .timeline-card {
  height: 100%;
  box-sizing: border-box;
  padding: 18px;
  border-radius: 12px;
  border: 1px solid var(--hairline);
  background: var(--glass-bg-subtle);
}

.stream-item.tier-deep .timeline-card {
  box-shadow: inset 2px 0 0 #3fb68b;
}

/* Compact folded skim silhouette with WCAG-safe contrast */
.stream-item.tier-skim:not(.is-skim-expanded) .timeline-card {
  padding-top: 13px;
  padding-bottom: 13px;
  opacity: 0.88;
  cursor: pointer;
}
.stream-item.tier-skim:not(.is-skim-expanded) .timeline-card:hover {
  opacity: 1;
}

.stream-item.is-highlighted .timeline-card {
  background: color-mix(in srgb, var(--primary-color) 7%, transparent);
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

.meta-left {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  min-width: 0;
}

.meta-right.card-footer-actions {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  flex-wrap: wrap;
  gap: 4px 6px;
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--hairline);
}

.spatial-timeline.gallery-grid .meta-right.card-footer-actions {
  margin-top: auto;
  padding-top: 10px;
}

.meta-sep {
  color: var(--text-tertiary);
  opacity: 0.55;
  font-size: var(--type-caption);
  margin-right: 4px;
}

/* Always clickable (pointer-events: auto), calm resting tone -> crisp focus/hover */
.row-action-secondary {
  opacity: 0.78;
  pointer-events: auto;
  transition: opacity 0.16s ease, color 0.16s ease, background-color 0.16s ease;
}
.timeline-card:hover .row-action-secondary,
.timeline-card:focus-within .row-action-secondary,
.row-action-secondary:focus-visible,
.row-action-secondary.active,
.row-action-secondary.is-starred {
  opacity: 1;
}

.time,
.domain-chip {
  font-size: var(--type-caption);
  font-weight: 500;
  color: var(--text-tertiary);
}

.tier-pill {
  font-size: var(--type-caption);
  font-weight: 560;
  padding: 2px 7px;
  border-radius: 5px;
  margin-left: 2px;
}
.tier-pill.pill-deep {
  color: var(--ink-emerald);
  background: rgba(63, 182, 139, 0.12);
}
.tier-pill.pill-continue {
  color: var(--text-secondary);
  background: var(--glass-bg-subtle);
}
.tier-pill.pill-skim {
  color: var(--ink-amber);
  background: rgba(194, 160, 104, 0.14);
}

.telemetry-readout {
  font-size: var(--type-caption);
  font-weight: 540;
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}

.resonance-spark-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 520;
  cursor: pointer;
  transition: color 0.16s ease, background-color 0.16s ease, opacity 0.16s ease;
}

.resonance-spark-btn:hover,
.resonance-spark-btn.active {
  color: var(--accent-ink);
  background: color-mix(in srgb, var(--primary-color) 12%, transparent);
}

/* Inline 256-D Semantic Resonance Sub-Drawer */
.inline-resonance-drawer {
  margin: 10px 0 4px;
  padding: 10px 12px;
  border-radius: 9px;
  background: var(--glass-bg-subtle);
  border: 1px solid color-mix(in srgb, var(--primary-color) 30%, var(--hairline));
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.resonance-head {
  font-size: var(--type-caption);
  font-weight: 630;
  color: var(--accent-ink);
}

.resonance-empty {
  margin: 0;
  font-size: var(--type-secondary);
  color: var(--text-tertiary);
}
.resonance-error-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.resonance-retry-btn {
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--hairline-strong);
  background: transparent;
  color: var(--text-primary);
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 560;
  cursor: pointer;
  flex-shrink: 0;
}
.resonance-retry-btn:hover:not(:disabled) {
  border-color: var(--primary-color);
  color: var(--accent-ink);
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
  padding: 5px 6px;
  margin-left: -6px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-primary);
  font: inherit;
  font-size: var(--type-secondary);
  text-align: left;
  cursor: pointer;
}
.resonance-hit-btn:hover {
  background: var(--glass-bg-hover);
  color: var(--accent-ink);
}
.res-arrow {
  color: var(--accent-ink);
  font-size: var(--type-caption);
}
.res-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.res-score {
  font-size: var(--type-caption);
  color: var(--text-tertiary);
  flex-shrink: 0;
}

.title {
  display: block;
  font-size: 0.9375rem;
  font-weight: 560;
  line-height: 1.48;
  color: var(--text-primary);
  text-decoration: none;
  overflow-wrap: break-word;
  word-break: normal;
}
a.title:hover {
  color: var(--accent-ink);
}

.record-excerpt {
  margin: 6px 0 0;
  font-size: 0.84375rem;
  line-height: 1.6;
  color: var(--text-secondary);
  overflow-wrap: break-word;
  word-break: normal;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  overflow: hidden;
}

.card-inline-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  margin-top: 8px;
}

.mini-item-tag {
  font-size: var(--type-caption);
  font-weight: 500;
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
  font-weight: 600;
  background: transparent;
}

/* Whisper Optical Completion Energy Bar */
.energy-bar-track {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 2px;
  background: transparent;
}

.energy-bar-fill {
  display: block;
  height: 100%;
  opacity: 0.56;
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
  flex-shrink: 0;
  margin: 12px 22px 0;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  border: 1px solid color-mix(in srgb, var(--ink-rose) 42%, transparent);
  background: color-mix(in srgb, var(--ink-rose) 10%, transparent);
  color: var(--ink-rose);
  font-size: var(--type-secondary);
}
.drawer-notice {
  flex-shrink: 0;
  margin: 12px 22px 0;
  padding: 9px 14px;
  border-radius: var(--radius-md);
  border: 1px solid color-mix(in srgb, var(--primary-color) 36%, var(--hairline));
  background: color-mix(in srgb, var(--primary-color) 10%, transparent);
  color: var(--text-primary);
  font-size: var(--type-secondary);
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
  font-size: var(--type-caption);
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
  font-size: var(--type-control);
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

.pagination {
  flex-shrink: 0;
  padding: 12px 22px 18px;
  border-top: 1px solid var(--hairline);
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
.resonance-retry-btn:focus-visible,
a.title:focus-visible {
  outline: 2px solid var(--primary-color);
  outline-offset: 2px;
}

.nutrition-spark-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border-radius: 999px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 560;
  cursor: pointer;
  white-space: nowrap;
  transition: background 0.16s ease, color 0.16s ease, opacity 0.16s ease;
}
.nutrition-spark-btn .nutri-dot {
  width: 5.5px;
  height: 5.5px;
  border-radius: 50%;
  background: currentColor;
}
.nutrition-spark-btn.is-whole {
  background: rgba(63, 182, 139, 0.12);
  color: var(--ink-emerald);
}
.nutrition-spark-btn.is-snack {
  background: rgba(108, 139, 184, 0.14);
  color: var(--text-secondary);
}
.nutrition-spark-btn.is-sodium {
  background: rgba(217, 104, 104, 0.14);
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
  font-size: var(--type-control);
  font-weight: 660;
  letter-spacing: -0.01em;
  color: var(--text-primary);
}
.nutri-exp-pill {
  font-size: var(--type-caption);
  color: var(--text-tertiary);
}
.nutri-empty-telemetry {
  margin: 0;
  padding-bottom: 4px;
  font-size: var(--type-caption);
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
  font-size: var(--type-secondary);
  padding: 4px 0;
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
  padding: 3px 10px;
  font: inherit;
  font-size: var(--type-caption);
  cursor: pointer;
}
.nutri-refresh-btn:hover:not(:disabled) {
  border-color: var(--primary-color);
  color: var(--text-primary);
}
.nutri-row {
  margin: 0;
  font-size: var(--type-secondary);
  line-height: 1.55;
  color: var(--text-primary);
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  column-gap: 8px;
  align-items: baseline;
}
.nutri-k {
  flex-shrink: 0;
  font-size: var(--type-caption);
  font-weight: 640;
  color: var(--text-secondary);
}
.nutri-v.is-tip {
  color: var(--text-secondary);
}
.nutri-trust-footer {
  padding-top: 6px;
  border-top: 1px solid var(--hairline);
  font-size: var(--type-caption);
  color: var(--text-tertiary);
}

.stream-item.is-starred-card .timeline-card {
  box-shadow: inset 2px 0 0 #c2a068;
}

.curated-cat-chip {
  font-size: var(--type-caption);
  font-weight: 560;
  padding: 2px 7px;
  border-radius: 5px;
  color: var(--accent-ink);
  background: color-mix(in srgb, var(--primary-color) 12%, transparent);
}

.mark-digested-btn,
.curate-spark-btn,
.star-gem-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 520;
  cursor: pointer;
  transition: opacity 0.18s ease, color 0.16s ease, background-color 0.16s ease;
}

.mark-digested-btn:hover {
  color: var(--ink-emerald);
  background: rgba(63, 182, 139, 0.12);
}

.curate-spark-btn:hover,
.curate-spark-btn.active {
  color: var(--accent-ink);
  background: color-mix(in srgb, var(--primary-color) 12%, transparent);
}

.star-gem-btn {
  margin-left: auto;
  padding: 3px 7px;
  font-size: var(--type-body);
  line-height: 1.1;
}
.star-gem-btn:hover {
  color: var(--ink-amber);
  background: rgba(251, 191, 36, 0.12);
}
.star-gem-btn.is-starred {
  color: var(--ink-amber);
  background: rgba(251, 191, 36, 0.14);
}

.mark-digested-btn:focus-visible,
.curate-spark-btn:focus-visible,
.star-gem-btn:focus-visible {
  outline: 2px solid var(--primary-color);
  outline-offset: 2px;
}

.inline-curation-card {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--glass-bg-subtle);
  border: 1px solid color-mix(in srgb, var(--primary-color) 28%, var(--hairline));
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.curation-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.curation-label {
  font-size: var(--type-caption);
  font-weight: 620;
  color: var(--text-secondary);
}

.curation-saved-chip {
  font-size: var(--type-caption);
  font-weight: 600;
  color: var(--ink-emerald);
}

.curation-digest-action {
  border: 1px solid var(--hairline-strong);
  background: transparent;
  color: var(--text-secondary);
  border-radius: 999px;
  padding: 2px 9px;
  font: inherit;
  font-size: var(--type-caption);
  cursor: pointer;
}
.curation-digest-action:hover:not(:disabled) {
  color: var(--accent-ink);
  border-color: var(--primary-color);
}

.curation-cat-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.curation-cat-pill {
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--hairline);
  background: var(--input-bg);
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 540;
  cursor: pointer;
  transition: all 0.15s ease;
}
.curation-cat-pill:hover:not(:disabled) {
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
  gap: 8px;
}

.curation-tags-input {
  flex: 1;
  min-width: 0;
  padding: 6px 10px;
  border-radius: 7px;
  border: 1px solid var(--hairline-strong);
  background: var(--input-bg);
  color: var(--text-primary);
  font: inherit;
  font-size: var(--type-secondary);
}

.curation-tags-save {
  padding: 6px 12px;
  border-radius: 7px;
  border: 1px solid color-mix(in srgb, var(--primary-color) 42%, transparent);
  background: color-mix(in srgb, var(--primary-color) 14%, transparent);
  color: var(--accent-ink);
  font: inherit;
  font-size: var(--type-caption);
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.curation-tags-save:hover:not(:disabled) {
  background: color-mix(in srgb, var(--primary-color) 22%, transparent);
}

@media (forced-colors: active) {
  .tier-pill,
  .curated-cat-chip,
  .drawer-alert,
  .drawer-notice,
  .resonance-retry-btn,
  .nutri-refresh-btn,
  .curation-digest-action,
  .curation-cat-pill,
  .curation-tags-input,
  .curation-tags-save {
    background: Canvas !important;
    color: CanvasText !important;
    border: 1px solid ButtonBorder !important;
  }
  .curation-cat-pill.active,
  .cyber-tag.is-selected {
    forced-color-adjust: none;
    background: SelectedItem !important;
    color: SelectedItemText !important;
    border: 2px solid SelectedItem !important;
  }
  .nutri-zone-bar {
    border: 1px solid ButtonBorder;
    background: Canvas;
  }
  .zone-marker {
    forced-color-adjust: none;
    background: Highlight !important;
    border-color: Canvas !important;
  }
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
