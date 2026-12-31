import { afterEach, beforeEach, expect, onTestFinished, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { enableAutoUnmount, flushPromises, mount, shallowMount } from '@vue/test-utils'
import { useAppStore } from '@/stores/app'
import { visibleWorkCards } from '@/api/workGroups'
import LibraryToolbar from '@/components/LibraryToolbar.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import LibraryView from '@/views/LibraryView.vue'
import WorkGroupModal from '@/components/WorkGroupModal.vue'

// #171 display names and ADR-006 directory spellings. All paths are inert strings.
const cards = [
  { id: 'scarlet_en', name: 'Scarlet Law', game_dir: 'X:/sample/【PC】Scarlet Law' },
  { id: 'scarlet_40', name: '猩红法则 v0.4.0（renpy·2版）', game_dir: 'X:/sample/猩红法则0.4.0' },
  { id: 'scarlet_41', name: '猩红法则 v0.4.1', game_dir: 'X:/sample/ScarletLaw-0.4.1-pc' },
].map(card => ({ ...card, engine: 'renpy', work_group_id: 'scarlet_en' }))

const mocks = vi.hoisted(() => ({ preview: vi.fn(), unlink: vi.fn() }))
vi.mock('@/api/workGroups', async original => ({
  ...(await original<typeof import('@/api/workGroups')>()),
  previewWorkGroup: mocks.preview,
  unlinkWorkGroup: mocks.unlink,
}))

enableAutoUnmount(afterEach)
beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

function library() {
  return mount(LibraryView, { global: { stubs: { LibraryGuide: true, LibraryQuickDrawer: true } } })
}

test('单独搜到归并成员，双击打开该安装的原工作台', async () => {
  const app = useAppStore()
  app.projects = cards
  const wrapper = library()
  expect(wrapper.findAll('article')).toHaveLength(1)
  await wrapper.get('input[placeholder*="RJ"]').setValue('0.4.1')
  expect(wrapper.get('article').text()).toContain('猩红法则 v0.4.1')
  await wrapper.get('article').trigger('dblclick')
  expect(app.selectedProject).toMatchObject({ id: 'scarlet_41', game_dir: cards[2].game_dir })
  expect(app.workbenchTab).toBe('overview')
})

test('同路径新项目未确认归并时，局部刷新留下的旧成员标记不能折叠卡片', () => {
  const projects = [{ ...cards[0], work_group_id: '', name: 'Sun', steam_app_id: '920002' }, cards[1]]
  expect(visibleWorkCards(projects, projects)).toEqual(projects)
})

test('旧组冲突时展开提示，从命中卡打开自己的工作台并可核对、撤销旧组', async () => {
  const app = useAppStore()
  const warning = 'steam 编号冲突（810001 / 920002）'
  app.projects = cards.map(card => ({ ...card, work_group_id: '', work_group_owner_id: cards[0].id,
    work_group_warning: warning, steam_app_id: card.id === 'scarlet_41' ? '920002' : '810001' }))
  const wrapper = library()
  expect(wrapper.findAll('article')).toHaveLength(3)
  await wrapper.get('input[placeholder*="RJ"]').setValue('920002')
  expect(wrapper.get('article').text()).toContain(warning)
  await wrapper.get('article').trigger('dblclick')
  expect(app.selectedProjectId).toBe('scarlet_41')

  const members = cards.map(card => ({ ...card, installations: [], ids: {} }))
  mocks.preview.mockResolvedValue({ members, candidates: [], conflicts: [warning] })
  vi.spyOn(app, 'refreshProjects').mockResolvedValue(undefined)
  // jsdom doesn't implement the native dialog display method.
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = vi.fn()
    onTestFinished(() => Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal'))
  }
  const dialog = mount(WorkGroupModal, {
    props: { initialProjectId: 'scarlet_41' }, global: { stubs: { teleport: true } },
  })
  await flushPromises()
  expect(dialog.text()).toContain(warning)
  const undo = dialog.findAll('button').find(button => button.text() === '取消归并')
  expect(undo).toBeDefined()
  await undo!.trigger('click')
  await flushPromises()
  expect(mocks.unlink).toHaveBeenCalledWith('scarlet_en')
})

test('回收站恢复单卡后重新读取整组，搜索恢复的成员仍进入原工作台', async () => {
  const app = useAppStore()
  app.projects = [cards[0], cards[1]]
  const refresh = vi.spyOn(app, 'refreshProjects').mockImplementation(async () => { app.projects = cards })
  const wrapper = mount(LibraryView, { global: { stubs: {
    LibraryGuide: true, LibraryQuickDrawer: true,
    ProjectTrashModal: { template: '<button id="restore" @click="$emit(\'restored\')">恢复</button>' },
  } } })
  wrapper.getComponent(LibraryToolbar).vm.$emit('openTrash')
  await flushPromises()
  // The restore endpoint returns Project.stats(), which has no work_group_id.
  app.upsertProject({ ...cards[2], work_group_id: undefined })
  await wrapper.get('#restore').trigger('click')
  await flushPromises()
  expect(refresh).toHaveBeenCalledWith({ preserveOrder: true })
  expect(wrapper.findAll('article')).toHaveLength(1)
  await wrapper.get('input[placeholder*="RJ"]').setValue('0.4.1')
  await wrapper.get('article').trigger('dblclick')
  expect(app.selectedProjectId).toBe(cards[2].id)
})

test.each(['official', 'community', 'machine'] as const)('同路径重建后按新编号进入校对，%s 来源保留全部入口', async source => {
  const app = useAppStore()
  const rebuilt = { ...cards[1], name: 'Sun', work_group_id: '', steam_app_id: '920002',
    chinese_localization: { has_chinese: true, source, verified: true, reason: '', evidence: [] } }
  app.projects = [{ ...cards[0], work_group_id: '', steam_app_id: '810001' }, rebuilt]
  const wrapper = library()
  expect(wrapper.findAll('article')).toHaveLength(2)
  await wrapper.get('input[placeholder*="RJ"]').setValue('920002')
  await wrapper.get('article').trigger('dblclick')
  expect(app.selectedProject).toMatchObject(rebuilt)
  const workbench = shallowMount(WorkbenchView, { props: { project: app.selectedProject! } })
  const tabs = workbench.findAll('[role="tab"]')
  expect(tabs).toHaveLength(5)
  await tabs.find(tab => tab.text().includes('校对工作台'))!.trigger('click')
  expect(app.workbenchTab).toBe('proofread')
  expect(app.selectedProjectId).toBe(rebuilt.id)
})
