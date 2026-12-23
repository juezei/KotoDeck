import type { ProjectSummary } from '@/api/client'

const COMPACT_STRIP_RE = /[\s\-_.:：/\\()（）[\]【】'"~·•!！?？,，]+/g
const TOKEN_SPLIT_RE = /[\s\-_.:：/\\()（）[\]【】'"~·•!！?？,，]+/

function normalizeText(raw: string): string {
  return String(raw || '').normalize('NFKC').toLowerCase()
}

function compactText(raw: string): string {
  return normalizeText(raw).replace(COMPACT_STRIP_RE, '')
}

/**
 * 游戏库搜索容错匹配：
 * 1. 支持 NFKC（全角转半角）与大小写无关；
 * 2. 支持忽略空格与标点差异（例如 "ScarletLaw" <-> "Scarlet Law"、"ptbr" <-> "PT-BR"）；
 * 3. 支持多词空格/连字符拆分 AND 匹配（例如 "sky ptbr"、"butterfly renpy"）。
 */
export function matchesProjectSearch(p: ProjectSummary, rawQuery: string): boolean {
  const qNorm = normalizeText(rawQuery).trim()
  if (!qNorm) return true

  const aliasStr = Array.isArray(p.aliases) ? p.aliases.join(' ') : ''
  const rawHay = `${p.title_zh || ''} ${p.search_title_zh || ''} ${p.name || ''} ${p.original_title || ''} ${aliasStr} ${p.rj_code || ''} ${p.engine || ''} ${p.developer || ''} ${p.id || ''} ${p.game_dir || ''} ${p.note || ''}`
  const hayNorm = normalizeText(rawHay)
  if (hayNorm.includes(qNorm)) return true

  const qCompact = compactText(qNorm)
  const hayCompact = compactText(rawHay)
  if (qCompact && hayCompact.includes(qCompact)) return true

  const tokens = qNorm.split(TOKEN_SPLIT_RE).filter(Boolean)
  if (tokens.length > 1) {
    return tokens.every((tok) => hayNorm.includes(tok) || hayCompact.includes(tok))
  }
  return false
}
