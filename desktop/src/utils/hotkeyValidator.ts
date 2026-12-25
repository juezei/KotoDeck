/** 校验全局截屏 OCR 热键格式与内置快捷键冲突（避免覆盖 Ctrl+K 命令面板等系统热键）。 */
const MODIFIERS = new Set(['ctrl', 'control', 'alt', 'shift', 'super', 'meta', 'cmd', 'command', 'win'])

const RESERVED_COMBOS: Record<string, string> = {
  'ctrl+k': '全局命令面板 (Ctrl+K)',
  'ctrl+shift+h': '封面隐私模糊开关 (Ctrl+Shift+H)',
  'ctrl+c': '系统复制 (Ctrl+C)',
  'ctrl+v': '系统粘贴 (Ctrl+V)',
  'ctrl+x': '系统剪切 (Ctrl+X)',
  'ctrl+a': '系统全选 (Ctrl+A)',
  'ctrl+z': '系统撤销 (Ctrl+Z)',
  'alt+f4': '关闭窗口 (Alt+F4)',
}

export function normalizeHotkey(raw: string): string {
  const parts = String(raw || '')
    .split('+')
    .map((x) => x.trim().toLowerCase())
    .filter(Boolean)
    .map((p) => (p === 'control' ? 'ctrl' : p === 'command' || p === 'cmd' ? 'meta' : p))
  if (parts.length === 0) return ''
  const mods: string[] = []
  const keys: string[] = []
  for (const p of parts) {
    if (MODIFIERS.has(p)) {
      if (!mods.includes(p)) mods.push(p)
    } else {
      keys.push(p)
    }
  }
  const modOrder = ['ctrl', 'alt', 'shift', 'meta', 'super', 'win']
  mods.sort((a, b) => modOrder.indexOf(a) - modOrder.indexOf(b))
  return [...mods, ...keys].join('+')
}

export function validateGlobalOcrHotkey(raw: string): string | null {
  const trimmed = String(raw || '').trim()
  if (!trimmed) return null // 允许留空禁用全局热键
  const parts = trimmed.split('+').map((x) => x.trim()).filter(Boolean)
  const norm = normalizeHotkey(trimmed)
  if (RESERVED_COMBOS[norm]) {
    return `快捷键「${trimmed}」与内置功能「${RESERVED_COMBOS[norm]}」冲突，请换用其他组合（如 Alt+Q、Alt+Shift+Q）`
  }
  const mods = parts.filter((p) => MODIFIERS.has(p.toLowerCase()))
  const keys = parts.filter((p) => !MODIFIERS.has(p.toLowerCase()))
  if (keys.length !== 1) {
    return '全局热键必须包含且仅包含 1 个主键（例如 Alt+Q 或 Ctrl+Shift+O）'
  }
  const mainKey = keys[0].toLowerCase()
  const isFunctionKey = /^f([1-9]|1[0-2])$/.test(mainKey)
  if (mods.length === 0 && !isFunctionKey) {
    return '全局热键必须搭配修饰键（Alt / Ctrl / Shift）或使用 F1–F12，避免干扰日常打字'
  }
  if (mainKey === 'escape' || mainKey === 'esc') {
    return '不能将 Esc 设为全局截屏热键（会与取消框选和关闭弹窗冲突）'
  }
  return null
}
