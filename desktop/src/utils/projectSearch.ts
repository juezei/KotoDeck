import type { ProjectSummary } from '@/api/client'
import { foldZhVariants, toPinyinInitials } from '@/utils/zhSearchNormalize'

const COMPACT_STRIP_RE = /[\s\-_.:：/\\()（）[\]【】'"~·•!！?？,，]+/g
const TOKEN_SPLIT_RE = /[\s\-_.:：/\\()（）[\]【】'"~·•!！?？,，]+/
const ASCII_ALNUM_RE = /^[a-z0-9]{2,}$/

function normalizeText(raw: string): string {
  return foldZhVariants(raw).toLowerCase()
}

function compactText(raw: string): string {
  return normalizeText(raw).replace(COMPACT_STRIP_RE, '')
}

/**
 * 游戏库搜索容错匹配：
 * 1. 支持 NFKC（全角转半角）、繁体/日文汉字折算简体（如「時姦」↔「时奸」、「清掃員伝説」↔「清扫员传说」）与大小写无关；
 * 2. 支持隐藏中文检索名（search_title_zh）与拼音首字母匹配（如「xrkxq」↔「夏日狂想曲」）；
 * 3. 支持忽略空格与标点差异（例如 "ScarletLaw" <-> "Scarlet Law"、"ptbr" <-> "PT-BR"）；
 * 4. 支持多词空格/连字符拆分 AND 匹配（例如 "sky ptbr"、"xrkxq rpgmaker"）。
 */
export function matchesProjectSearch(p: ProjectSummary, rawQuery: string): boolean {
  const qNorm = normalizeText(rawQuery).trim()
  if (!qNorm) return true

  const aliasStr = Array.isArray(p.aliases) ? p.aliases.join(' ') : ''
  const rawHay = `${p.title_zh || ''} ${p.search_title_zh || ''} ${p.name || ''} ${p.original_title || ''} ${aliasStr} ${p.rj_code || ''} ${p.steam_app_id || ''} ${p.engine || ''} ${p.developer || ''} ${p.id || ''} ${p.game_dir || ''} ${p.note || ''}`
  const hayNorm = normalizeText(rawHay)
  if (hayNorm.includes(qNorm)) return true

  const qCompact = compactText(qNorm)
  const hayCompact = compactText(rawHay)
  if (qCompact && hayCompact.includes(qCompact)) return true

  const titleFields = [
    p.title_zh || '',
    p.search_title_zh || '',
    p.name || '',
    p.original_title || '',
    aliasStr,
  ].filter(Boolean)
  let cachedPinyin: string[] | null = null
  const getPinyinList = () => {
    if (cachedPinyin === null) {
      cachedPinyin = titleFields.map((t) => toPinyinInitials(t)).filter(Boolean)
    }
    return cachedPinyin
  }
  const matchPinyin = (tok: string) =>
    ASCII_ALNUM_RE.test(tok) && getPinyinList().some((py) => py.includes(tok))

  if (qCompact && matchPinyin(qCompact)) return true

  const tokens = qNorm.split(TOKEN_SPLIT_RE).filter(Boolean)
  if (tokens.length > 1) {
    return tokens.every(
      (tok) => hayNorm.includes(tok) || hayCompact.includes(tok) || matchPinyin(tok)
    )
  }
  return false
}
