// @vitest-environment jsdom
import { beforeEach, expect, test } from 'vitest'
import {
  UI_LANGUAGE_STORAGE_KEY,
  activeLocale,
  detectSystemLocale,
  normalizeUiLanguagePref,
  registerLocaleMessages,
  setUiLanguagePref,
  t,
  uiLanguagePref,
} from '@/i18n'

beforeEach(() => {
  localStorage.clear()
  setUiLanguagePref('auto')
})

test('i18n 预留底座：默认 auto 安全回落 zh-CN，避免英文系统出现中英混杂界面', () => {
  expect(normalizeUiLanguagePref(undefined)).toBe('auto')
  expect(normalizeUiLanguagePref('fr-FR')).toBe('auto')
  expect(normalizeUiLanguagePref('en')).toBe('en')
  expect(detectSystemLocale('zh-CN')).toBe('zh-CN')
  expect(detectSystemLocale('en-US')).toBe('en')

  setUiLanguagePref('auto')
  expect(uiLanguagePref.value).toBe('auto')
  expect(activeLocale.value).toBe('zh-CN')
  expect(document.documentElement.lang).toBe('zh-CN')
  expect(t('nav.library')).toBe('游戏库')
  expect(t('library.totalCount', { count: 42 })).toBe('共 42 款作品')
})

test('i18n 预留底座：显式切换 en 时按英文词典与参数插值解析，缺失键优雅回退', () => {
  setUiLanguagePref('en')
  expect(localStorage.getItem(UI_LANGUAGE_STORAGE_KEY)).toBe('en')
  expect(activeLocale.value).toBe('en')
  expect(document.documentElement.lang).toBe('en')
  expect(t('nav.library')).toBe('Library')
  expect(t('library.totalCount', { count: 12 })).toBe('12 games')

  // 未注册键回退到 fallback 文本并支持插值
  expect(t('custom.missing', '默认提示 {n}', { n: 3 })).toBe('默认提示 3')

  // 支持运行时增量注册词条
  registerLocaleMessages('en', { 'custom.greeting': 'Hello {name}' })
  expect(t('custom.greeting', '你好 {name}', { name: 'KotoDeck' })).toBe('Hello KotoDeck')
})
