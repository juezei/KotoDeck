// @vitest-environment jsdom
import { beforeEach, expect, test, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import CommandPaletteModal from '@/components/CommandPaletteModal.vue'
import CoverImage from '@/components/CoverImage.vue'
import CoverProvenance from '@/components/CoverProvenance.vue'
import { coverLayout } from '@/api/coverLayout'
import { updateCover } from '@/api/projectCovers'
import * as client from '@/api/client'
import { previewBatchScrape } from '@/api/batchScrape'
import CoverScrapeGallery from '@/views/detail/CoverScrapeGallery.vue'
import DetailOverviewTab from '@/views/detail/DetailOverviewTab.vue'
import type { ProjectSummary } from '@/api/client'
import * as libraryOrgApi from '@/api/libraryOrg'
import * as projectsApi from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { mergeProjectsInPlace } from '@/stores/appAutoMetadata'
import { matchesProjectSearch } from '@/utils/projectSearch'
import { foldZhVariants, toPinyinInitials } from '@/utils/zhSearchNormalize'

vi.mock('@/api/overlay', () => ({
  isTauriRuntime: vi.fn(() => false),
  toggleOverlayWindow: vi.fn(),
  registerGlobalOcrHotkey: vi.fn().mockResolvedValue(undefined),
  syncMinimizeToTray: vi.fn().mockResolvedValue(undefined),
}))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.restoreAllMocks()
})

test('黑神话 Steam 简繁写法可双向检索，晚到结果保留主动清空', () => {
  const base = { id: 'steam_2358720', name: 'Black Myth: Wukong', game_dir: '', engine: 'generic' }
  const simplified = { ...base, title_zh: '黑神话：悟空' }
  const traditional = { ...base, title_zh: '黑神話：悟空' }
  expect(matchesProjectSearch(simplified, traditional.title_zh)).toBe(true)
  expect(matchesProjectSearch(traditional, simplified.title_zh)).toBe(true)
  const current = { ...base, title_zh: '', title_zh_revision: '1798599653000000000', title_zh_confirmed: true }
  expect(mergeProjectsInPlace([current], [{ ...traditional, cover: 'new.webp' }])).toEqual([{ ...current, cover: 'new.webp' }])
})

test('中文检索支持简繁/日文汉字折算、拼音首字母、隐藏检索词与 Steam AppID，且命令面板行为一致', async () => {
  expect(foldZhVariants('時姦勇者')).toBe('时奸勇者')
  expect(foldZhVariants('清掃員伝説')).toBe('清扫员传说')
  expect(foldZhVariants('二手3C店的闇营业')).toBe('二手3C店的暗营业')

  const pJp: ProjectSummary = {
    id: 'jp_kanji',
    name: '時姦勇者',
    original_title: '時姦勇者',
    engine: 'rpgmaker',
    game_dir: 'D:\\Games\\時姦勇者',
  }
  const pCleaner: ProjectSummary = {
    id: 'jp_cleaner',
    name: '清掃員伝説EX',
    original_title: '清掃員伝説EX',
    engine: 'generic',
    game_dir: 'D:\\Games\\清掃員伝説EX',
  }
  const pSummer: ProjectSummary = {
    id: 'summer_1',
    name: 'Amaenbo',
    original_title: 'あまえんぼ',
    title_zh: '夏日狂想曲',
    steam_app_id: '2495450',
    engine: 'rpgmaker',
    game_dir: 'D:\\Games\\Amaenbo',
  }
  const pHidden: ProjectSummary = {
    id: 'hidden_1',
    name: 'Dark Realm',
    original_title: 'Dark Realm',
    title_zh: '',
    search_title_zh: '暗影领域',
    engine: 'renpy',
    game_dir: 'D:\\Games\\Dark Realm',
  }

  expect(matchesProjectSearch(pJp, '时奸')).toBe(true)
  expect(matchesProjectSearch(pCleaner, '清扫员传说')).toBe(true)
  expect(matchesProjectSearch(pSummer, '2495450')).toBe(true)
  expect(matchesProjectSearch(pHidden, '暗影领域')).toBe(true)

  const pySummer = toPinyinInitials('夏日狂想曲')
  if (pySummer) {
    expect(pySummer).toBe('xrkxq')
    expect(matchesProjectSearch(pSummer, 'xrkxq')).toBe(true)
    expect(matchesProjectSearch(pSummer, 'xrkxq rpgmaker')).toBe(true)
    expect(matchesProjectSearch(pHidden, 'ayly')).toBe(true)
  }

  // CommandPaletteModal 同步复用 matchesProjectSearch
  const app = useAppStore()
  app.setProjects([pJp, pCleaner, pSummer, pHidden])
  const w = mount(CommandPaletteModal)
  await w.get('input[type="text"]').setValue('清扫员传说')
  expect(w.text()).toContain('清掃員伝説EX')
  await w.get('input[type="text"]').setValue('暗影领域')
  expect(w.text()).toContain('Dark Realm')
  w.unmount()
})

test('横卡沿用旧请求，竖卡方向随画廊、预览、入库与后台补图请求传递', async () => {
  const request = vi.spyOn(client, 'apiRequest').mockResolvedValue({})
  await projectsApi.searchProjectMetadata('summer', { query: 'Summer Pockets' })
  expect(JSON.parse(String(request.mock.calls[0][1]?.body))).toEqual({ query: 'Summer Pockets' })
  const { default: LibraryView } = await import('@/views/LibraryView.vue')
  const library = mount(LibraryView)
  try {
    await library.findAll('button').find(button => button.text() === '筛选')!.trigger('click')
    await library.findAll('button').find(button => button.text() === '16:10 横版')!.trigger('click')
    expect(library.text()).toContain('3:4 竖版')
    request.mockClear()
    await projectsApi.searchProjectMetadata('summer', { query: 'Summer Pockets' })
    await projectsApi.startBatchScrape()
    await previewBatchScrape()
    await libraryOrgApi.translateLibraryTitles({ project_ids: ['summer'] })
    await projectsApi.openProject({ auto_scrape: true })
    await updateCover('summer', { action: 'restore_auto' })
    expect(request).toHaveBeenCalledTimes(6)
    for (const [, options] of request.mock.calls) {
      expect(JSON.parse(String(options?.body)).cover_portrait).toBe(true)
    }
  } finally {
    library.unmount()
    coverLayout.portrait = false
  }
})

test('Summer Pockets 合并资料后候选与当前封面各显示图片站点编号和发行版', () => {
  const item = { source: 'steam', external_id: '897220', cover_source: 'vndb', cover_external_id: 'v20424',
    cover_url: 'https://t.vndb.org/cv/08/75908.jpg', cover_role: '数字发行图', cover_release_id: 'r71942',
    cover_edition_title: 'Summer Pockets', cover_width: 600, cover_height: 900 }
  const provenance = mount(CoverProvenance, { props: { item } })
  expect(provenance.text()).toContain('数字发行图 · r71942 · Summer Pockets')
  expect(provenance.text()).toContain('v20424')
  expect(provenance.text()).not.toContain('897220')
  provenance.unmount()
  const project = { id: 'summer', name: 'Summer Pockets', cover_evidence: {
    source: 'vndb', external_id: 'v20424', role: '数字发行图', release_id: 'r71942', edition: 'Summer Pockets',
    width: 600, height: 900, language: '', reason: '已核验 VNDB Windows 完整发行版', sha256: '', method: 'manual',
  } }
  const wrapper = mount(CoverScrapeGallery, { props: { project } })
  expect(wrapper.text()).toContain('VNDB v20424')
  expect(wrapper.text()).toContain('发行版 r71942 Summer Pockets')
  expect(wrapper.text()).toContain('手选')
  wrapper.unmount()
})

test('CoverScrapeGallery 展示 DLsite 官方样品 CG 并支持一键设为封面', async () => {
  const proj: ProjectSummary = {
    id: 'dl_smp',
    name: 'あまえんぼ',
    original_title: 'あまえんぼ',
    engine: 'rpgmaker',
    game_dir: 'D:\\Games\\Amaenbo',
  }
  const base = 'https' + '://cdn.example.test'
  const mainUrl = `${base}/main.jpg`
  const smpUrl = `${base}/smp1.jpg`
  vi.spyOn(projectsApi, 'searchProjectMetadata').mockResolvedValueOnce({
    query: 'あまえんぼ',
    rj_code: '',
    errors: {},
    results: [
      {
        source: 'dlsite',
        external_id: 'RJ258362',
        rj_code: 'RJ258362',
        original_title: 'あまえんぼ',
        title_zh: '夏日狂想曲',
        cover_url: mainUrl,
        cover_edition_title: 'あまえんぼ',
        sample_covers: [smpUrl],
        relation: 'same',
      },
    ],
  })
  const setCovSpy = vi.spyOn(libraryOrgApi, 'setProjectCoverData').mockResolvedValueOnce({
    result: { cover: 'cover.jpg' },
    project: { ...proj, cover: 'cover.jpg', cover_source: 'manual' },
  })

  const w = mount(CoverScrapeGallery, { props: { project: proj } })
  await w.findAll('button').find((b) => b.text().includes('搜索封面与资料'))!.trigger('click')
  await flushPromises()

  expect(w.text()).toContain('官方样品 CG')
  const smpBtn = w.find('button[title="使用此样品 CG 作为封面"]')
  expect(smpBtn.exists()).toBe(true)
  await smpBtn.trigger('click')
  await flushPromises()

  expect(setCovSpy).toHaveBeenCalledWith('dl_smp', { cover_url: smpUrl, source: 'dlsite', external_id: 'RJ258362',
    cover_role: '样品图', cover_edition_title: 'あまえんぼ' })
  w.unmount()
})

test('封面画廊按素材展示尺寸与发行版，并只提交当前选择的图片', async () => {
  const project: ProjectSummary = { id: 'summer', name: 'Summer Pockets' }
  const root = 'https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/897220/'
  const header = { cover_url: root + 'header.jpg?t=1732683225', cover_external_id: '897220',
    cover_source: 'steam', cover_role: '商店横幅', cover_width: 460, cover_height: 215 }
  const vertical = { ...header, cover_url: root + 'library_600x900.jpg', cover_role: '商店竖图',
    cover_width: 600, cover_height: 900, cover_release_id: 'r71942' }
  vi.spyOn(projectsApi, 'searchProjectMetadata').mockResolvedValue({
    query: project.name, rj_code: '', errors: {}, cover_source_errors: { steamgriddb: '未配置' }, cover_lookup_token: 'current',
    results: [{ source: 'steam', external_id: '897220', cover_url: header.cover_url, relation: 'same', cover_assets: [header, vertical] }],
  })
  const apply = vi.spyOn(libraryOrgApi, 'setProjectCoverData').mockResolvedValue({ result: { cover: 'cover.jpg' }, project })
  const wrapper = mount(CoverScrapeGallery, { props: { project } })
  await wrapper.findAll('button').find(button => button.text().includes('搜索封面与资料'))!.trigger('click')
  await flushPromises()
  await wrapper.get('select').setValue(vertical.cover_url)
  expect(wrapper.text()).toContain('SteamGridDB · 未配置')
  expect(wrapper.text()).toContain('商店竖图 · r71942')
  expect(wrapper.text()).toContain('600×900')
  await wrapper.findAll('button').find(button => button.text() === '仅换图')!.trigger('click')
  expect(apply).toHaveBeenCalledWith('summer', { ...vertical, source: 'steam', external_id: '897220', cover_lookup_token: 'current' })
  wrapper.unmount()
})

test('DetailOverviewTab 展示封面来源徽标、支持框选截屏设封面并持久化隐藏中文检索词', async () => {
  const proj: ProjectSummary = {
    id: 'det_1',
    name: 'Shadow Game',
    original_title: 'Shadow Game',
    title_zh: '',
    search_title_zh: '暗影游戏',
    engine: 'unity',
    game_dir: 'D:\\Games\\Shadow Game',
    cover: 'cover.png',
    has_cover: true,
    cover_source: 'dlsite',
  }
  const captureSpy = vi.spyOn(libraryOrgApi, 'captureProjectCover').mockResolvedValueOnce({
    result: { cover: 'cover.png', cancelled: false },
    project: { ...proj, cover_source: 'manual' },
  })
  const updateSpy = vi.spyOn(projectsApi, 'updateProjectMeta').mockResolvedValueOnce({
    result: { ok: true },
    project: { ...proj, search_title_zh: '暗影游戏 影子' },
  })

  const w = mount(DetailOverviewTab, { props: { project: proj } })
  expect(w.text()).toContain('来源：DLsite')

  await w.findAll('button').find((b) => b.text().includes('框选截屏设封面'))!.trigger('click')
  await flushPromises()
  expect(captureSpy).toHaveBeenCalledWith('det_1')

  const hiddenInput = w.find('input[placeholder*="自动补全或手动追加俗称"]')
  expect((hiddenInput.element as HTMLInputElement).value).toBe('暗影游戏')
  await hiddenInput.setValue('暗影游戏 影子')
  await w.findAll('button').find((b) => b.text().includes('保存作品资料'))!.trigger('click')
  await flushPromises()

  expect(updateSpy).toHaveBeenCalledWith(
    'det_1',
    expect.objectContaining({ search_title_zh: '暗影游戏 影子' })
  )
  const save = w.findAll('button').find((b) => b.text().includes('保存作品资料'))!
  updateSpy.mockResolvedValue({ result: { ok: true }, project: proj })
  await hiddenInput.setValue('暗影游戏')
  await save.trigger('click')
  await flushPromises()
  expect(updateSpy.mock.calls.at(-1)?.[1]).not.toHaveProperty('search_title_zh')
  expect(updateSpy.mock.calls.at(-1)?.[1]).not.toHaveProperty('title_zh')
  await hiddenInput.setValue('')
  await save.trigger('click')
  await flushPromises()
  expect(updateSpy.mock.calls.at(-1)?.[1]).toHaveProperty('search_title_zh', '')
  w.unmount()
})


test('标题位于安全区时横竖卡使用同一裁切阈值，完整显示优先', async () => {
  for (const [width, height, targetRatio, expected] of [
    [460, 215, 1.6, true], [616, 353, 1.6, false], // KARLSON 的实测横封保留铺满
    [560, 420, 1.6, true], [300, 300, .75, true],
    [600, 800, .75, false],
  ] as const) {
    const wrapper = mount(CoverImage, { props: {
      src: 'cover.jpg', alt: '封面', targetRatio, titleRegions: [[0.25, 0.25, 0.75, 0.75]],
    } })
    const foreground = wrapper.get('img[alt="封面"]')
    Object.defineProperties(foreground.element, { naturalWidth: { value: width }, naturalHeight: { value: height } })
    await foreground.trigger('load')
    expect(foreground.classes().includes('object-contain')).toBe(expected)
    await wrapper.setProps({ complete: true })
    expect(wrapper.get('img[alt="封面"]').classes()).toContain('object-contain')
    wrapper.unmount()
  }
})
