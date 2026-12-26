const ENGINE_PREFIX_RE = /^(?:renpy\d*|rpgm(?:v|z|vx|xp)?|rpgmv|rpgmz|rpgvx|rpgxp|rgss\d*|tyrano|unity(?:[-_\s]+(?:mono|il2cpp))?|godot\d*|wolf|kirikiri|krkr|nscripter|onscripter)[-_\s]+/i

export function cleanQueryTitle(raw: string): string {
  const cleaned = raw
    .replace(/[\[(（【][^\]\)）】]*(?:dl|汉化|漢化|中文|官中|机翻|精翻|无修|無修|步兵|完整版|正式版|体验版|pc|win|steam|patch|ver\.?\s*\d|v\s*\d|rj\d+|vj\d+|bj\d+)[^\]\)）】]*[\])）】]/gi, ' ')
    .replace(/(?:^|[\s_-])(?:ver\.?|v)\s*\d+(?:\.\d+)*[a-z]?(?=$|[\s_-])/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  const stripped = cleaned.replace(ENGINE_PREFIX_RE, '').trim()
  return stripped || cleaned
}
