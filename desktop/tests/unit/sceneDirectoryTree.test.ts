// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import type { SceneSummary } from '@/api/scenes'
import SceneDirectoryTree from '@/views/workbench/SceneDirectoryTree.vue'

test('Wolf 示例保留事件 0，公共事件直接定位且无虚构页码', async () => {
  const wrapper = mount(SceneDirectoryTree, { props: { activeIndex: 0, scenes: [
    scene(0, { id: 'SampleMapA.mps::ev0_p0', file: 'SampleMapA.mps', event_id: 0, event_name: '夕一（ゆういち）', page: 0 }),
    scene(1, { id: 'CommonEvent.dat::ce212', file: 'CommonEvent.dat', label: '公共事件 212 相談コマンド', event_id: 212, page: null }),
  ] } })
  expect(wrapper.text()).toContain('事件 0 · 夕一（ゆういち）')
  expect(wrapper.text().match(/第 1 页/g)).toHaveLength(1)
  await wrapper.findAll('button').find(button => button.text().includes('相談コマンド'))!.trigger('click')
  expect(wrapper.emitted('select')).toEqual([[1]])
})

function scene(index: number, fields: Partial<SceneSummary>): SceneSummary {
  return {
    index, id: 'scene:' + index, label: 'start', file: 'story.ks',
    total: 3, translated: 0, qa_count: 0, ...fields,
  }
}

test('无标签文件可直接选择，有显式标签的文件也能选择无标签正文', async () => {
  const wrapper = mount(SceneDirectoryTree, {
    props: {
      activeIndex: 3,
      scenes: [
        scene(3, { file: 'opening.rpy', label: 'pre_label', directory_label: null }),
        scene(5, { directory_label: null }),
        scene(8, { directory_label: 'start' }),
        scene(10, { label: 'legacy_label' }),
      ],
    },
  })

  const direct = wrapper.get('nav > button')
  expect(direct.text()).toContain('opening.rpy')
  expect(direct.attributes('aria-current')).toBe('location')
  await direct.trigger('click')

  const mixed = wrapper.get('nav > details')
  expect(mixed.get('summary').text()).toBe('story.ks')
  const buttons = mixed.findAll('button')
  expect(buttons.map(button => button.get('span').text())).toEqual(['无标签正文', 'start', 'legacy_label'])
  for (const button of buttons) await button.trigger('click')
  expect(wrapper.emitted('select')).toEqual([[3], [5], [8], [10]])
})

test('旧 RPG Maker 地图按事件和页选择，界面文本独立分组', async () => {
  const wrapper = mount(SceneDirectoryTree, {
    props: {
      activeIndex: 7,
      scenes: [
        scene(7, { id: 'ev3_p1', file: 'data/Map002.json', label: 'Legacy page', map_id: 2, event_id: 3, page: 1 }),
        scene(11, { id: 'UI:data/Map002.json::0', file: 'data/Map002.json', label: '菜单' }),
      ],
    },
  })

  const [map, ui] = wrapper.findAll('nav > details')
  expect(map.get('summary').text()).toBe('data/Map002.json')
  expect(map.findAll('summary').map(summary => summary.text())).toEqual(['data/Map002.json', '事件 3'])
  const page = map.get('button')
  expect(page.get('span').text()).toBe('第 2 页')
  expect(page.attributes('aria-current')).toBe('location')
  await page.trigger('click')
  expect(ui.get('summary').text()).toBe('界面文本')
  expect(ui.get('button').text()).toContain('菜单')
  await ui.get('button').trigger('click')
  expect(wrapper.emitted('select')).toEqual([[7], [11]])
})

test('同一地图的各事件按数字页码排序，保留快照索引和当前页', async () => {
  const file = 'Map002.json'
  const scenes = [
    scene(4, { file, event_id: 3, page: 10 }),
    scene(5, { file, event_id: 4, page: 1 }),
    scene(6, { file, event_id: 3, page: 0 }),
    scene(8, { file, event_id: 3, page: 2 }),
    scene(9, { file, event_id: 4, page: 0 }),
    scene(12, { file: 'Map003.json', event_id: 3, page: 1 }),
  ]
  const wrapper = mount(SceneDirectoryTree, { props: { activeIndex: 8, scenes } })
  const events = wrapper.findAll('nav > details details')
  expect(events.map(event => event.findAll('button').map(button => button.get('span').text()))).toEqual([
    ['第 1 页', '第 3 页', '第 11 页'], ['第 1 页', '第 2 页'], ['第 2 页'],
  ])
  expect(events[0].get('[aria-current="location"]').get('span').text()).toBe('第 3 页')
  for (const button of wrapper.findAll('button')) await button.trigger('click')
  expect(wrapper.emitted('select')).toEqual([[6], [8], [4], [9], [5], [12]])
  expect(scenes.map(row => row.index)).toEqual([4, 5, 6, 8, 9, 12])
})
