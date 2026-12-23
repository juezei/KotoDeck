// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import DetailHeroBanner from '@/views/detail/DetailHeroBanner.vue'
import PipelineStepsGrid from '@/views/workbench/PipelineStepsGrid.vue'
import type { ProjectSummary } from '@/api/client'
import * as projectsApi from '@/api/projects'

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
})

const baseGenericProj: ProjectSummary = {
  id: 'nothing_mz',
  name: 'Nothing',
  engine: 'generic',
  game_dir: 'D:\\Games\\Nothing',
  play_status: 'unplayed',
  hook_installed: false,
}

test('DetailHeroBanner 支持手动切换引擎与点击「重识」逃生口（问题 62）', async () => {
  const updSpy = vi.spyOn(projectsApi, 'updateProjectMeta').mockResolvedValue({
    result: { ok: true },
    project: { ...baseGenericProj, engine: 'rpgmaker' },
  })
  const redetectSpy = vi.spyOn(projectsApi, 'redetectProjectEngine').mockResolvedValue({
    result: {
      previous_engine: 'generic',
      detected_engine: 'rpgmaker',
      display_name: 'RPG Maker MV/MZ',
      changed: true,
      game_dir: 'D:\\Games\\Nothing',
    },
    project: { ...baseGenericProj, engine: 'rpgmaker' },
  })

  const w = mount(DetailHeroBanner, {
    props: { project: baseGenericProj, favorite: false },
  })

  const sel = w.get('select[aria-label="游戏引擎"]')
  await sel.setValue('rpgmaker')
  await flushPromises()
  expect(updSpy).toHaveBeenCalledWith('nothing_mz', { engine: 'rpgmaker' })

  const redetectBtn = w.findAll('button').find((b) => b.text().includes('重识'))
  expect(redetectBtn).toBeTruthy()
  await redetectBtn!.trigger('click')
  await flushPromises()
  expect(redetectSpy).toHaveBeenCalledWith('nothing_mz')
  w.unmount()
})

test('PipelineStepsGrid STEP 1 发出 change-engine 与 redetect-engine 事件（问题 62）', async () => {
  const w = mount(PipelineStepsGrid, {
    props: {
      project: baseGenericProj,
      totalLines: 0,
      translatedLines: 0,
      progressPct: 0,
      busyStep: null,
      running: false,
    },
  })

  const sel = w.get('select[aria-label="步骤一引擎选择"]')
  await sel.setValue('rpgmaker')
  expect(w.emitted('change-engine')?.[0]).toEqual(['rpgmaker'])

  const btn = w.findAll('button').find((b) => b.text().includes('重新识别'))
  expect(btn).toBeTruthy()
  await btn!.trigger('click')
  expect(w.emitted('redetect-engine')).toHaveLength(1)
  w.unmount()
})
