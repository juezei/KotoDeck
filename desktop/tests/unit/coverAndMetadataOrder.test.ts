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
  ])
  const spy = vi.spyOn(libraryOrgApi, 'translateLibraryTitles').mockResolvedValue({
    result: { updated: 0, covers_updated: 1 },
    projects: app.projects,
  })
  await app.autoResolveMissingTitles()
  await flushPromises()
  expect(spy).toHaveBeenCalledTimes(1)
  expect(spy).toHaveBeenCalledWith(expect.objectContaining({
    project_ids: ['loc_fresh'],
    use_online_db: true,
    force: false,
  }))
})
