// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import CoverImage from '@/components/CoverImage.vue'
import LibraryGameCard from '@/components/LibraryGameCard.vue'
import LibraryQuickDrawer from '@/components/LibraryQuickDrawer.vue'
import DetailHeroBanner from '@/views/detail/DetailHeroBanner.vue'
import { useAppStore } from '@/stores/app'
import { mergeProjectsInPlace } from '@/stores/appAutoMetadata'
import { getCoverSourceLabel } from '@/api/projectMetadata'
import type { TitleCandidate } from '@/api/client'
import * as libraryOrgApi from '@/api/libraryOrg'
import * as projectsApi from '@/api/projects'

vi.mock('@/api/overlay', () => ({
  toggleOverlayWindow: vi.fn(),
  registerGlobalOcrHotkey: vi.fn().mockResolvedValue(undefined),
  syncMinimizeToTray: vi.fn().mockResolvedValue(undefined),
}))

beforeEach(() => {
  setActivePinia(createPinia())
  localStorage.clear()
  vi.restoreAllMocks()
})

test('无图与破图使用游戏名占位，图标与真封面可随封面版本更新', async () => {
  const w = mount(CoverImage, { props: { alt: 'godot4 survivor wuxia', engine: 'godot' } })
  const placeholder = '[role="img"][aria-label="godot4 survivor wuxia"]'
  expect(w.get(placeholder).text()).toBe('godot4 survivor wuxia')
  expect(w.attributes('data-engine')).toBe('godot')
  expect(w.find('img').exists()).toBe(false)

  await w.setProps({ src: '/cover?v=1', isIcon: true })
  await w.get('img').trigger('error')
  expect(w.find('img').exists()).toBe(false)
  expect(w.get(placeholder).exists()).toBe(true)

  // 真机库内 godot4 survivor wuxia 的图标为 256×256 RGBA。
  await w.setProps({ src: '/cover?v=2' })
  const icon = w.get('img')
  Object.defineProperties(icon.element, { naturalWidth: { value: 256 }, naturalHeight: { value: 256 } })
  await icon.trigger('load')
  expect(icon.classes()).toEqual(expect.arrayContaining(['h-[65%]', 'w-auto', 'object-contain']))
  const backdrop = w.get('img[aria-hidden="true"]')
  expect(backdrop.classes()).toContain('blur-xl')
  expect(w.find(placeholder).exists()).toBe(false)
  for (const image of w.findAll('img')) {
    expect(image.classes()).toContain('kt-cover-media')
    expect(image.attributes('referrerpolicy')).toBe('no-referrer')
  }

  await w.setProps({ src: '/cover?v=3', isIcon: false })
  expect(w.get(placeholder).exists()).toBe(true)
  const cover = w.get('img')
  Object.defineProperties(cover.element, { naturalWidth: { value: 640 }, naturalHeight: { value: 400 } })
  await cover.trigger('load')
  expect(cover.classes()).toContain('object-cover')
  expect(w.findAll('img')).toHaveLength(1)
  expect(w.find(placeholder).exists()).toBe(false)
  w.unmount()
})

test('卡片、抽屉和详情透传封面设置并对真机裁字图走比例回退', async () => {
  const project = {
    id: 'cultivator', name: 'カルティベーター', engine: 'rpgmaker', game_dir: 'cultivator',
    cover: 'cover.webp', cover_contain: false,
  }
  const card = mount(LibraryGameCard, { props: {
    project, portraitMode: false, canLoadCovers: true, coverRev: 0, selected: false, batchMode: false, launching: false,
  } })
  const drawer = mount(LibraryQuickDrawer, { props: { project } })
  const hero = mount(DetailHeroBanner, { props: { project, favorite: false } })
  for (const view of [card, drawer, hero]) {
    const image = view.getComponent(CoverImage)
    expect(image.props()).toMatchObject({ engine: 'rpgmaker', complete: false })
    // 尺寸取自现有真机库的 カルティベーター cover.webp。
    const foreground = image.get('img')
    Object.defineProperties(foreground.element, { naturalWidth: { value: 816 }, naturalHeight: { value: 624 } })
    await foreground.trigger('load')
    expect(foreground.classes()).toContain('object-contain')
    await view.setProps({ project: { ...project, cover_contain: true } })
    expect(image.props('complete')).toBe(true)
    view.unmount()
  }
})

test('mergeProjectsInPlace 与后台自动补全更新字段时不打乱现有游戏库卡片顺序', async () => {
  const initial = [
    { id: 'a', name: 'Game A', engine: 'renpy', game_dir: 'D:/A' },
    { id: 'b', name: 'Game B', engine: 'unity', game_dir: 'D:/B' },
    { id: 'c', name: 'Game C', engine: 'rpgmaker', game_dir: 'D:/C' },
  ]
  // 后端按 updated_at 倒序返回：c 跳到最前
  const reordered = [
    { id: 'c', name: 'Game C', title_zh: '游戏C', engine: 'rpgmaker', game_dir: 'D:/C', cover: 'cover.jpg' },
    { id: 'a', name: 'Game A', engine: 'renpy', game_dir: 'D:/A' },
    { id: 'b', name: 'Game B', engine: 'unity', game_dir: 'D:/B' },
  ]
  const merged = mergeProjectsInPlace(initial, reordered)
  expect(merged.map((p) => p.id)).toEqual(['a', 'b', 'c'])
  expect(merged[2].title_zh).toBe('游戏C')

  // 验证 store.refreshProjects({ preserveOrder: true }) 同样保序且移除已删除项
  const app = useAppStore()
  app.setProjects(initial)
  vi.spyOn(projectsApi, 'fetchProjects').mockResolvedValue({
    projects: [reordered[0], reordered[1]],
  })
  vi.spyOn(libraryOrgApi, 'autoFillLibraryCovers').mockResolvedValue({
    result: { filled: 1 },
    projects: [reordered[0], reordered[1]],
  })
  vi.spyOn(libraryOrgApi, 'translateLibraryTitles').mockResolvedValue({
    result: { updated: 0 },
    projects: [reordered[0], reordered[1]],
  })

  await app.refreshProjects({ preserveOrder: true })
  await flushPromises()
  expect(app.projects.map((p) => p.id)).toEqual(['a', 'c'])
  expect(app.projects[1].title_zh).toBe('游戏C')
})

test('autoResolveMissingTitles 会将未冷却的 local 封面纳入权威库升级队列，跳过 dlsite/manual 及冷却中项目', async () => {
  const nowSec = Math.floor(Date.now() / 1000)
  const app = useAppStore()
  app.setProjects([
    { id: 'loc_fresh', name: 'Amaenbo', title_zh: '夏日狂想曲', engine: 'rpgmaker', game_dir: 'D:/A', has_cover: true, cover: 'cover.png', cover_is_icon: false, cover_source: 'local', auth_cover_checked_at: 0 },
    { id: 'loc_cool', name: 'Unlisted', title_zh: '未收录', engine: 'renpy', game_dir: 'D:/B', has_cover: true, cover: 'cover.png', cover_is_icon: false, cover_source: 'local', auth_cover_checked_at: nowSec },
    { id: 'dl_done', name: 'DLGame', title_zh: '已升级', engine: 'rpgmaker', game_dir: 'D:/C', has_cover: true, cover: 'cover.png', cover_is_icon: false, cover_source: 'dlsite' },
    { id: 'man_keep', name: 'ManGame', title_zh: '手动图', engine: 'renpy', game_dir: 'D:/D', has_cover: true, cover: 'cover.png', cover_is_icon: false, cover_source: 'manual' },
    { id: 'cleared', name: 'NoCover', title_zh_confirmed: true, engine: 'renpy', game_dir: 'D:/E', cover_manually_cleared: true },
    { id: 'cleared_no_title', name: 'Untranslated', engine: 'renpy', game_dir: 'D:/F', cover_manually_cleared: true },
    { id: 'missing_cover', name: 'MissingCover', title_zh_confirmed: true, engine: 'renpy', game_dir: 'D:/G' },
  ])
  const spy = vi.spyOn(libraryOrgApi, 'translateLibraryTitles').mockResolvedValue({
    result: { updated: 0, covers_updated: 1 },
    projects: app.projects,
  })
  await app.autoResolveMissingTitles()
  await flushPromises()
  expect(spy).toHaveBeenCalledTimes(2)
  expect(spy).toHaveBeenNthCalledWith(1, expect.objectContaining({
    project_ids: ['loc_fresh', 'missing_cover'],
    use_online_db: true,
    bing_cover_fallback: true,
    force: false,
  }))
  expect(spy).toHaveBeenNthCalledWith(2, expect.objectContaining({
    project_ids: ['cleared_no_title'], bing_cover_fallback: false,
  }))
})

test('封面标签区分 SteamGridDB、VNDB 发行版和手动锁定', () => {
  const evidence = { source: 'vndb', external_id: 'v12', release_id: 'r34', role: '发行版盒面',
    language: '', width: 600, height: 900, sha256: '', reason: '', method: 'manual' }
  expect(getCoverSourceLabel({ has_cover: true, cover_source: 'steamgriddb' })).toBe('SteamGridDB')
  expect(getCoverSourceLabel({ has_cover: true, cover_source: 'vndb_release' })).toBe('VNDB 发行版')
  expect(getCoverSourceLabel({ has_cover: true, cover_source: 'vndb' })).toBe('VNDB')
  expect(getCoverSourceLabel({ cover: 'cover.webp', cover_source: 'manual', cover_evidence: evidence })).toBe('手动锁定 · VNDB 发行版')
  expect(getCoverSourceLabel({ cover: 'cover.webp', cover_source: 'manual',
    cover_evidence: { ...evidence, source: 'steamgriddb', release_id: '' } })).toBe('手动锁定 · SteamGridDB')
  expect(getCoverSourceLabel({ cover: 'cover.webp', cover_source: 'manual' })).toBe('手动锁定')
})

test('普通刷新与单项目晚到响应保留新译名，安装或发行版切换接收新范围候选', async () => {
  const app = useAppStore()
  app.setBatchImporting(true)
  const base = { id: 'game', name: 'Game', engine: 'renpy', game_dir: 'D:/A', active_installation_id: 'a', release_id: 'r1' }
  const candidate: TitleCandidate = { id: 'first', text: '新译名', original_text: '', source: 'vndb', language: 'zh',
    edition: '', external_id: 'v1', release_id: 'r1', kind: 'official', relation: 'same', reason: '', confirmed: true }
  const stale = { ...base, title_zh: '旧译名', title_zh_revision: '1798599653000000000', title_candidates: [] }
  const latest = { ...base, title_zh: '新译名', title_zh_kind: 'official', title_zh_source: 'vndb',
    title_zh_locale: 'zh', title_zh_revision: '1798599653000000001', title_zh_confirmed: true, title_candidates: [candidate] }
  const other = { ...base, id: 'other' }
  app.setProjects([stale, other])
  vi.spyOn(libraryOrgApi, 'autoFillLibraryCovers').mockResolvedValue({ result: { filled: 0 }, projects: [] })
  let respond!: (value: Awaited<ReturnType<typeof projectsApi.fetchProjects>>) => void
  vi.spyOn(projectsApi, 'fetchProjects').mockReturnValueOnce(new Promise(resolve => { respond = resolve }))

  const refreshing = app.refreshProjects()
  app.upsertProject(latest)
  respond({ projects: [other, { ...stale, cover: 'new.webp' }] })
  await refreshing
  expect(app.projects).toEqual([other, { ...latest, cover: 'new.webp' }])
  expect(app.upsertProject({ ...stale, note: '新备注' })).toMatchObject({ ...latest, note: '新备注' })

  const installed = { ...stale, active_installation_id: 'b', game_dir: 'D:/B', title_candidates: [] }
  expect(app.upsertProject(installed)).toMatchObject({ ...installed, title_zh: '新译名',
    title_zh_revision: latest.title_zh_revision })
  app.upsertProject(latest)
  const scoped = { ...stale, release_id: 'r2', title_candidates: [{ ...candidate, id: 'second', release_id: 'r2' }] }
  expect(app.upsertProject(scoped)).toMatchObject({ ...scoped, title_zh: '新译名', title_zh_revision: latest.title_zh_revision })
})

test('批量撤销以新修订恢复旧译名，撤销前发出的列表请求不能写回被撤销的译名', async () => {
  const app = useAppStore()
  app.setBatchImporting(true)
  const base = { id: 'game', name: 'Game', engine: 'renpy', game_dir: 'D:/A' }
  const restored = { ...base, title_zh: '旧译名', title_zh_revision: '3' }
  const beforeUndo = { ...base, title_zh: '批量译名', title_zh_revision: '2' }
  app.setProjects([beforeUndo])
  vi.spyOn(libraryOrgApi, 'autoFillLibraryCovers').mockResolvedValue({ result: { filled: 0 }, projects: [] })
  let respond!: (value: Awaited<ReturnType<typeof projectsApi.fetchProjects>>) => void
  vi.spyOn(projectsApi, 'fetchProjects')
    .mockReturnValueOnce(new Promise(resolve => { respond = resolve }))
    .mockResolvedValueOnce({ projects: [restored] })
  const staleRefresh = app.refreshProjects()
  await app.refreshProjects()
  respond({ projects: [beforeUndo] })
  await staleRefresh
  expect(app.projects).toEqual([restored])
})
