import { ref } from 'vue'
import { registerTitleDisplayModeGetter, type TitleDisplayMode } from '@/api/client'

export type { TitleDisplayMode }

export const TITLE_DISPLAY_STORAGE_KEY = 'kotodeck_title_display_mode_v1'

export const TITLE_DISPLAY_OPTIONS: Array<{
  key: TitleDisplayMode
  label: string
  desc: string
}> = [
  {
    key: 'zh_primary',
    label: '突出中文译名 + 原名副标题（推荐）',
    desc: '主标题醒目展示中文译名，下方小字保留日文/英文原名',
  },
  {
    key: 'zh_only',
    label: '仅显示中文译名',
    desc: '游戏库卡片仅展示中文译名（点进详情页仍完整展示全部名称）',
  },
  {
    key: 'orig_primary',
    label: '突出日/英原名 + 中文副标题',
    desc: '主标题展示日文/英文原名，下方小字附带中文译名',
  },
  {
    key: 'orig_only',
    label: '仅显示日/英原名',
    desc: '游戏库卡片仅展示日文/英文原名（点进详情页仍完整展示全部名称）',
  },
]

const VALID_MODES = new Set<TitleDisplayMode>(['zh_primary', 'zh_only', 'orig_primary', 'orig_only'])

export function normalizeTitleDisplayMode(raw?: string | null): TitleDisplayMode {
  const s = (raw || '').trim() as TitleDisplayMode
  return VALID_MODES.has(s) ? s : 'zh_primary'
}

function loadInitialMode(): TitleDisplayMode {
  try {
    if (typeof localStorage === 'undefined') return 'zh_primary'
    return normalizeTitleDisplayMode(localStorage.getItem(TITLE_DISPLAY_STORAGE_KEY))
  } catch {
    return 'zh_primary'
  }
}

export const currentTitleDisplayMode = ref<TitleDisplayMode>(loadInitialMode())
registerTitleDisplayModeGetter(() => currentTitleDisplayMode.value)

export function setTitleDisplayMode(mode?: string | null): TitleDisplayMode {
  const next = normalizeTitleDisplayMode(mode)
  currentTitleDisplayMode.value = next
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(TITLE_DISPLAY_STORAGE_KEY, next)
    }
  } catch {
    // ignore storage quota
  }
  return next
}
