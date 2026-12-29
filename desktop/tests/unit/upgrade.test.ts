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
    new_game_dir: 'D:/Demo2', auto_extract: true, auto_translate: false, auto_mount: true, migrate_saves: true,
  })
  expect(useAppStore().refreshStatus).toHaveBeenCalledTimes(1)
  modal.unmount()
})


test('已核验官中安装的升级默认关闭提取和补译，允许手动勾选', async () => {
  setActivePinia(createPinia())
  vi.spyOn(useAppStore(), 'refreshStatus').mockResolvedValue()
  vi.mocked(upgradeProjectVersion).mockClear().mockResolvedValue({ task_id: 'task' })
  const modal = mount(ProjectInfoModal, {
    props: { project: { id: 'demo', name: 'Demo', game_dir: 'D:/Demo', engine: 'renpy', installations: [{
      id: 'official', game_dir: 'D:/Demo2', chinese_localization: {
        has_chinese: true, source: 'official', verified: true, reason: '发行说明', evidence: ['发行说明'],
      },
    }] } },
    global: { stubs: { ProjectMetadataLookup: true, ProjectVersionsSection: true } },
  })
  await modal.get('input[placeholder*="新版游戏"]').setValue('D:/Demo2')
  const checkbox = (text: string) => modal.findAll('label').find(label => label.text().includes(text))!.get('input')
  const extract = checkbox('自动提取新版原文')
  const translate = checkbox('增量翻译')
  expect((extract.element as HTMLInputElement).checked).toBe(false)
  expect((translate.element as HTMLInputElement).checked).toBe(false)
  await extract.setValue(true)
  await translate.setValue(true)
  await modal.findAll('button').find(button => button.text().includes('开始版本升级'))!.trigger('click')
  expect(upgradeProjectVersion).toHaveBeenLastCalledWith('demo', {
    new_game_dir: 'D:/Demo2', auto_extract: true, auto_translate: true, auto_mount: false, migrate_saves: true,
  })
  modal.unmount()
})
