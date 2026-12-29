// User interface preferences composable: light/dark theme with safe View Transitions,
// accent spectrum, cross-platform CJK font stack, layout density, ambient motion,
// diet mode, and bilingual i18n reactivity.
import { reactive, computed, watch, nextTick } from 'vue'
import { MESSAGES, ALLOWED_FONTS, DEFAULT_FONT, DIET_MODES } from '../i18n/messages.js'

export const UI_PREFS_KEY = 'idm_ui_prefs_v2'
export const ALLOWED_DENSITIES = new Set(['comfortable', 'compact'])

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

/**
 * @typedef {Object} UiPreferencesState
 * @property {'zh'|'en'} lang
 * @property {boolean} isLightMode
 * @property {string} themeColor
 * @property {string} fontFamily
 * @property {'comfortable'|'compact'} density
 * @property {boolean} ambientMotion
 * @property {string} dietMode
 */

/**
 * Load and sanitize persisted UI preferences from storage without throwing.
 *
 * @param {Pick<Storage, 'getItem'> | null} [storage]
 * @returns {UiPreferencesState}
 */
export function loadUiPrefs(storage = typeof localStorage !== 'undefined' ? localStorage : null) {
  const defaults = {
    lang: 'zh',
    isLightMode: false,
    themeColor: '#38bdf8',
    fontFamily: DEFAULT_FONT,
    density: 'comfortable',
    ambientMotion: true,
    dietMode: 'balanced',
  }
  if (!storage || typeof storage.getItem !== 'function') return defaults
  try {
    const raw = JSON.parse(storage.getItem(UI_PREFS_KEY) || storage.getItem('idm_ui_prefs_v1') || 'null')
    if (!raw || typeof raw !== 'object') return defaults
    return {
      lang: raw.lang === 'en' ? 'en' : 'zh',
      isLightMode: Boolean(raw.isLightMode),
      themeColor: typeof raw.themeColor === 'string' && /^#[0-9a-fA-F]{6}$/.test(raw.themeColor)
        ? raw.themeColor
        : defaults.themeColor,
      fontFamily: ALLOWED_FONTS.has(raw.fontFamily) ? raw.fontFamily : defaults.fontFamily,
      density: ALLOWED_DENSITIES.has(raw.density) ? raw.density : defaults.density,
      ambientMotion: raw.ambientMotion !== false,
      dietMode: DIET_MODES.some(m => m.id === raw.dietMode) ? raw.dietMode : defaults.dietMode,
    }
  } catch {
    return defaults
  }
}

/**
 * Ensure cross-platform macOS/Linux/Windows CJK font fallbacks remain attached.
 *
 * @param {string} fontFamily
 * @returns {string}
 */
export function buildResolvedFontStack(fontFamily) {
  const raw = String(fontFamily || DEFAULT_FONT).trim()
  const genericMatch = /,\s*(sans-serif|monospace|serif)\s*$/i.exec(raw)
  const generic = genericMatch ? genericMatch[1] : 'sans-serif'
  const base = genericMatch ? raw.slice(0, genericMatch.index).trim() : raw
  const pool = generic.toLowerCase() === 'serif' ? SERIF_CJK_FALLBACKS : SANS_CJK_FALLBACKS
  const lowerBase = base.toLowerCase()
  const missing = pool.filter(font => !lowerBase.includes(font.replace(/^['"]|['"]$/g, '').toLowerCase()))
  if (!missing.length) return raw
  return `${base}, ${missing.join(', ')}, ${generic}`
}

/**
 * Manage reactive UI preferences, document theme/density synchronization,
 * safe View Transitions crossfade, and platform keyboard shortcut labels.
 *
 * @param {Object} [options]
 * @param {Pick<Storage, 'getItem'|'setItem'> | null} [options.storage]
 * @param {Document | null} [options.doc]
 * @param {Window | null} [options.win]
 */
export function usePreferences({
  storage = typeof localStorage !== 'undefined' ? localStorage : null,
  doc = typeof document !== 'undefined' ? document : null,
  win = typeof window !== 'undefined' ? window : null,
} = {}) {
  const settings = reactive(loadUiPrefs(storage))

  watch(settings, value => {
    if (!storage || typeof storage.setItem !== 'function') return
    try {
      storage.setItem(UI_PREFS_KEY, JSON.stringify({
        lang: value.lang,
        isLightMode: value.isLightMode,
        themeColor: value.themeColor,
        fontFamily: value.fontFamily,
        density: value.density,
        ambientMotion: value.ambientMotion,
        dietMode: value.dietMode,
      }))
    } catch { /* Non-critical UI preference persistence */ }
  }, { deep: true })

  const lang = computed(() => settings.lang)
  const t = computed(() => MESSAGES[lang.value] || MESSAGES.zh)

  watch(lang, value => {
    if (doc?.documentElement) {
      doc.documentElement.lang = value === 'zh' ? 'zh-CN' : 'en'
    }
  }, { immediate: true })

  watch(() => settings.isLightMode, value => {
    if (doc?.documentElement?.classList) {
      doc.documentElement.classList.toggle('light-mode', Boolean(value))
    }
  }, { immediate: true })

  watch(() => settings.density, value => {
    if (doc?.documentElement) {
      doc.documentElement.dataset.density = ALLOWED_DENSITIES.has(value) ? value : 'comfortable'
    }
  }, { immediate: true })

  const activeDietPreset = computed(() => DIET_MODES.find(m => m.id === settings.dietMode) || DIET_MODES[0])
  const resolvedFontStack = computed(() => buildResolvedFontStack(settings.fontFamily))

  const customStyles = computed(() => ({
    '--primary-color': settings.themeColor,
    '--font-family': resolvedFontStack.value,
  }))

  const isApplePlatform = typeof navigator !== 'undefined'
    && /Mac|iPhone|iPad|iPod/i.test(navigator.userAgentData?.platform || navigator.platform || navigator.userAgent || '')
  const shortcutLabel = isApplePlatform ? '⌘ K' : 'Ctrl K'
  const shortcutTitleHint = isApplePlatform ? '⌘K' : 'Ctrl+K'

  function toggleTheme() {
    const reduced = Boolean(win?.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches)
    if (doc && typeof doc.startViewTransition === 'function' && !reduced) {
      let toggled = false
      try {
        const transition = doc.startViewTransition(async () => {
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

  function setDensity(mode) {
    if (ALLOWED_DENSITIES.has(mode)) settings.density = mode
  }

  function toggleDensity() {
    settings.density = settings.density === 'compact' ? 'comfortable' : 'compact'
  }

  return {
    settings,
    lang,
    t,
    activeDietPreset,
    resolvedFontStack,
    customStyles,
    isApplePlatform,
    shortcutLabel,
    shortcutTitleHint,
    toggleTheme,
    setDensity,
    toggleDensity,
  }
}
