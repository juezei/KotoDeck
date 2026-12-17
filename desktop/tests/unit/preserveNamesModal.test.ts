// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import type { ProjectSummary } from '@/api/client'
import PreserveNamesModal from '@/views/workbench/PreserveNamesModal.vue'
import TabPipeline from '@/views/workbench/TabPipeline.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const mocks = vi.hoisted(() => ({
  fetchNameLocks: vi.fn(),
  extractNameCandidates: vi.fn(),
  confirmNameLocks: vi.fn(),
  unlockNameLock: vi.fn(),
  startPreserveNamesRetranslate: vi.fn(),
  fetchRetranslateSnapshots: vi.fn(),
  rollbackRetranslateSnapshot: vi.fn(),
  subscribeTaskStream: vi.fn(),
  tauriOpen: vi.fn(),
  browsePath: vi.fn(),
}))

vi.mock('@tauri-apps/plugin-dialog', () => ({ open: mocks.tauriOpen }))
vi.mock('@/api/nameLocks', async (original) => ({
  ...(await original<typeof import('@/api/nameLocks')>()),
  fetchNameLocks: mocks.fetchNameLocks,
  extractNameCandidates: mocks.extractNameCandidates,
  confirmNameLocks: mocks.confirmNameLocks,
  unlockNameLock: mocks.unlockNameLock,
  startPreserveNamesRetranslate: mocks.startPreserveNamesRetranslate,
  fetchRetranslateSnapshots: mocks.fetchRetranslateSnapshots,
  rollbackRetranslateSnapshot: mocks.rollbackRetranslateSnapshot,
}))
vi.mock('@/api/workbench', async (original) => ({
  ...(await original<typeof import('@/api/workbench')>()),
  subscribeTaskStream: mocks.subscribeTaskStream,
}))
vi.mock('@/api/projects', async (original) => ({
  ...(await original<typeof import('@/api/projects')>()),
  browsePath: mocks.browsePath,
}))

const sampleProject: ProjectSummary = {
  id: 'p_b0',
  name: 'MisakiVN',
  engine: 'renpy',
  game_dir: 'D:/Games/MisakiVN',
  total_lines: 20,
  translated_lines: 10,
  hook_installed: false,
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  mocks.fetchNameLocks.mockResolvedValue({ locks: [], conflicts: [] })
  mocks.fetchRetranslateSnapshots.mockResolvedValue({ snapshots: [] })
  mocks.tauriOpen.mockResolvedValue('D:/old/ManualTransFile.json')
  mocks.subscribeTaskStream.mockReturnValue(() => {})
})

test('在工作台打开保留旧人名重译弹窗，提取冲突候选、批量确认并以默认不沿用旧文风启动重译', async () => {
  mocks.extractNameCandidates.mockResolvedValue({
    extraction: {
      path: 'D:/old/ManualTransFile.json',
      file_fingerprint: 'fp1',
      encoding_format: 'json',
      total_dict_entries: 10,
      known_names_count: 2,
      summary: { total: 2, ready: 0, conflict: 1, needs_confirm: 0, pending_manual: 1 },
      candidates: [
        {
          src: '美咲',
          character: '美咲',
          kind: 'full_name',
          status: 'conflict',
          source: 'old_json_key',
          suggested_dst: '美崎',
          variants: [
            { dst: '美崎', count: 3, source: 'old_json_key', examples: [{ src: '美咲', dst: '美崎' }] },
            { dst: '美咲', count: 2, source: 'dialogue_inferred', examples: [] },
          ],
          examples: [{ src: '美咲が待ってるよ。', dst: '美崎正在进行等待。' }],
          existing_lock: null,
        },
        {
          src: '蒼太',
          character: '蒼太',
          kind: 'full_name',
          status: 'pending_manual',
          source: 'manual_needed',
          suggested_dst: '',
          variants: [],
          examples: [{ src: '蒼太が来た。', dst: '苍太来了。' }],
          existing_lock: null,
        },
      ],
    },
  })
  mocks.confirmNameLocks.mockResolvedValue({
    result: {
      confirmed: 1,
      locked_rejected: [],
      synced_chars: 1,
      synced_terms: 1,
      locks: [
        { src: '美咲', dst: '美崎', kind: 'full_name', character: '美咲', locked: true, source: 'old_json_key' },
      ],
    },
  })
  mocks.startPreserveNamesRetranslate.mockResolvedValue({ task_id: 'tid_b0_1' })

  const wrapper = mount(TabPipeline, { props: { project: sampleProject } })
  await wrapper.findAll('button').find((b) => b.text().includes('保留旧人名重译'))!.trigger('click')
  await flushPromises()

  expect(wrapper.text()).toContain('保留习惯译名，重新精翻全文')
  await wrapper.findAll('button').find((b) => b.text().includes('选择旧翻译 JSON'))!.trigger('click')
  await flushPromises()

  expect(mocks.extractNameCandidates).toHaveBeenCalledWith('p_b0', 'D:/old/ManualTransFile.json')
  expect(wrapper.text()).toContain('多译名冲突')
  expect(wrapper.text()).toContain('美崎 (3次)')
  expect(wrapper.text()).toContain('美咲 (2次)')

  // 批量确认锁定
  await wrapper.findAll('button').find((b) => b.text().includes('批量确认锁定'))!.trigger('click')
  await flushPromises()
  expect(mocks.confirmNameLocks).toHaveBeenCalledTimes(1)

  // 点击启动重译：默认 keep_old_style=false, incremental=false
  await wrapper.findAll('button').find((b) => b.text().includes('保留旧人名，重译全文'))!.trigger('click')
  await flushPromises()
  expect(mocks.startPreserveNamesRetranslate).toHaveBeenCalledWith('p_b0', {
    old_dict_path: 'D:/old/ManualTransFile.json',
    keep_old_style: false,
    incremental: false,
  })
  expect(mocks.subscribeTaskStream).toHaveBeenCalledWith('tid_b0_1', expect.any(Function), expect.any(Function))
  wrapper.unmount()
})

test('支持显式解锁更名、手动补录、展示译后冲突与切回旧包还原', async () => {
  const app = useAppStore()
  const toast = useToastStore()
  app.upsertProject(sampleProject)

  mocks.fetchNameLocks.mockResolvedValue({
    locks: [
      { src: '美咲', dst: '美崎', kind: 'full_name', character: '美咲', locked: true, source: 'manual' },
    ],
    conflicts: [
      {
        src: '美咲が待ってるよ。',
        src_name: '美咲',
        expected: '美崎',
        actual: '美咲在等你呢。',
        kind: 'full_name',
        speaker: '蒼太',
        reason: '人名译名冲突',
      },
    ],
  })
  mocks.fetchRetranslateSnapshots.mockResolvedValue({
    snapshots: [
      {
        snapshot_id: 'retrans_snap_1',
        path: 'D:/snap.ntpack',
        label: '重译前旧方案 · old.json',
        exported_at: 1734300000,
        entries_count: 15,
        summary: { entries: 15 },
      },
    ],
  })
  mocks.unlockNameLock.mockResolvedValue({
    result: {
      ok: true,
      src: '美咲',
      removed: false,
      locks: [
        { src: '美咲', dst: '美崎', kind: 'full_name', character: '美咲', locked: false, source: 'manual' },
      ],
    },
  })
  mocks.confirmNameLocks.mockResolvedValue({
    result: {
      confirmed: 1,
      locked_rejected: [],
      synced_chars: 1,
      synced_terms: 1,
      locks: [
        { src: '美咲', dst: '美纱', kind: 'full_name', character: '美咲', locked: true, source: 'manual' },
      ],
    },
  })
  mocks.rollbackRetranslateSnapshot.mockResolvedValue({
    result: { ok: true },
    project: sampleProject,
  })

  const wrapper = mount(PreserveNamesModal, { props: { project: sampleProject } })
  await flushPromises()

  // 展示译后冲突明细
  expect(wrapper.text()).toContain('美咲 → 美崎')
  expect(wrapper.text()).toContain('美咲在等你呢。')

  // 点击解锁 -> 修改译名 -> 保存并锁定
  await wrapper.findAll('button').find((b) => b.text().trim() === '解锁')!.trigger('click')
  await flushPromises()
  expect(mocks.unlockNameLock).toHaveBeenCalledWith('p_b0', '美咲', false)

  const editInput = wrapper.find('input[value="美崎"]')
  await editInput.setValue('美纱')
  await wrapper.findAll('button').find((b) => b.text().includes('保存并锁定'))!.trigger('click')
  await flushPromises()
  expect(mocks.confirmNameLocks).toHaveBeenCalledWith(
    'p_b0',
    [{ src: '美咲', dst: '美纱', kind: 'full_name', character: '美咲', locked: true }],
    true
  )

  // 点击切回旧包 -> 弹出确认框 -> 确认后调用 rollbackRetranslateSnapshot
  await wrapper.findAll('button').find((b) => b.text().includes('切回旧包'))!.trigger('click')
  await flushPromises()
  expect(toast.confirmState?.title).toContain('切回重译前旧包')
  toast.resolveConfirm(true)
  await flushPromises()
  expect(mocks.rollbackRetranslateSnapshot).toHaveBeenCalledWith('p_b0', { snapshot_id: 'retrans_snap_1' })
  wrapper.unmount()
})
