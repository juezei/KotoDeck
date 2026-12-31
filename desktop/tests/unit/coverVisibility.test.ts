import { mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import CoverImage from '@/components/CoverImage.vue'
import LibraryGameCard from '@/components/LibraryGameCard.vue'

// Measured in the authorized 封面名字对照 exports by test_cover_visibility.py.
const scarletLaw = [[0.73, 0.68, 1, 1]]
const morningMist = [[0.57, 0.71, 1, 0.96]]

test.each([
  { portrait: false, width: 1920, height: 1080, regions: scarletLaw, name: 'Scarlet Law' },
  { portrait: true, width: 600, height: 900, regions: morningMist, name: '出会い朝霧煙草の残り香と夜明けの君' },
])('$name 保护裁切边缘并响应布局切换', async ({ portrait, width, height, regions, name }) => {
  const evidence = { width, height, title_regions: regions, source: 'local', external_id: '', release_id: '',
    role: '主图', language: '', sha256: '', reason: '', method: 'auto' }
  const project = { name, id: 'sample', game_dir: 'sample', engine: 'generic', cover: 'cover.jpg', cover_evidence: evidence }
  const card = mount(LibraryGameCard, { props: {
    project, portraitMode: portrait, canLoadCovers: true, coverRev: 0, selected: false, batchMode: false, launching: false,
  } })
  const image = card.getComponent(CoverImage)
  const front = image.get('img')
  Object.defineProperties(front.element, { naturalWidth: { value: width }, naturalHeight: { value: height } })
  await front.trigger('load')
  expect(front.classes()).toContain('object-contain')
  expect(front.classes().some(c => c.includes('group-hover'))).toBe(false)
  expect(image.get('img[aria-hidden="true"]').classes()).toContain('blur-xl')
  const centered = { ...project, cover_evidence: { ...evidence, title_regions: [[0.15, 0.2, 0.85, 0.8]] } }
  await card.setProps({ project: centered })
  expect(front.classes()).toContain('object-cover')
  await card.setProps({ portraitMode: !portrait })
  expect(front.classes()).toContain('object-contain')
  await card.setProps({ portraitMode: portrait, project: { ...centered, cover_contain: true } })
  expect(front.classes()).toContain('object-contain')
  card.unmount()
})

test('旧图、画廊预览和无效区域均保留完整前景', async () => {
  const image = mount(CoverImage, { props: { src: '/cover', alt: 'Rebirth Pub', hoverZoom: true } })
  const front = image.get('img')
  Object.defineProperties(front.element, { naturalWidth: { value: 616 }, naturalHeight: { value: 353 } })
  await front.trigger('load')
  for (const titleRegions of [undefined, [], [[0, 1]], [[0, 0, NaN, 1]]]) {
    await image.setProps({ titleRegions })
    expect(front.classes()).toContain('object-contain')
  }
  image.unmount()
})
