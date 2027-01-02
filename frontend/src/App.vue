<template>
  <div
    class="spatial-shell dashboard-container"
    :style="customStyles"
    :data-density="settings.density"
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

      <!-- Prominent Synthetic Sample Preview Banner (only when user opts into preview) -->
      <div
        v-if="isSampleView"
        class="sample-preview-banner"
        role="region"
        :aria-label="t.sampleBannerBadge"
        :inert="drawerOpen || showSpotlight || showSettings"
        data-testid="sample-preview-banner"
      >
        <div class="sample-banner-copy">
          <span class="sample-banner-pill">
            <span class="sample-banner-dot" aria-hidden="true"></span>
            <span>{{ t.sampleBannerBadge }}</span>
          </span>
          <span class="sample-banner-text">{{ t.sampleBannerDesc }}</span>
        </div>
        <div class="sample-banner-actions">
          <button
            type="button"
            class="glass-pill-btn primary-btn sample-banner-btn"
            data-testid="sample-connect-btn"
            @click="openConnectPreferencesFromSample"
          >
            {{ t.sampleConnectCta }}
          </button>
          <button
            type="button"
            class="glass-pill-btn sample-banner-btn"
            data-testid="sample-exit-btn"
            @click="exitSamplePreviewAndReset"
          >
            {{ t.sampleExitCta }}
          </button>
        </div>
      </div>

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
                <strong data-testid="saved-total">{{ displayRecords.total ?? '—' }}</strong>
                <span>{{ hasActiveFilters ? t.filteredPages : (lang === 'zh' ? '篇' : 'pages') }}</span>
              </span>
              <span v-if="hasActiveFilters" class="active-filter-chip" data-testid="active-filter-strip">
                <span>{{ t.activeFilterBadge }}: {{ activeFilterSummary }}</span>
                <button
                  type="button"
                  class="active-filter-clear-btn"
                  data-testid="active-filter-clear"
                  :aria-label="t.clearActiveFilterBtn"
                  :title="t.clearActiveFilterBtn"
                  :disabled="maintenance || recordsLoading"
                  @click="clearRecordFilters"
                >×</button>
              </span>
              <button
                v-if="connected && !isSampleView && analysis.status === 'ready' && snapshotNewCount > 0"
                type="button"
                class="ambient-stale-pill"
                :disabled="maintenance || analysis.status === 'loading'"
                data-testid="ambient-stale-pill"
                @click="runAnalysis"
              >
                <span class="ambient-stale-dot" aria-hidden="true"></span>
                <span>{{ snapshotNewCount === 1 ? t.ambientStaleHintOne : t.ambientStaleHint.replace('{n}', String(snapshotNewCount)) }}</span>
              </button>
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
              <span>{{ analysis.status === 'loading' ? t.running : (displayAnalysis.status === 'ready' ? t.runUpdate : t.run) }}</span>
            </button>

            <button
              ref="recordsButton"
              type="button"
              class="hero-btn hero-ghost-btn"
              @click="openRecords()"
              :disabled="!isInteractiveWorkspace || maintenance"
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
        <div v-if="syncStatusError" class="inline-error inline-error-row" role="alert" data-testid="sync-status-error">
          <span>{{ syncStatusError }}</span>
          <button type="button" class="inline-error-dismiss" :aria-label="t.close" @click="syncStatusError = ''">×</button>
        </div>

        <!-- Single accessible status node -->
        <p
          role="status"
          aria-live="polite"
          data-testid="analysis-status"
          :class="displayAnalysis.status === 'ready' ? (showProvenance ? 'provenance-status-lead' : 'sr-only') : 'status-primary'"
        >
          <span v-if="!connected && !isSampleView">{{ t.connectHint }} </span>
          <span>{{ analysisHeadline }}</span>
          <span class="provenance-inline">{{ analysisCoverageDetail ? ' ' + analysisCoverageDetail : '' }}</span>
        </p>

        <!-- Progressive Disclosure Provenance Panel -->
        <div
          v-show="showProvenance"
          class="provenance-drawer"
          :class="{ 'is-joined': displayAnalysis.status === 'ready' }"
          data-testid="provenance-panel"
        >
          <div v-if="displayAnalysis.status === 'ready' || recordsUpdatedAt" class="provenance-meta-line">
            <template v-if="displayAnalysis.status === 'ready'">
              <span>{{ displayAnalysis.dateTimezone }}（{{ displayAnalysis.cached ? t.cachedHitBadge : t.freshComputeBadge }}）</span>
              <span v-if="peakHourLabel">{{ t.peakHour }} {{ peakHourLabel }}</span>
              <span v-if="highSimilarityCount !== null">{{ t.highSimPairs }} {{ highSimilarityCount }}</span>
              <span v-if="sentimentMixLabel">{{ sentimentMixLabel }}</span>
            </template>
            <span v-if="recordsUpdatedAt" data-testid="records-status">
              {{ t.updated }} {{ formatTime(records.snapshotAt) }}<template v-if="recordsRefreshed"> · {{ t.recordsRefreshed }}</template><span v-if="recordsError"> · {{ t.stale }}</span>
            </span>
          </div>
          <p>{{ t.recordLimit }} {{ t.snapshotHint }} {{ t.analysisLimit }}</p>
          <p v-if="displayAnalysis.generatedAt">{{ t.snapshot }} {{ formatTime(displayAnalysis.generatedAt) }}</p>
          <p v-if="displayAnalysis.window.from_ts != null">
            {{ t.window }} {{ formatZoneTime(displayAnalysis.window.from_ts, displayAnalysis.dateTimezone) }} — {{ formatZoneTime(displayAnalysis.window.to_ts, displayAnalysis.dateTimezone) }} ({{ displayAnalysis.dateTimezone }})
          </p>
          <p v-if="displayAnalysis.window.truncated" role="alert">
            {{ t.truncated.replace('{n}', displayAnalysis.window.input_count).replace('{total}', displayAnalysis.window.available_count) }}
          </p>
          <p v-if="displayAnalysis.status === 'ready'">
            {{ t.coverage.replace('{n}', displayAnalysis.window.processed_count).replace('{total}', displayAnalysis.window.available_count) }}
          </p>
        </div>

        <!-- Integrated Matte Sculpted Dial, 24h Rhythm, Mode Strip & Serendipity -->
        <CognitiveMetabolismStudio
          :metabolism="displayMetabolism"
          :records-items="displayRecords.items"
          :active-diet-mode="settings.dietMode"
          :is-sample="isSampleView"
          :lang="lang"
          :t="t"
          @select-diet-mode="selectDietMode"
          @inspect-item="openRecords"
        />
      </section>

      <!-- First-Run Welcome Card (only when disconnected, not in sample preview, and not in desktop sandbox) -->
      <OnboardingWelcomeCard
        v-if="!connected && !samplePreviewActive && !runtimeDemoSandbox"
        :inert="drawerOpen || showSpotlight || showSettings"
        :t="t"
        :service-online="serviceOnline"
        @connect="openConnectPreferences"
        @enter-sample="enterSamplePreviewClean"
      />

      <!-- Narrative Information Diet Receipt & Connected Cold-Start Strip -->
      <DietNarrativeReceipt
        :inert="drawerOpen || showSpotlight || showSettings"
        :connected="connected"
        :is-sample="isSampleView"
        :diet-mode="settings.dietMode"
        :records-total="displayRecords.total"
        :has-active-filters="hasActiveFilters"
        :analysis="displayAnalysis"
        :metabolism="displayMetabolism"
        :records-items="displayRecords.items"
        :category-map="constellationCategoryMap"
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

      <!-- Anti-Hoarding Continue Reading Shelf (auto-hides when 0 half-read items exist) -->
      <ContinueReadingShelf
        :inert="drawerOpen || showSpotlight || showSettings"
        :records-items="displayRecords.items"
        :category-map="constellationCategoryMap"
        :is-sample="isSampleView"
        :is-light-mode="settings.isLightMode"
        :disabled="maintenance"
        :pending-ids="continuePendingIds"
        :action-error="continueActionError"
        :t="t"
        @inspect-item="id => openRecords(id)"
        @mark-done="markContinueItemDone"
        @dismiss-item="dismissContinueItem"
        @dismiss-error="continueActionError = ''"
      />

      <!-- Asymmetric 12-Column Analytics Grid -->
      <main class="bento-grid dashboard-grid" :inert="drawerOpen || showSpotlight || showSettings" :aria-label="t.charts">
        <article class="bento-card tech-card spotlight-card bento-span-5" @mousemove="onCardPointerMove">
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
              <div v-if="hasSentimentSeries" class="mini-seg-switch" role="group" :aria-label="t.sentiment" data-testid="sentiment-mode-switch">
                <button
                  type="button"
                  class="mini-seg-btn"
                  :class="{ active: sentimentViewMode === 'bar' }"
                  :aria-pressed="sentimentViewMode === 'bar'"
                  @click="sentimentViewMode = 'bar'"
                >
                  {{ t.sentModeBar }}
                </button>
                <button
                  type="button"
                  class="mini-seg-btn"
                  :class="{ active: sentimentViewMode === 'line' }"
                  :aria-pressed="sentimentViewMode === 'line'"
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

    <!-- Spotlight Command Palette (Ctrl+K / Cmd+K) -->
    <SpotlightModal
      :open="showSpotlight"
      :is-light-mode="settings.isLightMode"
      :connected="isInteractiveWorkspace"
      :is-sample="isSampleView"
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
      :items="displayRecords.items"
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
      @inspect-item="id => openRecords(id)"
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
      :active-maintenance-op="activeMaintenanceOp"
      :maintenance-message="maintenanceMessage"
      :analysis-loading="analysis.status === 'loading'"
      :analysis-ready="displayAnalysis.status === 'ready'"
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
      :nutrition-probing="nutritionProbing"
      :nutrition-testing="nutritionTesting"
      :nutrition-batch-loading="nutritionBatchLoading"
      :nutrition-message="nutritionMessage"
      :nutrition-error="nutritionIsError"
      :ollama-test-result="ollamaTestResult"
      :models-status="modelsStatus"
      :models-loading="modelsLoading"
      :models-error="modelsError"
      :diagnostics-bundle="diagnosticsBundle"
      :diagnostics-loading="diagnosticsLoading"
      :diagnostics-error="diagnosticsError"
      :diagnostics-copied="diagnosticsCopied"
      :diagnostics-downloaded="diagnosticsDownloaded"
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
      @refresh-models-status="loadModelsStatus"
      @copy-diagnostics="copyDiagnosticsJson"
      @download-diagnostics="downloadDiagnosticsJson"
      @save-nutrition-config="saveNutritionConfig"
      @clear-nutrition-api-key="clearNutritionApiKey"
      @probe-ollama="probeOllamaModels"
      @test-ollama="testOllamaConnection"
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
      @window-days-changed="onWindowDaysChanged"
      @clear-maintenance-message="onClearMaintenanceMessage"
    />

    <!-- Right-Side Reading Trace Drawer -->
    <RecordsDrawer
      ref="recordsDialog"
      :open="drawerOpen"
      :records="displayRecords"
      :category-map="constellationCategoryMap"
      :is-sample="isSampleView"
      :maintenance="maintenance"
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
      :resonance-loading-ids="drawerResonanceLoadingMap"
      :curating-ids="drawerCuratingMap"
      :curate-saved-id="drawerCurateSavedId"
      :nutrition-enabled="connected && Boolean(nutritionConfig?.enabled)"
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
import './styles/app-shell.css'
import AmbientParticleField from './components/AmbientParticleField.vue'
import CognitiveMetabolismStudio from './components/CognitiveMetabolismStudio.vue'
import OnboardingWelcomeCard from './components/OnboardingWelcomeCard.vue'
import DietNarrativeReceipt from './components/DietNarrativeReceipt.vue'
import ContinueReadingShelf from './components/ContinueReadingShelf.vue'
import SpotlightModal from './components/SpotlightModal.vue'
import PreferencesModal from './components/PreferencesModal.vue'
import RecordsDrawer from './components/RecordsDrawer.vue'
import { createCyberCharts, resolveStarCategory } from './cyber-charts.js'
import { createLocalApi } from './local-api.js'
import {
  analysisSnapshot,
  emptyAnalysis,
  recordsPage,
  mergeRecordsPage,
} from './dashboard-data.js'
import { formatRequestError } from './composables/useErrorFormatting.js'
import { usePreferences } from './composables/usePreferences.js'
import { useSamplePreview } from './composables/useSamplePreview.js'
import { useDiagnosticsAndModels } from './composables/useDiagnosticsAndModels.js'
import { useAnalyticsViewModel } from './composables/useAnalyticsViewModel.js'
import { useNutritionSidecar } from './composables/useNutritionSidecar.js'
import { useSpotlightState } from './composables/useSpotlightState.js'
import { useVaultAndEngine } from './composables/useVaultAndEngine.js'
import { useMetabolism } from './composables/useMetabolism.js'
import { useDrawerResonance } from './composables/useDrawerResonance.js'

const {
  settings,
  lang,
  t,
  activeDietPreset,
  customStyles,
  isApplePlatform,
  shortcutLabel,
  shortcutTitleHint,
  toggleTheme,
} = usePreferences()

const {
  samplePreviewActive,
  sampleRecords,
  sampleAnalysis,
  sampleMetabolism,
  enterSamplePreview,
  exitSamplePreview,
  curateSampleItem,
  markSampleItemDone,
} = useSamplePreview(lang)

const showSettings = ref(false)
const activePrefTab = ref('connection')
const showSpotlight = ref(false)
const showProvenance = ref(false)
const isScrolled = ref(false)
const highlightedRecordId = ref(null)
const requestedDrawerLens = ref('all')
const constellationBridgeOnly = ref(false)
const sentimentViewMode = ref('bar')

let api
const runtimeSameOrigin = typeof document !== 'undefined' && Boolean(document.querySelector('meta[name="idm-same-origin-api"]'))
const runtimeDemoSandbox = typeof document !== 'undefined' && Boolean(document.querySelector('meta[name="idm-demo-sandbox"]'))
try {
  api = createLocalApi(import.meta.env.VITE_API_BASE_URL || (runtimeSameOrigin ? window.location.origin : 'http://127.0.0.1:8000'))
} catch { /* Invalid non-loopback endpoint rejected safely */ }

const serviceOnline = ref(null)
const healthChecking = ref(false)
const connected = ref(false)
const pairing = ref(false)
const keyDraft = ref('')
const connectionMessage = ref('')
const maintenance = ref(false)
const maintenanceMessage = ref('')
const analysisOptions = reactive({ days: 7, timezone: 'utc', cacheMode: 'force' })

const isSampleView = computed(() => !connected.value && samplePreviewActive.value)
const isInteractiveWorkspace = computed(() => connected.value || isSampleView.value)
const connectionStatusLabel = computed(() => {
  if (serviceOnline.value === false) return t.value.serviceOffline
  return connected.value ? t.value.connected : t.value.disconnected
})

const drawerCuratingMap = reactive({})
const drawerCurateSavedId = ref(null)
const drawerActionError = ref('')
const continuePendingIds = ref([])
const continueActionError = ref('')
let curateSavedTimer = null
let resizeRafId = 0

let dataGeneration = 0
const emptyRecords = () => ({ items: [], total: null, page: 0, pageSize: 50, hasMore: false, nextCursor: null, snapshotAt: null })
const records = reactive(emptyRecords())
const recordsLoading = ref(false)
const recordsError = ref(false)
const recordsUpdatedAt = ref(null)
const recordsRefreshed = ref(false)
const analysis = ref(emptyAnalysis())
const category = ref('global')
const drawerOpen = ref(false)
const deleteRecordId = ref('')

const recordsDialog = ref(null)
const recordsButton = ref(null)
const settingsButton = ref(null)
const spotlightButton = ref(null)
const pieRef = ref(null)
const graphRef = ref(null)
const repeatRef = ref(null)
const sentimentRef = ref(null)

let recordController
let analysisController
let timer
let charts
const curationSeqByItem = new Map()
let recordBackground = false
let disposed = false

const formatError = error => formatRequestError(error, t.value)
const handleUnauthorized = () => {
  disconnect()
  connectionMessage.value = t.value.keyError
}

const {
  metabolismData,
  syncStatusError,
  snapshotNewCount,
  clearAmbientMetabolismTimer,
  abortMetabolismRequests,
  resetMetabolismState,
  markSnapshotBaseline,
  observeBackgroundTotal,
  refreshMetabolism,
  selectDietMode,
} = useMetabolism({
  getApi: () => api,
  connected,
  maintenance,
  analysis,
  analysisOptions,
  settings,
  t,
  getEpoch: () => dataGeneration,
  isDisposed: () => disposed,
  formatError,
  onUnauthorized: handleUnauthorized,
  hasActiveFilters: () => hasActiveFilters.value,
})

const displayRecords = computed(() => (isSampleView.value ? sampleRecords.value : records))
const displayAnalysis = computed(() => (isSampleView.value ? sampleAnalysis.value : analysis.value))
const displayMetabolism = computed(() => (isSampleView.value ? sampleMetabolism.value : metabolismData.value))

const constellationCategoryMap = computed(() => {
  const nodes = displayMetabolism.value?.constellation?.nodes
  if (!Array.isArray(nodes) || !nodes.length) return null
  const map = new Map()
  for (const s of nodes) {
    if (s && typeof s === 'object' && s.id !== null && s.id !== undefined) {
      map.set(String(s.id), resolveStarCategory(s))
    }
  }
  return map
})

const {
  modelsStatus,
  modelsLoading,
  modelsError,
  diagnosticsBundle,
  diagnosticsLoading,
  diagnosticsError,
  diagnosticsCopied,
  diagnosticsDownloaded,
  loadModelsStatus,
  copyDiagnosticsJson,
  downloadDiagnosticsJson,
  resetDiagnosticsAndModels,
} = useDiagnosticsAndModels({
  getApi: () => api,
  connected,
  maintenance,
  getEpoch: () => dataGeneration,
  isDisposed: () => disposed,
  t,
  formatError,
  onUnauthorized: handleUnauthorized,
})

const {
  nutritionConfig,
  nutritionDraft,
  nutritionSaving,
  nutritionProbing,
  nutritionTesting,
  nutritionBatchLoading,
  nutritionMessage,
  nutritionIsError,
  ollamaTestResult,
  drawerNutritionLoadingId,
  drawerNutritionLoadingMap,
  clearNutritionTransientLoading,
  resetNutritionState,
  loadNutritionConfig,
  probeOllamaModels,
  testOllamaConnection,
  saveNutritionConfig,
  clearNutritionApiKey,
  runBatchNutrition,
  analyzeItemNutrition,
} = useNutritionSidecar({
  getApi: () => api,
  connected,
  maintenance,
  records,
  settings,
  t,
  drawerActionError,
  getEpoch: () => dataGeneration,
  isDisposed: () => disposed,
  formatError,
  onUnauthorized: handleUnauthorized,
})

const {
  activeMaintenanceOp,
  restoreFile,
  importFile,
  exportOptions,
  backupOptions,
  summaryData,
  summaryLoading,
  historyData,
  historyLoading,
  summaryError,
  attentionData,
  attentionLoading,
  inferenceData,
  inferenceLoading,
  pendingPairings,
  pairingsLoading,
  resolvingPairingId,
  clearVaultEngineCaches,
  clearPairingsOnReset,
  clearFilesOnDisconnect,
  abortPairings,
  selectBackup,
  selectImportFile,
  downloadBackup,
  submitImport,
  downloadExport,
  restoreBackup,
  deleteAll,
  deleteRecord,
  runLibrarySummary,
  loadAnalysisHistory,
  runAttentionSummary,
  loadInferenceStatus,
  reindexEmbeddings,
  loadPendingPairings,
  resolvePairing,
} = useVaultAndEngine({
  getApi: () => api,
  connected,
  maintenance,
  maintenanceMessage,
  connectionMessage,
  records,
  analysisOptions,
  t,
  getEpoch: () => dataGeneration,
  isDisposed: () => disposed,
  formatError,
  onUnauthorized: handleUnauthorized,
  resetData,
  afterMutationRefresh: async epoch => {
    await fetchRecords()
    if (!disposed && epoch === dataGeneration && connected.value) {
      refreshMetabolism()
      loadNutritionConfig()
    }
  },
})

const {
  categoryLabel,
  sourceLabel,
  formatTime,
  formatZoneTime,
  isLiveConstellation,
  analysisHeadline,
  analysisCoverageDetail,
  highSimilarityCount,
  cognitiveAgitation,
  peakHourLabel,
  sentimentMixLabel,
  activeCrossBridgeCount,
  constellationBadgeText,
  echoDiagnosticBadge,
  hasSentimentSeries,
  topicBreakdown,
  hasTopicDwellRing,
  echoFooterMeta,
  sentimentFooterText,
} = useAnalyticsViewModel({
  analysis: displayAnalysis,
  metabolismData: displayMetabolism,
  category,
  attentionData,
  analysisOptions,
  settings,
  lang,
  t,
})

const {
  filterDraft,
  activeFilters,
  hasActiveFilters,
  activeFilterSummary,
  rankedData,
  rankedLoading,
  rankedError,
  similarData,
  similarLoading,
  similarError,
  similarRecordId,
  cancelPendingSearch,
  clearSpotlightTransient,
  resetSpotlightFilters,
  applyRecordFilters,
  clearRecordFilters,
  loadSimilarRecords,
} = useSpotlightState({
  getApi: () => api,
  connected,
  samplePreviewActive,
  sampleRecords,
  maintenance,
  showSpotlight,
  sourceLabel,
  fetchRecords,
  onCloseSpotlight: closeSpotlight,
  getEpoch: () => dataGeneration,
  isDisposed: () => disposed,
  formatError,
  onUnauthorized: handleUnauthorized,
})

async function probeHealth() {
  if (disposed || !api || healthChecking.value) {
    if (!disposed && !api) serviceOnline.value = false
    return
  }
  healthChecking.value = true
  try {
    const ok = await api.health()
    if (!disposed) serviceOnline.value = ok
  } finally {
    if (!disposed) healthChecking.value = false
  }
}

const {
  drawerResonanceMap,
  drawerResonanceLoadingId,
  drawerResonanceLoadingMap,
  clearDrawerResonance,
  loadDrawerItemResonance,
} = useDrawerResonance({
  getApi: () => api,
  connected,
  maintenance,
  isSampleView,
  sampleMetabolism,
  sampleRecords,
  getEpoch: () => dataGeneration,
  isDisposed: () => disposed,
  onUnauthorized: handleUnauthorized,
})

function openConnectPreferences() {
  activePrefTab.value = 'connection'
  showSettings.value = true
}
function clearDrawerCurateSaved() {
  clearTimeout(curateSavedTimer); curateSavedTimer = null; drawerCurateSavedId.value = null
}
function markDrawerCurateSaved(itemId) {
  clearTimeout(curateSavedTimer)
  drawerCurateSavedId.value = itemId
  curateSavedTimer = setTimeout(() => { if (!disposed) drawerCurateSavedId.value = null }, 1600)
}
const onWindowDaysChanged = () => { if (!disposed && connected.value && !maintenance.value) refreshMetabolism() }
const onClearMaintenanceMessage = () => { if (!maintenance.value) maintenanceMessage.value = '' }
const openConnectPreferencesFromSample = () => { exitSamplePreviewAndReset(); openConnectPreferences() }
async function closeSettings() { showSettings.value = false; await nextTick(); settingsButton.value?.focus() }
async function closeSpotlight() { showSpotlight.value = false; await nextTick(); spotlightButton.value?.focus() }

function resetSampleViewUi() {
  category.value = 'global'
  constellationBridgeOnly.value = false
  clearSpotlightTransient()
  clearDrawerResonance()
  drawerActionError.value = ''
  continuePendingIds.value = []
  continueActionError.value = ''
}
function enterSamplePreviewClean() { dataGeneration++; resetSampleViewUi(); enterSamplePreview() }
function exitSamplePreviewAndReset() {
  exitSamplePreview()
  drawerOpen.value = false
  showSpotlight.value = false
  resetSampleViewUi()
  resetSpotlightFilters()
}

function onCardPointerMove(event) {
  const card = event.currentTarget
  if (!card) return
  const rect = card.getBoundingClientRect()
  card.style.setProperty('--spot-x', `${Math.round(event.clientX - rect.left)}px`)
  card.style.setProperty('--spot-y', `${Math.round(event.clientY - rect.top)}px`)
}

function clearSecondaryCaches() {
  clearVaultEngineCaches()
  clearNutritionTransientLoading()
  clearSpotlightTransient()
  resetDiagnosticsAndModels()
  resetMetabolismState()
  curationSeqByItem.clear()
  for (const k of Object.keys(drawerCuratingMap)) delete drawerCuratingMap[k]
  clearDrawerCurateSaved()
  clearDrawerResonance()
  drawerActionError.value = ''
  continuePendingIds.value = []
  continueActionError.value = ''
  constellationBridgeOnly.value = false
  highlightedRecordId.value = null
}

function resetData({ preserveFilters = false } = {}) {
  dataGeneration++
  cancelPendingSearch()
  clearAmbientMetabolismTimer()
  recordController?.abort()
  analysisController?.abort()
  abortMetabolismRequests()
  recordController = undefined
  analysisController = undefined
  recordBackground = false
  Object.assign(records, emptyRecords())
  recordsLoading.value = false
  recordsError.value = false
  recordsUpdatedAt.value = null
  recordsRefreshed.value = false
  analysis.value = emptyAnalysis()
  category.value = 'global'
  deleteRecordId.value = ''
  clearPairingsOnReset()
  clearSecondaryCaches()
  resetNutritionState()
  if (!preserveFilters) resetSpotlightFilters()
}

function disconnect() {
  api?.disconnect()
  exitSamplePreview()
  connected.value = false
  keyDraft.value = ''
  maintenance.value = false
  resetData()
  clearFilesOnDisconnect()
  drawerOpen.value = false
  showSpotlight.value = false
  activePrefTab.value = 'connection'
  showSettings.value = true
}

async function connect() {
  if (disposed || pairing.value || connected.value) return
  pairing.value = true
  connectionMessage.value = ''
  exitSamplePreview()
  resetData()
  const epoch = dataGeneration
  try {
    if (!api) throw new Error('INVALID_LOCAL_API')
    await api.pair(keyDraft.value.trim())
    if (disposed || epoch !== dataGeneration) return
    exitSamplePreview()
    connected.value = true
    serviceOnline.value = true
    keyDraft.value = ''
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

async function updateItemCuration(patch, { errorTarget = 'drawer' } = {}) {
  if (disposed || maintenance.value || !patch?.item_id) return
  if (isSampleView.value) {
    curateSampleItem(patch)
    if (errorTarget !== 'continue') markDrawerCurateSaved(patch.item_id)
    return
  }
  if (!connected.value || !api) return
  const itemKey = String(patch.item_id)
  if (errorTarget === 'continue') {
    if (continuePendingIds.value.includes(itemKey)) return
    continueActionError.value = ''
    continuePendingIds.value = [...continuePendingIds.value, itemKey]
  } else {
    drawerActionError.value = ''
    drawerCuratingMap[itemKey] = true
  }
  const epoch = dataGeneration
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
      if (errorTarget !== 'continue') markDrawerCurateSaved(patch.item_id)
      if (patch.custom_category !== undefined || patch.clear_custom_category || patch.starred !== undefined) {
        refreshMetabolism()
      }
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && curationSeqByItem.get(itemKey) === seq) {
      if (error.message === 'HTTP_401') handleUnauthorized()
      else if (error.name !== 'AbortError') {
        if (errorTarget === 'continue') continueActionError.value = formatError(error)
        else drawerActionError.value = formatError(error)
      }
    }
  } finally {
    if (!disposed && epoch === dataGeneration && curationSeqByItem.get(itemKey) === seq) {
      if (errorTarget === 'continue') {
        continuePendingIds.value = continuePendingIds.value.filter(id => id !== itemKey)
      } else {
        delete drawerCuratingMap[itemKey]
      }
    }
  }
}

function applyContinueOverride(payload, override) {
  const itemId = typeof payload === 'object' ? payload?.item_id : payload
  if (!itemId || maintenance.value) return
  if (isSampleView.value) {
    if (override === 'deep') markSampleItemDone(itemId)
    else curateSampleItem({ item_id: itemId, digestion_override: override })
    return
  }
  updateItemCuration({ item_id: itemId, digestion_override: override }, { errorTarget: 'continue' })
}
const markContinueItemDone = payload => applyContinueOverride(payload, 'deep')
const dismissContinueItem = payload => applyContinueOverride(payload, 'dismissed')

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
  recordController = controller
  recordBackground = background
  const current = () => !disposed && epoch === dataGeneration && recordController === controller && !controller.signal.aborted
  try {
    let response
    let refreshed = false
    try {
      response = await api.get('/items', { params: buildItemsParams(append), signal: controller.signal })
    } catch (error) {
      if (!append || error.code !== 'items_snapshot_expired' || !current()) throw error
      dataGeneration++
      epoch = dataGeneration
      analysisController?.abort()
      analysisController = undefined
      abortMetabolismRequests()
      cancelPendingSearch()
      Object.assign(records, emptyRecords())
      recordsUpdatedAt.value = null
      deleteRecordId.value = ''
      analysis.value = emptyAnalysis()
      category.value = 'global'
      clearSecondaryCaches()
      recordsRefreshed.value = false
      refreshed = true
      append = false
      response = await api.get('/items', { params: buildItemsParams(false), signal: controller.signal })
    }
    if (!current() || (background && (showSettings.value || showSpotlight.value || drawerOpen.value))) return
    const prevTotal = records.total
    const page = recordsPage(response.data)
    if (!append && page.page !== 1) throw new Error('Invalid first records page')
    Object.assign(records, append ? mergeRecordsPage(records, page) : page)
    if (!append) recordsRefreshed.value = refreshed
    if (!records.items.some(item => String(item.id) === deleteRecordId.value)) deleteRecordId.value = ''
    if (!records.items.some(item => String(item.id) === similarRecordId.value)) similarRecordId.value = ''
    recordsUpdatedAt.value = Date.now()
    recordsError.value = false
    if (refreshed) {
      refreshMetabolism()
    } else if (background && !append && !hasActiveFilters.value) {
      observeBackgroundTotal({ prevTotal, nextTotal: page.total, epoch })
    }
    return { ok: true, error: null }
  } catch (error) {
    if (current() && error.message === 'HTTP_401') handleUnauthorized()
    else if (current() && error.name !== 'AbortError') recordsError.value = true
    return { ok: false, error }
  } finally {
    if (recordController === controller) {
      recordController = undefined
      recordBackground = false
      recordsLoading.value = false
    }
  }
}

async function runAnalysis() {
  if (disposed || !connected.value || maintenance.value || analysis.value.status === 'loading') return
  markSnapshotBaseline(null)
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
      markSnapshotBaseline(analysis.value.status === 'ready' && !hasActiveFilters.value ? records.total : null)
      refreshMetabolism()
    }
  } catch (error) {
    if (!disposed && epoch === dataGeneration && analysisController === controller) {
      if (error.message === 'HTTP_401') handleUnauthorized()
      else if (error.code === 'analysis_snapshot_expired') analysis.value = emptyAnalysis('snapshot_expired')
      else if (error.name !== 'AbortError') analysis.value = emptyAnalysis('request_error')
    }
  } finally {
    if (analysisController === controller) analysisController = undefined
  }
}

const recordTags = computed(() => [
  ...new Set(displayRecords.value.items.flatMap(item => {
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
    const body = document.body
    const overflow = body.style.overflow
    const padding = body.style.paddingRight
    const gutter = window.innerWidth - document.documentElement.clientWidth
    if (gutter > 0) body.style.paddingRight = `${parseFloat(getComputedStyle(body).paddingRight) + gutter}px`
    body.style.overflow = 'hidden'
    restoreBodyScroll = () => { body.style.overflow = overflow; body.style.paddingRight = padding }
  } else {
    restoreBodyScroll?.()
    restoreBodyScroll = undefined
  }
})

async function openRecords(focusItemId = null, lens = 'all') {
  if (!isInteractiveWorkspace.value || maintenance.value) return
  highlightedRecordId.value = focusItemId
  requestedDrawerLens.value = typeof lens === 'string' && lens ? lens : 'all'
  showSettings.value = false
  showSpotlight.value = false
  drawerOpen.value = true
  await nextTick()
  recordsDialog.value?.focus()
  if (connected.value) fetchRecords()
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
    analysis: displayAnalysis.value,
    category: category.value,
    settings,
    constellation: displayMetabolism.value?.constellation || null,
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

watch(
  [
    displayAnalysis,
    category,
    () => settings.isLightMode,
    () => settings.themeColor,
    () => settings.fontFamily,
    lang,
    () => displayMetabolism.value?.constellation,
    constellationBridgeOnly,
    sentimentViewMode,
  ],
  () => nextTick(updateCharts)
)

const resize = () => {
  if (resizeRafId) return
  resizeRafId = requestAnimationFrame(() => {
    resizeRafId = 0
    if (!disposed) charts?.resize()
  })
}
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
      const bootstrapEpoch = dataGeneration
      api.exchangeDesktopBootstrap(bootstrapCode)
        .then(async () => {
          if (disposed || bootstrapEpoch !== dataGeneration) return
          exitSamplePreview()
          resetData()
          const epoch = dataGeneration
          connected.value = true
          serviceOnline.value = true
          await fetchRecords()
          if (disposed || epoch !== dataGeneration || !connected.value) return
          refreshMetabolism()
          loadNutritionConfig()
          if (runtimeDemoSandbox) runAnalysis()
        })
        .catch(() => {
          if (!disposed) {
            connectionMessage.value = t.value.bootstrapFailedMsg
            probeHealth()
          }
        })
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
  clearDrawerCurateSaved()
  if (resizeRafId) {
    cancelAnimationFrame(resizeRafId)
    resizeRafId = 0
  }
  restoreBodyScroll?.()
  restoreBodyScroll = undefined
  api?.disconnect()
  clearInterval(timer)
  abortMetabolismRequests()
  cancelPendingSearch()
  abortPairings()
  recordController?.abort()
  analysisController?.abort()
  window.removeEventListener('resize', resize)
  window.removeEventListener('scroll', onScroll)
  window.removeEventListener('keydown', onWindowKeydown)
  forcedColorsQuery?.removeEventListener?.('change', onForcedColorsChange)
  forcedColorsQuery = null
  charts?.dispose()
})
</script>

<style scoped>
/* Asymmetric 12-Column Analytics Bento Grid (preserved in App.vue per visual contract) */
.bento-grid {
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: 18px;
}
.spatial-shell[data-density="compact"] .bento-grid {
  gap: 14px;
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

@media (max-width: 840px) {
  .bento-span-5,
  .bento-span-7,
  .bento-span-6 {
    grid-column: span 12;
  }
}
</style>
