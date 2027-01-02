<template>
  <section
    class="welcome-card tonal-card spotlight-card"
    data-testid="onboarding-welcome-card"
    :aria-label="t.welcomeTitle"
    @mousemove="onPointerMove"
  >
    <div class="welcome-top">
      <div class="welcome-copy-col">
        <div class="welcome-eyebrow-row">
          <span class="welcome-badge">
            <span class="welcome-dot" :class="{ 'is-ready': serviceOnline === true }" aria-hidden="true"></span>
            <span>{{ t.welcomeBadge }}</span>
          </span>
          <span class="welcome-contrast-pill" data-testid="welcome-contrast-pill">
            {{ t.welcomeContrastPill }}
          </span>
        </div>

        <h2 class="welcome-title">{{ t.welcomeTitle }}</h2>
        <p class="welcome-subtitle">{{ t.welcomeSubtitle }}</p>
      </div>

      <div class="welcome-actions">
        <button
          type="button"
          class="glass-pill-btn primary-btn welcome-cta-primary"
          data-testid="welcome-connect-btn"
          @click="$emit('connect')"
        >
          <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="1.9" fill="none" aria-hidden="true">
            <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"></path>
            <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"></path>
          </svg>
          <span>{{ t.welcomeConnectCta }}</span>
        </button>

        <button
          type="button"
          class="glass-pill-btn welcome-cta-secondary"
          data-testid="welcome-sample-btn"
          @click="$emit('enter-sample')"
        >
          <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="1.8" fill="none" aria-hidden="true">
            <polygon points="6 4 20 12 6 20 6 4"></polygon>
          </svg>
          <span>{{ t.welcomeSampleCta }}</span>
        </button>

        <span
          v-if="serviceOnline !== null"
          class="welcome-service-note"
          :class="serviceOnline ? 'is-online' : 'is-waiting'"
        >
          {{ serviceOnline ? t.welcomeServiceReady : t.welcomeServiceWaiting }}
        </span>
      </div>
    </div>

    <ol class="welcome-steps">
      <li class="welcome-step">
        <span class="step-index" aria-hidden="true">01</span>
        <div class="step-body">
          <h3>{{ t.welcomeStep1Title }}</h3>
          <p>{{ t.welcomeStep1Desc }}</p>
        </div>
      </li>
      <li class="welcome-step">
        <span class="step-index" aria-hidden="true">02</span>
        <div class="step-body">
          <h3>{{ t.welcomeStep2Title }}</h3>
          <p>{{ t.welcomeStep2Desc }}</p>
        </div>
      </li>
      <li class="welcome-step">
        <span class="step-index" aria-hidden="true">03</span>
        <div class="step-body">
          <h3>{{ t.welcomeStep3Title }}</h3>
          <p>{{ t.welcomeStep3Desc }}</p>
        </div>
      </li>
    </ol>
  </section>
</template>

<script setup>
defineProps({
  t: { type: Object, required: true },
  serviceOnline: { type: Boolean, default: null },
})

defineEmits(['connect', 'enter-sample'])

function onPointerMove(event) {
  const card = event.currentTarget
  if (!card) return
  const rect = card.getBoundingClientRect()
  card.style.setProperty('--spot-x', `${Math.round(event.clientX - rect.left)}px`)
  card.style.setProperty('--spot-y', `${Math.round(event.clientY - rect.top)}px`)
}
</script>

<style scoped>
.welcome-card {
  padding: 24px 28px;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.welcome-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
  flex-wrap: wrap;
}

.welcome-copy-col {
  flex: 1 1 380px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.welcome-eyebrow-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
}

.welcome-badge {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-size: var(--type-secondary);
  font-weight: 560;
  color: var(--text-secondary);
}

.welcome-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--text-tertiary);
  flex-shrink: 0;
}
.welcome-dot.is-ready {
  background: var(--ink-emerald);
}

.welcome-contrast-pill {
  display: inline-flex;
  align-items: center;
  padding: 3px 11px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--hairline);
  background: var(--surface-subtle);
  font-size: var(--type-caption);
  font-weight: 500;
  color: var(--text-secondary);
  line-height: 1.4;
}

.welcome-title {
  margin: 0;
  font-size: var(--type-title-lg);
  font-weight: 600;
  letter-spacing: -0.02em;
  line-height: 1.35;
  color: var(--text-primary);
}

.welcome-subtitle {
  margin: 0;
  max-width: 64ch;
  font-size: var(--type-body);
  line-height: 1.6;
  color: var(--text-secondary);
}

.welcome-actions {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 8px;
  flex-shrink: 0;
  padding-top: 2px;
}

.welcome-cta-primary,
.welcome-cta-secondary {
  min-width: 184px;
  justify-content: center;
}

.welcome-service-note {
  font-size: var(--type-caption);
  color: var(--text-tertiary);
  text-align: right;
}
.welcome-service-note.is-online {
  color: var(--ink-emerald);
}

.welcome-steps {
  list-style: none;
  margin: 0;
  padding: 16px 0 0;
  border-top: 1px solid var(--hairline);
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px 22px;
}

.welcome-step {
  display: flex;
  align-items: flex-start;
  gap: 11px;
  min-width: 0;
}

.step-index {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 7px;
  border: 1px solid var(--hairline-strong);
  background: var(--surface-subtle);
  font-size: var(--type-caption);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
  margin-top: 1px;
}

.step-body {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.step-body h3 {
  margin: 0;
  font-size: var(--type-body);
  font-weight: 580;
  color: var(--text-primary);
}

.step-body p {
  margin: 0;
  font-size: var(--type-secondary);
  line-height: 1.52;
  color: var(--text-tertiary);
}

@media (forced-colors: active) {
  .welcome-card {
    background: Canvas;
    color: CanvasText;
    border-color: ButtonBorder;
  }
  .welcome-contrast-pill,
  .step-index {
    background: Canvas;
    color: CanvasText;
    border-color: ButtonBorder;
  }
}

@media (max-width: 840px) {
  .welcome-steps {
    grid-template-columns: 1fr;
    gap: 14px;
  }
  .welcome-actions {
    width: 100%;
    flex-direction: row;
    flex-wrap: wrap;
    align-items: center;
  }
  .welcome-service-note {
    width: 100%;
    text-align: left;
  }
}

@media (max-width: 600px) {
  .welcome-card {
    padding: 18px;
    gap: 16px;
  }
  .welcome-title {
    font-size: 1.08rem;
  }
  .welcome-cta-primary,
  .welcome-cta-secondary {
    flex: 1 1 auto;
    min-width: 0;
  }
}
</style>
