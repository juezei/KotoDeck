// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import SavesView from '@/views/SavesView.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import { previewSaveRestore, restoreSaveBackup } from '@/api/system'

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
