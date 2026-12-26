// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import type { ProjectSummary } from '@/api/client'
import TranslationPacksManager from '@/views/workbench/TranslationPacksManager.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const mocks = vi.hoisted(() => ({
  fetchTranslationPacks: vi.fn(),
  addTranslationPack: vi.fn(),
  activateTranslationPack: vi.fn(),
  deactivateTranslationPack: vi.fn(),
  deleteTranslationPack: vi.fn(),
  tauriOpen: vi.fn(),
  browsePath: vi.fn(),
}))

vi.mock('@tauri-apps/plugin-dialog', () => ({ open: mocks.tauriOpen }))
vi.mock('@/api/translationPacks', async (original) => ({
  ...(await original<typeof import('@/api/translationPacks')>()),
  fetchTranslationPacks: mocks.fetchTranslationPacks,
  addTranslationPack: mocks.addTranslationPack,
  activateTranslationPack: mocks.activateTranslationPack,
  deactivateTranslationPack: mocks.deactivateTranslationPack,
  deleteTranslationPack: mocks.deleteTranslationPack,
}))
vi.mock('@/api/projects', async (original) => ({
  ...(await original<typeof import('@/api/projects')>()),
  browsePath: mocks.browsePath,
}))

const sampleProject: ProjectSummary = {
  id: 'p_a3',
  name: 'PackVN',
  engine: 'renpy',
  game_dir: 'D:/Games/PackVN',
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

test('展示多套译文包元数据（作者/来源/适配版本/摘要/启用状态），支持切换、停用与删除', async () => {
  const app = useAppStore()
  const toast = useToastStore()
  app.upsertProject(sampleProject)

  const packA = {
    id: 'pack_a',
    name: '汉化组A精修',
    author: '汉化组A',
    source: '社区精修',
    target_version: 'v1.0',
    file_digest: 'abcdef1234567890',
    file_name: 'a.json',
    kind: 'dict_json',
    entries_count: 120,
    created_at: 1734300000,
    updated_at: 1734300000,
    active: true,
  }
  const packB = {
    id: 'pack_b',
    name: '汉化组B润色',
    author: '汉化组B',
    source: '贴吧分享',
    target_version: 'v1.2',
    file_digest: '9876543210fedcba',
    file_name: 'b.json',
    kind: 'dict_json',
    entries_count: 145,
    created_at: 1734300100,
    updated_at: 1734300100,
    active: false,
  }

  mocks.fetchTranslationPacks
    .mockResolvedValueOnce({ active_pack_id: 'pack_a', has_baseline: true, packs: [packA, packB] })
    .mockResolvedValueOnce({
      active_pack_id: 'pack_b',
      packs: [{ ...packA, active: false }, { ...packB, active: true }],
    })
    .mockResolvedValueOnce({
      active_pack_id: '',
      packs: [{ ...packA, active: false }, { ...packB, active: false }],
    })
    .mockResolvedValueOnce({
      active_pack_id: '',
      packs: [{ ...packB, active: false }],
    })

  mocks.activateTranslationPack.mockResolvedValue({
    result: {
      ok: true,
      pack_id: 'pack_b',
      pack_name: '汉化组B润色',
      previous_pack_id: 'pack_a',
      applied_entries: 140,
      preserved_manual: 5,
      cache_size: 145,
      mount_sync: { action: 'remounted', synced: true, entries: 145 },
    },
    project: { ...sampleProject, active_pack_id: 'pack_b', active_pack_name: '汉化组B润色' },
  })
  mocks.deactivateTranslationPack.mockResolvedValue({
    result: {
      ok: true,
      previous_pack_id: 'pack_b',
      preserved_manual: 5,
      cache_size: 5,
      baseline_restored: true,
      mount_sync: { action: 'unmounted', synced: true, removed: ['00_nexttrans_loader.rpy'] },
    },
    project: { ...sampleProject, active_pack_id: '', active_pack_name: '', hook_installed: false },
  })
  mocks.deleteTranslationPack.mockResolvedValue({
    result: {
      ok: true,
      deleted: 'pack_a',
      was_active: false,
      mount_sync: { action: 'failed', synced: false, error: '目录只读' },
    },
    project: sampleProject,
  })

  const wrapper = mount(TranslationPacksManager, { props: { project: sampleProject } })
  await flushPromises()

  for (const txt of ['汉化组A精修', '作者：汉化组A', '来源：社区精修', '适配 v1.0', '摘要 abcdef12', '已启用', '汉化组B润色']) {
    expect(wrapper.text()).toContain(txt)
  }

  // 切换到包 B -> 提示已自动同步刷新游戏挂载词典
  await wrapper.findAll('button').find((b) => b.text().includes('切换启用'))!.trigger('click')
  await flushPromises()
  expect(mocks.activateTranslationPack).toHaveBeenCalledWith('p_a3', 'pack_b')
  expect(toast.items.some((it) => it.message.includes('已自动同步刷新游戏挂载词典'))).toBe(true)

  // 停用当前包 -> 提示已自动卸载游戏挂载补丁
  await wrapper.findAll('button').find((b) => b.text().includes('停用'))!.trigger('click')
  expect(toast.confirmState?.title).toBe('停用当前译文包')
  toast.resolveConfirm(true)
  await flushPromises()
  expect(mocks.deactivateTranslationPack).toHaveBeenCalledWith('p_a3', 'pack_b')
  expect(toast.items.some((it) => it.message.includes('已自动卸载游戏挂载补丁'))).toBe(true)

  // 删除包 A -> 挂载同步失败时额外弹出中文错误提示
  await wrapper.findAll('button[title="删除译文包"]')[0].trigger('click')
  await flushPromises()
  expect(toast.confirmState?.title).toBe('删除译文包')
  toast.resolveConfirm(true)
  await flushPromises()
  expect(mocks.deleteTranslationPack).toHaveBeenCalledWith('p_a3', 'pack_a')
  expect(toast.items.some((it) => it.type === 'error' && it.message.includes('目录只读'))).toBe(true)
  wrapper.unmount()
})

test('停用确认说明会恢复其他非人工词条并传递当前活动包，取消时不改变项目', async () => {
  const app = useAppStore()
  const toast = useToastStore()
  app.upsertProject(sampleProject)
  const active = {
    id: 'pack_active',
    name: 'Butterfly 精修包',
    author: '样本作者',
    source: '真实样本回归',
    target_version: '2.20',
    file_digest: 'sample123',
    file_name: 'butterfly.ntpack',
    kind: 'ntpack',
    entries_count: 17,
    active: true,
    created_at: 1,
    updated_at: 1,
  }
  mocks.fetchTranslationPacks.mockResolvedValue({
    active_pack_id: active.id,
    has_baseline: true,
    packs: [active],
  })
  mocks.deactivateTranslationPack.mockResolvedValue({
    result: {
      ok: true,
      previous_pack_id: active.id,
      baseline_restored: true,
      preserved_manual: 1,
      cache_size: 18,
      mount_sync: { action: 'skipped', synced: false, reason: 'game_dir_missing' },
    },
    project: { ...sampleProject, active_pack_id: '' },
  })

  const wrapper = mount(TranslationPacksManager, { props: { project: sampleProject } })
  await flushPromises()
  const deactivate = () => wrapper.findAll('button').find((button) => button.text().includes('停用'))!
  await deactivate().trigger('click')
  expect(toast.confirmState?.title).toBe('停用当前译文包')
  expect(toast.confirmState?.message).toContain('恢复首次启用译文包前的完整词库')
  expect(toast.confirmState?.message).toContain('锁定的人工译文和 OCR 词条会保留')
  toast.resolveConfirm(false)
  await flushPromises()
  expect(mocks.deactivateTranslationPack).not.toHaveBeenCalled()
  expect(app.projects.find((project) => project.id === sampleProject.id)?.active_pack_id).toBeUndefined()

  await deactivate().trigger('click')
  toast.resolveConfirm(true)
  await flushPromises()
  expect(mocks.deactivateTranslationPack).toHaveBeenCalledWith(sampleProject.id, active.id)
  expect(toast.items.some((item) => item.message.includes('已恢复激活前词库'))).toBe(true)
  expect(toast.items.some((item) => item.message.includes('挂载未刷新（游戏目录不可用）'))).toBe(true)
  expect(app.projects.find((project) => project.id === sampleProject.id)?.active_pack_id).toBe('')
  wrapper.unmount()
})
