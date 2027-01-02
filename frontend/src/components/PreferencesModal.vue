<template>
  <transition name="pref-fade">
    <div
      v-if="open"
      class="pref-backdrop"
      @click.self="$emit('close')"
      @wheel.self.prevent
      data-testid="pref-backdrop"
    >
      <div
        ref="modalRef"
        id="ui-settings"
        class="settings-panel preferences-modal liquid-glass"
        role="dialog"
        aria-modal="true"
        :aria-label="t.prefTitle"
        tabindex="-1"
        @keydown="onModalKeydown"
        @keydown.esc="onEscapeKey"
      >
        <aside class="pref-sidebar">
          <div class="pref-brand">
            <span class="pref-orb" :style="{ background: settings.themeColor }"></span>
            <span class="pref-brand-title">{{ t.prefTitle }}</span>
          </div>

          <nav
            class="pref-nav"
            role="tablist"
            :aria-label="t.prefTitle"
            :aria-orientation="isCompactViewport ? 'horizontal' : 'vertical'"
            @keydown="onTablistKeydown"
          >
            <button
              id="pref-tab-btn-connection"
              type="button"
              role="tab"
              class="pref-tab-btn"
              :class="{ active: activeTab === 'connection' }"
              :aria-selected="activeTab === 'connection'"
              aria-controls="pref-pane-connection"
              :tabindex="activeTab === 'connection' ? 0 : -1"
              data-testid="pref-tab-connection"
              @click="selectPrefTab('connection')"
            >
              <svg viewBox="0 0 24 24" width="16" height="16" stroke="currentColor" stroke-width="1.7" fill="none" aria-hidden="true">
                <rect x="4" y="11" width="16" height="10" rx="2"></rect>
                <path d="M8 11V7a4 4 0 0 1 8 0v4"></path>
              </svg>
              <span>{{ t.prefTabs.connection }}</span>
            </button>

            <button
              id="pref-tab-btn-appearance"
              type="button"
              role="tab"
              class="pref-tab-btn"
              :class="{ active: activeTab === 'appearance' }"
              :aria-selected="activeTab === 'appearance'"
              aria-controls="pref-pane-appearance"
              :tabindex="activeTab === 'appearance' ? 0 : -1"
              data-testid="pref-tab-appearance"
              @click="selectPrefTab('appearance')"
            >
              <svg viewBox="0 0 24 24" width="16" height="16" stroke="currentColor" stroke-width="1.7" fill="none" aria-hidden="true">
                <circle cx="12" cy="12" r="4"></circle>
                <path d="M12 3v2M12 19v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M3 12h2M19 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"></path>
              </svg>
              <span>{{ t.prefTabs.appearance }}</span>
            </button>

            <button
              id="pref-tab-btn-engine"
              type="button"
              role="tab"
              class="pref-tab-btn"
              :class="{ active: activeTab === 'engine' }"
              :aria-selected="activeTab === 'engine'"
              aria-controls="pref-pane-engine"
              :tabindex="activeTab === 'engine' ? 0 : -1"
              data-testid="pref-tab-engine"
              @click="selectPrefTab('engine')"
            >
              <svg viewBox="0 0 24 24" width="16" height="16" stroke="currentColor" stroke-width="1.7" fill="none" aria-hidden="true">
                <rect x="6" y="6" width="12" height="12" rx="2"></rect>
                <path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"></path>
              </svg>
              <span>{{ t.prefTabs.engine }}</span>
            </button>

            <button
              id="pref-tab-btn-vault"
              type="button"
              role="tab"
              class="pref-tab-btn"
              :class="{ active: activeTab === 'vault' }"
              :aria-selected="activeTab === 'vault'"
              aria-controls="pref-pane-vault"
              :tabindex="activeTab === 'vault' ? 0 : -1"
              data-testid="pref-tab-vault"
              @click="selectPrefTab('vault')"
            >
              <svg viewBox="0 0 24 24" width="16" height="16" stroke="currentColor" stroke-width="1.7" fill="none" aria-hidden="true">
                <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path>
              </svg>
              <span>{{ t.prefTabs.vault }}</span>
            </button>
          </nav>

          <div class="pref-sidebar-foot">
            <span
              class="service-pill"
              :class="serviceOnline === true ? 'is-online' : serviceOnline === false ? 'is-offline' : ''"
              data-testid="service-health"
            >
              <span class="service-dot"></span>
              {{ serviceOnline === true ? t.serviceOnline : serviceOnline === false ? t.serviceOffline : t.serviceChecking }}
            </span>
          </div>
        </aside>

        <div class="pref-main">
          <header class="pref-header">
            <h3>{{ currentHeading }}</h3>
            <button type="button" class="glass-pill-btn icon-close-btn" @click="$emit('close')" :aria-label="t.close" data-testid="pref-close">
              <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" aria-hidden="true">
                <path d="M18 6L6 18M6 6l12 12"></path>
              </svg>
            </button>
          </header>

          <div class="pref-scroll-shell">
            <div class="pref-scroll-fade top" :class="{ 'is-visible': scrollFadeTop }" aria-hidden="true"></div>
            <div
              ref="scrollAreaRef"
              class="pref-scroll-area"
              data-testid="pref-scroll-area"
              @scroll.passive="updateScrollFades"
            >
            <!-- TAB 1: CONNECTION & PKCE PAIRING -->
            <section
              id="pref-pane-connection"
              v-show="activeTab === 'connection'"
              role="tabpanel"
              aria-labelledby="pref-tab-btn-connection"
              class="pref-pane"
              :aria-label="t.connection"
            >
              <div class="pane-section">
                <p class="hint-copy">{{ t.keyHint }}</p>
                <form class="stack-form" @submit.prevent="$emit('connect')">
                  <input
                    v-if="!connected"
                    class="glass-input"
                    :value="keyDraft"
                    @input="$emit('update:keyDraft', $event.target.value)"
                    type="password"
                    autocomplete="off"
                    :aria-label="t.adminKey"
                    :placeholder="t.adminKey"
                    data-testid="admin-key"
                  />
                  <div class="btn-row">
                    <button
                      v-if="!connected"
                      type="submit"
                      class="glass-pill-btn primary-btn"
                      :disabled="pairing || !keyDraft.trim()"
                      data-testid="connect"
                    >
                      {{ pairing ? t.loading : t.connect }}
                    </button>
                    <button
                      v-else
                      type="button"
                      class="glass-pill-btn danger-btn"
                      @click="$emit('disconnect')"
                      data-testid="disconnect"
                    >
                      {{ t.disconnect }}
                    </button>
                    <button
                      type="button"
                      class="glass-pill-btn"
                      @click="$emit('probe-health')"
                      :disabled="healthChecking"
                      data-testid="check-health"
                    >
                      {{ t.pingBtn }}
                    </button>
                  </div>
                  <span class="status-micro">{{ connected ? t.connected : t.disconnected }}</span>
                </form>
                <p v-if="connectionMessage" class="callout-banner" role="status">{{ connectionMessage }}</p>
              </div>

              <div v-if="connected" class="pane-section separated">
                <div class="group-header">
                  <h4>{{ t.pairingTitle }}</h4>
                  <button
                    type="button"
                    class="glass-pill-btn"
                    @click="$emit('check-pairings')"
                    :disabled="maintenance || pairingsLoading"
                    data-testid="check-pairings"
                  >
                    {{ pairingsLoading ? t.loading : t.checkPairingsBtn }}
                  </button>
                </div>
                <ul v-if="pendingPairings !== null" class="compact-list" data-testid="pending-pairings">
                  <li v-if="!pendingPairings.length" class="hint-copy">{{ t.noPendingPairings }}</li>
                  <li v-for="req in pendingPairings" :key="req.requestId" class="compact-row">
                    <span>{{ req.clientName }}（<strong class="code-chip">{{ req.verificationCode }}</strong>）</span>
                    <span class="inline-actions">
                      <button
                        type="button"
                        class="glass-pill-btn primary-btn mini-btn"
                        :disabled="maintenance || Boolean(resolvingPairingId)"
                        @click="$emit('resolve-pairing', req.requestId, true)"
                        :data-testid="'approve-pairing-' + req.requestId"
                      >{{ t.approvePairBtn }}</button>
                      <button
                        type="button"
                        class="glass-pill-btn danger-btn mini-btn"
                        :disabled="maintenance || Boolean(resolvingPairingId)"
                        @click="$emit('resolve-pairing', req.requestId, false)"
                        :data-testid="'reject-pairing-' + req.requestId"
                      >{{ t.rejectPairBtn }}</button>
                    </span>
                  </li>
                </ul>
              </div>
            </section>

            <!-- TAB 2: APPEARANCE & OPTICS -->
            <section
              id="pref-pane-appearance"
              v-show="activeTab === 'appearance'"
              role="tabpanel"
              aria-labelledby="pref-tab-btn-appearance"
              class="pref-pane"
              :aria-label="t.sysUi"
            >
              <div class="pane-section">
                <div class="grid-2">
                  <div class="field-block">
                    <label for="ui-language">{{ t.langLabel }}</label>
                    <select id="ui-language" class="glass-select" v-model="settings.lang">
                      <option value="zh">简体中文</option>
                      <option value="en">English</option>
                    </select>
                  </div>
                  <div class="field-block">
                    <label id="ui-mode-label">{{ t.visMode }}</label>
                    <div
                      class="segmented-switch"
                      role="switch"
                      tabindex="0"
                      aria-labelledby="ui-mode-label"
                      :aria-checked="settings.isLightMode"
                      data-testid="theme-toggle"
                      @click="$emit('toggle-theme')"
                      @keydown.space.prevent="$emit('toggle-theme')"
                      @keydown.enter.prevent="$emit('toggle-theme')"
                    >
                      <span class="seg-option" :class="{ active: !settings.isLightMode }">{{ t.dark }}</span>
                      <span class="seg-option" :class="{ active: settings.isLightMode }">{{ t.light }}</span>
                    </div>
                  </div>
                </div>

                <div class="field-block">
                  <span id="ui-color-label" class="field-label">{{ t.color }}</span>
                  <div class="swatch-bar" role="group" aria-labelledby="ui-color-label">
                    <button
                      v-for="preset in accentPresets"
                      :key="preset.id"
                      type="button"
                      class="swatch-dot"
                      :class="{ selected: settings.themeColor.toLowerCase() === preset.hex.toLowerCase() }"
                      :style="{ backgroundColor: preset.hex }"
                      :aria-label="settings.lang === 'zh' ? preset.zh : preset.en"
                      :aria-pressed="settings.themeColor.toLowerCase() === preset.hex.toLowerCase()"
                      :title="settings.lang === 'zh' ? preset.zh : preset.en"
                      @click="settings.themeColor = preset.hex"
                    ></button>
                    <label class="custom-plus-swatch" :class="{ selected: !isPresetColor }" :title="t.customColorTitle">
                      <span class="custom-plus-glyph" aria-hidden="true">+</span>
                      <input id="ui-color" class="sr-color-input" type="color" v-model="settings.themeColor" :aria-label="t.customColorTitle" />
                    </label>
                  </div>
                </div>

                <div class="grid-2">
                  <div class="field-block">
                    <label for="ui-font">{{ t.font }}</label>
                    <select id="ui-font" class="glass-select" v-model="settings.fontFamily">
                      <option :value="defaultFont">{{ shortFontLabel(t.fontOptions.spatial) }}</option>
                      <option value="'Segoe UI', 'Microsoft YaHei', sans-serif">{{ shortFontLabel(t.fontOptions.segoe) }}</option>
                      <option value="Helvetica, Arial, sans-serif">{{ shortFontLabel(t.fontOptions.helvetica) }}</option>
                      <option value="'Georgia', 'Songti SC', 'Times New Roman', serif">{{ shortFontLabel(t.fontOptions.serif) }}</option>
                      <option value="'JetBrains Mono', 'Cascadia Code', 'Courier New', monospace">{{ shortFontLabel(t.fontOptions.mono) }}</option>
                    </select>
                  </div>
                  <div class="field-block">
                    <label id="ui-ambient-label">{{ t.ambientLabel }}</label>
                    <div
                      class="segmented-switch"
                      role="switch"
                      tabindex="0"
                      aria-labelledby="ui-ambient-label"
                      :aria-checked="settings.ambientMotion"
                      :title="settings.ambientMotion ? t.ambientOn : t.ambientOff"
                      data-testid="ambient-toggle"
                      @click="settings.ambientMotion = !settings.ambientMotion"
                      @keydown.space.prevent="settings.ambientMotion = !settings.ambientMotion"
                      @keydown.enter.prevent="settings.ambientMotion = !settings.ambientMotion"
                    >
                      <span class="seg-option" :class="{ active: settings.ambientMotion }">{{ t.ambientShortOn }}</span>
                      <span class="seg-option" :class="{ active: !settings.ambientMotion }">{{ t.ambientShortOff }}</span>
                    </div>
                  </div>
                </div>

                <div class="field-block">
                  <label id="ui-density-label">{{ t.densityLabel }}</label>
                  <div
                    class="segmented-switch"
                    role="switch"
                    tabindex="0"
                    aria-labelledby="ui-density-label"
                    :aria-checked="settings.density === 'compact'"
                    data-testid="density-toggle"
                    @click="settings.density = settings.density === 'compact' ? 'comfortable' : 'compact'"
                    @keydown.space.prevent="settings.density = settings.density === 'compact' ? 'comfortable' : 'compact'"
                    @keydown.enter.prevent="settings.density = settings.density === 'compact' ? 'comfortable' : 'compact'"
                  >
                    <span class="seg-option" :class="{ active: settings.density !== 'compact' }">{{ t.densityComfortable }}</span>
                    <span class="seg-option" :class="{ active: settings.density === 'compact' }">{{ t.densityCompact }}</span>
                  </div>
                </div>
              </div>
            </section>

            <!-- TAB 3: ANALYSIS & LOCAL AI -->
            <section
              id="pref-pane-engine"
              v-show="activeTab === 'engine'"
              role="tabpanel"
              aria-labelledby="pref-tab-btn-engine"
              class="pref-pane"
              :aria-label="t.analysisConsole"
            >
              <p v-if="!connected" class="hint-copy">{{ t.connectHint }}</p>
              <template v-else>
                <!-- Everyday Section 1: Statistical Window -->
                <div class="pane-section">
                  <div class="field-block window-days-field">
                    <label for="analysis-days">{{ t.windowDaysLabel }}</label>
                    <select
                      id="analysis-days"
                      class="glass-select"
                      v-model.number="analysisOptions.days"
                      :disabled="analysisLoading"
                      data-testid="analysis-days"
                      @change="onWindowDaysChange"
                    >
                      <option :value="7">7 {{ t.daysUnit }}</option>
                      <option :value="14">14 {{ t.daysUnit }}</option>
                      <option :value="30">30 {{ t.daysUnit }}</option>
                      <option :value="90">90 {{ t.daysUnit }}</option>
                    </select>
                  </div>
                  <p v-if="windowDaysDirty && analysisReady" class="hint-copy window-hint-cue" role="status" data-testid="window-days-hint">
                    {{ t.windowChangedHint }}
                  </p>
                </div>

                <!-- Everyday Section 2: Optional Sidecar AI Nutritionist (Default OFF) -->
                <div v-if="nutritionDraft" class="pane-section separated" data-testid="llm-nutrition-panel">
                  <div class="group-header">
                    <h4>{{ t.llmSectionTitle }}</h4>
                    <span v-if="nutritionConfig && nutritionConfig.analyzed_count > 0" class="micro-pill accent-micro-pill">
                      {{ t.llmAnalyzedBadge.replace('{n}', nutritionConfig.analyzed_count) }}
                    </span>
                  </div>
                  <p class="hint-copy">{{ t.llmSectionHint }}</p>

                  <div class="llm-mode-tabs" role="radiogroup" data-testid="llm-provider-switch" @keydown="onLlmRadioKeydown">
                    <button
                      type="button"
                      role="radio"
                      :aria-checked="nutritionDraft.provider === 'disabled'"
                      :tabindex="nutritionDraft.provider === 'disabled' ? 0 : -1"
                      class="llm-mode-tab"
                      :class="{ active: nutritionDraft.provider === 'disabled' }"
                      :disabled="maintenance || nutritionSaving"
                      @click="selectLlmProvider('disabled')"
                    >{{ t.llmModeOff }}</button>
                    <button
                      type="button"
                      role="radio"
                      :aria-checked="nutritionDraft.provider === 'ollama'"
                      :tabindex="nutritionDraft.provider === 'ollama' ? 0 : -1"
                      class="llm-mode-tab"
                      :class="{ active: nutritionDraft.provider === 'ollama' }"
                      :disabled="maintenance || nutritionSaving"
                      @click="selectLlmProvider('ollama')"
                    >{{ t.llmModeOllama }}</button>
                    <button
                      type="button"
                      role="radio"
                      :aria-checked="nutritionDraft.provider === 'openai_compatible'"
                      :tabindex="nutritionDraft.provider === 'openai_compatible' ? 0 : -1"
                      class="llm-mode-tab"
                      :class="{ active: nutritionDraft.provider === 'openai_compatible' }"
                      :disabled="maintenance || nutritionSaving"
                      @click="selectLlmProvider('openai_compatible')"
                    >{{ t.llmModeCustom }}</button>
                  </div>

                  <template v-if="nutritionDraft.provider === 'ollama'">
                    <!-- 1-Click Local Ollama Status & Auto-Detect Card -->
                    <div class="ollama-status-card" data-testid="ollama-status-card">
                      <div class="ollama-status-head">
                        <span class="ollama-status-line" :class="ollamaStatusToneClass" data-testid="ollama-status-text">
                          <span class="ollama-status-dot" aria-hidden="true"></span>
                          <span>{{ ollamaStatusText }}</span>
                        </span>
                        <button
                          type="button"
                          class="glass-pill-btn mini-btn"
                          :disabled="maintenance || nutritionSaving || nutritionTesting || nutritionProbing"
                          @click="$emit('probe-ollama')"
                          data-testid="probe-ollama"
                        >{{ nutritionProbing ? t.llmProbingBtn : t.llmProbeBtn }}</button>
                      </div>

                      <!-- Running with 0 chat models: copyable 1-line pull command -->
                      <div
                        v-if="nutritionConfig?.ollama_detected === true && ollamaModelsInfo.chatModels.length === 0"
                        class="ollama-pull-box"
                        data-testid="ollama-pull-hint"
                      >
                        <span class="hint-copy">{{ t.llmOllamaPullHint }}</span>
                        <div class="catalog-cmd-row">
                          <code class="cmd-code">ollama pull qwen2.5:3b</code>
                          <button
                            type="button"
                            class="glass-pill-btn mini-btn"
                            data-testid="copy-ollama-pull"
                            @click="copyModelCommand('ollama-quick-pull', 'ollama pull qwen2.5:3b')"
                          >
                            {{ copiedModelCmdId === 'ollama-quick-pull' ? t.modelHubCopiedCmdBtn : t.modelHubCopyCmdBtn }}
                          </button>
                        </div>
                        <p v-if="copyCmdError && copyCmdErrorTarget === 'ollama-quick-pull'" class="callout-banner is-error" role="alert" data-testid="copy-cmd-error">{{ copyCmdError }}</p>
                      </div>
                    </div>

                    <!-- Clean Model Dropdown (chat models only, recommended first) with manual fallback -->
                    <div class="field-block">
                      <div class="label-inline-row">
                        <label for="llm-ollama-model">{{ ollamaModelsInfo.chatModels.length > 0 && !manualOllamaModel ? t.llmOllamaSelectLabel : t.llmModelName }}</label>
                        <button
                          v-if="ollamaModelsInfo.chatModels.length > 0"
                          type="button"
                          class="inline-text-link"
                          :disabled="maintenance || nutritionSaving"
                          data-testid="ollama-manual-model-toggle"
                          @click="manualOllamaModel = !manualOllamaModel"
                        >{{ manualOllamaModel ? t.llmOllamaSelectToggle : t.llmOllamaManualToggle }}</button>
                      </div>

                      <select
                        v-if="ollamaModelsInfo.chatModels.length > 0 && !manualOllamaModel"
                        id="llm-ollama-model"
                        class="glass-select"
                        v-model="nutritionDraft.model"
                        :disabled="maintenance || nutritionSaving"
                        data-testid="llm-model"
                      >
                        <option
                          v-for="tag in ollamaSelectOptions"
                          :key="tag"
                          :value="tag"
                        >
                          {{ tag === ollamaModelsInfo.recommended ? `${tag} · ${t.llmOllamaRecommendedTag}` : tag }}
                        </option>
                      </select>

                      <input
                        v-else
                        id="llm-ollama-model"
                        class="glass-input"
                        v-model="nutritionDraft.model"
                        placeholder="qwen2.5:3b"
                        :disabled="maintenance || nutritionSaving"
                        data-testid="llm-model"
                      />
                    </div>

                    <!-- Subtle Custom Local URL Disclosure (collapsed when default 127.0.0.1:11434) -->
                    <details
                      class="inline-disclosure"
                      :open="customOllamaUrlOpen"
                      data-testid="ollama-custom-url-toggle"
                      @toggle="onCustomUrlToggle"
                    >
                      <summary class="inline-disclosure-summary">
                        <span>{{ t.llmOllamaCustomUrlToggle }}</span>
                        <span class="disclosure-meta-url">{{ nutritionDraft.baseUrl || 'http://127.0.0.1:11434' }}</span>
                      </summary>
                      <div class="field-block inline-disclosure-body">
                        <label for="llm-ollama-url">{{ t.llmBaseUrl }}</label>
                        <input
                          id="llm-ollama-url"
                          class="glass-input"
                          v-model="nutritionDraft.baseUrl"
                          type="url"
                          placeholder="http://127.0.0.1:11434"
                          :disabled="maintenance || nutritionSaving"
                          data-testid="llm-base-url"
                        />
                      </div>
                    </details>
                  </template>

                  <template v-else-if="nutritionDraft.provider === 'openai_compatible'">
                    <div class="mini-pills preset-pills">
                      <button
                        v-for="p in llmPresets"
                        :key="p.id"
                        type="button"
                        class="micro-pill clickable-preset"
                        :disabled="maintenance || nutritionSaving"
                        @click="applyPreset(p)"
                      >{{ p.label }}</button>
                    </div>
                    <div class="grid-2">
                      <div class="field-block">
                        <label for="llm-custom-url">{{ t.llmBaseUrl }}</label>
                        <input
                          id="llm-custom-url"
                          class="glass-input"
                          v-model="nutritionDraft.baseUrl"
                          type="url"
                          placeholder="https://api.deepseek.com/v1"
                          :disabled="maintenance || nutritionSaving"
                          data-testid="llm-base-url"
                        />
                      </div>
                      <div class="field-block">
                        <label for="llm-custom-model">{{ t.llmModelName }}</label>
                        <input
                          id="llm-custom-model"
                          class="glass-input"
                          v-model="nutritionDraft.model"
                          placeholder="deepseek-chat"
                          :disabled="maintenance || nutritionSaving"
                          data-testid="llm-model"
                        />
                      </div>
                    </div>
                    <div class="field-block">
                      <div class="label-inline-row">
                        <label for="llm-api-key">{{ t.llmApiKey }}</label>
                        <button
                          v-if="nutritionConfig?.has_api_key"
                          type="button"
                          class="clear-key-link"
                          :disabled="maintenance || nutritionSaving"
                          data-testid="clear-llm-api-key"
                          @click="$emit('clear-nutrition-api-key')"
                        >{{ t.llmClearKeyBtn }}</button>
                      </div>
                      <input
                        id="llm-api-key"
                        class="glass-input"
                        v-model="nutritionDraft.apiKey"
                        type="password"
                        autocomplete="off"
                        :disabled="maintenance || nutritionSaving"
                        :placeholder="apiKeyPlaceholder"
                        data-testid="llm-api-key"
                      />
                    </div>
                    <label class="consent-check-row">
                      <input type="checkbox" v-model="nutritionDraft.allowRemoteApi" :disabled="maintenance || nutritionSaving" data-testid="llm-remote-consent" />
                      <span>{{ t.llmRemoteConsent }}</span>
                    </label>
                  </template>

                  <div class="btn-row">
                    <button
                      type="button"
                      class="glass-pill-btn primary-btn"
                      :disabled="maintenance || nutritionSaving"
                      @click="$emit('save-nutrition-config')"
                      data-testid="save-llm-config"
                    >{{ nutritionSaving ? t.loading : (nutritionDraft.provider === 'disabled' ? t.llmSaveOffBtn : t.llmSaveBtn) }}</button>
                    <button
                      v-if="nutritionDraft.provider === 'ollama'"
                      type="button"
                      class="glass-pill-btn"
                      :disabled="maintenance || nutritionSaving || nutritionTesting"
                      @click="$emit('test-ollama')"
                      data-testid="test-ollama"
                    >{{ nutritionTesting ? t.llmTestingBtn : t.llmTestBtn }}</button>
                    <button
                      v-if="nutritionConfig?.enabled"
                      type="button"
                      class="glass-pill-btn"
                      :disabled="maintenance || nutritionSaving || nutritionBatchLoading"
                      @click="$emit('run-batch-nutrition')"
                      data-testid="batch-nutrition"
                    >{{ nutritionBatchLoading ? t.running : t.llmBatchBtn }}</button>
                  </div>

                  <p
                    v-if="ollamaTestBannerText"
                    class="callout-banner"
                    :class="ollamaTestResult?.ok ? 'is-ok' : 'is-error'"
                    :role="ollamaTestResult?.ok ? 'status' : 'alert'"
                    data-testid="ollama-test-result"
                  >{{ ollamaTestBannerText }}</p>

                  <p
                    v-if="nutritionMessage"
                    class="callout-banner"
                    :class="{ 'is-error': nutritionError }"
                    :role="nutritionError ? 'alert' : 'status'"
                    data-testid="llm-status-msg"
                  >{{ nutritionMessage }}</p>
                </div>

                <!-- Collapsible Advanced & Diagnostics Disclosure (default collapsed) -->
                <details
                  class="advanced-disclosure"
                  data-testid="pref-engine-advanced"
                  @toggle="onEngineAdvancedToggle"
                >
                  <summary class="advanced-summary">
                    <div class="advanced-summary-copy">
                      <span class="advanced-summary-title">{{ t.prefEngineAdvancedTitle }}</span>
                      <span class="advanced-summary-hint">{{ t.prefEngineAdvancedHint }}</span>
                    </div>
                    <svg class="advanced-chevron" viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" aria-hidden="true">
                      <polyline points="6 9 12 15 18 9"></polyline>
                    </svg>
                  </summary>

                  <div class="advanced-body">
                    <div class="grid-2">
                      <div class="field-block">
                        <label for="analysis-timezone">{{ t.timezoneLabel }}</label>
                        <select id="analysis-timezone" class="glass-select" v-model="analysisOptions.timezone" :disabled="analysisLoading" data-testid="analysis-timezone">
                          <option value="utc">UTC</option>
                          <option value="local">{{ t.localTzOption }}</option>
                        </select>
                      </div>
                      <div class="field-block">
                        <label for="analysis-cache-mode">{{ t.cacheModeLabel }}</label>
                        <select id="analysis-cache-mode" class="glass-select" v-model="analysisOptions.cacheMode" :disabled="analysisLoading" data-testid="analysis-cache-mode">
                          <option value="force">{{ t.forceRecompute }}</option>
                          <option value="reuse">{{ t.reuseCache }}</option>
                        </select>
                      </div>
                    </div>

                    <div class="pane-section separated">
                      <div class="btn-row">
                        <button type="button" class="glass-pill-btn primary-btn" @click="$emit('run-summary')" :disabled="maintenance || summaryLoading" data-testid="run-summary">
                          {{ summaryLoading ? t.loading : t.runSummary }}
                        </button>
                        <button type="button" class="glass-pill-btn" @click="$emit('run-attention')" :disabled="maintenance || attentionLoading" data-testid="run-attention">
                          {{ attentionLoading ? t.loading : t.runAttention }}
                        </button>
                        <button type="button" class="glass-pill-btn" @click="$emit('load-history')" :disabled="maintenance || historyLoading" data-testid="load-history">
                          {{ historyLoading ? t.loading : t.loadHistory }}
                        </button>
                      </div>
                      <div class="btn-row">
                        <button type="button" class="glass-pill-btn" @click="$emit('check-inference')" :disabled="maintenance || inferenceLoading" data-testid="check-inference">
                          {{ inferenceLoading ? t.loading : t.checkInferenceBtn }}
                        </button>
                        <button type="button" class="glass-pill-btn" @click="$emit('reindex-embeddings')" :disabled="maintenance" data-testid="reindex-embeddings">
                          {{ activeMaintenanceOp === 'reindex' ? t.runningOp : t.reindexBtn }}
                        </button>
                      </div>

                      <div v-if="inferenceData" class="telemetry-card" data-testid="inference-status">
                        <div class="telemetry-kv">
                          <span>{{ t.infEmbedLabel }}: <strong>{{ inferenceData.embeddingModel }} ({{ inferenceData.embeddingDim }}d)</strong></span>
                          <span>{{ t.infRuntimeLabel }}: <strong>{{ inferenceData.onnxInstalled ? 'ONNX Runtime' : t.infBuiltin }}</strong></span>
                        </div>
                        <div class="telemetry-kv">
                          <span>{{ t.infSyncedLabel }}: <strong>{{ inferenceData.indexedActive }}/{{ inferenceData.totalItems }}</strong></span>
                          <span>{{ t.infClsLabel }}: <strong>{{ inferenceData.classifierBackend }}</strong></span>
                        </div>
                        <div v-if="inferenceConfigWarnings.length" class="config-warn-stack" role="alert" data-testid="inference-config-error">
                          <p v-for="warn in inferenceConfigWarnings" :key="warn" class="status-micro warn-micro warn-line">
                            {{ warn }}
                          </p>
                        </div>
                      </div>

                      <div v-if="summaryData" class="telemetry-card" data-testid="library-summary">
                        <div class="telemetry-kv">
                          <span>{{ t.summaryTotal }}: <strong>{{ summaryData.totalCount }}</strong></span>
                          <span>{{ t.summaryRepeat }}: <strong>{{ summaryData.repeatPercent !== null ? `${summaryData.repeatPercent}%` : '—' }}</strong></span>
                        </div>
                        <div class="mini-pills">
                          <span v-for="(val, chKey) in summaryData.channels" :key="chKey" class="micro-pill">
                            {{ t.channelNames[chKey] || chKey }}: {{ val }}
                          </span>
                        </div>
                      </div>

                      <div v-if="attentionData" class="telemetry-card" data-testid="attention-summary">
                        <div class="telemetry-kv">
                          <span>{{ t.attVisits }}: <strong>{{ attentionData.totalVisits }}</strong></span>
                          <span>{{ t.attDwell }}: <strong>{{ formatDwell(attentionData.totalDwellMs) || '—' }}</strong></span>
                        </div>
                        <div class="telemetry-kv">
                          <span>{{ t.attDeep }}: <strong>{{ attentionData.deepPercent !== null ? `${attentionData.deepPercent}%` : '—' }}</strong></span>
                          <span>{{ t.attSwitch }}: <strong>{{ attentionData.switchPercent !== null ? `${attentionData.switchPercent}%` : '—' }}</strong></span>
                        </div>
                      </div>

                      <ul v-if="historyData" class="compact-list" data-testid="analysis-history">
                        <li v-if="!historyData.runs.length" class="hint-copy">{{ t.noHistory }}</li>
                        <li v-for="run in historyData.runs" :key="run.id" class="compact-row">
                          <span>#{{ run.id }} ({{ run.day }})</span>
                          <span>{{ run.totalCount }}p / {{ run.repeatPercent !== null ? `${run.repeatPercent}%` : '—' }}</span>
                        </li>
                      </ul>
                      <p v-if="summaryError" class="callout-banner is-error" role="alert">{{ summaryError }}</p>
                    </div>

                    <!-- Local Intelligence Engine / Model Hub Readiness -->
                    <div class="pane-section separated" data-testid="model-hub-panel">
                      <div class="group-header">
                        <h4>{{ t.modelHubTitle }}</h4>
                        <button
                          type="button"
                          class="glass-pill-btn mini-btn"
                          :disabled="maintenance || modelsLoading"
                          data-testid="refresh-models-status"
                          @click="$emit('refresh-models-status')"
                        >
                          {{ modelsLoading ? t.loading : t.modelHubRefreshBtn }}
                        </button>
                      </div>
                      <p class="hint-copy">{{ t.modelHubHint }}</p>

                      <div v-if="modelsStatus" class="telemetry-card model-hub-card">
                        <div class="telemetry-kv">
                          <span>
                            {{ t.modelHubTierLabel }}:
                            <strong class="model-tier-tag" :class="`tier-${modelsStatus.engineTier}`" data-testid="model-hub-tier">
                              {{ modelTierLabel(modelsStatus.engineTier) }}
                            </strong>
                          </span>
                          <span class="micro-pill" :class="{ 'accent-micro-pill': modelsStatus.onnxRuntimeAvailable }">
                            {{ modelsStatus.onnxRuntimeAvailable ? t.modelHubOrtReady : t.modelHubOrtMissing }}
                          </span>
                        </div>

                        <div class="telemetry-kv">
                          <span>
                            {{ t.modelHubOllamaSection }}:
                            <strong>{{ modelsStatus.ollama.reachable ? t.modelHubOllamaReady : t.modelHubOllamaIdle }}</strong>
                            <template v-if="modelsStatus.ollama.activeModel"> · {{ modelsStatus.ollama.activeModel }}</template>
                          </span>
                        </div>

                        <div v-if="modelsStatus.ollama.installedModels.length" class="mini-pills">
                          <span v-for="tag in modelsStatus.ollama.installedModels.slice(0, 6)" :key="tag" class="micro-pill">
                            {{ tag }}
                          </span>
                        </div>

                        <div class="model-subblock">
                          <span class="model-subhead">{{ t.modelHubOnnxSection }}</span>
                          <p v-if="!modelsStatus.installedOnnx.length" class="hint-copy">{{ t.modelHubOnnxEmpty }}</p>
                          <ul v-else class="compact-list">
                            <li v-for="bundle in modelsStatus.installedOnnx" :key="`${bundle.task}-${bundle.filename}`" class="compact-row">
                              <span class="model-row-title">{{ bundle.task }} · {{ bundle.filename }}</span>
                              <span class="mini-pills">
                                <span v-if="bundle.sizeMb !== null" class="micro-pill">{{ bundle.sizeMb }} MB</span>
                                <span class="micro-pill" :class="bundle.valid ? 'ok-pill' : 'warn-pill'">
                                  {{ bundle.valid ? t.modelHubOnnxValid : t.modelHubOnnxInvalid }}
                                </span>
                              </span>
                            </li>
                          </ul>
                        </div>

                        <div v-if="modelsStatus.recommendedCatalog.length" class="model-subblock">
                          <span class="model-subhead">{{ t.modelHubCatalogTitle }}</span>
                          <ul class="compact-list">
                            <li v-for="entry in modelsStatus.recommendedCatalog" :key="entry.id" class="catalog-row">
                              <div class="catalog-row-top">
                                <span class="model-row-title">
                                  <strong>{{ entry.name }}</strong>
                                  <span class="status-micro"> · {{ entry.runtime }}{{ entry.task ? ` / ${entry.task}` : '' }}</span>
                                </span>
                                <span class="mini-pills">
                                  <span v-if="entry.approxSizeMb" class="micro-pill">~{{ entry.approxSizeMb }} MB</span>
                                  <span v-if="entry.minRamGb" class="micro-pill">{{ entry.minRamGb }} GB RAM</span>
                                  <span v-if="entry.installed" class="micro-pill ok-pill">{{ t.modelHubInstalledTag }}</span>
                                </span>
                              </div>
                              <div v-if="entry.command" class="catalog-cmd-row">
                                <code class="cmd-code">{{ entry.command }}</code>
                                <button
                                  type="button"
                                  class="glass-pill-btn mini-btn"
                                  :aria-label="`${copiedModelCmdId === entry.id ? t.modelHubCopiedCmdBtn : t.modelHubCopyCmdBtn}: ${entry.name}`"
                                  :data-testid="`copy-model-cmd-${entry.id}`"
                                  @click="copyModelCommand(entry.id, entry.command)"
                                >
                                  {{ copiedModelCmdId === entry.id ? t.modelHubCopiedCmdBtn : t.modelHubCopyCmdBtn }}
                                </button>
                              </div>
                            </li>
                          </ul>
                        </div>
                      </div>
                      <p v-if="copyCmdError && copyCmdErrorTarget !== 'ollama-quick-pull'" class="callout-banner is-error" role="alert" data-testid="copy-cmd-error">{{ copyCmdError }}</p>
                      <p v-if="modelsError" class="callout-banner" role="status" data-testid="model-hub-error">{{ modelsError }}</p>
                    </div>
                  </div>
                </details>
              </template>
            </section>

            <!-- TAB 4: DATA VAULT -->
            <section
              id="pref-pane-vault"
              v-show="activeTab === 'vault'"
              role="tabpanel"
              aria-labelledby="pref-tab-btn-vault"
              class="pref-pane"
              :aria-label="t.dataManagement"
            >
              <p v-if="!connected" class="hint-copy">{{ t.connectHint }}</p>
              <template v-else>
                <div class="pane-section">
                  <h4>{{ t.ioConsole }}</h4>
                  <p class="hint-copy">{{ t.ioHint }}</p>
                  <div class="grid-2 align-end">
                    <div class="field-block">
                      <label for="import-file">{{ t.importLabel }}</label>
                      <input
                        ref="importInputRef"
                        id="import-file"
                        class="glass-input file-input"
                        type="file"
                        accept=".csv,.json,.jsonl,text/csv,application/json"
                        @change="$emit('select-import', $event)"
                        :disabled="maintenance"
                        data-testid="import-file"
                      />
                    </div>
                    <button
                      type="button"
                      class="glass-pill-btn primary-btn"
                      @click="$emit('submit-import')"
                      :disabled="maintenance || !hasImportFile"
                      data-testid="import-submit"
                    >
                      {{ activeMaintenanceOp === 'import' ? t.runningOp : t.importBtn }}
                    </button>
                  </div>

                  <div class="grid-3 align-end">
                    <div class="field-block">
                      <label for="export-view">{{ t.exportViewLabel }}</label>
                      <select id="export-view" class="glass-select" v-model="exportOptions.view" :disabled="maintenance" data-testid="export-view">
                        <option value="analysis">{{ t.exportViews.analysis }}</option>
                        <option value="raw">{{ t.exportViews.raw }}</option>
                        <option value="training">{{ t.exportViews.training }}</option>
                        <option value="curated">{{ t.exportViews.curated }}</option>
                      </select>
                    </div>
                    <div class="field-block">
                      <label for="export-format">{{ t.exportFormatLabel }}</label>
                      <select id="export-format" class="glass-select" v-model="exportOptions.fmt" :disabled="maintenance" data-testid="export-format">
                        <option value="csv">CSV</option>
                        <option value="json">JSON</option>
                        <option value="jsonl">JSONL</option>
                      </select>
                    </div>
                    <button type="button" class="glass-pill-btn" @click="$emit('export-download')" :disabled="maintenance" data-testid="export-download">
                      {{ activeMaintenanceOp === 'export' ? t.runningOp : t.exportBtn }}
                    </button>
                  </div>
                </div>

                <div class="pane-section separated">
                  <h4>{{ t.dataManagement }}</h4>
                  <p class="hint-copy">{{ t.backupHint }}</p>
                  <p class="hint-copy">{{ t.deletionHint }}</p>
                  <div class="grid-2">
                    <div class="field-block">
                      <label for="backup-scope">{{ t.backupScopeLabel }}</label>
                      <select id="backup-scope" class="glass-select" v-model="backupOptions.scope" :disabled="maintenance" data-testid="backup-scope">
                        <option value="all">{{ t.backupScopeAll }}</option>
                        <option value="window">{{ t.backupScopeWindow.replace('{n}', analysisOptions.days) }}</option>
                      </select>
                    </div>
                    <div class="field-block">
                      <label for="restore-mode">{{ t.restoreModeLabel }}</label>
                      <select id="restore-mode" class="glass-select" v-model="backupOptions.restoreMode" :disabled="maintenance" data-testid="restore-mode">
                        <option value="replace">{{ t.restoreModeReplace }}</option>
                        <option value="merge">{{ t.restoreModeMerge }}</option>
                      </select>
                    </div>
                  </div>

                  <div class="btn-row">
                    <button type="button" class="glass-pill-btn" @click="$emit('refresh-records')" :disabled="maintenance || recordsLoading" data-testid="refresh-records">
                      {{ recordsLoading ? t.loading : t.refresh }}
                    </button>
                    <button type="button" class="glass-pill-btn primary-btn" @click="$emit('backup')" :disabled="maintenance" data-testid="backup">
                      {{ activeMaintenanceOp === 'backup' ? t.runningOp : t.backup }}
                    </button>
                  </div>

                  <div class="grid-2 align-end">
                    <div class="field-block">
                      <label for="restore-file">{{ t.restoreFile }}</label>
                      <input
                        ref="restoreInputRef"
                        id="restore-file"
                        class="glass-input file-input"
                        type="file"
                        accept=".json,application/json"
                        @change="$emit('select-backup', $event)"
                        :disabled="maintenance"
                        data-testid="restore-file"
                      />
                    </div>
                    <button type="button" class="glass-pill-btn" @click="$emit('restore')" :disabled="maintenance || !hasRestoreFile" data-testid="restore">
                      {{ activeMaintenanceOp === 'restore' ? t.runningOp : (backupOptions.restoreMode === 'merge' ? t.restoreMergeBtn : t.restore) }}
                    </button>
                  </div>

                  <div class="field-block">
                    <label for="delete-record-id">{{ t.chooseRecord }}</label>
                    <select
                      id="delete-record-id"
                      class="glass-select"
                      :value="deleteRecordId"
                      @change="$emit('update:deleteRecordId', $event.target.value)"
                      :disabled="maintenance"
                      data-testid="delete-record-id"
                    >
                      <option value="">{{ t.chooseRecord }}</option>
                      <option v-for="item in items" :key="item.id" :value="String(item.id)">
                        #{{ item.id }} {{ item.title || t.untitled }}
                      </option>
                    </select>
                  </div>

                  <div class="btn-row">
                    <button
                      type="button"
                      class="glass-pill-btn"
                      @click="$emit('delete-record', deleteRecordId)"
                      :disabled="maintenance || !deleteRecordId"
                      data-testid="delete-record"
                    >
                      {{ activeMaintenanceOp === 'delete-record' ? t.runningOp : t.deleteRecord }}
                    </button>
                    <button
                      type="button"
                      class="glass-pill-btn danger-btn"
                      @click="$emit('delete-all')"
                      :disabled="maintenance"
                      data-testid="delete-all"
                    >
                      {{ activeMaintenanceOp === 'delete-all' ? t.runningOp : t.deleteAll }}
                    </button>
                  </div>
                </div>

                <!-- Collapsed Troubleshooting & Sanitized Diagnostics Bundle Export -->
                <details
                  class="advanced-disclosure"
                  data-testid="pref-vault-diagnostics"
                  @toggle="onDetailsToggle"
                >
                  <summary class="advanced-summary">
                    <div class="advanced-summary-copy">
                      <span class="advanced-summary-title">{{ t.prefVaultDiagnosticsTitle }}</span>
                      <span class="advanced-summary-hint">{{ t.prefVaultDiagnosticsHint }}</span>
                    </div>
                    <svg class="advanced-chevron" viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" aria-hidden="true">
                      <polyline points="6 9 12 15 18 9"></polyline>
                    </svg>
                  </summary>

                  <div class="advanced-body" data-testid="diagnostics-panel">
                    <p class="hint-copy">{{ t.diagnosticsHint }}</p>
                    <p class="status-micro ok-micro">{{ t.diagnosticsPrivacyNote }}</p>
                    <div class="btn-row">
                      <button
                        type="button"
                        class="glass-pill-btn"
                        :disabled="maintenance || diagnosticsLoading"
                        data-testid="copy-diagnostics"
                        @click="$emit('copy-diagnostics')"
                      >
                        {{ diagnosticsLoading ? t.loading : (diagnosticsCopied ? t.diagnosticsCopiedBtn : t.diagnosticsCopyBtn) }}
                      </button>
                      <button
                        type="button"
                        class="glass-pill-btn primary-btn"
                        :disabled="maintenance || diagnosticsLoading"
                        data-testid="download-diagnostics"
                        @click="$emit('download-diagnostics')"
                      >
                        {{ diagnosticsLoading ? t.loading : (diagnosticsDownloaded ? t.diagnosticsDownloadedBtn : t.diagnosticsDownloadBtn) }}
                      </button>
                    </div>
                    <div v-if="diagnosticsBundle" class="telemetry-card" data-testid="diagnostics-preview">
                      <div class="telemetry-kv">
                        <span>{{ t.diagnosticsAppLabel }}: <strong>{{ diagnosticsBundle.appVersion }}</strong></span>
                        <span>{{ diagnosticsBundle.platform.os }} · Python {{ diagnosticsBundle.platform.pythonVersion }}</span>
                      </div>
                      <div class="telemetry-kv">
                        <span>{{ t.diagnosticsDbLabel }}: <strong>{{ diagnosticsBundle.database.itemCount ?? '—' }}</strong> {{ t.diagnosticsItemsUnit }} · <strong>{{ diagnosticsBundle.database.visitCount ?? '—' }}</strong> {{ t.diagnosticsVisitsUnit }}</span>
                        <span>{{ t.diagnosticsEngineLabel }}: <strong>{{ modelTierLabel(diagnosticsBundle.engine.tier) }}</strong></span>
                      </div>
                    </div>
                    <p v-if="diagnosticsError" class="callout-banner" role="status" data-testid="diagnostics-error">{{ diagnosticsError }}</p>
                  </div>
                </details>
              </template>
            </section>

            <p
              v-if="maintenanceMessage"
              class="callout-banner"
              :class="{ 'is-error': maintenanceIsError }"
              :role="maintenanceIsError ? 'alert' : 'status'"
              data-testid="data-result"
            >
              {{ maintenanceMessage }}
            </p>
            </div>
            <div class="pref-scroll-fade bottom" :class="{ 'is-visible': scrollFadeBottom }" aria-hidden="true"></div>
          </div>
        </div>
      </div>
    </div>
  </transition>
</template>

<script setup>
import { ref, computed, watch, nextTick, onMounted, onUnmounted } from 'vue'
import { formatDwellDuration } from '../dashboard-data.js'
import { DEFAULT_FONT } from '../i18n/messages.js'
import { copyTextToClipboard } from '../composables/useErrorFormatting.js'
import { partitionOllamaModels, formatOllamaTestResultMessage } from '../composables/useNutritionSidecar.js'

const REFINED_SWATCHES = [
  { id: 'slate', hex: '#6c8bb8', zh: '雾蓝', en: 'Slate Blue' },
  { id: 'jade', hex: '#3fb68b', zh: '松烟翠', en: 'Botanical Jade' },
  { id: 'lavender', hex: '#8f82ad', zh: '暮紫', en: 'Dusty Lavender' },
  { id: 'ochre', hex: '#c2a068', zh: '暖赭', en: 'Soft Ochre' },
  { id: 'terracotta', hex: '#c9786b', zh: '陶土', en: 'Muted Clay' },
]

const shortFontLabel = label => String(label || '').replace(/\s*[（(][^）)]*[）)]\s*$/, '').trim()

const props = defineProps({
  open: { type: Boolean, default: false },
  activeTab: { type: String, default: 'connection' },
  settings: { type: Object, required: true },
  t: { type: Object, required: true },
  serviceOnline: { type: Boolean, default: null },
  healthChecking: { type: Boolean, default: false },
  connected: { type: Boolean, default: false },
  pairing: { type: Boolean, default: false },
  keyDraft: { type: String, default: '' },
  connectionMessage: { type: String, default: '' },
  pendingPairings: { type: Array, default: null },
  pairingsLoading: { type: Boolean, default: false },
  resolvingPairingId: { type: String, default: '' },
  maintenance: { type: Boolean, default: false },
  activeMaintenanceOp: { type: String, default: '' },
  maintenanceMessage: { type: String, default: '' },
  analysisLoading: { type: Boolean, default: false },
  analysisReady: { type: Boolean, default: false },
  analysisOptions: { type: Object, required: true },
  exportOptions: { type: Object, required: true },
  backupOptions: { type: Object, required: true },
  summaryData: { type: Object, default: null },
  summaryLoading: { type: Boolean, default: false },
  attentionData: { type: Object, default: null },
  attentionLoading: { type: Boolean, default: false },
  historyData: { type: Object, default: null },
  historyLoading: { type: Boolean, default: false },
  inferenceData: { type: Object, default: null },
  inferenceLoading: { type: Boolean, default: false },
  summaryError: { type: String, default: '' },
  recordsLoading: { type: Boolean, default: false },
  hasImportFile: { type: Boolean, default: false },
  hasRestoreFile: { type: Boolean, default: false },
  items: { type: Array, default: () => [] },
  deleteRecordId: { type: String, default: '' },
  nutritionConfig: { type: Object, default: null },
  nutritionDraft: {
    type: Object,
    default: () => ({
      provider: 'disabled',
      baseUrl: 'http://127.0.0.1:11434',
      model: 'qwen2.5:3b',
      apiKey: '',
      allowRemoteApi: false,
    }),
  },
  nutritionSaving: { type: Boolean, default: false },
  nutritionProbing: { type: Boolean, default: false },
  nutritionTesting: { type: Boolean, default: false },
  nutritionBatchLoading: { type: Boolean, default: false },
  nutritionMessage: { type: String, default: '' },
  nutritionError: { type: Boolean, default: false },
  ollamaTestResult: { type: Object, default: null },
  modelsStatus: { type: Object, default: null },
  modelsLoading: { type: Boolean, default: false },
  modelsError: { type: String, default: '' },
  diagnosticsBundle: { type: Object, default: null },
  diagnosticsLoading: { type: Boolean, default: false },
  diagnosticsError: { type: String, default: '' },
  diagnosticsCopied: { type: Boolean, default: false },
  diagnosticsDownloaded: { type: Boolean, default: false },
})

const emit = defineEmits([
  'close',
  'update:activeTab',
  'update:keyDraft',
  'update:deleteRecordId',
  'connect',
  'disconnect',
  'probe-health',
  'check-pairings',
  'resolve-pairing',
  'toggle-theme',
  'run-summary',
  'run-attention',
  'load-history',
  'check-inference',
  'reindex-embeddings',
  'refresh-models-status',
  'copy-diagnostics',
  'download-diagnostics',
  'save-nutrition-config',
  'clear-nutrition-api-key',
  'probe-ollama',
  'test-ollama',
  'run-batch-nutrition',
  'select-import',
  'submit-import',
  'export-download',
  'refresh-records',
  'backup',
  'select-backup',
  'restore',
  'delete-record',
  'delete-all',
  'window-days-changed',
  'clear-maintenance-message',
])

const modalRef = ref(null)
const scrollAreaRef = ref(null)
const importInputRef = ref(null)
const restoreInputRef = ref(null)
const scrollFadeTop = ref(false)
const scrollFadeBottom = ref(false)
const isCompactViewport = ref(false)
const copiedModelCmdId = ref('')
const copyCmdError = ref('')
const copyCmdErrorTarget = ref('')
const windowDaysDirty = ref(false)
const manualOllamaModel = ref(false)
const customOllamaUrlOpen = ref(false)
let copiedCmdTimer = null
let copyCmdSeq = 0
let unmounted = false
let compactMediaQuery = null
let scrollResizeObserver = null
function teardownScrollObserver() {
  if (scrollResizeObserver) {
    scrollResizeObserver.disconnect()
    scrollResizeObserver = null
  }
}
function resetCopiedModelCmd() {
  copyCmdSeq++
  clearTimeout(copiedCmdTimer)
  copiedModelCmdId.value = ''
  copyCmdError.value = ''
  copyCmdErrorTarget.value = ''
}
function selectPrefTab(tab) {
  if (tab === props.activeTab) return
  copyCmdError.value = ''
  copyCmdErrorTarget.value = ''
  emit('clear-maintenance-message')
  emit('update:activeTab', tab)
}
function onWindowDaysChange() {
  windowDaysDirty.value = true
  emit('window-days-changed')
}
function onCompactMediaChange(event) {
  isCompactViewport.value = Boolean(event.matches)
}
onMounted(() => {
  if (typeof window !== 'undefined' && window.matchMedia) {
    compactMediaQuery = window.matchMedia('(max-width: 600px)')
    isCompactViewport.value = Boolean(compactMediaQuery.matches)
    compactMediaQuery.addEventListener?.('change', onCompactMediaChange)
  }
})
onUnmounted(() => {
  unmounted = true
  resetCopiedModelCmd()
  compactMediaQuery?.removeEventListener?.('change', onCompactMediaChange)
  teardownScrollObserver()
})

function modelTierLabel(tier) {
  if (tier === 'onnx_local') return props.t.modelHubTierOnnx
  if (tier === 'ollama_hybrid') return props.t.modelHubTierOllama
  return props.t.modelHubTierHeuristic
}

async function copyModelCommand(id, command) {
  if (!command || unmounted || !props.open) return
  copyCmdError.value = ''
  copyCmdErrorTarget.value = ''
  const seq = ++copyCmdSeq
  const ok = await copyTextToClipboard(command)
  if (unmounted || !props.open || !props.connected || seq !== copyCmdSeq) return
  if (!ok) {
    copyCmdErrorTarget.value = id
    copyCmdError.value = props.t.copyFailedMsg
    return
  }
  copiedModelCmdId.value = id
  clearTimeout(copiedCmdTimer)
  copiedCmdTimer = setTimeout(() => {
    if (!unmounted && seq === copyCmdSeq) copiedModelCmdId.value = ''
  }, 1800)
}
const PREF_TABS = ['connection', 'appearance', 'engine', 'vault']
const LLM_MODES = ['disabled', 'ollama', 'openai_compatible']
const accentPresets = REFINED_SWATCHES
const defaultFont = DEFAULT_FONT
const formatDwell = ms => formatDwellDuration(ms)

const maintenanceIsError = computed(() => {
  const msg = String(props.maintenanceMessage || '').trim()
  if (!msg) return false
  const t = props.t || {}
  const exactErrors = [
    t.largeBackup,
    t.largeImport,
    t.failedOperation,
    t.errorHttp400,
    t.errorHttp409,
    t.errorHttp413,
    t.errorHttp422,
    t.errorHttp429,
    t.errorHttp502,
    t.errorHttp503,
    t.errorOffline,
  ].filter(Boolean)
  if (exactErrors.includes(msg)) return true
  return /HTTP\s+[45]\d{2}|[（(](?:400|409|413|422|429|502|503)[）)]|failed|not confirmed|exceeds|unreachable|timed out|操作结果未确认|请求失败|无法连接|请求过于频繁|超过大小限制|格式校验未通过/i.test(msg)
})

const inferenceConfigWarnings = computed(() => {
  const data = props.inferenceData
  if (!data) return []
  const list = []
  if (data.embeddingConfigError) list.push(props.t.infEmbedConfigErr)
  if (data.classifierConfigError) list.push(props.t.infClsConfigErr)
  if (data.sentimentConfigError) list.push(props.t.infSentConfigErr)
  return list
})

function updateScrollFades() {
  const el = scrollAreaRef.value
  if (!el) {
    scrollFadeTop.value = false
    scrollFadeBottom.value = false
    return
  }
  scrollFadeTop.value = el.scrollTop > 4
  scrollFadeBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight > 4
}

function onEscapeKey(event) {
  if (event.isComposing || event.keyCode === 229) return
  event.stopPropagation()
  event.preventDefault()
  emit('close')
}

function onModalKeydown(event) {
  if (event.key !== 'Tab' || !modalRef.value) return
  const selector = 'summary:not([tabindex="-1"]), button:not(:disabled):not([tabindex="-1"]), a[href]:not([tabindex="-1"]), input:not(:disabled):not([tabindex="-1"]), select:not(:disabled):not([tabindex="-1"]), textarea:not(:disabled):not([tabindex="-1"]), [tabindex="0"]'
  const focusable = [...modalRef.value.querySelectorAll(selector)].filter(el => {
    if (el.getClientRects().length === 0) return false
    const style = typeof getComputedStyle === 'function' ? getComputedStyle(el) : null
    return !style || (style.visibility !== 'hidden' && style.display !== 'none')
  })
  const first = focusable[0]
  const last = focusable.at(-1)
  if (!first) {
    event.preventDefault()
    modalRef.value.focus()
    return
  }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === modalRef.value)) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && (document.activeElement === last || document.activeElement === modalRef.value)) {
    event.preventDefault()
    first.focus()
  }
}

function onTablistKeydown(event) {
  const keys = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End']
  if (!keys.includes(event.key)) return
  event.preventDefault()
  const idx = Math.max(0, PREF_TABS.indexOf(props.activeTab))
  let nextIdx = idx
  if (event.key === 'Home') nextIdx = 0
  else if (event.key === 'End') nextIdx = PREF_TABS.length - 1
  else if (event.key === 'ArrowDown' || event.key === 'ArrowRight') nextIdx = (idx + 1) % PREF_TABS.length
  else nextIdx = (idx - 1 + PREF_TABS.length) % PREF_TABS.length
  const nextTab = PREF_TABS[nextIdx]
  selectPrefTab(nextTab)
  nextTick(() => {
    modalRef.value?.querySelector(`[data-testid="pref-tab-${nextTab}"]`)?.focus()
  })
}

function onLlmRadioKeydown(event) {
  const keys = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End']
  if (!keys.includes(event.key) || props.maintenance || props.nutritionSaving) return
  event.preventDefault()
  const idx = Math.max(0, LLM_MODES.indexOf(props.nutritionDraft?.provider || 'disabled'))
  let nextIdx = idx
  if (event.key === 'Home') nextIdx = 0
  else if (event.key === 'End') nextIdx = LLM_MODES.length - 1
  else if (event.key === 'ArrowDown' || event.key === 'ArrowRight') nextIdx = (idx + 1) % LLM_MODES.length
  else nextIdx = (idx - 1 + LLM_MODES.length) % LLM_MODES.length
  const nextMode = LLM_MODES[nextIdx]
  selectLlmProvider(nextMode)
  nextTick(() => {
    const radios = modalRef.value?.querySelectorAll('[data-testid="llm-provider-switch"] [role="radio"]')
    radios?.[nextIdx]?.focus()
  })
}

const llmPresets = [
  { id: 'deepseek', label: 'DeepSeek', url: 'https://api.deepseek.com/v1', model: 'deepseek-chat', remote: true },
  { id: 'qwen', label: '通义千问 Qwen', url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', model: 'qwen-plus', remote: true },
  { id: 'silicon', label: 'SiliconFlow', url: 'https://api.siliconflow.cn/v1', model: 'Qwen/Qwen2.5-7B-Instruct', remote: true },
  { id: 'lmstudio', label: 'LM Studio (127.0.0.1)', url: 'http://127.0.0.1:1234/v1', model: 'local-model', remote: false },
]

function isLoopbackOllamaUrl(rawUrl) {
  if (typeof rawUrl !== 'string' || !rawUrl.trim()) return false
  try {
    const parsed = new URL(rawUrl.trim())
    if (!['http:', 'https:'].includes(parsed.protocol)) return false
    const host = parsed.hostname.toLowerCase()
    return ['127.0.0.1', 'localhost', '[::1]'].includes(host)
      && parsed.port === '11434'
      && (parsed.pathname === '/' || parsed.pathname === '')
  } catch {
    return false
  }
}

const ollamaModelsInfo = computed(() => partitionOllamaModels(
  props.nutritionConfig?.ollama_models || [],
  props.nutritionConfig?.recommended_ollama_model || null
))

const ollamaSelectOptions = computed(() => {
  const list = [...ollamaModelsInfo.value.chatModels]
  const current = String(props.nutritionDraft?.model || '').trim()
  if (current && !list.includes(current)) {
    list.push(current)
  }
  return list
})

const isCustomOllamaUrl = computed(() => {
  const raw = String(props.nutritionDraft?.baseUrl || '').trim().replace(/\/+$/, '')
  return Boolean(raw) && raw !== 'http://127.0.0.1:11434'
})

watch(
  isCustomOllamaUrl,
  isCustom => {
    if (isCustom) customOllamaUrlOpen.value = true
  },
  { immediate: true }
)

function onCustomUrlToggle(event) {
  customOllamaUrlOpen.value = Boolean(event?.target?.open)
  onDetailsToggle()
}

const ollamaStatusToneClass = computed(() => {
  if (props.nutritionProbing) return 'is-probing'
  if (props.nutritionConfig?.ollama_detected === true) {
    return ollamaModelsInfo.value.chatModels.length > 0 ? 'is-ready' : 'is-warn'
  }
  if (props.nutritionConfig?.ollama_detected === false) return 'is-warn'
  return 'is-idle'
})

const ollamaStatusText = computed(() => {
  if (props.nutritionProbing) return props.t.llmProbingBtn
  if (props.nutritionConfig?.ollama_detected === true) {
    const n = ollamaModelsInfo.value.chatModels.length
    if (n > 0) return props.t.llmOllamaReadyCount.replace('{n}', String(n))
    if (ollamaModelsInfo.value.embeddingModels.length > 0) return props.t.llmOllamaOnlyEmbed
    return props.t.llmOllamaNoModels
  }
  if (props.nutritionConfig?.ollama_detected === false) {
    return props.t.llmOllamaOffline
  }
  return props.t.llmProbeBtn
})

const ollamaTestBannerText = computed(() => formatOllamaTestResultMessage(props.ollamaTestResult, props.t))

function onDetailsToggle() {
  nextTick(updateScrollFades)
}

function onEngineAdvancedToggle(event) {
  onDetailsToggle()
  if (event?.target?.open && props.connected && !props.modelsStatus && !props.modelsLoading) {
    emit('refresh-models-status')
  }
}

function selectLlmProvider(provider) {
  if (!props.nutritionDraft || props.nutritionSaving) return
  if (props.nutritionDraft.provider === provider) return
  props.nutritionDraft.provider = provider
  props.nutritionDraft.allowRemoteApi = false
  props.nutritionDraft.apiKey = ''
  manualOllamaModel.value = false
  if (provider === 'ollama') {
    if (!isLoopbackOllamaUrl(props.nutritionDraft.baseUrl)) {
      props.nutritionDraft.baseUrl = 'http://127.0.0.1:11434'
    }
    customOllamaUrlOpen.value = isCustomOllamaUrl.value
    const { chatModels, recommended } = ollamaModelsInfo.value
    if (recommended && !chatModels.includes(props.nutritionDraft.model)) {
      props.nutritionDraft.model = recommended
    } else if (!props.nutritionDraft.model) {
      props.nutritionDraft.model = 'qwen2.5:3b'
    }
    if (props.connected) {
      emit('probe-ollama', { silent: true })
    }
  } else if (provider === 'openai_compatible') {
    if (!props.nutritionDraft.baseUrl || isLoopbackOllamaUrl(props.nutritionDraft.baseUrl)) {
      props.nutritionDraft.baseUrl = 'https://api.deepseek.com/v1'
      props.nutritionDraft.model = 'deepseek-chat'
    }
  }
}

function applyPreset(preset) {
  if (!props.nutritionDraft || props.nutritionSaving) return
  props.nutritionDraft.baseUrl = preset.url
  props.nutritionDraft.model = preset.model
  props.nutritionDraft.allowRemoteApi = false
  props.nutritionDraft.apiKey = ''
}

function originOfUrl(rawUrl) {
  if (typeof rawUrl !== 'string' || !rawUrl.trim()) return null
  try {
    return new URL(rawUrl.trim()).origin.toLowerCase()
  } catch {
    return null
  }
}

const apiKeyPlaceholder = computed(() => {
  if (!props.nutritionConfig?.has_api_key) return props.t.llmApiKeyPlaceholder
  const savedOrigin = originOfUrl(props.nutritionConfig?.base_url)
  const draftOrigin = originOfUrl(props.nutritionDraft?.baseUrl)
  if (savedOrigin && draftOrigin !== savedOrigin) {
    return props.settings.lang === 'zh'
      ? '接口地址已变更，请重新输入新地址密钥（留空不复用旧密钥）'
      : 'Endpoint origin changed — enter key for this origin (old key not reused)'
  }
  return props.t.llmApiKeySavedPlaceholder.replace('{mask}', props.nutritionConfig.api_key_masked || '••••')
})

watch(
  () => props.hasImportFile,
  hasFile => {
    if (!hasFile && importInputRef.value) importInputRef.value.value = ''
  }
)

watch(
  () => props.hasRestoreFile,
  hasFile => {
    if (!hasFile && restoreInputRef.value) restoreInputRef.value.value = ''
  }
)

const isPresetColor = computed(() => (
  accentPresets.some(p => p.hex.toLowerCase() === String(props.settings.themeColor || '').toLowerCase())
))

const currentHeading = computed(() => {
  if (props.activeTab === 'appearance') return props.t.sysUi
  if (props.activeTab === 'engine') return props.t.analysisConsole
  if (props.activeTab === 'vault') return props.t.dataManagement
  return props.t.connection
})

watch(
  [
    () => props.activeTab,
    () => props.connected,
    () => props.inferenceData,
    () => props.nutritionConfig,
    () => props.nutritionDraft?.provider,
    () => props.nutritionMessage,
    () => props.ollamaTestResult,
    () => props.summaryData,
    () => props.attentionData,
    () => props.historyData,
    () => props.pendingPairings,
    () => props.maintenanceMessage,
    () => props.summaryError,
    () => props.connectionMessage,
    () => props.modelsStatus,
    () => props.modelsError,
    () => props.diagnosticsBundle,
    () => props.diagnosticsError,
  ],
  async ([nextTab], [prevTab]) => {
    if (nextTab !== prevTab && scrollAreaRef.value) scrollAreaRef.value.scrollTop = 0
    await nextTick()
    updateScrollFades()
  }
)

watch(
  () => props.open,
  async isOpen => {
    teardownScrollObserver()
    if (isOpen) {
      await nextTick()
      if (!props.open) return
      if (scrollAreaRef.value) scrollAreaRef.value.scrollTop = 0
      updateScrollFades()
      teardownScrollObserver()
      if (typeof ResizeObserver === 'function' && scrollAreaRef.value) {
        scrollResizeObserver = new ResizeObserver(updateScrollFades)
        scrollResizeObserver.observe(scrollAreaRef.value)
        for (const pane of scrollAreaRef.value.querySelectorAll('.pref-pane')) {
          scrollResizeObserver.observe(pane)
        }
      }
      modalRef.value?.focus()
    } else {
      resetCopiedModelCmd()
      windowDaysDirty.value = false
      scrollFadeTop.value = false
      scrollFadeBottom.value = false
    }
  }
)

watch(
  () => props.analysisLoading,
  loading => {
    if (loading) windowDaysDirty.value = false
  }
)

watch(
  () => props.connected,
  isConn => {
    if (!isConn) {
      resetCopiedModelCmd()
      windowDaysDirty.value = false
    }
  }
)
</script>

<style scoped>
.pref-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1050;
  background: var(--backdrop-scrim);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
  overscroll-behavior: contain;
}

.preferences-modal {
  width: min(800px, 94vw);
  min-height: min(460px, 86dvh);
  max-height: min(640px, 86dvh);
  background: var(--glass-bg-elevated);
  box-shadow: var(--glass-inner-bevel), var(--glass-shadow);
  display: flex;
  flex-direction: row;
  align-items: stretch;
  overflow: hidden;
  outline: none;
}

.pref-sidebar {
  width: 204px;
  flex-shrink: 0;
  padding: 22px 12px 18px;
  border-right: 1px solid var(--hairline);
  background: rgba(255, 255, 255, 0.02);
  display: flex;
  flex-direction: column;
  gap: 18px;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.light-mode .pref-sidebar {
  background: rgba(17, 19, 24, 0.02);
}

.pref-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 10px;
}
.pref-orb {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.pref-brand-title {
  font-size: var(--type-body, 0.90625rem);
  font-weight: 640;
  color: var(--text-primary);
}

.pref-nav {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.pref-tab-btn {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 11px;
  border-radius: 9px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--type-control, 0.875rem);
  font-weight: 510;
  cursor: pointer;
  text-align: left;
  transition: background-color 0.16s ease, color 0.16s ease;
}
.pref-tab-btn:hover {
  background: var(--glass-bg-subtle);
  color: var(--text-primary);
}
.pref-tab-btn.active {
  background: rgba(255, 255, 255, 0.075);
  color: var(--text-primary);
  font-weight: 560;
}
.light-mode .pref-tab-btn.active {
  background: rgba(17, 19, 24, 0.065);
}
.pref-tab-btn svg {
  flex-shrink: 0;
  opacity: 0.68;
}
.pref-tab-btn.active svg {
  color: var(--text-primary);
  opacity: 0.96;
}

.pref-sidebar-foot {
  margin-top: auto;
  padding: 0 8px;
}

.service-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--type-caption, 0.75rem);
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--hairline);
  color: var(--text-tertiary);
}
.service-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}
.service-pill.is-online {
  color: var(--ink-emerald);
  border-color: rgba(16, 185, 129, 0.34);
  background: rgba(16, 185, 129, 0.08);
}
.service-pill.is-offline {
  color: var(--ink-rose);
  border-color: rgba(244, 63, 94, 0.34);
  background: rgba(244, 63, 94, 0.08);
}

.pref-main {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}

.pref-header {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 24px 14px;
  border-bottom: 1px solid var(--hairline);
}
.pref-header h3 {
  margin: 0;
  font-size: var(--type-title, 1.0625rem);
  font-weight: 640;
  letter-spacing: -0.015em;
}
.icon-close-btn {
  width: 30px;
  height: 30px;
  padding: 0;
}

.pref-scroll-shell {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.pref-scroll-fade {
  position: absolute;
  left: 0;
  right: 8px;
  height: 22px;
  pointer-events: none;
  z-index: 2;
  opacity: 0;
  transition: opacity 0.18s ease;
}
.pref-scroll-fade.top {
  top: 0;
  background: linear-gradient(to bottom, var(--glass-bg-elevated), transparent);
}
.pref-scroll-fade.bottom {
  bottom: 0;
  background: linear-gradient(to top, var(--glass-bg-elevated), transparent);
}
.pref-scroll-fade.is-visible {
  opacity: 1;
}

.pref-scroll-area {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
  scrollbar-width: thin;
  scrollbar-color: color-mix(in srgb, var(--text-tertiary) 45%, transparent) transparent;
  padding: 20px 20px 28px 24px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.pref-scroll-area::-webkit-scrollbar {
  width: 8px;
}
.pref-scroll-area::-webkit-scrollbar-track {
  background: transparent;
  margin: 6px 0;
}
.pref-scroll-area::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--text-tertiary) 42%, transparent);
  border-radius: 999px;
  border: 2px solid transparent;
  background-clip: padding-box;
}
.pref-scroll-area::-webkit-scrollbar-thumb:hover {
  background: color-mix(in srgb, var(--primary-color) 65%, var(--text-secondary));
  border: 2px solid transparent;
  background-clip: padding-box;
}

.pref-pane,
.pane-section {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.pane-section.separated {
  padding-top: 16px;
  border-top: 1px solid var(--hairline);
}
.pane-section h4 {
  margin: 0;
  font-size: var(--type-body, 0.9375rem);
  font-weight: 620;
  color: var(--text-primary);
}
.group-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.stack-form,
.field-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.field-block label,
.field-block .field-label {
  font-size: var(--type-secondary, 0.8125rem);
  font-weight: 560;
  color: var(--text-secondary);
}

.grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.grid-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.align-end {
  align-items: end;
}

.btn-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.hint-copy {
  margin: 0;
  font-size: var(--type-secondary, 0.8125rem);
  line-height: 1.55;
  color: var(--text-tertiary);
}
.window-hint-cue {
  color: var(--accent-ink);
}
.status-micro {
  font-size: var(--type-secondary, 0.8125rem);
  color: var(--text-tertiary);
}

.callout-banner {
  margin: 0;
  padding: 9px 12px;
  border-radius: var(--radius-md);
  font-size: 0.84375rem;
  line-height: 1.5;
  background: color-mix(in srgb, var(--primary-color) 10%, var(--glass-bg-subtle));
  border-left: 2px solid var(--primary-color);
  color: var(--text-primary);
}
.callout-banner.is-ok {
  background: color-mix(in srgb, var(--ink-emerald) 10%, var(--glass-bg-subtle));
  border-left-color: var(--ink-emerald);
  color: var(--text-primary);
}
.callout-banner.is-error {
  background: color-mix(in srgb, var(--ink-rose) 10%, var(--glass-bg-subtle));
  border-left-color: var(--ink-rose);
  color: var(--ink-rose);
}
.light-mode .callout-banner.is-error {
  background: color-mix(in srgb, #be3f3f 10%, var(--glass-bg-subtle));
  border-left-color: #9c2b2b;
  color: #9c2b2b;
}
.label-inline-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.clear-key-link {
  border: none;
  background: transparent;
  padding: 0;
  font: inherit;
  font-size: var(--type-caption, 0.75rem);
  font-weight: 560;
  color: var(--ink-rose);
  cursor: pointer;
}
.clear-key-link:hover:not(:disabled) {
  text-decoration: underline;
}
.config-warn-stack {
  margin-top: 4px;
  padding-top: 6px;
  border-top: 1px solid var(--hairline);
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.warn-line {
  margin: 0;
}

.segmented-switch {
  display: grid;
  grid-template-columns: 1fr 1fr;
  padding: 3px;
  border-radius: 10px;
  background: var(--input-bg);
  border: 1px solid var(--hairline-strong);
  cursor: pointer;
}
.seg-option {
  text-align: center;
  padding: 6px 8px;
  border-radius: 7px;
  font-size: var(--type-secondary, 0.8125rem);
  color: var(--text-tertiary);
  transition: all 0.18s ease;
}
.seg-option.active {
  background: rgba(255, 255, 255, 0.09);
  color: var(--text-primary);
  font-weight: 580;
}
.light-mode .seg-option.active {
  background: rgba(255, 255, 255, 0.92);
  box-shadow: 0 1px 2px rgba(17, 19, 24, 0.08);
}

/* 5 Perceptually-Uniform Swatches + Clean Frosted + Custom Swatch */
.swatch-bar {
  display: flex;
  align-items: center;
  gap: 11px;
  flex-wrap: wrap;
  padding: 2px 0;
}
.swatch-dot {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: none;
  padding: 0;
  cursor: pointer;
  transition: transform 0.16s var(--spring-out), box-shadow 0.16s ease;
}
.swatch-dot:hover {
  transform: scale(1.06);
}
.swatch-dot.selected {
  box-shadow: 0 0 0 2px var(--glass-bg-elevated), 0 0 0 3.5px var(--text-primary);
}

.custom-plus-swatch {
  position: relative;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: 1px solid var(--hairline-strong);
  background: var(--glass-bg-subtle);
  color: var(--text-secondary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background-color 0.16s ease, border-color 0.16s ease, color 0.16s ease, box-shadow 0.16s ease;
}
.custom-plus-swatch:hover {
  background: var(--glass-bg-hover);
  color: var(--text-primary);
}
.custom-plus-swatch.selected {
  box-shadow: 0 0 0 2px var(--glass-bg-elevated), 0 0 0 3.5px var(--text-primary);
}
.custom-plus-swatch:focus-within {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}
.custom-plus-swatch.selected .custom-plus-glyph {
  color: var(--accent-ink);
}
.custom-plus-glyph {
  font-size: 0.95rem;
  font-weight: 500;
  line-height: 1;
  transform: translateY(-0.5px);
}
.sr-color-input {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  opacity: 0;
  cursor: pointer;
  border: none;
  padding: 0;
}

.telemetry-card {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 11px 13px;
  border-radius: 10px;
  background: var(--input-bg);
  border: 1px solid var(--hairline);
  font-size: var(--type-secondary, 0.8125rem);
}
.telemetry-kv {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.mini-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.micro-pill {
  font-size: var(--type-caption, 0.75rem);
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--glass-bg-subtle);
  border: 1px solid var(--hairline);
  color: var(--text-secondary);
}

.compact-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.compact-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 11px;
  border-radius: 9px;
  background: var(--input-bg);
  border: 1px solid var(--hairline);
  font-size: var(--type-secondary, 0.8125rem);
}
.code-chip {
  color: var(--accent-ink);
}
.inline-actions {
  display: inline-flex;
  gap: 6px;
}
.mini-btn {
  padding: 4px 11px;
  font-size: var(--type-caption, 0.75rem);
}
.file-input {
  padding: 6px 8px;
  font-size: var(--type-secondary, 0.8125rem);
}

.llm-mode-tabs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 5px;
  padding: 4px;
  border-radius: 10px;
  background: var(--input-bg);
  border: 1px solid var(--hairline);
}
.llm-mode-tab {
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  border-radius: 7px;
  padding: 7px 8px;
  font: inherit;
  font-size: var(--type-secondary, 0.8125rem);
  font-weight: 560;
  cursor: pointer;
  transition: background 0.16s ease, color 0.16s ease, border-color 0.16s ease;
}
.llm-mode-tab.active {
  background: color-mix(in srgb, var(--primary-color) 18%, transparent);
  border-color: color-mix(in srgb, var(--primary-color) 48%, transparent);
  color: var(--text-primary);
  font-weight: 640;
}
.preset-pills {
  margin-top: 2px;
}
.clickable-preset {
  cursor: pointer;
  border: 1px solid var(--hairline-strong);
  transition: border-color 0.16s ease, color 0.16s ease;
}
.clickable-preset:hover {
  border-color: var(--primary-color);
  color: var(--text-primary);
}
.consent-check-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: var(--type-secondary, 0.8125rem);
  line-height: 1.5;
  color: var(--text-secondary);
  cursor: pointer;
}
.consent-check-row input[type="checkbox"] {
  margin-top: 2px;
  accent-color: var(--primary-color);
}
.accent-micro-pill {
  border-color: color-mix(in srgb, var(--primary-color) 42%, transparent);
  color: var(--accent-ink);
}
.window-days-field {
  max-width: 240px;
}

.ollama-status-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--input-bg);
  border: 1px solid var(--hairline);
}
.ollama-status-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.ollama-status-line {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: var(--type-secondary, 0.8125rem);
  color: var(--text-secondary);
}
.ollama-status-line.is-ready {
  color: var(--ink-emerald);
}
.ollama-status-line.is-warn {
  color: var(--ink-amber);
}
.ollama-status-dot {
  width: 6.5px;
  height: 6.5px;
  border-radius: 50%;
  background: currentColor;
  flex-shrink: 0;
}
.ollama-pull-box {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 8px;
  border-top: 1px solid var(--hairline);
}
.inline-text-link {
  border: none;
  background: transparent;
  padding: 0;
  font: inherit;
  font-size: var(--type-caption, 0.75rem);
  font-weight: 520;
  color: var(--accent-ink);
  cursor: pointer;
}
.inline-text-link:hover:not(:disabled) {
  text-decoration: underline;
}
.inline-disclosure {
  border-radius: 9px;
  border: 1px solid var(--hairline);
  background: var(--glass-bg-subtle);
  padding: 8px 12px;
}
.inline-disclosure-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: var(--type-secondary, 0.8125rem);
  font-weight: 520;
  color: var(--text-secondary);
  cursor: pointer;
  list-style: none;
}
.inline-disclosure-summary::-webkit-details-marker {
  display: none;
}
.inline-disclosure-summary:hover {
  color: var(--text-primary);
}
.inline-disclosure-summary:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
  border-radius: 6px;
}
.disclosure-meta-url {
  font-family: ui-monospace, 'SF Mono', 'JetBrains Mono', 'Cascadia Code', monospace;
  font-size: var(--type-caption, 0.75rem);
  color: var(--text-tertiary);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.inline-disclosure-body {
  margin-top: 10px;
}

/* Collapsible Advanced & Diagnostics Disclosure */
.advanced-disclosure {
  margin-top: 4px;
  border-radius: 12px;
  border: 1px solid var(--hairline);
  background: var(--glass-bg-subtle);
  overflow: hidden;
}
.advanced-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 11px 14px;
  cursor: pointer;
  list-style: none;
  user-select: none;
  transition: background-color 0.16s ease;
}
.advanced-summary::-webkit-details-marker {
  display: none;
}
.advanced-summary:hover {
  background: var(--glass-bg-hover);
}
.advanced-summary:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: -2px;
  border-radius: 12px;
}
.advanced-summary-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.advanced-summary-title {
  font-size: var(--type-control, 0.875rem);
  font-weight: 580;
  color: var(--text-primary);
}
.advanced-summary-hint {
  font-size: var(--type-caption, 0.75rem);
  color: var(--text-tertiary);
}
.advanced-chevron {
  flex-shrink: 0;
  color: var(--text-tertiary);
  transition: transform 0.2s var(--spring-out);
}
.advanced-disclosure[open] > .advanced-summary .advanced-chevron {
  transform: rotate(180deg);
}
.advanced-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 12px 14px 14px;
  border-top: 1px solid var(--hairline);
}

.ok-micro {
  color: var(--ink-emerald);
}
.warn-micro {
  color: var(--ink-amber);
}
.model-hub-card {
  gap: 10px;
}
.model-tier-tag {
  color: var(--accent-ink);
}
.model-tier-tag.tier-onnx_local {
  color: var(--ink-emerald);
}
.model-tier-tag.tier-ollama_hybrid {
  color: var(--ink-violet);
}
.model-subblock {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-top: 8px;
  border-top: 1px solid var(--hairline);
}
.model-subhead {
  font-size: var(--type-caption, 0.75rem);
  font-weight: 560;
  color: var(--text-secondary);
}
.model-row-title {
  min-width: 0;
  overflow-wrap: anywhere;
}
.ok-pill {
  color: var(--ink-emerald);
  border-color: color-mix(in srgb, var(--ink-emerald) 38%, transparent);
}
.warn-pill {
  color: var(--ink-amber);
  border-color: color-mix(in srgb, var(--ink-amber) 38%, transparent);
}
.catalog-row {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 9px 11px;
  border-radius: 9px;
  background: var(--glass-bg-subtle);
  border: 1px solid var(--hairline);
  font-size: var(--type-secondary, 0.8125rem);
}
.catalog-row-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.catalog-cmd-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.cmd-code {
  font-family: ui-monospace, 'SF Mono', 'JetBrains Mono', 'Cascadia Code', monospace;
  font-size: var(--type-caption, 0.75rem);
  padding: 3px 8px;
  border-radius: 6px;
  background: var(--input-bg);
  border: 1px solid var(--hairline);
  color: var(--text-primary);
  overflow-wrap: anywhere;
}

.pref-fade-enter-active,
.pref-fade-leave-active {
  transition: opacity 0.22s var(--spring-out);
}
.pref-fade-enter-active .preferences-modal,
.pref-fade-leave-active .preferences-modal {
  transition: transform 0.28s var(--spring-sheet), opacity 0.22s var(--spring-out);
}
.pref-fade-enter-from,
.pref-fade-leave-to {
  opacity: 0;
}
.pref-fade-enter-from .preferences-modal,
.pref-fade-leave-to .preferences-modal {
  opacity: 0;
  transform: scale(0.975) translateY(8px);
}

@media (forced-colors: active) {
  .swatch-dot {
    forced-color-adjust: none;
    border: 1.5px solid ButtonBorder;
  }
  .swatch-dot.selected {
    outline: 2.5px solid Highlight;
    outline-offset: 2px;
    box-shadow: none;
  }
  .custom-plus-swatch {
    border: 1.5px solid ButtonBorder;
    background: Canvas;
    color: CanvasText;
  }
  .custom-plus-swatch.selected {
    outline: 2.5px solid Highlight;
    outline-offset: 2px;
    box-shadow: none;
  }
  .custom-plus-swatch:focus-within {
    outline: 2px solid Highlight;
    outline-offset: 2px;
  }
  .callout-banner,
  .telemetry-card,
  .compact-row,
  .catalog-row,
  .cmd-code,
  .service-pill,
  .micro-pill,
  .ollama-status-card,
  .inline-disclosure,
  .advanced-disclosure {
    border: 1px solid ButtonBorder;
    background: Canvas;
    color: CanvasText;
  }
  .callout-banner.is-error {
    border-left-width: 3px;
  }
  .clear-key-link,
  .inline-text-link {
    color: LinkText;
  }
}

@media (prefers-reduced-motion: reduce) {
  .advanced-chevron {
    transition-duration: 0.01ms !important;
  }
}

@media (max-width: 840px) {
  .preferences-modal {
    width: min(740px, 95vw);
  }
  .pref-sidebar {
    width: 172px;
  }
}
@media (max-width: 600px) {
  .preferences-modal {
    flex-direction: column;
    min-height: min(400px, 88dvh);
    max-height: 88dvh;
  }
  .pref-sidebar {
    width: auto;
    border-right: none;
    border-bottom: 1px solid var(--hairline);
    padding: 12px;
    gap: 10px;
  }
  .pref-nav {
    flex-direction: row;
    overflow-x: auto;
  }
  .pref-tab-btn {
    width: auto;
    flex-shrink: 0;
    white-space: nowrap;
  }
  .compact-row,
  .group-header,
  .label-inline-row {
    flex-wrap: wrap;
  }
  .llm-mode-tabs {
    grid-template-columns: minmax(0, 1fr);
  }
  .grid-2,
  .grid-3 {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
