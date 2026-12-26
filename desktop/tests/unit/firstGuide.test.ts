import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { createPinia } from 'pinia'
import type { ProjectSummary } from '@/api/client'
import { guideExtractionKey, useFirstGuide } from '@/stores/firstGuide'

const project: ProjectSummary = {
  id: 'witch', name: 'Witch House', engine: 'rpgmaker_rgss', game_dir: 'D:/WitchHouse',
  active_installation_id: 'inst_1', last_extract_at: 100, fingerprint: 'first',
}
const extraction = guideExtractionKey(project)
const exported = { label: '译文包', path: 'D:/译文/Witch House.ntpack' }

function start(empty = false) {
  const guide = useFirstGuide(createPinia())
  guide.initialize(empty)
  return guide
}

beforeEach(() => localStorage.clear())
afterEach(() => vi.restoreAllMocks())

test('首次空库自动展示，已有游戏保持关闭，初始化只采纳首次库状态', () => {
  const existing = start()
  existing.initialize(true)
  expect(existing.active).toBe(false)
  expect(start(true).active).toBe(true)
  expect(start().active).toBe(true)
})

test('兼容旧版关闭偏好，手动重开、关闭后重新加载仍生效', () => {
  localStorage.setItem('kotodeck_first_guide_v1', 'closed')
  const guide = start(true)
  expect(guide.active).toBe(false)
  guide.setActive(true)
  const reopened = start()
  expect(reopened.active).toBe(true)
  reopened.setActive(false)
  expect(start(true).active).toBe(false)
})

test('逐项写入后立即重建 Pinia，恢复查看、导出标签和路径、曾挂载，关闭后可继续', () => {
  const renpy = guideExtractionKey({ ...project, id: 'butterfly', engine: 'renpy' })
  start(true).viewed.add(extraction)
  const viewed = start()
  expect(viewed.viewed.has(extraction)).toBe(true)
  expect(viewed.exportsByExtraction.has(extraction)).toBe(false)
  viewed.exportsByExtraction.set(extraction, exported)
  const saved = start()
  expect(saved.exportsByExtraction.get(extraction)).toEqual(exported)
  saved.mountedByExtraction.add(renpy)
  saved.setActive(false)
  const restored = start()
  restored.setActive(true)
  expect(restored.viewed.has(extraction)).toBe(true)
  expect(restored.exportsByExtraction.get(extraction)).toEqual(exported)
  expect(restored.mountedByExtraction.has(renpy)).toBe(true)
  expect(restored.mountedByExtraction.has(extraction)).toBe(false)
  expect(restored.exportsByExtraction.has(renpy)).toBe(false)
})

test('项目、安装、引擎、提取时间或指纹变化时隔离旧进度，旧项目按目录区分安装', () => {
  const guide = start(true)
  guide.viewed.add(extraction)
  guide.exportsByExtraction.set(extraction, exported)
  const restored = start()
  for (const change of [
    { id: 'other' }, { active_installation_id: 'inst_2' }, { engine: 'godot' },
    { last_extract_at: 101 }, { fingerprint: 'second' },
  ]) {
    const key = guideExtractionKey({ ...project, ...change })
    expect(restored.viewed.has(key)).toBe(false)
    expect(restored.exportsByExtraction.has(key)).toBe(false)
  }
  const legacy = { ...project, active_installation_id: undefined }
  expect(guideExtractionKey(legacy)).not.toBe(guideExtractionKey({ ...legacy, game_dir: 'D:/Other' }))
})

test('损坏的进度不会覆盖关闭偏好，后续操作可重新保存', () => {
  localStorage.setItem('kotodeck_first_guide_v1', 'closed')
  localStorage.setItem('kotodeck_first_guide_progress_v1', '{')
  const guide = start(true)
  expect(guide.active).toBe(false)
  expect(guide.viewed.size).toBe(0)
  guide.setActive(true)
  guide.viewed.add(extraction)
  expect(start().viewed.has(extraction)).toBe(true)
})

test('无效导出路径不能冒充成功，保留有效的查看记录', () => {
  localStorage.setItem('kotodeck_first_guide_progress_v1', JSON.stringify({
    viewed: [extraction, null], mounted: {}, exports: [[extraction, { label: '译文包', path: ' ' }], null],
  }))
  const guide = start()
  expect([...guide.viewed]).toEqual([extraction])
  expect(guide.mountedByExtraction.size).toBe(0)
  expect(guide.exportsByExtraction.size).toBe(0)
})

test('本地存储拒绝访问时仍可在本次会话使用向导', () => {
  vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('拒绝访问') })
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('空间不足') })
  const guide = start(true)
  expect(guide.active).toBe(true)
  guide.exportsByExtraction.set(extraction, exported)
  expect(guide.exportsByExtraction.get(extraction)).toEqual(exported)
  guide.setActive(false)
  expect(guide.active).toBe(false)
})
