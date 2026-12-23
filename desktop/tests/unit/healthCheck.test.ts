// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import ProjectHealthModal from '@/components/ProjectHealthModal.vue'
import type { ProjectSummary } from '@/api/client'

const mocks = vi.hoisted(() => ({
  fetchProjectHealth: vi.fn(),
  repairProjectHealth: vi.fn(),
  exportProjectDiagnostics: vi.fn(),
}))

vi.mock('@/api/health', async (original) => ({
  ...(await original<typeof import('@/api/health')>()),
  fetchProjectHealth: mocks.fetchProjectHealth,
  repairProjectHealth: mocks.repairProjectHealth,
  exportProjectDiagnostics: mocks.exportProjectDiagnostics,
}))

const sampleProject: ProjectSummary = {
  id: 'p_c4',
  name: 'HealthVN',
  engine: 'renpy',
  game_dir: 'D:/Games/HealthVN',
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

test('ProjectHealthModal 展示 6 项健康检查、触发自动修复、导航修复入口与导出脱敏诊断报告', async () => {
  mocks.fetchProjectHealth.mockResolvedValue({
    health: {
      project_id: 'p_c4',
      project_name: 'HealthVN',
      engine: 'renpy',
      checked_at: 1734300000,
      overall: 'warn',
      score: 80,
      counts: { ok: 4, warn: 2, error: 0 },
      checks: [
        { key: 'executable', title: '主程序与游戏目录', status: 'warn', summary: '游戏目录指向内部子目录（game），建议归位至根目录', detail: '', repair_action: 'normalize_game_dir', repair_label: '归位至游戏根目录' },
        { key: 'versions', title: '版本与多安装记录', status: 'ok', summary: '正常', detail: '', repair_action: '', repair_label: '' },
        { key: 'mount_deps', title: '挂载依赖与环境', status: 'ok', summary: '正常', detail: '', repair_action: '', repair_label: '' },
        { key: 'residue', title: '挂载残留检查', status: 'warn', summary: '发现 1 个残留文件', detail: 'game/zz_nexttrans_hook.rpy', repair_action: 'clean_residue', repair_label: '一键清理残留' },
        { key: 'font', title: '中文字体支持', status: 'ok', summary: '正常', detail: '', repair_action: '', repair_label: '' },
        { key: 'backup', title: '存档与备份状态', status: 'warn', summary: '未检测到存档目录', detail: '', repair_action: 'open_saves', repair_label: '前往存档管理' },
      ],
    },
  })
  mocks.repairProjectHealth.mockResolvedValue({
    result: { ok: true, action: 'clean_residue', message: '已清理 1 个残留文件', health: {
      project_id: 'p_c4', project_name: 'HealthVN', engine: 'renpy', checked_at: 1734300010,
      overall: 'ok', score: 100, counts: { ok: 6, warn: 0, error: 0 }, checks: [],
    } },
    health: {
      project_id: 'p_c4', project_name: 'HealthVN', engine: 'renpy', checked_at: 1734300010,
      overall: 'ok', score: 100, counts: { ok: 6, warn: 0, error: 0 }, checks: [],
    },
    project: sampleProject,
  })
  mocks.exportProjectDiagnostics.mockResolvedValue({
    result: {
      zip_path: 'C:/diag/kotodeck_diag.zip',
      zip_size: 4096,
      sanitized: true,
      excluded: ['api_key'],
      health_overall: 'ok',
    },
  })

  const w = mount(ProjectHealthModal, { props: { project: sampleProject } })
  await flushPromises()

  for (const txt of ['健康分 80', '主程序与游戏目录', '归位至游戏根目录', '挂载残留检查', '一键清理残留', '前往存档管理']) {
    expect(w.text()).toContain(txt)
  }

  // 点击前往存档管理 -> emit navigate('saves')
  await w.findAll('button').find((b) => b.text().includes('前往存档管理'))!.trigger('click')
  expect(w.emitted('navigate')?.[0]).toEqual(['saves'])

  // 点击归位至游戏根目录 -> 调用后端 repairProjectHealth(id, 'normalize_game_dir')
  await w.findAll('button').find((b) => b.text().includes('归位至游戏根目录'))!.trigger('click')
  await flushPromises()
  expect(mocks.repairProjectHealth).toHaveBeenCalledWith('p_c4', 'normalize_game_dir')
  expect(w.text()).toContain('健康分 100')

  // 点击导出脱敏诊断报告
  await w.findAll('button').find((b) => b.text().includes('导出脱敏诊断报告'))!.trigger('click')
  await flushPromises()
  expect(mocks.exportProjectDiagnostics).toHaveBeenCalledWith('p_c4')
  expect(w.text()).toContain('C:/diag/kotodeck_diag.zip')
  w.unmount()
})
