import { createHash } from 'node:crypto'
import { Check, Star } from 'lucide-vue-next'
import { createPinia, setActivePinia } from 'pinia'
import LibraryQuickDrawer from '@/components/LibraryQuickDrawer.vue'
import DetailHeroBanner from '@/views/detail/DetailHeroBanner.vue'
import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import type { ProjectSummary } from '@/api/client'
import CoverImage from '@/components/CoverImage.vue'
import LibraryGameCard from '@/components/LibraryGameCard.vue'
import records from '../../../tests/fixtures/metadata/cover_title_samples.json'

// 12 月 23 日接口快照的 460×215 横幅。#12 仅在归档中，#29/31/32 的对照导出图尺寸不同。
const bannerIds = new Set([
  '01', '02', '03', '05', '06', '07', '08', '09', '11', '14', '15', '16', '18', '19', '20', '21', '29', '31', '32',
].map(number => 'dec23-' + number))
const banners = records.filter(row => bannerIds.has(row.id))
  .map(row => ({ id: row.id, name: row.original, digest: row.observed.cover }))
banners.push({
  id: 'dec23-12', name: 'Love n Life Happy Student',
  digest: 'b03f554e111f7fc69d836da22017613847753412f0151600a4bb48c480bd0bc5',
})

const cardProps = {
  portraitMode: false, canLoadCovers: true, coverRev: 0, selected: false, batchMode: false, launching: false,
}

async function loadCard(project: Pick<ProjectSummary, 'id' | 'name' | 'cover_evidence'>, width: number, height: number) {
  const card = mount(LibraryGameCard, { props: {
    ...cardProps, project: { ...project, game_dir: 'sample', engine: 'generic', cover: 'cover.jpg', favorite: true },
  } })
  const front = card.getComponent(CoverImage).get('img')
  Object.defineProperties(front.element, { naturalWidth: { value: width }, naturalHeight: { value: height } })
  await front.trigger('load')
  return { card, front }
}

test('双布局样本与历史接口门禁的二十张图对应', () => {
  const hashes = banners.map(row => row.digest).sort().join('')
  expect(banners).toHaveLength(20)
  expect(createHash('sha256').update(hashes).digest('hex'))
    .toBe('1b50db6884fccaed6aff00cf67e8463a31da7081977bcf85851b6c31f7c6b2c9')
})

test.each(banners)('$id 旧库横幅横竖切换保留整幅和完整展示名', async ({ id, name }) => {
  const { card, front } = await loadCard({ id, name }, 460, 215)
  for (const portraitMode of [false, true]) {
    await card.setProps({ portraitMode })
    const image = card.getComponent(CoverImage)
    expect(image.props('targetRatio')).toBe(portraitMode ? 3 / 4 : 16 / 10)
    expect(front.classes()).toContain('object-contain')
    expect(front.attributes('alt')).toBe(name)
    expect(card.get('h2').attributes('title')).toBe(name)
    expect(image.element.parentElement!.children).toHaveLength(1)
    expect(image.element.parentElement!.classList.contains(portraitMode ? 'aspect-[3/4]' : 'aspect-[16/10]')).toBe(true)
    expect(card.get('h2').text()).toBe(name)
  }
  card.unmount()
})

// #29 左上首行、#14 右下末字及 #22 竖图底部均与原角标/按钮相交。
test.each([
  { id: 'dec23-29', width: 460, height: 215, portraitMode: false, box: [0.19643, 0, 0.44643, 0.46154] },
  { id: 'dec23-14', width: 460, height: 215, portraitMode: false, box: [0.60714, 0.34615, 0.94643, 1] },
  { id: 'dec23-22', width: 600, height: 900, portraitMode: true, box: [0.56757, 0.71429, 1, 0.96429] },
])('$id 控件不压图题，启动与勾选仍可用', async ({ id, width, height, portraitMode, box }) => {
  const name = id === 'dec23-22' ? '出会い朝霧煙草の残り香と夜明けの君' : banners.find(row => row.id === id)!.name
  const cover_evidence = { width, height, title_regions: [box], source: 'local', external_id: '', release_id: '',
    role: '主图', language: '', sha256: '', reason: '', method: 'auto' }
  const project = { id, name, cover_evidence }
  const { card, front } = await loadCard(project, width, height)
  await card.setProps({ portraitMode })
  const frame = card.getComponent(CoverImage).element.parentElement!
  expect(front.classes()).toContain('object-contain')
  expect(frame.children).toHaveLength(1)
  expect(card.text()).toContain('未玩')
  expect(card.findComponent(Star).exists()).toBe(true)
  expect(card.get('h2').attributes('title')).toBe(name)
  await card.get('button').trigger('click')
  expect(card.emitted('launch')).toHaveLength(1)
  expect(card.emitted('click')).toBeUndefined()
  await card.setProps({ batchMode: true, selected: true })
  expect(frame.children).toHaveLength(1)
  expect(card.find('button').exists()).toBe(false)
  expect(card.findComponent(Check).exists()).toBe(true)
  await card.trigger('click')
  expect(card.emitted('click')).toHaveLength(1)
  card.unmount()
})

test('换图时旧尺寸的 Dusk City 标题框不能放行 Scarlet Law 的右侧裁切', async () => {
  const evidence = { width: 616, height: 353, title_regions: [[0.10714, 0.21875, 0.73214, 0.6875]],
    source: 'steam', external_id: '', release_id: '', role: '主图', language: '', sha256: '', reason: '', method: 'auto' }
  const project = { id: 'sample', name: 'Dusk City', cover_evidence: evidence }
  const { card, front } = await loadCard(project, 616, 353)
  expect(front.classes()).toContain('object-cover')
  await card.setProps({ coverRev: 1 })
  const replacement = card.getComponent(CoverImage).get('img')
  Object.defineProperties(replacement.element, { naturalWidth: { value: 1920 }, naturalHeight: { value: 1080 } })
  await replacement.trigger('load')
  expect(replacement.classes()).toContain('object-contain')
  card.unmount()
})

test('库卡、快启与详情同步核对尺寸，识别同秒换图并尊重手工清空', async () => {
  setActivePinia(createPinia())
  const project = { id: 'dec23-04', name: 'Dusk City', game_dir: 'sample', engine: 'generic', updated_at: 123,
    cover: 'cover.jpg', has_cover: true, cover_evidence: { width: 616, height: 353, source: 'steam',
      external_id: '', release_id: '', role: '主图', language: '', method: 'auto', reason: '',
      sha256: records.find(row => row.id === 'dec23-04')!.observed.cover, title_regions: [[0.15, 0.2, 0.85, 0.8]] } }
  const views = [mount(LibraryGameCard, { props: { ...cardProps, project } }),
    mount(LibraryQuickDrawer, { props: { project } }), mount(DetailHeroBanner, { props: { project, favorite: false } })]
  for (const view of views) {
    const image = view.getComponent(CoverImage)
    const oldUrl = image.props('src')
    const front = image.get('img')
    Object.defineProperties(front.element, { naturalWidth: { value: 1920 }, naturalHeight: { value: 1080 } })
    await front.trigger('load')
    expect(front.classes()).toContain('object-contain')
    const replaced = { ...project, cover_evidence: { ...project.cover_evidence, width: 1920, height: 1080,
      // Scarlet Law 对照导出图，摘要来自 test_cover_visibility.py。
      sha256: 'cb643871df7ce0a3200d239c9c5597d7a197dcf9bd97cd136f4f2c619bbd2a85' } }
    await view.setProps({ project: replaced })
    expect(image.props('src')).not.toBe(oldUrl)
    expect(image.find('[role="img"]').exists()).toBe(true)
    await view.setProps({ project: { ...replaced, cover_manually_cleared: true } })
    expect(image.find('img').exists()).toBe(false)
    view.unmount()
  }
})
