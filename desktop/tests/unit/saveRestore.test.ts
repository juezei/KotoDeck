// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import SavesView from '@/views/SavesView.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import { fetchProjectSaveDirs, previewSaveRestore, restoreSaveBackup } from '@/api/system'

vi.mock('@/api/system', async original => ({
  ...await original<typeof import('@/api/system')>(),
  fetchSaves: vi.fn(async () => ({
    vault_dir: 'D:/vault',
    backups: [{ id: 'snap-1', project_id: 'demo', note: '第一章前', created_at: '2026-12-17', file_count: 1, size: 128 }],
  })),
  fetchProjectSaveDirs: vi.fn(async () => ({ primary: 'D:/saves', candidates: ['D:/saves'] })),
  previewSaveRestore: vi.fn(),
  restoreSaveBackup: vi.fn(async () => ({ result: { safety_backup: 'safe-1' } })),
}))

vi.mock('@/api/libraryOrg', async original => ({
  ...await original<typeof import('@/api/libraryOrg')>(),
  fetchSaveTimeline: vi.fn(async () => ({ groups: [] })),
}))

beforeEach(() => {
  vi.clearAllMocks()
})

test('完整替换存档在旧后端缺少预览凭证时拦截，有凭证时透传 preview_token', async () => {
  setActivePinia(createPinia())
  const app = useAppStore()
  app.projects = [{ id: 'demo', name: 'Demo', engine: 'renpy' } as never]
  const toast = useToastStore()

  vi.mocked(previewSaveRestore)
    .mockResolvedValueOnce({
      preview: {
        mode: 'replace',
        target_dir: 'D:/saves',
        total_files: 1,
        total_bytes: 128,
        existing_files: 2,
        unsafe_skipped: 0,
        will_add: [],
        will_overwrite: ['slot1.save'],
        will_delete: ['extra.save'],
        requires_confirm: true,
      },
    })
    .mockResolvedValueOnce({
      preview: {
        preview_token: 'tok-123',
        mode: 'replace',
        target_dir: 'D:/saves',
        total_files: 1,
        total_bytes: 128,
        existing_files: 2,
        unsafe_skipped: 0,
        will_add: [],
        will_overwrite: ['slot1.save'],
        will_delete: ['extra.save'],
        requires_confirm: true,
      },
    })

  const wrapper = mount(SavesView)
  await flushPromises()

  const modeSelect = wrapper.findAll('select').find(el => el.html().includes('replace'))!
  await modeSelect.setValue('replace')
  const restoreBtn = wrapper.findAll('button').find(el => el.text().includes('还原'))!

  // 1) 旧后端未返回 preview_token：弹窗报错且不发起还原
  await restoreBtn.trigger('click')
  await flushPromises()
  expect(restoreSaveBackup).not.toHaveBeenCalled()
  expect(toast.items.some(t => t.type === 'error' && t.message.includes('预览校验'))).toBe(true)

  // 2) 新后端返回 preview_token：确认后携带 preview_token 调用还原
  await restoreBtn.trigger('click')
  await flushPromises()
  expect(toast.confirmState?.title).toContain('完整替换')
  toast.resolveConfirm(true)
  await flushPromises()
  expect(restoreSaveBackup).toHaveBeenCalledExactlyOnceWith('snap-1', 'demo', {
    mode: 'replace',
    confirm_replace: true,
    preview_token: 'tok-123',
    target_dir: 'D:/saves',
    safety_backup: true,
  })
  wrapper.unmount()
})

test('根目录禁用完整替换，合并确认显示范围并拒绝旧后端预览', async () => {
  setActivePinia(createPinia())
  const app = useAppStore()
  app.projects = [{ id: 'demo', name: 'Demo', engine: 'tyrano', game_dir: 'D:/game' } as never]
  const toast = useToastStore()
  vi.mocked(fetchProjectSaveDirs).mockResolvedValue({
    primary: 'D:/game',
    candidates: [{ path: 'D:/game', exists: true, file_count: 2, files_only: true, root_patterns: ['*.sav'] }],
  })
  vi.mocked(previewSaveRestore).mockResolvedValue({
    preview: {
      preview_token: '', mode: 'merge', target_dir: 'D:/game', total_files: 1,
      total_bytes: 128, existing_files: 2, unsafe_skipped: 0, will_add: [], will_overwrite: ['slot1.sav'],
      will_delete: [], requires_confirm: false, files_only: true, root_patterns: ['*.sav'],
    },
  })
  const wrapper = mount(SavesView)
  await flushPromises()
  expect(wrapper.text()).toContain('游戏根目录仅允许合并还原')
  const directory = wrapper.get('input[placeholder*="存档路径"]')
  const mode = wrapper.get('select[aria-label="存档还原模式"]')
  const replaceOption = wrapper.get('option[value="replace"]').element as HTMLOptionElement
  expect(replaceOption.disabled).toBe(true)
  await directory.setValue('D:/game/save')
  expect(replaceOption.disabled).toBe(false)
  await mode.setValue('replace')
  await directory.setValue('d:/GAME/')
  expect(replaceOption.disabled).toBe(true)
  expect((mode.element as HTMLSelectElement).value).toBe('merge')
  const restore = wrapper.findAll('button').find(el => el.text().includes('还原'))!
  await restore.trigger('click')
  await flushPromises()
  expect(toast.confirmState?.message).toContain('仅处理游戏根目录顶层的 *.sav')
  toast.resolveConfirm(true)
  await flushPromises()
  expect(restoreSaveBackup).toHaveBeenCalledWith('snap-1', 'demo', expect.objectContaining({
    mode: 'merge', target_dir: 'D:/game',
  }))

  vi.mocked(previewSaveRestore).mockResolvedValueOnce({
    preview: {
      preview_token: 'old-root-token', mode: 'merge', target_dir: 'D:/game', total_files: 1,
      total_bytes: 128, existing_files: 2, unsafe_skipped: 0, will_add: [], will_overwrite: [], will_delete: [],
      requires_confirm: false,
    },
  })
  await wrapper.findAll('button').find(el => el.text() === '还原')!.trigger('click')
  await flushPromises()
  expect(restoreSaveBackup).toHaveBeenCalledTimes(1)
  expect(toast.items.some(item => item.type === 'error' && item.message.includes('未确认根目录存档范围'))).toBe(true)
  wrapper.unmount()
})
