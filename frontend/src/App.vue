<template>
  <div
    class="spatial-shell dashboard-container"
    :style="customStyles"
    :class="{ 'light-mode': settings.isLightMode }"
  >
    <AmbientParticleField
      :accent-color="activeDietPreset.hue"
      :secondary-color="settings.themeColor"
      :is-light-mode="settings.isLightMode"
      :enabled="settings.ambientMotion"
      :cadence-hz="activeDietPreset.cadenceHz"
      :agitation="cognitiveAgitation"
    />

    <div class="spatial-stage" :class="{ 'is-curtain-blurred': showSpotlight || showSettings || drawerOpen }">
      <!-- Calm Sticky Borderless Header -->
      <header
        class="spatial-topbar tech-header"
        :class="{ 'is-scrolled': isScrolled }"
        :inert="drawerOpen || showSpotlight || showSettings"
      >
        <div class="brand-cluster">
          <div class="prism-emblem" :style="{ '--emblem-accent': settings.themeColor }" aria-hidden="true">
            <span class="prism-core"></span>
          </div>
          <div class="brand-titles">
            <h1 class="spatial-title" title="Information Diet Manager" aria-label="Information Diet Manager">Information Diet</h1>
            <span
              v-if="runtimeDemoSandbox"
              class="demo-sandbox-tag"
              data-testid="demo-sandbox-badge"
              :title="lang === 'zh' ? '当前运行在系统临时目录隔离沙盒，绝不触碰或修改你的个人数据库' : 'Running in an isolated temporary sandbox; your personal database is untouched'"
            >· {{ lang === 'zh' ? '演示沙盒' : 'Sandbox' }}</span>
          </div>
        </div>

        <div class="topbar-actions">
          <button
            ref="spotlightButton"
            type="button"
            class="apple-nav-search-btn"
            @click="showSpotlight = true"
            :title="`${t.spotlightTitle} (${shortcutTitleHint})`"
            :aria-label="t.spotlightTitle"
            aria-keyshortcuts="Control+K Meta+K"
            data-testid="spotlight-toggle"
          >
            <span class="nav-search-left">
              <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="1.8" fill="none" aria-hidden="true">
                <circle cx="11" cy="11" r="7.5"></circle>
                <line x1="20.5" y1="20.5" x2="16.3" y2="16.3"></line>
              </svg>
              <span class="nav-search-text">{{ t.spotlightTrigger }}</span>
              <span v-if="hasActiveFilters" class="filter-dot"></span>
            </span>
            <kbd class="idm-kbd nav-search-shortcut">{{ shortcutLabel }}</kbd>
          </button>

          <div
            class="connection-indicator"
            :class="{ 'is-live': connected && serviceOnline !== false, 'is-warning': !connected || serviceOnline === false }"
            role="status"
            :title="connectionStatusLabel"
            :aria-label="connectionStatusLabel"
          >
            <span class="live-dot" aria-hidden="true"></span>
            <span v-if="!connected || serviceOnline === false" class="connection-warn-text">
              {{ serviceOnline === false ? t.serviceOffline : t.disconnected }}
            </span>
            <span v-else class="sr-only">{{ t.connected }}</span>
          </div>

          <button
            ref="settingsButton"
            type="button"
            class="quiet-icon-btn"
            @click="showSettings = !showSettings"
            :title="t.prefTitle"
            :aria-label="t.prefTitle"
            :aria-expanded="showSettings"
            aria-controls="ui-settings"
            data-testid="settings-toggle"
          >
            <svg viewBox="0 0 24 24" width="16" height="16" stroke="currentColor" stroke-width="1.7" fill="none">
              <circle cx="12" cy="12" r="3"></circle>
              <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"></path>
            </svg>
          </button>
        </div>
      </header>

      <!-- Unified Quiet Observatory Hero Stage -->
      <section
        class="hero-bento summary-card spotlight-card"
        :inert="drawerOpen || showSpotlight || showSettings"
        @mousemove="onCardPointerMove"
      >
        <div class="hero-top-row">
          <div class="hero-headline-group">
            <div class="eyebrow-row">
              <span class="eyebrow-label">{{ t.report }}</span>
              <span class="eyebrow-sep" aria-hidden="true">/</span>
              <span class="exp-whisper">{{ t.experimental }}</span>
              <span class="archive-count-inline">
                <strong data-testid="saved-total">{{ records.total ?? '—' }}</strong>
                <span>{{ hasActiveFilters ? t.filteredPages : (lang === 'zh' ? '篇' : 'pages') }}</span>
              </span>
              <span v-if="hasActiveFilters" class="active-filter-inline" data-testid="active-filter-strip">
                {{ t.activeFilterBadge }}: {{ activeFilterSummary }}
              </span>
              <button
                v-if="category !== 'global'"
                type="button"
                class="reset-cat-chip"
                @click="category = 'global'"
              >{{ categoryLabel(category) }} ×</button>
            </div>
          </div>

          <div class="hero-actions">
            <button
              type="button"
              class="hero-btn hero-primary-btn"
              @click="runAnalysis"
              :disabled="!connected || maintenance || analysis.status === 'loading'"
              :title="t.analysisLimit"
              data-testid="run-analysis"
            >
              <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="1.9" fill="none" :class="{ 'spin-anim': analysis.status === 'loading' }">
                <polyline points="23 4 23 10 17 10"></polyline>
                <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path>
              </svg>
              <span>{{ analysis.status === 'loading' ? t.running : (analysis.status === 'ready' ? t.runUpdate : t.run) }}</span>
            </button>

            <button
              ref="recordsButton"
              type="button"
              class="hero-btn hero-ghost-btn"
              @click="openRecords()"
              :disabled="!connected || maintenance"
              data-testid="records-toggle"
            >
              <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="1.8" fill="none">
                <path d="M4 6h16M4 12h16M4 18h11"></path>
              </svg>
              <span>{{ t.traceBtn }}</span>
            </button>

            <button
              type="button"
              class="hero-btn hero-provenance-btn"
              :class="{ active: showProvenance }"
              @click="showProvenance = !showProvenance"
              :aria-expanded="showProvenance"
              data-testid="provenance-toggle"
            >
              <svg viewBox="0 0 24 24" width="13" height="13" stroke="currentColor" stroke-width="1.8" fill="none" aria-hidden="true">
                <circle cx="12" cy="12" r="9.5"></circle>
                <line x1="12" y1="11" x2="12" y2="16"></line>
                <circle cx="12" cy="7.5" r="0.6" fill="currentColor" stroke="none"></circle>
              </svg>
              <span>{{ t.provenanceBtn }}</span>
            </button>
          </div>
        </div>

        <p v-if="recordsError" class="inline-error" role="alert">{{ t.recordsError }}</p>
        <p v-if="syncStatusError" class="inline-error" role="alert" data-testid="sync-status-error">{{ syncStatusError }}</p>

        <!-- Single accessible status node: visible when not ready, sr-only when ready & collapsed, inside provenance panel when expanded -->
        <p
          role="status"
          aria-live="polite"
          data-testid="analysis-status"
          :class="analysis.status === 'ready' ? (showProvenance ? 'provenance-status-lead' : 'sr-only') : 'status-primary'"
        >
          <span v-if="!connected">{{ t.connectHint }} </span>
          <span>{{ analysisHeadline }}</span>
          <span class="provenance-inline">{{ analysisCoverageDetail ? ' ' + analysisCoverageDetail : '' }}</span>
        </p>

        <!-- Progressive Disclosure Provenance Panel (all telemetry tucked cleanly here) -->
        <div
          v-show="showProvenance"
          class="provenance-drawer"
          :class="{ 'is-joined': analysis.status === 'ready' }"
          data-testid="provenance-panel"
        >
          <div v-if="analysis.status === 'ready' || recordsUpdatedAt" class="provenance-meta-line">
            <template v-if="analysis.status === 'ready'">
              <span>{{ analysis.dateTimezone }}（{{ analysis.cached ? t.cachedHitBadge : t.freshComputeBadge }}）</span>
              <span v-if="peakHourLabel">{{ t.peakHour }} {{ peakHourLabel }}</span>
              <span v-if="highSimilarityCount !== null">{{ t.highSimPairs }} {{ highSimilarityCount }}</span>
              <span v-if="sentimentMixLabel">{{ sentimentMixLabel }}</span>
            </template>
            <span v-if="recordsUpdatedAt" data-testid="records-status">
              {{ t.updated }} {{ formatTime(records.snapshotAt) }}<template v-if="recordsRefreshed"> · {{ t.recordsRefreshed }}</template><span v-if="recordsError"> · {{ t.stale }}</span>
            </span>
          </div>
          <p>{{ t.recordLimit }} {{ t.snapshotHint }} {{ t.analysisLimit }}</p>
          <p v-if="analysis.generatedAt">{{ t.snapshot }} {{ formatTime(analysis.generatedAt) }}</p>
          <p v-if="analysis.window.from_ts != null">
            {{ t.window }} {{ formatZoneTime(analysis.window.from_ts, analysis.dateTimezone) }} — {{ formatZoneTime(analysis.window.to_ts, analysis.dateTimezone) }} ({{ analysis.dateTimezone }})
          </p>
          <p v-if="analysis.window.truncated" role="alert">
            {{ t.truncated.replace('{n}', analysis.window.input_count).replace('{total}', analysis.window.available_count) }}
          </p>
          <p v-if="analysis.status === 'ready'">
            {{ t.coverage.replace('{n}', analysis.window.processed_count).replace('{total}', analysis.window.available_count) }}
          </p>
        </div>

        <!-- Integrated Matte Sculpted Dial, 24h Rhythm, Mode Strip & Serendipity -->
        <CognitiveMetabolismStudio
          :metabolism="metabolismData"
          :active-diet-mode="settings.dietMode"
          :lang="lang"
          :t="t"
          @select-diet-mode="selectDietMode"
          @inspect-item="openRecords"
        />
      </section>

      <!-- Narrative Information Diet Receipt & Cold-Start Onboarding Strip -->
      <DietNarrativeReceipt
        :inert="drawerOpen || showSpotlight || showSettings"
        :connected="connected"
        :records-total="records.total"
        :has-active-filters="hasActiveFilters"
        :analysis="analysis"
        :metabolism="metabolismData"
        :records-items="records.items"
        :topic-breakdown="topicBreakdown"
        :active-category="category"
        :active-topic-label="categoryLabel(category)"
        :cross-bridge-count="activeCrossBridgeCount"
        :echo-meta="echoFooterMeta"
        :is-light-mode="settings.isLightMode"
        :theme-color="settings.themeColor"
        :window-days="analysisOptions.days"
        :lang="lang"
        :t="t"
        @select-category="key => { category = key }"
        @open-drawer-lens="({ lens, itemId }) => openRecords(itemId, lens)"
        @spotlight-bridges="spotlightConstellationBridges"
        @request-analysis="runAnalysis"
      />

      <!-- Asymmetric 12-Column Analytics Grid (Opaque Tonal Surfaces — No Glass-on-Glass) -->
      <main class="bento-grid dashboard-grid" :inert="drawerOpen || showSpotlight || showSettings" :aria-label="t.charts">
        <article class="bento-card tech-card spotlight-card interactive-card bento-span-5" @mousemove="onCardPointerMove">
          <div class="bento-card-head card-header">
            <h2 :title="t.categoriesHint">{{ t.categories }}</h2>
            <button
              v-if="category !== 'global'"
              type="button"
              class="card-pill accent-pill clickable-card-pill"
              @click="category = 'global'"
            >
              {{ categoryLabel(category) }} · {{ t.returnGlobal }} ×
            </button>
            <span v-else-if="hasTopicDwellRing" class="card-pill">
              {{ t.categoriesDualBadge }}
            </span>
          </div>
          <div ref="pieRef" class="chart-container" :class="{ 'pie-with-matrix': topicBreakdown.length > 0 }" role="img" :aria-label="t.categories"></div>
          <div v-if="topicBreakdown.length" class="topic-pill-matrix" data-testid="topic-pill-matrix">
            <button
              v-for="item in topicBreakdown"
              :key="item.id"
              type="button"
              class="topic-chip-btn"
              :class="{ active: category === item.id, dimmed: category !== 'global' && category !== item.id }"
              :style="{ '--topic-hue': item.color }"
              @click="category = category === item.id ? 'global' : item.id"
            >
              <span class="topic-dot"></span>
              <span class="topic-name">{{ item.label }}</span>
              <strong class="topic-pct">{{ item.countPct }}%</strong>
              <span v-if="item.dwellPct !== null" class="topic-dwell" :class="{ 'is-heavy': item.isDeepHeavy }">
                · {{ t.topicTimeTag.replace('{pct}', item.dwellPct) }}
              </span>
            </button>
          </div>
        </article>

        <article class="bento-card tech-card spotlight-card bento-span-7" @mousemove="onCardPointerMove">
          <div class="bento-card-head card-header">
            <h2 :title="t.graphHint">{{ category === 'global' ? t.graph : `${categoryLabel(category)} · ${t.graph}` }}</h2>
            <div class="card-head-tools">
              <button
                v-if="activeCrossBridgeCount > 0"
                type="button"
                class="card-pill clickable-card-pill bridge-lens-btn"
                :class="{ 'is-active': constellationBridgeOnly }"
                data-testid="bridge-spotlight-toggle"
                @click="constellationBridgeOnly = !constellationBridgeOnly"
              >
                <span class="bridge-spark"></span>
                {{ t.bridgeSpotlightBtn }} {{ activeCrossBridgeCount }}
              </button>
              <span class="card-pill" data-testid="constellation-badge">
                {{ constellationBadgeText }}
              </span>
            </div>
          </div>
          <div ref="graphRef" class="chart-container" :class="{ 'chart-with-footer': isLiveConstellation }" role="img" :aria-label="t.graphHint"></div>
          <div v-if="isLiveConstellation" class="card-micro-footer">
            <span>{{ t.constellationKeySize }} · {{ t.constellationKeyBridge }}</span>
          </div>
        </article>

        <article class="bento-card tech-card spotlight-card bento-span-6" @mousemove="onCardPointerMove">
          <div class="bento-card-head card-header">
            <h2 :title="t.repetitionHint">{{ category === 'global' ? t.repetition : `${categoryLabel(category)} · ${t.repetition}` }}</h2>
            <span
              v-if="echoDiagnosticBadge"
              class="card-pill"
              :class="`tone-${echoDiagnosticBadge.tone}`"
              data-testid="echo-diagnostic-badge"
            >
              {{ echoDiagnosticBadge.label }}
            </span>
          </div>
          <div ref="repeatRef" class="chart-container" :class="{ 'chart-with-footer': Boolean(echoFooterMeta) }" role="img" :aria-label="t.repetitionHint"></div>
          <div v-if="echoFooterMeta" class="card-micro-footer">
            <span class="micro-stat">{{ echoFooterMeta.cleanLabel }}</span>
            <span class="micro-key-hint">{{ echoFooterMeta.peakLabel }}</span>
          </div>
        </article>

        <article class="bento-card tech-card spotlight-card bento-span-6" @mousemove="onCardPointerMove">
          <div class="bento-card-head card-header">
            <h2 :title="t.sentimentHint">{{ category === 'global' ? t.sentiment : `${categoryLabel(category)} · ${t.sentiment}` }}</h2>
            <div class="card-head-tools">
              <div v-if="hasSentimentSeries" class="mini-seg-switch" role="group" data-testid="sentiment-mode-switch">
                <button
                  type="button"
                  class="mini-seg-btn"
                  :class="{ active: sentimentViewMode === 'bar' }"
                  @click="sentimentViewMode = 'bar'"
                >
                  {{ t.sentModeBar }}
                </button>
                <button
                  type="button"
                  class="mini-seg-btn"
                  :class="{ active: sentimentViewMode === 'line' }"
                  @click="sentimentViewMode = 'line'"
                >
                  {{ t.sentModeLine }}
                </button>
              </div>
            </div>
          </div>
          <div ref="sentimentRef" class="chart-container" :class="{ 'chart-with-footer': Boolean(sentimentFooterText) }" role="img" :aria-label="t.sentimentHint"></div>
          <div v-if="sentimentFooterText" class="card-micro-footer">
            <span class="micro-stat">{{ sentimentFooterText }}</span>
          </div>
        </article>
      </main>
    </div>

    <!-- Apple-Style Top-Down Full-Bleed Search Curtain (Ctrl+K / Cmd+K) -->
    <SpotlightModal
      :open="showSpotlight"
      :is-light-mode="settings.isLightMode"
      :connected="connected"
      :maintenance="maintenance"
      :records-loading="recordsLoading"
      :ranked-loading="rankedLoading"
      :similar-loading="similarLoading"
      :has-active-filters="hasActiveFilters"
      :filter-draft="filterDraft"
      :ranked-data="rankedData"
      :search-error="rankedError"
      :similar-error="similarError"
      :similar-data="similarData"
      :items="records.items"
      :selected-record-id="similarRecordId"
      :t="t"
      @close="closeSpotlight"
      @update-query="val => { filterDraft.q = val }"
      @update-mode="val => { filterDraft.mode = val }"
      @update-source="val => { filterDraft.source = val }"
      @apply-filter="applyRecordFilters"
      @clear-filter="clearRecordFilters"
      @select-record="val => { similarRecordId = val }"
      @find-similar="loadSimilarRecords"
    />

    <!-- Segmented System Preferences & Data Vault Sheet -->
    <PreferencesModal
      :open="showSettings"
      v-model:activeTab="activePrefTab"
      v-model:keyDraft="keyDraft"
      v-model:deleteRecordId="deleteRecordId"
      :settings="settings"
      :t="t"
      :service-online="serviceOnline"
      :health-checking="healthChecking"
      :connected="connected"
      :pairing="pairing"
      :connection-message="connectionMessage"
      :pending-pairings="pendingPairings"
      :pairings-loading="pairingsLoading"
      :resolving-pairing-id="resolvingPairingId"
      :maintenance="maintenance"
      :maintenance-message="maintenanceMessage"
      :analysis-loading="analysis.status === 'loading'"
      :analysis-options="analysisOptions"
      :export-options="exportOptions"
      :backup-options="backupOptions"
      :summary-data="summaryData"
      :summary-loading="summaryLoading"
      :attention-data="attentionData"
      :attention-loading="attentionLoading"
      :history-data="historyData"
      :history-loading="historyLoading"
      :inference-data="inferenceData"
      :inference-loading="inferenceLoading"
      :summary-error="summaryError"
      :records-loading="recordsLoading"
      :has-import-file="Boolean(importFile)"
      :has-restore-file="Boolean(restoreFile)"
      :items="records.items"
      :nutrition-config="nutritionConfig"
      :nutrition-draft="nutritionDraft"
      :nutrition-saving="nutritionSaving"
      :nutrition-batch-loading="nutritionBatchLoading"
      :nutrition-message="nutritionMessage"
      :nutrition-error="nutritionIsError"
      @close="closeSettings"
      @connect="connect"
      @disconnect="disconnect"
      @probe-health="probeHealth"
      @check-pairings="loadPendingPairings"
      @resolve-pairing="resolvePairing"
      @toggle-theme="toggleTheme"
      @run-summary="runLibrarySummary"
      @run-attention="runAttentionSummary"
      @load-history="loadAnalysisHistory"
      @check-inference="loadInferenceStatus"
      @reindex-embeddings="reindexEmbeddings"
      @save-nutrition-config="saveNutritionConfig"
      @clear-nutrition-api-key="clearNutritionApiKey"
      @probe-ollama="probeOllamaModels"
      @run-batch-nutrition="runBatchNutrition"
      @select-import="selectImportFile"
      @submit-import="submitImport"
      @export-download="downloadExport"
      @refresh-records="fetchRecords()"
      @backup="downloadBackup"
      @select-backup="selectBackup"
      @restore="restoreBackup"
      @delete-record="deleteRecord"
      @delete-all="deleteAll"
    />

    <!-- Right-Side Cognitive Digestion Capsule & Expandable Dual-Column Gallery -->
    <RecordsDrawer
      ref="recordsDialog"
      :open="drawerOpen"
      :records="records"
      :records-loading="recordsLoading"
      :records-error="recordsError"
      :action-error="drawerActionError"
      :has-active-filters="hasActiveFilters"
      :tags="recordTags"
      :theme-color="settings.themeColor"
      :highlighted-id="highlightedRecordId"
      :initial-lens="requestedDrawerLens"
      :resonance-map="drawerResonanceMap"
      :resonance-loading-id="drawerResonanceLoadingId"
      :nutrition-enabled="Boolean(nutritionConfig?.enabled)"
      :nutrition-loading-id="drawerNutritionLoadingId"
      :nutrition-loading-ids="drawerNutritionLoadingMap"
      :lang="lang"
      :t="t"
      @close="closeRecords"
      @load-more="fetchRecords(true)"
      @find-resonance="loadDrawerItemResonance"
      @analyze-nutrition="analyzeItemNutrition"
      @curate-item="updateItemCuration"
      @dismiss-error="drawerActionError = ''"
    />
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import './styles/liquid-glass.css'
import AmbientParticleField from './components/AmbientParticleField.vue'
import CognitiveMetabolismStudio from './components/CognitiveMetabolismStudio.vue'
import DietNarrativeReceipt from './components/DietNarrativeReceipt.vue'
import SpotlightModal from './components/SpotlightModal.vue'
import PreferencesModal from './components/PreferencesModal.vue'
import RecordsDrawer from './components/RecordsDrawer.vue'
import { MESSAGES, ALLOWED_FONTS, DEFAULT_FONT, DIET_MODES } from './i18n/messages.js'
import { createCyberCharts, resolveStarCategory, TOPIC_COLORS } from './cyber-charts.js'
import { createLocalApi } from './local-api.js'
import {
  analysisSnapshot, emptyAnalysis, recordsPage, mergeRecordsPage,
  librarySummary, analysisHistory, importAcknowledgement, parseTimezoneOffsetMinutes,
  attentionSummary, rankedSearchResults, similarItemsList,
  inferenceEngineStatus, reindexAcknowledgement, pendingPairingsList,
  cognitiveMetabolismSnapshot,
} from './dashboard-data.js'

const UI_PREFS_KEY = 'idm_ui_prefs_v2'

function loadUiPrefs() {
  const defaults = {
    lang: 'zh',
    isLightMode: false,
    themeColor: '#38bdf8',
    fontFamily: DEFAULT_FONT,
    ambientMotion: true,
    dietMode: 'balanced',
  }
  try {
    const raw = JSON.parse(localStorage.getItem(UI_PREFS_KEY) || localStorage.getItem('idm_ui_prefs_v1') || 'null')
    if (!raw || typeof raw !== 'object') return defaults
    return {
      lang: raw.lang === 'en' ? 'en' : 'zh',
      isLightMode: Boolean(raw.isLightMode),
      themeColor: typeof raw.themeColor === 'string' && /^#[0-9a-fA-F]{6}$/.test(raw.themeColor) ? raw.themeColor : defaults.themeColor,
      fontFamily: ALLOWED_FONTS.has(raw.fontFamily) ? raw.fontFamily : defaults.fontFamily,
      ambientMotion: raw.ambientMotion !== false,
      dietMode: DIET_MODES.some(m => m.id === raw.dietMode) ? raw.dietMode : defaults.dietMode,
    }
  } catch {
    return defaults
  }
}

const settings = reactive(loadUiPrefs())
watch(settings, value => {
  try {
    localStorage.setItem(UI_PREFS_KEY, JSON.stringify({
      lang: value.lang,
      isLightMode: value.isLightMode,
      themeColor: value.themeColor,
      fontFamily: value.fontFamily,
      ambientMotion: value.ambientMotion,
      dietMode: value.dietMode,
    }))
  } catch { /* Non-critical UI preference persistence */ }
}, { deep: true })

const lang = computed(() => settings.lang)
const t = computed(() => MESSAGES[lang.value] || MESSAGES.zh)
watch(lang, value => { document.documentElement.lang = value === 'zh' ? 'zh-CN' : 'en' }, { immediate: true })
watch(() => settings.isLightMode, value => {
  document.documentElement.classList.toggle('light-mode', Boolean(value))
}, { immediate: true })

const showSettings = ref(false)
const activePrefTab = ref('connection')
const showSpotlight = ref(false)
const showProvenance = ref(false)
const isScrolled = ref(false)
const highlightedRecordId = ref(null)
const requestedDrawerLens = ref('all')
const metabolismData = ref(null)
const constellationBridgeOnly = ref(false)
const sentimentViewMode = ref('bar')

const activeDietPreset = computed(() => DIET_MODES.find(m => m.id === settings.dietMode) || DIET_MODES[0])
const isLiveConstellation = computed(() => {
  if (analysis.value.status !== 'ready') return false
  const c = metabolismData.value?.constellation
  if (!c || Number(c.nodeCount || 0) < 3 || !Array.isArray(c.nodes)) return false
  if (category.value === 'global') return true
  if (!(Number(analysis.value.counts?.[category.value]) > 0)) return false
  return c.nodes.some(star => resolveStarCategory(star) === category.value)
})
const SANS_CJK_FALLBACKS = [
  "'PingFang SC'",
  "'Hiragino Sans GB'",
  "'Noto Sans CJK SC'",
  "'Source Han Sans SC'",
  "'WenQuanYi Micro Hei'",
  "'Microsoft YaHei UI'",
  "'Microsoft YaHei'",
]
const SERIF_CJK_FALLBACKS = [
  "'Songti SC'",
  "'Noto Serif CJK SC'",
  "'Source Han Serif SC'",
  "'PingFang SC'",
  "'Noto Sans CJK SC'",
  "'Microsoft YaHei'",
]
const resolvedFontStack = computed(() => {
  const raw = String(settings.fontFamily || DEFAULT_FONT).trim()
  const genericMatch = /,\s*(sans-serif|monospace|serif)\s*$/i.exec(raw)
  const generic = genericMatch ? genericMatch[1] : 'sans-serif'
  const base = genericMatch ? raw.slice(0, genericMatch.index).trim() : raw
  const pool = generic.toLowerCase() === 'serif' ? SERIF_CJK_FALLBACKS : SANS_CJK_FALLBACKS
  const lowerBase = base.toLowerCase()
  const missing = pool.filter(font => !lowerBase.includes(font.replace(/^['"]|['"]$/g, '').toLowerCase()))
  if (!missing.length) return raw
  return `${base}, ${missing.join(', ')}, ${generic}`
})
const customStyles = computed(() => ({
  '--primary-color': settings.themeColor,
  '--font-family': resolvedFontStack.value,
}))

const isApplePlatform = typeof navigator !== 'undefined'
  && /Mac|iPhone|iPad|iPod/i.test(navigator.userAgentData?.platform || navigator.platform || navigator.userAgent || '')
const shortcutLabel = isApplePlatform ? '⌘ K' : 'Ctrl K'
const shortcutTitleHint = isApplePlatform ? '⌘K' : 'Ctrl+K'

const toggleTheme = () => {
  const reduced = typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches
  if (typeof document !== 'undefined' && typeof document.startViewTransition === 'function' && !reduced) {
    let toggled = false
    try {
      const transition = document.startViewTransition(async () => {
        toggled = true
        settings.isLightMode = !settings.isLightMode
        await nextTick()
      })
      transition?.ready?.catch?.(() => {})
      transition?.finished?.catch?.(() => {})
      transition?.updateCallbackDone?.catch?.(() => {})
      return
    } catch {
      if (toggled) return
    }
  }
  settings.isLightMode = !settings.isLightMode
}
async function closeSettings() {
  showSettings.value = false
  await nextTick()
  settingsButton.value?.focus()
}
async function closeSpotlight() {
  showSpotlight.value = false
  await nextTick()
  spotlightButton.value?.focus()
}

function onCardPointerMove(event) {
  const card = event.currentTarget
  if (!card) return
  const rect = card.getBoundingClientRect()
  card.style.setProperty('--spot-x', `${Math.round(event.clientX - rect.left)}px`)
  card.style.setProperty('--spot-y', `${Math.round(event.clientY - rect.top)}px`)
}

let api
const runtimeSameOrigin = typeof document !== 'undefined' && Boolean(document.querySelector('meta[name="idm-same-origin-api"]'))
const runtimeDemoSandbox = typeof document !== 'undefined' && Boolean(document.querySelector('meta[name="idm-demo-sandbox"]'))
try {
  api = createLocalApi(import.meta.env.VITE_API_BASE_URL || (runtimeSameOrigin ? window.location.origin : 'http://127.0.0.1:8000'))
} catch { /* Invalid non-loopback endpoint rejected safely */ }

const serviceOnline = ref(null), healthChecking = ref(false)
const connectionStatusLabel = computed(() => {
  if (serviceOnline.value === false) return t.value.serviceOffline
  return connected.value ? t.value.connected : t.value.disconnected
})
async function probeHealth() {
  if (disposed || !api || healthChecking.value) { if (!disposed && !api) serviceOnline.value = false; return }
  healthChecking.value = true
  try {
    const ok = await api.health()
    if (!disposed) serviceOnline.value = ok
  } finally {
    if (!disposed) healthChecking.value = false
  }
}

const connected = ref(false), pairing = ref(false), keyDraft = ref(''), connectionMessage = ref('')
const maintenance = ref(false), maintenanceMessage = ref(''), restoreFile = ref(null), importFile = ref(null)
const analysisOptions = reactive({ days: 7, timezone: 'utc', cacheMode: 'force' })
const exportOptions = reactive({ view: 'analysis', fmt: 'csv' })
const backupOptions = reactive({ scope: 'all', restoreMode: 'replace' })
const filterDraft = reactive({ q: '', source: '', mode: 'snapshot' })
const activeFilters = reactive({ q: '', source: '' })
const hasActiveFilters = computed(() => Boolean(activeFilters.q || activeFilters.source))
const activeFilterSummary = computed(() => {
  const parts = []
  if (activeFilters.q) parts.push(`"${activeFilters.q}"`)
  if (activeFilters.source) parts.push(sourceLabel(activeFilters.source))
  return parts.join(' · ')
})

const summaryData = ref(null), summaryLoading = ref(false), historyData = ref(null), historyLoading = ref(false), summaryError = ref('')
const attentionData = ref(null), attentionLoading = ref(false)
const inferenceData = ref(null), inferenceLoading = ref(false)
const pendingPairings = ref(null), pairingsLoading = ref(false), resolvingPairingId = ref('')
const rankedData = ref(null), rankedLoading = ref(false), rankedError = ref('')
const similarData = ref(null), similarLoading = ref(false), similarError = ref('')
const similarRecordId = ref('')
const drawerResonanceMap = reactive({})
const drawerResonanceLoadingId = ref(null)
const nutritionConfig = ref(null)
const nutritionDraft = reactive({
  provider: 'disabled',
  baseUrl: 'http://127.0.0.1:11434',
  model: 'qwen2.5:3b',
  apiKey: '',
  allowRemoteApi: false,
})
const nutritionDraftDirty = ref(false)
let syncingNutritionDraft = false
watch(
  nutritionDraft,
  () => {
    if (!syncingNutritionDraft) nutritionDraftDirty.value = true
  },
  { deep: true, flush: 'sync' }
)
const nutritionSaving = ref(false)
const nutritionBatchLoading = ref(false)
const nutritionMessage = ref('')
const nutritionIsError = ref(false)
const drawerNutritionLoadingId = ref(null)
const drawerNutritionLoadingMap = reactive({})
const drawerActionError = ref('')
const syncStatusError = ref('')

function formatRequestError(error) {
  const msg = String(error?.message || '')
  if (msg === 'HTTP_400') return t.value.errorHttp400
  if (msg === 'HTTP_409') return t.value.errorHttp409
  if (msg === 'HTTP_413') return t.value.errorHttp413
  if (msg === 'HTTP_422') return t.value.errorHttp422
  if (msg === 'HTTP_429') {
    if (Number.isFinite(error?.retryAfterSeconds) && error.retryAfterSeconds > 0) {
      return t.value.errorHttp429Retry.replace('{s}', String(error.retryAfterSeconds))
    }
    return t.value.errorHttp429
  }
  if (msg === 'HTTP_502') return t.value.errorHttp502
  if (msg === 'HTTP_503') return t.value.errorHttp503
  if (error?.name === 'TimeoutError' || (error?.name === 'TypeError' && /fetch|network/i.test(msg))) {
    return t.value.errorOffline
  }
  return t.value.failedOperation
}

let dataGeneration = 0
const emptyRecords = () => ({ items: [], total: null, page: 0, pageSize: 50, hasMore: false, nextCursor: null, snapshotAt: null })
const records = reactive(emptyRecords())
const recordsLoading = ref(false), recordsError = ref(false), recordsUpdatedAt = ref(null), recordsRefreshed = ref(false)
const analysis = ref(emptyAnalysis()), category = ref('global'), drawerOpen = ref(false)
const recordsDialog = ref(null), recordsButton = ref(null), settingsButton = ref(null), spotlightButton = ref(null)
const deleteRecordId = ref('')
const pieRef = ref(null), graphRef = ref(null), repeatRef = ref(null), sentimentRef = ref(null)
let recordController, analysisController, metabolismController, searchController, pairingsController, dietModeController, liveSearchTimer, timer, charts
let searchSeq = 0
let dietModeSeq = 0
let pairingsSeq = 0
const curationSeqByItem = new Map()
let recordBackground = false
let disposed = false

const analysisHeadline = computed(() => {
  const state = analysis.value
  return (t.value.states[state.status] || t.value.states.request_error).replace('{n}', state.minimumRecords ?? '—')
})

const analysisCoverageDetail = computed(() => {
  const state = analysis.value
  if (state.status !== 'ready' || !state.coverage) return ''
  const coverage = state.coverage
  const values = {
    n: coverage.record_count,
    categories: coverage.category_count,
    sentiments: coverage.sentiment_count,
    timestamps: coverage.timestamp_count,
    comparisons: coverage.comparison_count,
    pairs: Math.max(0, coverage.record_count - 1),
    tz: state.dateTimezone || 'UTC',
  }
  return t.value.metricCoverage.replace(/\{(\w+)\}/g, (_, key) => values[key])
})

const cognitiveAgitation = computed(() => {
  const switchPct = attentionData.value?.switchPercent ?? metabolismData.value?.rings?.focus_calm?.rapid_switch_pct
  const highSim = highSimilarityCount.value
  if (typeof switchPct === 'number' && switchPct > 40) return Math.min(1, switchPct / 100)
  if (typeof highSim === 'number' && highSim > 4) return Math.min(0.85, 0.25 + highSim * 0.06)
  return 0.14
})

const peakHourLabel = computed(() => {
  const entries = Object.entries(analysis.value.hourlyDistribution || {}).filter(([, count]) => count > 0)
  if (!entries.length) return null
  entries.sort((a, b) => b[1] - a[1] || Number(a[0]) - Number(b[0]))
  const [hour, count] = entries[0]
  return `${String(Number(hour)).padStart(2, '0')}:00 (${count})`
})

const highSimilarityCount = computed(() => {
  const hist = analysis.value.similarityHistogram || {}
  return Object.hasOwn(hist, '0.8-1.0') ? hist['0.8-1.0'] : null
})

const validGlobalSentiment = computed(() => {
  const dist = analysis.value.sentimentDistribution || {}
  const pos = dist.positive, neu = dist.neutral, neg = dist.negative
  if (![pos, neu, neg].every(v => typeof v === 'number' && Number.isFinite(v) && v >= 0)) return null
  return { pos, neu, neg }
})

const sentimentMixLabel = computed(() => {
  const vals = validGlobalSentiment.value
  if (!vals) return null
  const fmt = val => Number(val.toFixed(1))
  return `${t.value.positive} ${fmt(vals.pos)}% · ${t.value.neutral} ${fmt(vals.neu)}% · ${t.value.negative} ${fmt(vals.neg)}%`
})

const constellationBadgeText = computed(() => {
  if (!isLiveConstellation.value) return t.value.constellationFallbackBadge
  const c = metabolismData.value?.constellation
  const crossCount = activeCrossBridgeCount.value
  const unit = t.value.constellationUnitPages || ''
  if (category.value === 'global') {
    const nodes = Number(c?.nodeCount || 0)
    const edges = Number(c?.edgeCount || 0)
    return edges > 0
      ? `${nodes} ${unit} · ${edges} ${t.value.constellationLinks} · ${crossCount} ${t.value.constellationBridges}`
      : `${nodes} ${unit}`
  }
  const matchedIds = new Set(
    (c?.nodes || []).filter(s => resolveStarCategory(s) === category.value).map(s => s.id)
  )
  const nodes = matchedIds.size
  const edges = (c?.edges || []).filter(e => matchedIds.has(e.source) || matchedIds.has(e.target)).length
  return edges > 0
    ? `${nodes} ${unit} · ${edges} ${t.value.constellationLinks} · ${crossCount} ${t.value.constellationBridges}`
    : `${nodes} ${unit}`
})

const echoDiagnosticBadge = computed(() => {
  if (analysis.value.status !== 'ready') return null
  const pts = (analysis.value.series?.[category.value]?.repeat || []).filter(v => typeof v === 'number' && Number.isFinite(v))
  if (!pts.length) return null
  const mean = Number((pts.reduce((s, v) => s + v, 0) / pts.length).toFixed(1))
  const peak = Number(Math.max(...pts).toFixed(1))
  if (peak >= 35) return { tone: 'amber', label: t.value.echoPeak.replace('{peak}', peak) }
  if (mean <= 15) return { tone: 'emerald', label: t.value.echoDiverse.replace('{mean}', mean) }
  return { tone: 'cyan', label: t.value.echoModerate.replace('{mean}', mean) }
})

const hasSentimentSeries = computed(() => {
  if (analysis.value.status !== 'ready') return false
  const s = analysis.value.series?.[category.value]
  if (!s) return false
  return ['positive', 'neutral', 'negative'].some(
    metric => Array.isArray(s[metric]) && s[metric].some(v => typeof v === 'number' && Number.isFinite(v))
  )
})

const hasSentimentSummary = computed(() => {
  if (analysis.value.status !== 'ready') return false
  if (category.value === 'global') {
    const vals = validGlobalSentiment.value
    return Boolean(vals && (vals.pos + vals.neu + vals.neg) > 0)
  }
  const s = analysis.value.series?.[category.value]
  if (!s) return false
  const avg = arr => {
    const valid = (arr || []).filter(v => typeof v === 'number' && Number.isFinite(v))
    return valid.length ? valid.reduce((a, b) => a + b, 0) / valid.length : null
  }
  const pos = avg(s.positive), neu = avg(s.neutral), neg = avg(s.negative)
  return pos !== null && neu !== null && neg !== null && (pos + neu + neg) > 0
})

const sentimentSummaryValues = computed(() => {
  if (!hasSentimentSummary.value) return null
  if (category.value === 'global') {
    return validGlobalSentiment.value
  }
  const s = analysis.value.series?.[category.value]
  const avg = arr => {
    const valid = (arr || []).filter(v => typeof v === 'number' && Number.isFinite(v))
    return valid.length ? valid.reduce((a, b) => a + b, 0) / valid.length : 0
  }
  return { pos: avg(s.positive), neu: avg(s.neutral), neg: avg(s.negative) }
})

const topicBreakdown = computed(() => {
  if (analysis.value.status !== 'ready') return []
  const entries = Object.entries(analysis.value.counts || {})
    .filter(([, v]) => Number.isSafeInteger(v) && v > 0)
  const totalCount = entries.reduce((sum, [, v]) => sum + v, 0)
  if (!totalCount) return []

  const dwellByCat = {}
  let totalDwell = 0
  const stars = metabolismData.value?.constellation?.nodes
  if (Array.isArray(stars)) {
    for (const s of stars) {
      const ms = Math.max(0, Number(s?.dwell_ms || 0))
      if (ms <= 0) continue
      const k = resolveStarCategory(s)
      dwellByCat[k] = (dwellByCat[k] || 0) + ms
      totalDwell += ms
    }
  }

  return entries
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([id, count]) => {
      const countShare = count / totalCount
      const dwellShare = totalDwell > 0 ? (dwellByCat[id] || 0) / totalDwell : null
      return {
        id,
        label: categoryLabel(id),
        count,
        countPct: Number((countShare * 100).toFixed(1)),
        dwellPct: dwellShare !== null ? Math.round(dwellShare * 100) : null,
        isDeepHeavy: dwellShare !== null && (dwellShare - countShare) >= 0.08,
        color: TOPIC_COLORS[id] || settings.themeColor,
      }
    })
})

const hasTopicDwellRing = computed(() => topicBreakdown.value.some(item => (item.dwellPct || 0) > 0))

const activeCrossBridgeCount = computed(() => {
  if (!isLiveConstellation.value) return 0
  const c = metabolismData.value?.constellation
  const nodes = c?.nodes || []
  const edges = c?.edges || []
  const catById = new Map(nodes.map(s => [s.id, resolveStarCategory(s)]))
  const uniqueCats = new Set(catById.values())
  const isCross = e => (
    uniqueCats.size > 1
      ? catById.get(e.source) !== catById.get(e.target)
      : Boolean(e.bridge)
  )
  if (category.value === 'global') {
    return edges.filter(isCross).length
  }
  return edges.filter(e => (
    isCross(e) && (catById.get(e.source) === category.value || catById.get(e.target) === category.value)
  )).length
})

const snapshotWindowDays = computed(() => {
  if (analysis.value.status === 'ready') {
    const explicit = Number(analysis.value.window?.days)
    if (Number.isFinite(explicit) && explicit > 0) return Math.round(explicit)
    const fromTs = analysis.value.window?.from_ts
    const toTs = analysis.value.window?.to_ts
    if (Number.isFinite(fromTs) && Number.isFinite(toTs) && toTs > fromTs) {
      return Math.max(1, Math.round((toTs - fromTs) / 86400000))
    }
  }
  const metaDays = Number(metabolismData.value?.windowDays)
  if (Number.isFinite(metaDays) && metaDays > 0) return Math.round(metaDays)
  const fallback = Number(analysisOptions.days)
  return Number.isFinite(fallback) && fallback > 0 ? Math.round(fallback) : 7
})

const echoFooterMeta = computed(() => {
  if (analysis.value.status !== 'ready') return null
  const s = analysis.value.series?.[category.value]
  if (!s || !Array.isArray(s.dates) || !Array.isArray(s.repeat)) return null
  const pairs = []
  s.repeat.forEach((val, idx) => {
    if (typeof val === 'number' && Number.isFinite(val)) {
      const rawDate = String(s.dates[idx] || '')
      pairs.push({ val, day: /^\d{4}-\d{2}-\d{2}$/.test(rawDate) ? rawDate.slice(5) : rawDate })
    }
  })
  if (!pairs.length) return null
  const cleanCount = pairs.filter(p => p.val < 35).length
  const peakItem = pairs.reduce((best, cur) => (cur.val > best.val ? cur : best), pairs[0])
  return {
    cleanLabel: t.value.echoCleanDays.replace('{clean}', cleanCount).replace('{total}', pairs.length),
    peakLabel: peakItem.val <= 0
      ? t.value.echoNoRepeats.replace('{days}', snapshotWindowDays.value)
      : t.value.echoPeakDay.replace('{peak}', Number(peakItem.val.toFixed(1))).replace('{day}', peakItem.day),
  }
})

const sentimentFooterText = computed(() => {
  const vals = sentimentSummaryValues.value
  if (!vals) return null
  const fmt = val => Number((Number(val) || 0).toFixed(1))
  return `${t.value.positive} ${fmt(vals.pos)}% · ${t.value.neutral} ${fmt(vals.neu)}% · ${t.value.negative} ${fmt(vals.neg)}%`
})

const categoryLabel = key => key === 'global' ? t.value.allCategories : (t.value.cats[key] || key)
const sourceLabel = source => source === 'plugin' ? t.value.plugin : source === 'import' ? t.value.imported : (source || t.value.unknown)
const formatTime = value => typeof value === 'number' && Number.isFinite(new Date(value).getTime())
  ? new Date(value).toLocaleString(lang.value === 'zh' ? 'zh-CN' : 'en-GB')
  : t.value.unknown
const formatZoneTime = (value, tzLabel = 'UTC') => {
  if (typeof value !== 'number' || !Number.isFinite(new Date(value).getTime())) return t.value.unknown
  const offset = parseTimezoneOffsetMinutes(tzLabel)
  return new Date(value + offset * 60000).toISOString().replace('T', ' ').slice(0, 16)
}

function cancelPendingSearch() {
  clearTimeout(liveSearchTimer)
  liveSearchTimer = undefined
  searchSeq++
  searchController?.abort()
  searchController = undefined
  rankedLoading.value = false
}

function clearSecondaryCaches() {
  summaryData.value = null; historyData.value = null; summaryError.value = ''
  attentionData.value = null; inferenceData.value = null
  summaryLoading.value = false; attentionLoading.value = false; historyLoading.value = false; inferenceLoading.value = false
  similarLoading.value = false
  pairingsController?.abort(); pairingsController = undefined; pairingsSeq++
  dietModeController?.abort(); dietModeController = undefined; dietModeSeq++
  curationSeqByItem.clear()
  pairingsLoading.value = false; resolvingPairingId.value = ''
  nutritionSaving.value = false; nutritionBatchLoading.value = false
  rankedData.value = null; rankedError.value = ''; similarData.value = null; similarError.value = ''; similarRecordId.value = ''
  for (const k of Object.keys(drawerResonanceMap)) delete drawerResonanceMap[k]
  drawerResonanceLoadingId.value = null
  for (const k of Object.keys(drawerNutritionLoadingMap)) delete drawerNutritionLoadingMap[k]
  drawerNutritionLoadingId.value = null
  drawerActionError.value = ''
  syncStatusError.value = ''
  metabolismData.value = null
  constellationBridgeOnly.value = false
  highlightedRecordId.value = null
}

function resetData({ preserveFilters = false } = {}) {
  dataGeneration++; cancelPendingSearch()
  recordController?.abort(); analysisController?.abort(); metabolismController?.abort()
  recordController = undefined; analysisController = undefined; metabolismController = undefined; recordBackground = false
  Object.assign(records, emptyRecords())
  recordsLoading.value = false; recordsError.value = false; recordsUpdatedAt.value = null; recordsRefreshed.value = false
  analysis.value = emptyAnalysis(); category.value = 'global'; deleteRecordId.value = ''
  pendingPairings.value = null
  clearSecondaryCaches()
  nutritionConfig.value = null
  nutritionMessage.value = ''
  nutritionIsError.value = false
  syncingNutritionDraft = true
  try {
    nutritionDraft.provider = 'disabled'
    nutritionDraft.baseUrl = 'http://127.0.0.1:11434'
    nutritionDraft.model = 'qwen2.5:3b'
    nutritionDraft.allowRemoteApi = false
    nutritionDraft.apiKey = ''
    nutritionDraftDirty.value = false
  } finally {
    syncingNutritionDraft = false
  }
  if (!preserveFilters) {
    filterDraft.q = ''; filterDraft.source = ''; filterDraft.mode = 'snapshot'
    activeFilters.q = ''; activeFilters.source = ''
  }
}

async function refreshMetabolism() {
  if (disposed || !connected.value || !api) return
  metabolismController?.abort()
  const controller = new AbortController()
  metabolismController = controller
  const epoch = dataGeneration
  const params = {
    days: analysisOptions.days,
    tz_offset_minutes: -new Date().getTimezoneOffset(),
    diet_mode: settings.dietMode,
  }
  try {
    const { data } = await api.get('/dashboard/metabolism', { params, signal: controller.signal })
    if (!disposed && epoch === dataGeneration && metabolismController === controller) {
      metabolismData.value = cognitiveMetabolismSnapshot(data)
      syncStatusError.value = ''
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && metabolismController === controller) {
      if (error.message === 'HTTP_401') {
        disconnect()
        connectionMessage.value = t.value.keyError
      } else if (error.name !== 'AbortError') {
        syncStatusError.value = `${t.value.metabolismSyncError} ${formatRequestError(error)}`
      }
    }
  } finally {
    if (metabolismController === controller) metabolismController = undefined
  }
}

async function selectDietMode(modeId) {
  if (!DIET_MODES.some(m => m.id === modeId)) return
  settings.dietMode = modeId
  if (disposed || !connected.value || !api) return
  dietModeController?.abort()
  const controller = new AbortController()
  dietModeController = controller
  const seq = ++dietModeSeq
  const epoch = dataGeneration
  try {
    await api.post('/diet/mode', { mode: modeId }, { signal: controller.signal })
    if (!disposed && epoch === dataGeneration && seq === dietModeSeq) syncStatusError.value = ''
  } catch (error) {
    if (!disposed && epoch === dataGeneration && seq === dietModeSeq) {
      if (error.message === 'HTTP_401') {
        disconnect()
        connectionMessage.value = t.value.keyError
        return
      }
      if (error.name !== 'AbortError') {
        syncStatusError.value = `${t.value.dietModeSyncError} ${formatRequestError(error)}`
      }
    }
  } finally {
    if (dietModeController === controller) dietModeController = undefined
  }
  if (!disposed && epoch === dataGeneration && seq === dietModeSeq && connected.value) {
    await refreshMetabolism()
  }
}

function disconnect() {
  api?.disconnect(); connected.value = false; keyDraft.value = ''; maintenance.value = false; resetData()
  restoreFile.value = null; importFile.value = null; maintenanceMessage.value = ''
  drawerOpen.value = false; showSpotlight.value = false
  activePrefTab.value = 'connection'; showSettings.value = true
}

async function connect() {
  if (disposed || pairing.value || connected.value) return
  pairing.value = true; connectionMessage.value = ''; resetData()
  const epoch = dataGeneration
  try {
    if (!api) throw new Error('INVALID_LOCAL_API')
    await api.pair(keyDraft.value.trim())
    if (disposed || epoch !== dataGeneration) return
    connected.value = true; serviceOnline.value = true; keyDraft.value = ''
    await fetchRecords()
    if (disposed || epoch !== dataGeneration || !connected.value) return
    refreshMetabolism()
    loadNutritionConfig()
  } catch {
    if (!disposed && epoch === dataGeneration) {
      connected.value = false
      connectionMessage.value = t.value.keyError
    }
  } finally {
    if (!disposed) pairing.value = false
  }
}

function selectBackup(event) {
  const file = event.target.files?.[0]
  restoreFile.value = file && file.size <= 20 * 1024 * 1024 ? file : null
  maintenanceMessage.value = file && !restoreFile.value ? t.value.largeBackup : ''
}

function selectImportFile(event) {
  const file = event.target.files?.[0]
  importFile.value = file && file.size <= 10 * 1024 * 1024 ? file : null
  maintenanceMessage.value = file && !importFile.value ? t.value.largeImport : ''
}

function triggerBrowserDownload(blob, filename) {
  const url = URL.createObjectURL(blob), link = document.createElement('a')
  link.href = url
  link.download = filename
  link.style.display = 'none'
  document.body.appendChild(link)
  try {
    link.click()
  } finally {
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 10000)
  }
}

async function dataAction(task, successMessage, { clearView = true } = {}) {
  if (disposed || !connected.value || maintenance.value) return
  maintenance.value = true; maintenanceMessage.value = ''
  if (clearView) resetData({ preserveFilters: true })
  const epoch = dataGeneration
  try {
    const dynamicMsg = await task()
    if (!disposed && epoch === dataGeneration) maintenanceMessage.value = typeof dynamicMsg === 'string' ? dynamicMsg : successMessage
  } catch (error) {
    if (!disposed && epoch === dataGeneration) {
      if (error.message === 'HTTP_401') { disconnect(); connectionMessage.value = t.value.keyError }
      else maintenanceMessage.value = t.value.failedOperation
    }
  } finally {
    if (!disposed && epoch === dataGeneration) {
      maintenance.value = false
      if (connected.value && clearView) {
        await fetchRecords()
        if (!disposed && epoch === dataGeneration && connected.value) {
          refreshMetabolism()
          loadNutritionConfig()
        }
      }
    }
  }
}

async function downloadBackup() {
  await dataAction(async () => {
    const now = Date.now()
    const params = backupOptions.scope === 'window'
      ? { from_ts: Math.max(0, now - analysisOptions.days * 86400000), to_ts: now }
      : undefined
    const { data } = await api.get('/data/backup', { params, responseType: 'blob' })
    triggerBrowserDownload(data, 'idm-pages-backup.json')
  }, t.value.backupDone, { clearView: false })
}

async function submitImport() {
  if (!importFile.value) return
  const file = importFile.value
  try {
    await dataAction(async () => {
      const form = new FormData()
      form.append('file', file, file.name)
      const { data } = await api.post('/import', form, { timeoutMs: 120000 })
      const ack = importAcknowledgement(data)
      return t.value.importDone
        .replace('{inserted}', ack.inserted)
        .replace('{duplicates}', ack.duplicates)
        .replace('{failed}', ack.failed)
    }, '')
  } finally {
    importFile.value = null
  }
}

async function downloadExport() {
  const view = exportOptions.view, fmt = exportOptions.fmt
  await dataAction(async () => {
    const isTraining = view === 'training' || view === 'curated'
    const path = isTraining ? '/export/lsj/training' : '/export/lsj'
    const params = view === 'curated'
      ? { fmt, label_field: 'curated' }
      : view === 'training'
        ? { fmt }
        : { view, fmt }
    const { data } = await api.get(path, { params, responseType: 'blob' })
    triggerBrowserDownload(data, `idm-export-${view}.${fmt}`)
  }, t.value.exportDone, { clearView: false })
}

async function restoreBackup() {
  const isMerge = backupOptions.restoreMode === 'merge'
  if (!restoreFile.value || !window.confirm(isMerge ? t.value.confirmMergeRestore : t.value.confirmRestore)) return
  const file = restoreFile.value
  try {
    if (!isMerge) {
      await dataAction(() => api.post('/data/restore', file, { headers: { 'X-IDM-Confirm': 'replace-records' }, timeoutMs: 120000 }), t.value.restoreDone)
      return
    }
    await dataAction(async () => {
      const { data } = await api.post('/data/restore', file, {
        params: { mode: 'merge' },
        headers: { 'X-IDM-Confirm': 'merge-records' },
        timeoutMs: 120000,
      })
      return t.value.restoreMergeDone
        .replace('{restored}', Number(data?.restored ?? 0))
        .replace('{duplicates}', Number(data?.duplicates ?? 0))
    }, '')
  } finally {
    restoreFile.value = null
  }
}

async function deleteAll() {
  if (window.confirm(t.value.confirmDelete)) {
    await dataAction(() => api.delete('/data', { headers: { 'X-IDM-Confirm': 'delete-all' } }), t.value.deleteDone)
  }
}

async function deleteRecord(id) {
  if (!records.items.some(item => String(item.id) === String(id))) return
  if (window.confirm(t.value.confirmRecord)) {
    await dataAction(() => api.delete('/items/' + id, { headers: { 'X-IDM-Confirm': 'delete-record' } }), t.value.deleteDone)
  }
}

async function runLibrarySummary() {
  if (disposed || !connected.value || maintenance.value || summaryLoading.value) return
  summaryLoading.value = true; summaryError.value = ''
  const epoch = dataGeneration
  try {
    const { data } = await api.get('/dashboard/summary')
    if (!disposed && epoch === dataGeneration) summaryData.value = librarySummary(data)
  } catch (error) {
    if (!disposed && epoch === dataGeneration && error.message === 'HTTP_401') { disconnect(); connectionMessage.value = t.value.keyError }
    else if (!disposed && epoch === dataGeneration && error.name !== 'AbortError') summaryError.value = formatRequestError(error)
  } finally {
    if (!disposed && epoch === dataGeneration) summaryLoading.value = false
  }
}

async function loadAnalysisHistory() {
  if (disposed || !connected.value || maintenance.value || historyLoading.value) return
  historyLoading.value = true; summaryError.value = ''
  const epoch = dataGeneration
  try {
    const { data } = await api.get('/analyze/history', { params: { limit: 5 } })
    if (!disposed && epoch === dataGeneration) historyData.value = analysisHistory(data)
  } catch (error) {
    if (!disposed && epoch === dataGeneration && error.message === 'HTTP_401') { disconnect(); connectionMessage.value = t.value.keyError }
    else if (!disposed && epoch === dataGeneration && error.name !== 'AbortError') summaryError.value = formatRequestError(error)
  } finally {
    if (!disposed && epoch === dataGeneration) historyLoading.value = false
  }
}

async function runAttentionSummary() {
  if (disposed || !connected.value || maintenance.value || attentionLoading.value) return
  attentionLoading.value = true; summaryError.value = ''
  const epoch = dataGeneration
  const params = { days: analysisOptions.days }
  if (analysisOptions.timezone === 'local') params.tz_offset_minutes = -new Date().getTimezoneOffset()
  try {
    const { data } = await api.get('/dashboard/attention', { params })
    if (!disposed && epoch === dataGeneration) attentionData.value = attentionSummary(data)
  } catch (error) {
    if (!disposed && epoch === dataGeneration && error.message === 'HTTP_401') { disconnect(); connectionMessage.value = t.value.keyError }
    else if (!disposed && epoch === dataGeneration && error.name !== 'AbortError') summaryError.value = formatRequestError(error)
  } finally {
    if (!disposed && epoch === dataGeneration) attentionLoading.value = false
  }
}

async function loadInferenceStatus() {
  if (disposed || !connected.value || maintenance.value || inferenceLoading.value) return
  inferenceLoading.value = true; summaryError.value = ''
  const epoch = dataGeneration
  try {
    const { data } = await api.get('/inference/status')
    if (!disposed && epoch === dataGeneration) inferenceData.value = inferenceEngineStatus(data)
  } catch (error) {
    if (!disposed && epoch === dataGeneration && error.message === 'HTTP_401') { disconnect(); connectionMessage.value = t.value.keyError }
    else if (!disposed && epoch === dataGeneration && error.name !== 'AbortError') summaryError.value = formatRequestError(error)
  } finally {
    if (!disposed && epoch === dataGeneration) inferenceLoading.value = false
  }
}

async function reindexEmbeddings() {
  await dataAction(async () => {
    const epoch = dataGeneration
    const { data } = await api.post('/embeddings/reindex', null, { params: { force: true }, timeoutMs: 120000 })
    const ack = reindexAcknowledgement(data)
    const statusRes = await api.get('/inference/status')
    if (!disposed && epoch === dataGeneration) {
      inferenceData.value = inferenceEngineStatus(statusRes.data)
    }
    return t.value.reindexDone
      .replace('{reindexed}', ack.reindexed)
      .replace('{model}', ack.model)
      .replace('{dim}', ack.dim)
  }, '', { clearView: false })
}

function syncNutritionDraftFromConfig(cfg, { forceDraft = false } = {}) {
  if (!cfg || typeof cfg !== 'object') return
  nutritionConfig.value = cfg
  if (!forceDraft && nutritionDraftDirty.value) return
  syncingNutritionDraft = true
  try {
    nutritionDraft.provider = cfg.provider || 'disabled'
    nutritionDraft.baseUrl = cfg.base_url || 'http://127.0.0.1:11434'
    nutritionDraft.model = cfg.model || 'qwen2.5:3b'
    nutritionDraft.allowRemoteApi = Boolean(cfg.allow_remote_api)
    nutritionDraft.apiKey = ''
    nutritionDraftDirty.value = false
  } finally {
    syncingNutritionDraft = false
  }
}

async function loadNutritionConfig(probe = false, { surfaceErrors = false, preserveDraft = false } = {}) {
  if (disposed || !connected.value || !api) return
  const epoch = dataGeneration
  try {
    const { data } = await api.get('/nutrition/config', { params: probe ? { probe_ollama: true } : undefined })
    if (!disposed && epoch === dataGeneration) {
      if (preserveDraft) {
        if (data && typeof data === 'object') nutritionConfig.value = data
      } else {
        syncNutritionDraftFromConfig(data, { forceDraft: false })
      }
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && error.message === 'HTTP_401') {
      disconnect()
      connectionMessage.value = t.value.keyError
    } else if (surfaceErrors && !disposed && epoch === dataGeneration && error.name !== 'AbortError') {
      nutritionIsError.value = true
      nutritionMessage.value = formatRequestError(error)
    }
  }
}

async function probeOllamaModels() {
  if (disposed || !connected.value || !api || nutritionSaving.value) return
  nutritionSaving.value = true
  nutritionMessage.value = ''
  nutritionIsError.value = false
  const epoch = dataGeneration
  try {
    await loadNutritionConfig(true, { surfaceErrors: true, preserveDraft: true })
    if (!disposed && epoch === dataGeneration && nutritionConfig.value?.ollama_models?.length && !nutritionDraft.model.trim()) {
      nutritionDraft.model = nutritionConfig.value.ollama_models[0]
    }
  } finally {
    if (!disposed && epoch === dataGeneration) nutritionSaving.value = false
  }
}

async function saveNutritionConfig() {
  if (disposed || !connected.value || !api || maintenance.value || nutritionSaving.value) return
  nutritionSaving.value = true
  nutritionMessage.value = ''
  nutritionIsError.value = false
  const epoch = dataGeneration
  try {
    const payload = {
      provider: nutritionDraft.provider,
      base_url: nutritionDraft.baseUrl.trim() || undefined,
      model: nutritionDraft.model.trim() || undefined,
      allow_remote_api: Boolean(nutritionDraft.allowRemoteApi),
    }
    if (nutritionDraft.apiKey.trim()) payload.api_key = nutritionDraft.apiKey.trim()
    const { data } = await api.post('/nutrition/config', payload, {
      headers: { 'X-IDM-Confirm': 'update-llm-config' },
    })
    if (!disposed && epoch === dataGeneration) {
      syncNutritionDraftFromConfig(data, { forceDraft: true })
      nutritionIsError.value = false
      nutritionMessage.value = t.value.llmSavedMsg
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && error.message === 'HTTP_401') {
      disconnect()
      connectionMessage.value = t.value.keyError
    } else if (!disposed && epoch === dataGeneration) {
      nutritionIsError.value = true
      nutritionMessage.value = formatRequestError(error)
    }
  } finally {
    if (!disposed && epoch === dataGeneration) nutritionSaving.value = false
  }
}

async function clearNutritionApiKey() {
  if (disposed || !connected.value || !api || maintenance.value || nutritionSaving.value) return
  nutritionSaving.value = true
  nutritionMessage.value = ''
  nutritionIsError.value = false
  const epoch = dataGeneration
  try {
    const payload = {
      provider: nutritionDraft.provider,
      base_url: nutritionDraft.baseUrl.trim() || undefined,
      model: nutritionDraft.model.trim() || undefined,
      allow_remote_api: Boolean(nutritionDraft.allowRemoteApi),
      clear_api_key: true,
    }
    const { data } = await api.post('/nutrition/config', payload, {
      headers: { 'X-IDM-Confirm': 'update-llm-config' },
    })
    if (!disposed && epoch === dataGeneration) {
      syncNutritionDraftFromConfig(data, { forceDraft: true })
      nutritionIsError.value = false
      nutritionMessage.value = t.value.llmKeyClearedMsg
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && error.message === 'HTTP_401') {
      disconnect()
      connectionMessage.value = t.value.keyError
    } else if (!disposed && epoch === dataGeneration) {
      nutritionIsError.value = true
      nutritionMessage.value = formatRequestError(error)
    }
  } finally {
    if (!disposed && epoch === dataGeneration) nutritionSaving.value = false
  }
}

async function runBatchNutrition() {
  if (disposed || !connected.value || !api || maintenance.value || nutritionBatchLoading.value) return
  nutritionBatchLoading.value = true
  nutritionMessage.value = ''
  nutritionIsError.value = false
  const epoch = dataGeneration
  try {
    const { data } = await api.post(
      '/nutrition/analyze_batch',
      { limit: 8, scope: 'priority', force: false },
      { timeoutMs: 180000 }
    )
    if (!disposed && epoch === dataGeneration) {
      if (Array.isArray(data?.items)) {
        const byId = new Map(data.items.map(card => [Number(card.item_id), card]))
        for (const item of records.items) {
          const hit = byId.get(Number(item.id))
          if (hit) item.nutrition = hit
        }
      }
      if (nutritionConfig.value && typeof data?.analyzed_total === 'number') {
        nutritionConfig.value.analyzed_count = data.analyzed_total
      }
      const analyzedCount = Number(data?.analyzed ?? 0)
      const cachedCount = Number(data?.cached ?? 0)
      const totalCount = Number(data?.analyzed_total ?? 0)
      const failedCount = Number(data?.failed ?? 0)
      const skippedPrivacyCount = Number(data?.skipped_privacy ?? 0)
      const lastError = typeof data?.last_error === 'string' && data.last_error.trim()
        ? data.last_error.trim()
        : ''
      if (failedCount > 0 || skippedPrivacyCount > 0 || lastError) {
        const details = []
        if (failedCount > 0) details.push(settings.lang === 'zh' ? `失败 ${failedCount} 篇` : `${failedCount} failed`)
        if (skippedPrivacyCount > 0) details.push(settings.lang === 'zh' ? `隐私跳过 ${skippedPrivacyCount} 篇` : `${skippedPrivacyCount} skipped (privacy)`)
        if (lastError) details.push(settings.lang === 'zh' ? `最近错误：${lastError}` : `last error: ${lastError}`)
        nutritionIsError.value = failedCount > 0
        nutritionMessage.value = settings.lang === 'zh'
          ? `营养精析部分完成：新生成 ${analyzedCount} 篇，复用缓存 ${cachedCount} 篇（全库累计 ${totalCount} 篇）；${details.join('，')}。`
          : `Nutrition pass completed with issues: ${analyzedCount} enriched, ${cachedCount} cached (${totalCount} total); ${details.join(', ')}.`
      } else {
        nutritionIsError.value = false
        nutritionMessage.value = t.value.llmBatchDone
          .replace('{analyzed}', analyzedCount)
          .replace('{cached}', cachedCount)
          .replace('{total}', totalCount)
      }
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && error.message === 'HTTP_401') {
      disconnect()
      connectionMessage.value = t.value.keyError
    } else if (!disposed && epoch === dataGeneration) {
      nutritionIsError.value = true
      nutritionMessage.value = formatRequestError(error)
    }
  } finally {
    if (!disposed && epoch === dataGeneration) nutritionBatchLoading.value = false
  }
}

async function analyzeItemNutrition(itemId, force = false) {
  if (disposed || !connected.value || !api || !itemId || drawerNutritionLoadingMap[itemId]) return
  drawerNutritionLoadingMap[itemId] = true
  drawerNutritionLoadingId.value = itemId
  drawerActionError.value = ''
  const epoch = dataGeneration
  try {
    const { data } = await api.post(`/nutrition/analyze/${encodeURIComponent(itemId)}`, null, {
      params: force ? { force: true } : undefined,
      timeoutMs: 90000,
    })
    if (!disposed && epoch === dataGeneration && data?.nutrition) {
      const target = records.items.find(it => Number(it.id) === Number(itemId))
      const hadNutrition = Boolean(target?.nutrition)
      if (target) target.nutrition = data.nutrition
      if (nutritionConfig.value) {
        if (typeof data.analyzed_total === 'number' && Number.isFinite(data.analyzed_total)) {
          nutritionConfig.value.analyzed_count = data.analyzed_total
        } else if (!data.cached && !hadNutrition) {
          nutritionConfig.value.analyzed_count = Number(nutritionConfig.value.analyzed_count || 0) + 1
        }
      }
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && error.message === 'HTTP_401') {
      disconnect()
      connectionMessage.value = t.value.keyError
    } else if (!disposed && epoch === dataGeneration && error.name !== 'AbortError') {
      drawerActionError.value = formatRequestError(error)
    }
  } finally {
    if (!disposed && epoch === dataGeneration) {
      delete drawerNutritionLoadingMap[itemId]
      const remaining = Object.keys(drawerNutritionLoadingMap)
      if (!remaining.length) {
        drawerNutritionLoadingId.value = null
      } else if (String(drawerNutritionLoadingId.value) === String(itemId)) {
        const nextKey = remaining[0]
        const numericNext = Number(nextKey)
        drawerNutritionLoadingId.value = Number.isSafeInteger(numericNext) && String(numericNext) === nextKey
          ? numericNext
          : nextKey
      }
    }
  }
}

async function updateItemCuration(patch) {
  if (disposed || !connected.value || !api || maintenance.value || !patch?.item_id) return
  drawerActionError.value = ''
  const epoch = dataGeneration
  const itemKey = String(patch.item_id)
  const seq = (curationSeqByItem.get(itemKey) || 0) + 1
  curationSeqByItem.set(itemKey, seq)
  try {
    const { data } = await api.post('/curation/item', patch, {
      headers: { 'X-IDM-Confirm': 'update-curation' },
    })
    if (!disposed && epoch === dataGeneration && curationSeqByItem.get(itemKey) === seq && data?.curation) {
      const target = records.items.find(it => Number(it.id) === Number(patch.item_id))
      if (target) target.curation = data.curation
      if (Array.isArray(rankedData.value?.items)) {
        const rankedTarget = rankedData.value.items.find(it => Number(it.id) === Number(patch.item_id))
        if (rankedTarget) rankedTarget.curation = data.curation
      }
      if (patch.custom_category !== undefined || patch.clear_custom_category || patch.starred !== undefined) {
        refreshMetabolism()
      }
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && curationSeqByItem.get(itemKey) === seq) {
      if (error.message === 'HTTP_401') {
        disconnect()
        connectionMessage.value = t.value.keyError
      } else if (error.name !== 'AbortError') {
        drawerActionError.value = formatRequestError(error)
      }
    }
  }
}

async function loadPendingPairings({ preserveMessage = false, force = false } = {}) {
  if (disposed || !connected.value || maintenance.value) return
  if (pairingsLoading.value) {
    if (!force) return
    pairingsController?.abort()
  }
  const controller = new AbortController()
  pairingsController = controller
  const seq = ++pairingsSeq
  pairingsLoading.value = true
  if (!preserveMessage) connectionMessage.value = ''
  const epoch = dataGeneration
  try {
    const { data } = await api.get('/pair/pending', { signal: controller.signal })
    if (!disposed && epoch === dataGeneration && seq === pairingsSeq && pairingsController === controller) {
      pendingPairings.value = pendingPairingsList(data)
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && seq === pairingsSeq && pairingsController === controller) {
      if (error.message === 'HTTP_401') { disconnect(); connectionMessage.value = t.value.keyError }
      else if (error.name !== 'AbortError') connectionMessage.value = formatRequestError(error)
    }
  } finally {
    if (pairingsController === controller) pairingsController = undefined
    if (!disposed && epoch === dataGeneration && seq === pairingsSeq) pairingsLoading.value = false
  }
}

async function resolvePairing(requestId, approve) {
  if (disposed || !connected.value || maintenance.value || !requestId || resolvingPairingId.value) return
  resolvingPairingId.value = requestId
  const epoch = dataGeneration
  try {
    const safeId = encodeURIComponent(requestId)
    const route = approve ? `/pair/approve/${safeId}` : `/pair/reject/${safeId}`
    const confirmHeader = approve ? 'approve-pairing' : 'reject-pairing'
    await api.post(route, undefined, { headers: { 'X-IDM-Confirm': confirmHeader } })
    if (disposed || epoch !== dataGeneration) return
    if (Array.isArray(pendingPairings.value)) {
      pendingPairings.value = pendingPairings.value.filter(req => req.requestId !== requestId)
    }
    connectionMessage.value = approve ? t.value.pairApprovedMsg : t.value.pairRejectedMsg
    await loadPendingPairings({ preserveMessage: true, force: true })
  } catch (error) {
    if (disposed || epoch !== dataGeneration) return
    if (error.message === 'HTTP_401') {
      disconnect()
      connectionMessage.value = t.value.keyError
    } else {
      connectionMessage.value = formatRequestError(error)
    }
  } finally {
    if (!disposed && epoch === dataGeneration) resolvingPairingId.value = ''
  }
}

async function loadDrawerItemResonance(id) {
  if (disposed || !connected.value || maintenance.value || !id) return
  const existing = drawerResonanceMap[id]
  if (existing && (existing.status === 'loading' || existing.status === 'ready')) return
  drawerResonanceMap[id] = { status: 'loading', items: [] }
  drawerResonanceLoadingId.value = id
  const epoch = dataGeneration
  try {
    const { data } = await api.get(`/items/${encodeURIComponent(id)}/similar`, { params: { limit: 3 } })
    if (!disposed && epoch === dataGeneration) {
      drawerResonanceMap[id] = { status: 'ready', items: similarItemsList(data).items || [] }
    }
  } catch (error) {
    if (disposed || epoch !== dataGeneration) return
    if (error.message === 'HTTP_401') {
      disconnect()
      connectionMessage.value = t.value.keyError
    } else {
      drawerResonanceMap[id] = { status: 'error', items: [] }
    }
  } finally {
    if (!disposed && epoch === dataGeneration && drawerResonanceLoadingId.value === id) drawerResonanceLoadingId.value = null
  }
}

async function loadSimilarRecords(id) {
  if (disposed || !connected.value || maintenance.value || !id || similarLoading.value) return
  similarLoading.value = true
  similarError.value = ''
  const epoch = dataGeneration
  try {
    const { data } = await api.get(`/items/${encodeURIComponent(id)}/similar`, { params: { limit: 5 } })
    if (!disposed && epoch === dataGeneration) {
      similarData.value = similarItemsList(data)
      similarError.value = ''
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && error.message === 'HTTP_401') { disconnect(); connectionMessage.value = t.value.keyError }
    else if (!disposed && epoch === dataGeneration && error.name !== 'AbortError') similarError.value = formatRequestError(error)
  } finally {
    if (!disposed && epoch === dataGeneration) similarLoading.value = false
  }
}

function isLiveSearchEligible(query) {
  return query.length >= 2 || /[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]/.test(query)
}

async function runLiveSearchPreview() {
  if (disposed || !showSpotlight.value || !connected.value || maintenance.value || !api) return
  const query = filterDraft.q.trim()
  if (!isLiveSearchEligible(query)) {
    rankedData.value = null
    rankedError.value = ''
    return
  }
  searchController?.abort()
  const controller = new AbortController()
  searchController = controller
  const seq = ++searchSeq
  const epoch = dataGeneration
  rankedLoading.value = true
  rankedError.value = ''
  try {
    const params = {
      q: query,
      mode: filterDraft.mode === 'snapshot' ? 'hybrid' : filterDraft.mode,
      limit: 20,
      include_curation: true,
    }
    if (filterDraft.source) params.source = filterDraft.source
    const { data } = await api.get('/items/search', { params, signal: controller.signal })
    if (!disposed && epoch === dataGeneration && seq === searchSeq && searchController === controller && !controller.signal.aborted) {
      rankedData.value = rankedSearchResults(data)
    }
  } catch (error) {
    if (disposed || epoch !== dataGeneration || seq !== searchSeq || searchController !== controller || controller.signal.aborted) return
    if (error.message === 'HTTP_401') {
      disconnect()
      connectionMessage.value = t.value.keyError
    } else if (error.name !== 'AbortError') {
      rankedError.value = formatRequestError(error)
    }
  } finally {
    if (!disposed && seq === searchSeq && searchController === controller) {
      searchController = undefined
      rankedLoading.value = false
    }
  }
}

watch(showSpotlight, open => {
  if (!open) cancelPendingSearch()
})

watch(
  [() => filterDraft.q, () => filterDraft.mode, () => filterDraft.source],
  ([rawQuery]) => {
    cancelPendingSearch()
    if (!showSpotlight.value || !connected.value || maintenance.value) return
    const query = (rawQuery || '').trim()
    if (!isLiveSearchEligible(query)) {
      rankedData.value = null
      rankedError.value = ''
      return
    }
    liveSearchTimer = setTimeout(runLiveSearchPreview, 200)
  }
)

async function applyRecordFilters() {
  if (disposed || !connected.value || maintenance.value) return
  cancelPendingSearch()
  const query = filterDraft.q.trim()
  rankedError.value = ''
  similarError.value = ''
  similarRecordId.value = ''; similarData.value = null
  if (filterDraft.mode !== 'snapshot' && query) {
    rankedLoading.value = true
    const controller = new AbortController()
    searchController = controller
    const seq = ++searchSeq
    const epoch = dataGeneration
    try {
      const params = { q: query, mode: filterDraft.mode, limit: 20, include_curation: true }
      if (filterDraft.source) params.source = filterDraft.source
      const { data } = await api.get('/items/search', { params, signal: controller.signal })
      if (!disposed && epoch === dataGeneration && seq === searchSeq && searchController === controller && !controller.signal.aborted) {
        rankedData.value = rankedSearchResults(data)
      }
    } catch (error) {
      if (disposed || epoch !== dataGeneration || seq !== searchSeq || searchController !== controller || controller.signal.aborted) return
      if (error.message === 'HTTP_401') { disconnect(); connectionMessage.value = t.value.keyError }
      else if (error.name !== 'AbortError') rankedError.value = formatRequestError(error)
    } finally {
      if (!disposed && seq === searchSeq && searchController === controller) {
        searchController = undefined
        rankedLoading.value = false
      }
    }
    return
  }
  rankedData.value = null
  activeFilters.q = query
  activeFilters.source = filterDraft.source
  const result = await fetchRecords(false, false, { force: true })
  if (result && !result.ok && result.error && result.error.name !== 'AbortError' && result.error.message !== 'HTTP_401') {
    rankedError.value = formatRequestError(result.error)
  }
}

async function clearRecordFilters() {
  if (disposed || !connected.value || maintenance.value) return
  cancelPendingSearch()
  filterDraft.q = ''; filterDraft.source = ''; filterDraft.mode = 'snapshot'
  activeFilters.q = ''; activeFilters.source = ''
  rankedData.value = null; rankedError.value = ''; similarData.value = null; similarError.value = ''; similarRecordId.value = ''
  const result = await fetchRecords(false, false, { force: true })
  if (result && !result.ok && result.error && result.error.name !== 'AbortError' && result.error.message !== 'HTTP_401') {
    rankedError.value = formatRequestError(result.error)
  }
}

function buildItemsParams(append) {
  const params = { pagination: 'cursor', page_size: 50, include_attention: true, include_nutrition: true, include_curation: true }
  if (append) params.cursor = records.nextCursor
  if (activeFilters.q) params.q = activeFilters.q
  if (activeFilters.source) params.source = activeFilters.source
  return params
}

async function fetchRecords(append = false, background = false, { force = false } = {}) {
  if (disposed || !connected.value || maintenance.value || (append && !records.hasMore)) return
  if (recordController) {
    if (!force && (background || !recordBackground)) return
    recordController.abort()
  }
  recordsLoading.value = !background
  const controller = new AbortController()
  let epoch = dataGeneration
  recordController = controller; recordBackground = background
  const current = () => !disposed && epoch === dataGeneration && recordController === controller && !controller.signal.aborted
  try {
    let response, refreshed = false
    try {
      response = await api.get('/items', { params: buildItemsParams(append), signal: controller.signal })
    } catch (error) {
      if (!append || error.code !== 'items_snapshot_expired' || !current()) throw error
      dataGeneration++; epoch = dataGeneration
      analysisController?.abort(); analysisController = undefined
      metabolismController?.abort(); metabolismController = undefined
      cancelPendingSearch()
      Object.assign(records, emptyRecords()); recordsUpdatedAt.value = null
      deleteRecordId.value = ''; analysis.value = emptyAnalysis(); category.value = 'global'
      clearSecondaryCaches()
      recordsRefreshed.value = false; refreshed = true; append = false
      response = await api.get('/items', { params: buildItemsParams(false), signal: controller.signal })
    }
    if (!current() || (background && (showSettings.value || showSpotlight.value || drawerOpen.value))) return
    const page = recordsPage(response.data)
    if (!append && page.page !== 1) throw new Error('Invalid first records page')
    Object.assign(records, append ? mergeRecordsPage(records, page) : page)
    if (!append) recordsRefreshed.value = refreshed
    if (!records.items.some(item => String(item.id) === deleteRecordId.value)) deleteRecordId.value = ''
    if (!records.items.some(item => String(item.id) === similarRecordId.value)) similarRecordId.value = ''
    recordsUpdatedAt.value = Date.now()
    recordsError.value = false
    if (refreshed) refreshMetabolism()
    return { ok: true, error: null }
  } catch (error) {
    if (current() && error.message === 'HTTP_401') { disconnect(); connectionMessage.value = t.value.keyError }
    else if (current() && error.name !== 'AbortError') recordsError.value = true
    return { ok: false, error }
  } finally {
    if (recordController === controller) {
      recordController = undefined; recordBackground = false; recordsLoading.value = false
    }
  }
}

async function runAnalysis() {
  if (disposed || !connected.value || maintenance.value || analysis.value.status === 'loading') return
  analysis.value = emptyAnalysis('loading')
  category.value = 'global'
  const epoch = dataGeneration
  const controller = new AbortController()
  analysisController = controller
  const params = {
    days: analysisOptions.days,
    force: analysisOptions.cacheMode !== 'reuse',
  }
  if (analysisOptions.timezone === 'local') {
    params.tz_offset_minutes = -new Date().getTimezoneOffset()
  }
  try {
    const response = await api.get('/dashboard/visualization', { params, signal: controller.signal, timeoutMs: 90000 })
    if (!disposed && epoch === dataGeneration && analysisController === controller) {
      analysis.value = analysisSnapshot(response.data)
      refreshMetabolism()
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && analysisController === controller) {
      if (error.message === 'HTTP_401') { disconnect(); connectionMessage.value = t.value.keyError }
      else if (error.code === 'analysis_snapshot_expired') analysis.value = emptyAnalysis('snapshot_expired')
      else if (error.name !== 'AbortError') analysis.value = emptyAnalysis('request_error')
    }
  } finally {
    if (analysisController === controller) analysisController = undefined
  }
}

const recordTags = computed(() => [
  ...new Set(records.items.flatMap(item => {
    const base = Array.isArray(item.tags) ? item.tags : []
    const refined = Array.isArray(item.nutrition?.refined_tags) ? item.nutrition.refined_tags : []
    return [...base, ...refined].filter(tag => typeof tag === 'string' && tag.trim())
  })),
].slice(0, 20))

let restoreBodyScroll
const anyOverlayOpen = computed(() => drawerOpen.value || showSettings.value || showSpotlight.value)
watch(anyOverlayOpen, open => {
  if (open) {
    if (restoreBodyScroll) return
    const body = document.body, overflow = body.style.overflow, padding = body.style.paddingRight
    const gutter = window.innerWidth - document.documentElement.clientWidth
    if (gutter > 0) body.style.paddingRight = `${parseFloat(getComputedStyle(body).paddingRight) + gutter}px`
    body.style.overflow = 'hidden'
    restoreBodyScroll = () => { body.style.overflow = overflow; body.style.paddingRight = padding }
  } else {
    restoreBodyScroll?.(); restoreBodyScroll = undefined
  }
})

async function openRecords(focusItemId = null, lens = 'all') {
  if (!connected.value || maintenance.value) return
  highlightedRecordId.value = focusItemId
  requestedDrawerLens.value = typeof lens === 'string' && lens ? lens : 'all'
  showSettings.value = false; showSpotlight.value = false; drawerOpen.value = true
  await nextTick()
  recordsDialog.value?.focus()
  fetchRecords()
}

function spotlightConstellationBridges() {
  constellationBridgeOnly.value = true
  graphRef.value?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
}

async function closeRecords({ restoreFocus = true } = {}) {
  drawerOpen.value = false
  highlightedRecordId.value = null
  requestedDrawerLens.value = 'all'
  if (restoreFocus) {
    await nextTick()
    recordsButton.value?.focus()
  }
}

function isEditableTarget(target) {
  if (!target || typeof target !== 'object') return false
  const tag = String(target.tagName || '').toUpperCase()
  if (tag === 'INPUT' || tag === 'TEXTAREA') return true
  if (target.isContentEditable) return true
  return Boolean(target.closest?.('[contenteditable="true"], [contenteditable=""]'))
}

function onWindowKeydown(event) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key.toLowerCase() === 'k' && !event.altKey && !event.shiftKey) {
    const macEditable = isApplePlatform && isEditableTarget(event.target)
    const matchesSpotlight = macEditable
      ? (event.metaKey && !event.ctrlKey)
      : (event.ctrlKey || event.metaKey)
    if (matchesSpotlight) {
      event.preventDefault()
      if (showSpotlight.value) {
        closeSpotlight()
      } else {
        if (drawerOpen.value) closeRecords({ restoreFocus: false })
        showSettings.value = false
        showSpotlight.value = true
      }
      return
    }
  }
  if (event.key === 'Escape') {
    if (showSpotlight.value) {
      event.preventDefault()
      closeSpotlight()
    } else if (showSettings.value) {
      event.preventDefault()
      closeSettings()
    } else if (drawerOpen.value) {
      event.preventDefault()
      closeRecords()
    }
  }
}

function updateCharts() {
  if (disposed || !charts) return
  charts.resize()
  charts.render({
    analysis: analysis.value,
    category: category.value,
    settings,
    constellation: metabolismData.value?.constellation || null,
    bridgeOnly: constellationBridgeOnly.value,
    sentimentMode: sentimentViewMode.value,
    labels: {
      categoryName: categoryLabel,
      noData: t.value.noData,
      missingMetric: t.value.missingMetric,
      returnGlobal: t.value.returnGlobal,
      pieCenterSamples: t.value.pieCenterSamples,
      dwellTooltip: t.value.categoriesDwellTooltip,
      echoAlertLine: t.value.echoAlertLine,
      echoSeriesName: t.value.repetition,
      sent: [t.value.positive, t.value.neutral, t.value.negative],
      graphRoot: t.value.graphRoot,
    },
  })
}

watch([analysis, category, settings, metabolismData, constellationBridgeOnly, sentimentViewMode], () => nextTick(updateCharts), { deep: true })
const resize = () => charts?.resize()
const onScroll = () => { isScrolled.value = window.scrollY > 8 }
let forcedColorsQuery = null
const onForcedColorsChange = () => nextTick(updateCharts)

onMounted(() => {
  charts = createCyberCharts(
    { pie: pieRef.value, graph: graphRef.value, repetition: repeatRef.value, sentiment: sentimentRef.value },
    key => { category.value = key },
    starId => { openRecords(starId) }
  )
  updateCharts()
  onScroll()
  window.addEventListener('resize', resize)
  window.addEventListener('scroll', onScroll, { passive: true })
  window.addEventListener('keydown', onWindowKeydown)
  if (typeof window.matchMedia === 'function') {
    forcedColorsQuery = window.matchMedia('(forced-colors: active)')
    forcedColorsQuery.addEventListener?.('change', onForcedColorsChange)
  }

  const rawHash = window.location.hash || ''
  if (rawHash.startsWith('#idm-bootstrap=')) {
    window.history.replaceState(null, '', window.location.pathname + window.location.search)
    let bootstrapCode = ''
    try {
      bootstrapCode = decodeURIComponent(rawHash.slice('#idm-bootstrap='.length)).trim()
    } catch {
      bootstrapCode = ''
    }
    if (api && bootstrapCode) {
      pairing.value = true
      const epoch = dataGeneration
      api.exchangeDesktopBootstrap(bootstrapCode)
        .then(async () => {
          if (disposed || epoch !== dataGeneration) return
          connected.value = true; serviceOnline.value = true
          await fetchRecords()
          if (disposed || epoch !== dataGeneration || !connected.value) return
          refreshMetabolism()
          loadNutritionConfig()
          if (runtimeDemoSandbox) {
            runAnalysis()
          }
        })
        .catch(() => { if (!disposed) probeHealth() })
        .finally(() => { if (!disposed) pairing.value = false })
    } else {
      probeHealth()
    }
  } else {
    probeHealth()
  }
  timer = setInterval(() => {
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
    if (!drawerOpen.value && !showSettings.value && !showSpotlight.value) fetchRecords(false, true)
  }, 30000)
})

onUnmounted(() => {
  disposed = true
  restoreBodyScroll?.(); restoreBodyScroll = undefined
  api?.disconnect()
  clearInterval(timer)
  cancelPendingSearch()
  recordController?.abort()
  analysisController?.abort()
  metabolismController?.abort()
  pairingsController?.abort()
  dietModeController?.abort()
  window.removeEventListener('resize', resize)
  window.removeEventListener('scroll', onScroll)
  window.removeEventListener('keydown', onWindowKeydown)
  forcedColorsQuery?.removeEventListener?.('change', onForcedColorsChange)
  forcedColorsQuery = null
  charts?.dispose()
})
</script>

<style scoped>
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

.spatial-stage {
  position: relative;
  z-index: 2;
  max-width: 1360px;
  margin: 0 auto;
  padding: 0 32px 64px;
  display: flex;
  flex-direction: column;
  gap: 36px;
  transition: filter 0.3s var(--spring-out), opacity 0.3s var(--spring-out);
}
.spatial-stage.is-curtain-blurred {
  filter: blur(9px) saturate(110%);
  pointer-events: none;
  user-select: none;
}

/* Calm Sticky Borderless Topbar (58px, <= 3 quiet right controls) */
.spatial-topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 58px;
  margin: 0 -32px -12px;
  padding: 0 32px;
  background: transparent;
  border-bottom: 1px solid transparent;
  transition: background-color 0.2s ease, border-color 0.2s ease, backdrop-filter 0.2s ease;
}
.spatial-topbar.is-scrolled {
  background: color-mix(in srgb, var(--bg-canvas) 82%, transparent);
  backdrop-filter: blur(20px) saturate(160%);
  -webkit-backdrop-filter: blur(20px) saturate(160%);
  border-bottom-color: var(--hairline);
}

.brand-cluster {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.prism-emblem {
  width: 22px;
  height: 22px;
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid var(--hairline);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
:global(.spatial-shell.light-mode) .prism-emblem {
  background: rgba(15, 23, 42, 0.045);
}
.prism-core {
  width: 6.5px;
  height: 6.5px;
  border-radius: 50%;
  background: var(--emblem-accent);
}

.brand-titles {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}
.spatial-title {
  margin: 0;
  font-size: 0.96rem;
  font-weight: 580;
  letter-spacing: -0.02em;
  color: var(--text-primary);
  white-space: nowrap;
}
.demo-sandbox-tag {
  font-size: 0.78rem;
  font-weight: 450;
  color: var(--text-tertiary);
  white-space: nowrap;
  cursor: help;
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.apple-nav-search-btn {
  display: inline-flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  min-width: 196px;
  height: 32px;
  padding: 0 7px 0 11px;
  border-radius: 9px;
  border: 1px solid var(--hairline);
  background: color-mix(in srgb, var(--text-primary) 3.5%, var(--surface-card));
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
  color: var(--text-tertiary);
  font: inherit;
  font-size: 0.79rem;
  font-weight: 450;
  cursor: pointer;
  transition: color 0.16s ease, background-color 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
}
:global(.spatial-shell.light-mode) .apple-nav-search-btn {
  background: #ffffff;
  border-color: rgba(17, 19, 24, 0.09);
  box-shadow: 0 1px 2px rgba(17, 19, 24, 0.04), inset 0 1px 0 rgba(255, 255, 255, 0.85);
}
.apple-nav-search-btn:hover {
  color: var(--text-primary);
  border-color: var(--hairline-strong);
  background: color-mix(in srgb, var(--text-primary) 5.5%, var(--surface-card));
}
:global(.spatial-shell.light-mode) .apple-nav-search-btn:hover {
  border-color: rgba(17, 19, 24, 0.15);
  box-shadow: 0 2px 6px -2px rgba(17, 19, 24, 0.08);
}
.nav-search-left {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.nav-search-text {
  white-space: nowrap;
}
.nav-search-shortcut {
  flex-shrink: 0;
}
@media (max-width: 600px) {
  .apple-nav-search-btn {
    min-width: 0;
    width: 32px;
    padding: 0;
    justify-content: center;
    gap: 0;
    border-radius: 999px;
    background: transparent;
    border-color: transparent;
    box-shadow: none;
  }
  .nav-search-text,
  .nav-search-shortcut {
    display: none;
  }
}
.filter-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--primary-color);
}

.connection-indicator {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-width: 24px;
  height: 32px;
  padding: 0 4px;
  font-size: 0.76rem;
  font-weight: 500;
  color: var(--text-tertiary);
}
.connection-indicator.is-warning {
  color: #d4a66a;
  padding: 0 6px;
}
:global(.spatial-shell.light-mode) .connection-indicator.is-warning {
  color: #8f6324;
}
.live-dot {
  width: 6.5px;
  height: 6.5px;
  border-radius: 50%;
  background: #64748b;
  flex-shrink: 0;
}
.connection-indicator.is-live .live-dot {
  background: #3fa882;
}
.connection-indicator.is-warning .live-dot {
  background: #d4a66a;
}

.quiet-icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  padding: 0;
  border-radius: 999px;
  border: none;
  background: transparent;
  color: var(--text-tertiary);
  cursor: pointer;
  transition: color 0.16s ease, background-color 0.16s ease;
}
.quiet-icon-btn:hover {
  color: var(--text-primary);
  background: var(--glass-bg-subtle);
}

/* Unified Opaque Tonal Surfaces (No Glass-on-Glass) */
.hero-bento,
.bento-card {
  position: relative;
  background: var(--surface-card, #101520);
  border: 1px solid var(--hairline);
  border-radius: var(--radius-xl);
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  box-shadow: none;
  transition: border-color 0.22s ease, background-color 0.22s ease;
}
:global(.spatial-shell.light-mode) .hero-bento,
:global(.spatial-shell.light-mode) .bento-card {
  background: var(--surface-card, #ffffff);
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}

.hero-bento {
  padding: 26px 28px 28px;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.hero-top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.hero-headline-group {
  display: flex;
  align-items: center;
  min-width: 0;
}

.eyebrow-row {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
}
.eyebrow-label {
  font-size: 0.92rem;
  font-weight: 580;
  letter-spacing: -0.01em;
  color: var(--text-primary);
}
.eyebrow-sep {
  font-size: 0.78rem;
  color: var(--text-tertiary);
  opacity: 0.5;
}
.exp-whisper {
  font-size: 0.76rem;
  font-weight: 450;
  color: var(--text-tertiary);
}
.archive-count-inline {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  margin-left: 8px;
  padding-left: 12px;
  border-left: 1px solid var(--hairline);
  font-size: 0.82rem;
  color: var(--text-tertiary);
  font-variant-numeric: tabular-nums;
}
.archive-count-inline strong {
  font-size: 1.06rem;
  font-weight: 560;
  color: var(--text-primary);
}
.active-filter-inline {
  margin-left: 6px;
  font-size: 0.76rem;
  color: var(--accent-ink);
}
.reset-cat-chip {
  font: inherit;
  font-size: 0.74rem;
  padding: 2px 9px;
  border-radius: 999px;
  border: none;
  background: var(--glass-bg-subtle);
  color: var(--text-secondary);
  cursor: pointer;
}
.reset-cat-chip:hover {
  background: var(--glass-bg-hover);
  color: var(--text-primary);
}

.hero-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.hero-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 32px;
  padding: 0 13px;
  border-radius: 999px;
  font: inherit;
  font-size: 0.79rem;
  font-weight: 520;
  cursor: pointer;
  transition: background-color 0.16s ease, color 0.16s ease, border-color 0.16s ease, opacity 0.16s ease;
}
.hero-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.hero-primary-btn {
  border: none;
  background: color-mix(in srgb, var(--primary-color) 18%, transparent);
  color: var(--text-primary);
  font-weight: 560;
}
.hero-primary-btn:hover:not(:disabled) {
  background: color-mix(in srgb, var(--primary-color) 26%, transparent);
}
.hero-ghost-btn {
  border: 1px solid var(--hairline);
  background: transparent;
  color: var(--text-secondary);
}
.hero-ghost-btn:hover:not(:disabled) {
  background: var(--glass-bg-subtle);
  color: var(--text-primary);
}
.hero-provenance-btn {
  border: none;
  padding: 0 8px;
  background: transparent;
  color: var(--text-tertiary);
  font-size: 0.76rem;
  font-weight: 480;
}
.hero-provenance-btn:hover,
.hero-provenance-btn.active {
  color: var(--text-primary);
  background: var(--glass-bg-subtle);
}

.spin-anim {
  animation: spin 0.9s linear infinite;
}
@keyframes spin {
  to { transform: rotate(360deg); }
}

.status-primary {
  margin: 0;
  font-size: 0.84rem;
  color: var(--text-secondary);
  line-height: 1.55;
}
.inline-error {
  margin: 0;
  font-size: 0.82rem;
  color: var(--ink-rose);
}

.provenance-status-lead {
  margin: 0;
  padding: 12px 16px 6px;
  border-left: 2px solid var(--hairline-strong);
  background: var(--glass-bg-subtle);
  border-radius: 0 10px 0 0;
  font-size: 0.78rem;
  color: var(--text-secondary);
  line-height: 1.55;
}
.provenance-drawer {
  padding: 12px 16px;
  border-left: 2px solid var(--hairline-strong);
  background: var(--glass-bg-subtle);
  border-radius: 0 10px 10px 0;
  font-size: 0.77rem;
  color: var(--text-tertiary);
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.provenance-drawer.is-joined {
  margin-top: -18px;
  padding-top: 4px;
  border-radius: 0 0 10px 0;
}
.provenance-meta-line {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 0;
  padding-bottom: 4px;
  border-bottom: 1px solid var(--hairline);
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}
.provenance-meta-line > span + span::before {
  content: '·';
  margin: 0 8px;
  color: var(--hairline-strong);
}
.provenance-drawer p {
  margin: 0;
  line-height: 1.55;
}

/* Asymmetric 12-Column Analytics Grid */
.bento-grid {
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: 24px;
}
.bento-span-5 {
  grid-column: span 5;
}
.bento-span-7 {
  grid-column: span 7;
}
.bento-span-6 {
  grid-column: span 6;
}

.bento-card {
  height: 100%;
  padding: 26px 28px;
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.interactive-card {
  cursor: pointer;
}

.bento-card-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.bento-card-head h2 {
  margin: 0;
  font-size: 0.92rem;
  font-weight: 580;
  letter-spacing: -0.012em;
  color: var(--text-primary);
}
.card-pill {
  font-size: 0.74rem;
  font-weight: 480;
  font-variant-numeric: tabular-nums;
  padding: 0;
  color: var(--text-tertiary);
  white-space: nowrap;
}
.accent-pill {
  color: var(--accent-ink);
}
.clickable-card-pill {
  font-family: inherit;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--glass-bg-subtle);
  border: none;
  cursor: pointer;
  transition: background-color 0.16s ease, color 0.16s ease;
}
.clickable-card-pill:hover {
  background: var(--glass-bg-hover);
  color: var(--text-primary);
}
.card-pill.tone-emerald {
  color: #6bc4a0;
}
:global(.spatial-shell.light-mode) .card-pill.tone-emerald {
  color: #2f7d60;
}
.card-pill.tone-cyan {
  color: var(--text-secondary);
}
.card-pill.tone-amber {
  color: #d4a66a;
}
:global(.spatial-shell.light-mode) .card-pill.tone-amber {
  color: #8f6324;
}

.chart-container {
  width: 100%;
  height: 292px;
}
.chart-container.pie-with-matrix {
  height: 228px;
}
.chart-container.chart-with-footer {
  height: 264px;
}

.card-head-tools {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.bridge-lens-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--text-secondary);
}
.bridge-spark {
  width: 5.5px;
  height: 5.5px;
  border-radius: 50%;
  background: var(--primary-color);
  opacity: 0.72;
}
.bridge-lens-btn.is-active {
  color: var(--text-primary);
  background: color-mix(in srgb, var(--primary-color) 16%, transparent);
}
.bridge-lens-btn.is-active .bridge-spark {
  opacity: 1;
}

.mini-seg-switch {
  display: inline-flex;
  padding: 2px;
  border-radius: 999px;
  border: none;
  background: rgba(255, 255, 255, 0.045);
}
:global(.spatial-shell.light-mode) .mini-seg-switch {
  background: rgba(15, 23, 42, 0.045);
}
.mini-seg-btn {
  font: inherit;
  font-size: 0.72rem;
  font-weight: 500;
  padding: 2px 9px;
  border: none;
  border-radius: 999px;
  background: transparent;
  color: var(--text-tertiary);
  cursor: pointer;
  transition: color 0.16s ease, background-color 0.16s ease;
}
.mini-seg-btn.active {
  background: rgba(255, 255, 255, 0.11);
  color: var(--text-primary);
}
:global(.spatial-shell.light-mode) .mini-seg-btn.active {
  background: #ffffff;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

/* Borderless 2-Column Editorial Legend Rows */
.topic-pill-matrix {
  margin-top: auto;
  padding-top: 12px;
  border-top: 1px solid var(--hairline);
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 2px 18px;
}
.topic-chip-btn {
  font: inherit;
  font-size: 0.76rem;
  font-variant-numeric: tabular-nums;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 8px;
  border-radius: 8px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  min-width: 0;
  transition: background-color 0.15s ease, color 0.15s ease, opacity 0.15s ease;
}
.topic-chip-btn:hover {
  background: var(--glass-bg-subtle);
  color: var(--text-primary);
}
.topic-chip-btn.active {
  background: color-mix(in srgb, var(--topic-hue) 12%, transparent);
  color: var(--text-primary);
}
.topic-chip-btn.dimmed {
  opacity: 0.45;
}
.topic-dot {
  width: 6.5px;
  height: 6.5px;
  border-radius: 50%;
  background: var(--topic-hue);
  flex-shrink: 0;
}
.topic-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.topic-pct {
  margin-left: auto;
  font-weight: 560;
  color: var(--text-primary);
  white-space: nowrap;
}
.topic-dwell {
  font-size: 0.72rem;
  color: var(--text-tertiary);
  white-space: nowrap;
}
.topic-dwell.is-heavy {
  color: #6bc4a0;
}
:global(.spatial-shell.light-mode) .topic-dwell.is-heavy {
  color: #2f7d60;
}

.card-micro-footer {
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid var(--hairline);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 0.74rem;
  font-variant-numeric: tabular-nums;
  color: var(--text-tertiary);
}
.micro-stat {
  font-weight: 480;
  color: var(--text-secondary);
}
.micro-key-hint {
  margin-left: auto;
  color: var(--text-tertiary);
}

@media (forced-colors: active) {
  .hero-bento,
  .bento-card {
    background: Canvas;
    color: CanvasText;
    border-color: ButtonBorder;
  }
  .hero-btn,
  .apple-nav-search-btn,
  .quiet-icon-btn,
  .mini-seg-switch {
    border: 1px solid ButtonBorder;
  }
  .topic-chip-btn.active,
  .mini-seg-btn.active {
    forced-color-adjust: none;
    background: SelectedItem;
    color: SelectedItemText;
  }
}

@media (max-width: 1080px) {
  .spatial-stage {
    padding: 0 20px 48px;
    gap: 28px;
  }
  .spatial-topbar {
    margin: 0 -20px -8px;
    padding: 0 20px;
  }
}
@media (max-width: 840px) {
  .spatial-stage {
    padding: 0 16px 36px;
    gap: 24px;
  }
  .spatial-topbar {
    margin: 0 -16px -6px;
    padding: 0 16px;
  }
  .bento-span-5,
  .bento-span-7,
  .bento-span-6 {
    grid-column: span 12;
  }
}
@media (max-width: 600px) {
  .spatial-topbar {
    height: auto;
    min-height: 54px;
    padding: 8px 16px;
    gap: 10px;
  }
  .brand-titles {
    gap: 6px;
  }
  .spatial-title {
    font-size: 0.9rem;
  }
  .topbar-actions {
    gap: 6px;
  }
  .apple-nav-search-btn {
    width: 32px;
    height: 32px;
    padding: 0;
    justify-content: center;
    background: var(--glass-bg-subtle);
  }
  .nav-search-text,
  .nav-search-shortcut {
    display: none;
  }
  .hero-bento {
    padding: 20px 18px 22px;
  }
  .hero-top-row {
    align-items: flex-start;
  }
  .bento-card {
    padding: 20px 18px;
  }
  .bento-card-head {
    flex-wrap: wrap;
    gap: 8px;
  }
  .card-head-tools {
    flex-wrap: wrap;
  }
  .topic-pill-matrix {
    grid-template-columns: 1fr;
    gap: 2px;
  }
}
</style>
