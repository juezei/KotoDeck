import { computed, ref } from 'vue'
import { enMessages } from './messages/en'
import { zhCNMessages, type MessageKey } from './messages/zhCN'

export type UiLanguagePref = 'auto' | 'zh-CN' | 'en'
export type ResolvedLocale = 'zh-CN' | 'en'
export type { MessageKey }

export const UI_LANGUAGE_STORAGE_KEY = 'kotodeck_ui_language'

/**
 * 当前已完成全量覆盖的界面语言列表。
 * 在英文词条尚未全量覆盖前，`auto` 模式保持回落至 `zh-CN`，避免非中文系统用户看到中英混杂的半成品界面。
 * 未来完成英文全量适配后，只需把 `'en'` 加入此集合即可让 `auto` 自动跟随英文系统切换。
 */
const AUTO_ENABLED_LOCALES: ReadonlySet<ResolvedLocale> = new Set(['zh-CN'])

const DICTIONARIES: Record<ResolvedLocale, Record<string, string>> = {
  'zh-CN': { ...zhCNMessages },
  en: { ...enMessages },
}

export function normalizeUiLanguagePref(raw?: string | null): UiLanguagePref {
  const s = String(raw || '').trim()
  if (s === 'zh-CN' || s === 'en' || s === 'auto') return s
  return 'auto'
}

export function detectSystemLocale(navigatorLang?: string): ResolvedLocale {
  const raw = (
    navigatorLang ??
    (typeof navigator !== 'undefined' ? navigator.language || '' : '')
  ).toLowerCase()
  if (raw.startsWith('zh')) return 'zh-CN'
  if (raw.startsWith('en')) return 'en'
  return 'zh-CN'
}

function loadSavedPref(): UiLanguagePref {
  try {
    return normalizeUiLanguagePref(localStorage.getItem(UI_LANGUAGE_STORAGE_KEY))
  } catch {
    return 'auto'
  }
}

export const uiLanguagePref = ref<UiLanguagePref>(loadSavedPref())

export const activeLocale = computed<ResolvedLocale>(() => {
  if (uiLanguagePref.value === 'zh-CN') return 'zh-CN'
  if (uiLanguagePref.value === 'en') return 'en'
  const detected = detectSystemLocale()
  return AUTO_ENABLED_LOCALES.has(detected) ? detected : 'zh-CN'
})

function syncDocumentLang(loc: ResolvedLocale) {
  if (typeof document !== 'undefined' && document.documentElement) {
    document.documentElement.lang = loc
  }
}

export function setUiLanguagePref(pref: string | null | undefined) {
  const next = normalizeUiLanguagePref(pref)
  uiLanguagePref.value = next
  try {
    localStorage.setItem(UI_LANGUAGE_STORAGE_KEY, next)
  } catch {
    // ignore storage errors in private/restricted environments
  }
  syncDocumentLang(activeLocale.value)
}

export function registerLocaleMessages(locale: ResolvedLocale, entries: Record<string, string>) {
  Object.assign(DICTIONARIES[locale], entries)
}

function interpolate(template: string, params?: Record<string, string | number>): string {
  if (!params) return template
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    Object.prototype.hasOwnProperty.call(params, key) ? String(params[key]) : match
  )
}

/**
 * 轻量零依赖文案查询：优先取当前语言词典，缺失时回退中文词典或 fallback 文案。
 */
export function t(
  key: MessageKey | (string & {}),
  fallbackOrParams?: string | Record<string, string | number>,
  params?: Record<string, string | number>
): string {
  const fallback = typeof fallbackOrParams === 'string' ? fallbackOrParams : ''
  const vars = typeof fallbackOrParams === 'object' && fallbackOrParams !== null ? fallbackOrParams : params
  const loc = activeLocale.value
  const raw = DICTIONARIES[loc]?.[key] ?? DICTIONARIES['zh-CN']?.[key] ?? fallback ?? key
  return interpolate(raw, vars)
}

syncDocumentLang(activeLocale.value)
