// @vitest-environment jsdom
import { test, expect, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { mount, flushPromises } from '@vue/test-utils'
import ProjectInfoModal from '@/components/ProjectInfoModal.vue'
import { upgradeProjectVersion } from '@/api/projects'
import { useAppStore } from '@/stores/app'

vi.mock('@/api/projects', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/projects')>(), upgradeProjectVersion: vi.fn(),
}))

test('升级失败后保留目标目录和关闭补译的选择，允许重试', async () => {
  setActivePinia(createPinia())
  vi.spyOn(useAppStore(), 'refreshStatus').mockResolvedValue()
  vi.mocked(upgradeProjectVersion).mockRejectedValueOnce(new Error('目录暂不可用'))
  const modal = mount(ProjectInfoModal, {
    props: { project: { id: 'demo', name: 'Demo', engine: 'renpy' } },
    global: { stubs: { ProjectMetadataLookup: true, ProjectVersionsSection: true } },
  })
  const dir = modal.get('input[placeholder*="新版游戏"]')
  await dir.setValue(' D:/Demo2 ')
  const label = modal.findAll('label').find(el => el.text().includes('增量翻译'))!
  await label.get('input').setValue(false)
  const submit = modal.findAll('button').find(b => b.text().includes('开始版本升级'))!
  await submit.trigger('click')
  await flushPromises()
  expect(modal.emitted('close')).toBeUndefined()
  await submit.trigger('click')
  await flushPromises()
  expect(upgradeProjectVersion).toHaveBeenCalledTimes(2)
  expect(upgradeProjectVersion).toHaveBeenLastCalledWith('demo', {
    new_game_dir: 'D:/Demo2', auto_translate: false, auto_mount: true, migrate_saves: true,
  })
  expect(useAppStore().refreshStatus).toHaveBeenCalledTimes(1)
  modal.unmount()
})
