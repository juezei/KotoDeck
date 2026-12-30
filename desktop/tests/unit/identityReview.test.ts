// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, expect, test, vi } from 'vitest'
import type { ProjectSummary } from '@/api/client'
import { reviewIdentity } from '@/api/identityReview'
import { fetchReleases } from '@/api/projectMetadata'
import IdentityReviewPanel from '@/components/IdentityReviewPanel.vue'
import CoverOptions from '@/views/detail/CoverOptions.vue'

vi.mock('@/api/identityReview', () => ({ reviewIdentity: vi.fn() }))
vi.mock('@/api/projectMetadata', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/projectMetadata')>(), fetchReleases: vi.fn(),
}))

beforeEach(() => setActivePinia(createPinia()))

const project: ProjectSummary = { id: 'academy', name: '洗脳学園', engine: 'generic', game_dir: '' }

test('洗脳学園双编号分别显示来源，旧响应可核对并原样提交安装证据', async () => {
  const evidence = [{ site: 'steam', value: '3773380', kind: 'config', file: 'steam_appid.txt' }]
  const preview = { installation: 'A', old: '', proposed: '', can_repair: false, can_undo: false,
    file: '目录', reason: '', evidence }
  vi.mocked(reviewIdentity).mockResolvedValue(preview)
  const panel = mount(IdentityReviewPanel, { props: { id: project.id, installation: 'A', project: {
    ...project, id_sources: {
      steam_app_id: { ...evidence[0], method: 'hint' },
      rj_code: { site: 'dlsite', value: 'RJ318008', kind: 'directory', file: '[RJ318008] 洗脳学園', method: 'confirmed' },
    },
  } } })
  const text = panel.text().replace(/\s+/g, ' ')
  expect(text).toContain('DLsite RJ318008 · 目录标签 [RJ318008] 洗脳学園 人工确认')
  expect(text).toContain('Steam AppID 3773380 · 安装配置 steam_appid.txt 待核对')
  await panel.get('button').trigger('click')
  await flushPromises()
  await panel.findAll('button')[1].trigger('click')
  await flushPromises()
  expect(reviewIdentity).toHaveBeenLastCalledWith('academy', { ...preview, decision: 'confirm', row: evidence[0] })
  await panel.setProps({ project, installation: 'B' })
  expect(panel.text()).not.toContain('3773380')
  panel.unmount()
})

test('REFLECTION BLUE 明示跨店发行号，选择后详情保留核验状态', async () => {
  const title = 'Summer Pockets REFLECTION BLUE'
  const link = { site: 'dlsite', external_id: 'VJ013550', release_id: 'r72534', languages: ['ja'],
    title: title + ' - Download Edition', relation: 'related' as const }
  const choice = { title, release_id: 'r102263', site: 'steam', external_id: '3418570',
    languages: ['en', 'ja', 'zh-Hans'], reason: '', release_links: [link] }
  const game = { ...project, name: title, external_ids: { vndb: 'v20424' } }
  const selected = { ...game, release_links: [link], id_sources: { steam_app_id: {
    site: 'steam', kind: 'release', method: 'confirmed', value: '3418570',
    source: 'vndb', external_id: 'v20424', release_id: 'r102263',
  } } }
  vi.mocked(fetchReleases).mockResolvedValueOnce({ items: [choice] }).mockResolvedValueOnce({ items: [choice], project: selected })
  const options = mount(CoverOptions, { props: { project: game } })
  await options.get('button').trigger('click')
  await flushPromises()
  const button = options.findAll('button').find(item => item.text().includes('r102263'))!
  expect(button.text()).toContain('相关发行版 · 待独立核验 · r72534 dlsite VJ013550')
  await button.trigger('click')
  await flushPromises()
  expect(fetchReleases).toHaveBeenLastCalledWith(project.id, choice)
  const panel = mount(IdentityReviewPanel, { props: { id: project.id, project: selected } })
  expect(panel.text()).toContain('VNDB v20424 r102263 人工确认')
  expect(panel.text()).toContain('r72534 · DLsite VJ013550 · ja')
  expect(panel.text()).not.toContain('DLsite VJ013550 · 商店条目')
  panel.unmount()
  options.unmount()
})
