export type PlayStatusKey = 'unplayed' | 'playing' | 'completed' | 'dropped'

export interface PlayStatusMeta {
  key: PlayStatusKey
  label: string
  badgeClass: string
}

export const PLAY_STATUS_LIST: PlayStatusMeta[] = [
  {
    key: 'unplayed',
    label: '未玩',
    badgeClass: 'bg-zinc-900/65 text-zinc-200',
  },
  {
    key: 'playing',
    label: '在玩',
    badgeClass: 'bg-indigo-600/85 text-white',
  },
  {
    key: 'completed',
    label: '通关',
    badgeClass: 'bg-emerald-600/85 text-white',
  },
  {
    key: 'dropped',
    label: '弃坑',
    badgeClass: 'bg-rose-600/80 text-white',
  },
]

const STATUS_MAP = Object.fromEntries(
  PLAY_STATUS_LIST.map((item) => [item.key, item])
) as Record<PlayStatusKey, PlayStatusMeta>

export function normalizePlayStatus(val?: string): PlayStatusKey {
  if (val === 'playing' || val === 'completed' || val === 'dropped') return val
  return 'unplayed'
}

export function getPlayStatusMeta(val?: string): PlayStatusMeta {
  return STATUS_MAP[normalizePlayStatus(val)]
}
