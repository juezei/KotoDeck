// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import CoverImage from '@/components/CoverImage.vue'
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

test('CoverImage 在 16:10 卡片下自动铺满 4:3 横版封面，纯竖版封面保持 contain 留边防裁切', async () => {
  const w = mount(CoverImage, {
    props: {
      src: '/api/projects/g1/cover?v=1',
      alt: 'DLsite 4:3 Cover',
      targetRatio: 16 / 10,
    },
  })

  const img = w.get('img')
  Object.defineProperty(img.element, 'naturalWidth', { value: 560, configurable: true })
  Object.defineProperty(img.element, 'naturalHeight', { value: 420, configurable: true })
  await img.trigger('load')
  expect(img.classes()).toContain('object-cover')
  expect(img.classes()).not.toContain('object-contain')
  expect(w.findAll('img').length).toBe(1)

  // 切换为纯竖版 3:4 封面，偏差 > 1.42 时切换氛围模糊底图 + object-contain
  await w.setProps({ src: '/api/projects/g2/cover?v=1' })
  const img2 = w.get('img')
  Object.defineProperty(img2.element, 'naturalWidth', { value: 600, configurable: true })
  Object.defineProperty(img2.element, 'naturalHeight', { value: 800, configurable: true })
  await img2.trigger('load')
  expect(w.findAll('img').length).toBe(2)
  expect(w.findAll('img')[1].classes()).toContain('object-contain')
  w.unmount()
})

test('CoverImage 加载失败时回退手柄占位图标，src 刷新后自动恢复图片渲染', async () => {
  const w = mount(CoverImage, {
    props: {
      src: '/api/projects/g1/cover?v=1',
      alt: 'Transient 404 Cover',
    },
  })

  await w.get('img').trigger('error')
  expect(w.find('img').exists()).toBe(false)
  expect(w.find('[aria-label="封面加载占位"]').exists()).toBe(true)

  // 后台刮削完成更新 coverRev 后，自动重置错误状态重新加载
  await w.setProps({ src: '/api/projects/g1/cover?v=2' })
  expect(w.find('img').exists()).toBe(true)
  expect(w.find('[aria-label="封面加载占位"]').exists()).toBe(false)
  w.unmount()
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
