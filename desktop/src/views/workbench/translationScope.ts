import type { TranslationScope } from '@/api/workbench'

export const scopeLabels: Record<TranslationScope, string> = {
  missing: '合并复用 · 仅补缺口',
  full: '推倒重来 · 全量重译',
  added: '仅补新增未译',
  changed: '仅重译改句',
}
