// Shared request error formatting, browser download, safe external URL, date, and clipboard helpers.
import { safeHttpUrl } from '../dashboard-data.js'

/**
 * Resolve an external HTTP(S) URL that is safe to open in a browser tab.
 * Wraps safeHttpUrl and returns '' whenever running in Sample Preview or when
 * targeting an RFC 2606 unresolvable .invalid host so callers route cleanly to
 * local drawer inspection instead of opening a dead ERR_NAME_NOT_RESOLVED tab.
 *
 * @param {unknown} rawUrl
 * @param {{ isSample?: boolean }} [options]
 * @returns {string}
 */
export function safeExternalHttpUrl(rawUrl, { isSample = false } = {}) {
  if (isSample === true) return ''
  const safe = safeHttpUrl(rawUrl)
  if (!safe) return ''
  try {
    const hostname = new URL(safe).hostname.toLowerCase().replace(/\.$/, '')
    if (hostname === 'invalid' || hostname.endsWith('.invalid')) return ''
    return safe
  } catch {
    return ''
  }
}

/**
 * Map a local-api error object into a localized, privacy-safe user message.
 * Never leaks arbitrary backend stack traces or raw secrets.
 *
 * @param {unknown} error
 * @param {Record<string, any>} t - Active locale dictionary from MESSAGES.
 * @returns {string}
 */
export function formatRequestError(error, t) {
  const msg = String(error?.message || '')
  if (msg === 'HTTP_400') return t.errorHttp400
  if (msg === 'HTTP_409') return t.errorHttp409
  if (msg === 'HTTP_413') return t.errorHttp413
  if (msg === 'HTTP_422') return t.errorHttp422
  if (msg === 'HTTP_429') {
    if (Number.isFinite(error?.retryAfterSeconds) && error.retryAfterSeconds > 0) {
      return t.errorHttp429Retry.replace('{s}', String(error.retryAfterSeconds))
    }
    return t.errorHttp429
  }
  if (msg === 'HTTP_502') return t.errorHttp502
  if (msg === 'HTTP_503') return t.errorHttp503
  if (error?.name === 'TimeoutError' || (error?.name === 'TypeError' && /fetch|network/i.test(msg))) {
    return t.errorOffline
  }
  return t.failedOperation
}

/**
 * Trigger a browser download using a DOM-attached anchor (Firefox/Safari safe)
 * and revoke the object URL cleanly afterwards.
 *
 * @param {Blob} blob
 * @param {string} filename
 * @returns {boolean} True when the browser download anchor was invoked cleanly.
 */
export function triggerBrowserDownload(blob, filename) {
  if (typeof document === 'undefined' || typeof URL === 'undefined' || !URL.createObjectURL) return false
  let url = ''
  try {
    url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.style.display = 'none'
    document.body.appendChild(link)
    try {
      link.click()
    } finally {
      link.remove()
    }
    return true
  } catch {
    return false
  } finally {
    if (url) setTimeout(() => URL.revokeObjectURL(url), 10000)
  }
}

/**
 * Legacy textarea clipboard fallback for non-secure or restricted contexts.
 *
 * @param {string} text
 * @returns {boolean}
 */
export function legacyCopyText(text) {
  if (typeof document === 'undefined') return false
  const area = document.createElement('textarea')
  area.value = String(text ?? '')
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.top = '-9999px'
  area.style.opacity = '0'
  document.body.appendChild(area)
  try {
    area.select()
    return Boolean(document.execCommand && document.execCommand('copy'))
  } catch {
    return false
  } finally {
    area.remove()
  }
}

/**
 * Copy text to clipboard using Clipboard API with silent fallback to execCommand.
 *
 * @param {string} text
 * @returns {Promise<boolean>}
 */
export async function copyTextToClipboard(text) {
  const payload = String(text ?? '')
  if (typeof navigator !== 'undefined' && navigator?.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(payload)
      return true
    } catch {
      return legacyCopyText(payload)
    }
  }
  return legacyCopyText(payload)
}

/**
 * Return local calendar date as YYYY-MM-DD (never UTC-shifted off the user's day).
 *
 * @param {Date} [date]
 * @returns {string}
 */
export function localIsoDate(date = new Date()) {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}
