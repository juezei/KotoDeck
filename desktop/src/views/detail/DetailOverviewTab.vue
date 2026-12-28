<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Camera, ClipboardPaste, Image as ImageIcon, Link2, Loader2, Save, Sparkles, Trash2 } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import {
  ENGINE_OPTIONS,
  autoFindProjectCover,
  browsePath,
  deleteProjectCover,
  getCoverSourceLabel,
  getEngineDisplayName,
  redetectProjectEngine,
  setProjectCover,
  updateProjectMeta,
} from '@/api/projects'
import { captureProjectCover, setProjectCoverData, translateLibraryTitles } from '@/api/libraryOrg'
import { PLAY_STATUS_LIST, normalizePlayStatus, type PlayStatusKey } from '@/constants/playStatus'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import CoverScrapeGallery from './CoverScrapeGallery.vue'
import DetailHeroBanner from './DetailHeroBanner.vue'
import IdentityReviewPanel from '@/components/IdentityReviewPanel.vue'
import TitleProvenance from '@/components/TitleProvenance.vue'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()

const nameInput = ref('')
const titleZhInput = ref('')
const searchTitleZhInput = ref('')
const originalTitleInput = ref('')
const developerInput = ref('')
const rjCodeInput = ref('')
const aliasesInput = ref('')
const noteInput = ref('')
const playStatus = ref<PlayStatusKey>('unplayed')
const engineInput = ref('generic')
const translationMode = ref<'auto' | 'official_zh'>('auto')
const favorite = ref(false)
const redetectingEngine = ref(false)

const coverUrlInput = ref('')
const savingMeta = ref(false)
const coverBusy = ref(false)
const translatingTitle = ref(false)
const metaOpen = ref(false)
const coverPanelOpen = ref(false)
const coverSourceLabel = computed(() => getCoverSourceLabel(props.project))

const SOURCE_NAMES: Record<string, string> = {
  game_files: '游戏内置配置', local_name: '目录中文名', steam: 'Steam 官方简中',
  dlsite: 'DLsite 官方中文', bangumi: 'Bangumi 番组计划', vndb: 'VNDB 中文条目',
  local: '本地名称库', llm: 'AI 玩家社区公认译名', google_fallback: '在线译名补全',
}

async function handleAutoTranslateTitle() {
  translatingTitle.value = true
  try {
    const res = await translateLibraryTitles({
      project_ids: [props.project.id],
      force: true,
      use_online_db: true,
    })
    if (res.projects) app.setProjects(res.projects)
    const hit = res.result.items?.[0]
    if (hit?.title_zh) {
      titleZhInput.value = hit.title_zh
      const srcText = SOURCE_NAMES[hit.source] || hit.source
      toast.success(`已获取中文译名「${hit.title_zh}」（来源：${srcText}）`)
    } else {
      toast.info('暂未获取到有效中文译名，可手动输入后保存')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '获取中文译名失败')
  } finally {
    translatingTitle.value = false
  }
}

function syncFromProject(p: ProjectSummary) {
  nameInput.value = p.name || ''
  titleZhInput.value = p.title_zh || ''
  searchTitleZhInput.value = p.search_title_zh || ''
  originalTitleInput.value = p.original_title || ''
  developerInput.value = p.developer || ''
  rjCodeInput.value = p.rj_code || ''
  aliasesInput.value = (p.aliases || []).join(', ')
  noteInput.value = p.note || ''
  playStatus.value = normalizePlayStatus(p.play_status)
  engineInput.value = p.engine || 'generic'
  translationMode.value = p.translation_mode === 'official_zh' ? 'official_zh' : 'auto'
  favorite.value = Boolean(p.favorite)
}

watch(() => props.project, syncFromProject, { immediate: true })

async function handleSaveMeta() {
  if (!nameInput.value.trim() && !titleZhInput.value.trim()) {
    toast.info('游戏名称不能为空')
    return
  }
  savingMeta.value = true
  try {
    const aliases = aliasesInput.value.split(/[,，\n]+/).map((x) => x.trim()).filter(Boolean)
    const res = await updateProjectMeta(props.project.id, {
      name: nameInput.value.trim() || titleZhInput.value.trim(),
      ...(titleZhInput.value !== (props.project.title_zh || '') && { title_zh: titleZhInput.value.trim() }),
      ...(searchTitleZhInput.value !== (props.project.search_title_zh || '') && {
        search_title_zh: searchTitleZhInput.value.trim(),
      }),
      original_title: originalTitleInput.value.trim(),
      developer: developerInput.value.trim(),
      ...(rjCodeInput.value !== (props.project.rj_code || '') && { rj_code: rjCodeInput.value.trim().toUpperCase() }),
      aliases,
      note: noteInput.value,
      engine: engineInput.value,
      play_status: playStatus.value,
      translation_mode: translationMode.value,
      favorite: favorite.value,
    })
    if (res.project) app.upsertProject(res.project)
    toast.success('作品资料已保存')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingMeta.value = false
  }
}

async function handleRedetectEngine() {
  redetectingEngine.value = true
  try {
    const res = await redetectProjectEngine(props.project.id)
    if (res.project) app.upsertProject(res.project)
    engineInput.value = res.result.detected_engine
    toast.success(
      res.result.changed
        ? `已重新识别为「${res.result.display_name || getEngineDisplayName(res.result.detected_engine)}」`
        : `重新识别结果仍为「${res.result.display_name || getEngineDisplayName(res.result.detected_engine)}」`
    )
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '重新识别引擎失败')
  } finally {
    redetectingEngine.value = false
  }
}

async function handleToggleFavorite() {
  const next = !favorite.value
  favorite.value = next
  try {
    const res = await updateProjectMeta(props.project.id, { favorite: next })
    if (res.project) app.upsertProject(res.project)
    toast.success(next ? '已加入收藏' : '已取消收藏')
  } catch (err) {
    favorite.value = !next
    toast.error(err instanceof Error ? err.message : '更新收藏状态失败')
  }
}

async function handlePickCover() {
  coverBusy.value = true
  try {
    const picked = await browsePath('image')
    if (!picked.path) return
    const res = await setProjectCover(props.project.id, picked.path)
    if (res.project) app.upsertProject(res.project)
    app.bumpCoverRev()
    toast.success('封面已更新')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '选择封面失败')
  } finally {
    coverBusy.value = false
  }
}

async function applyBlobAsCover(blob: Blob) {
  coverBusy.value = true
  try {
    const b64 = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result || ''))
      reader.onerror = () => reject(new Error('读取图片失败'))
      reader.readAsDataURL(blob)
    })
    const res = await setProjectCoverData(props.project.id, { data_b64: b64 })
    if (res.project) app.upsertProject(res.project)
    app.bumpCoverRev()
    toast.success('已使用粘贴的图片作为封面')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '粘贴封面失败')
  } finally {
    coverBusy.value = false
  }
}

async function handlePasteClipboardButton() {
  try {
    if (!navigator.clipboard?.read) {
      toast.info('请直接按键盘 Ctrl+V 粘贴复制好的图片')
      return
    }
    const items = await navigator.clipboard.read()
    for (const item of items) {
      const imgType = item.types.find((t) => t.startsWith('image/'))
      if (imgType) {
        const blob = await item.getType(imgType)
        await applyBlobAsCover(blob)
        return
      }
    }
    toast.info('剪贴板里没有图片（可在网页右键“复制图像”或截图后再粘贴）')
  } catch {
    toast.info('请直接按 Ctrl+V 粘贴剪贴板中的图片')
  }
}

function onWindowPaste(ev: ClipboardEvent) {
  const tag = (ev.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA') return
  const files = ev.clipboardData?.files
  if (files && files.length > 0 && files[0].type.startsWith('image/')) {
    ev.preventDefault()
    void applyBlobAsCover(files[0])
  }
}

async function handleApplyCoverUrl() {
  const u = coverUrlInput.value.trim()
  if (!u) return
  coverBusy.value = true
  try {
    const res = await setProjectCoverData(props.project.id, { cover_url: u })
    if (res.project) app.upsertProject(res.project)
    app.bumpCoverRev()
    coverUrlInput.value = ''
    toast.success('已下载并应用在线封面')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '下载图片链接失败')
  } finally {
    coverBusy.value = false
  }
}

async function handleAutoExtractCover() {
  coverBusy.value = true
  try {
    const res = await autoFindProjectCover(props.project.id)
    if (res.project) app.upsertProject(res.project)
    app.bumpCoverRev()
    toast.success('已从游戏目录/图标提取封面')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '目录中未找到可用封面或图标')
  } finally {
    coverBusy.value = false
  }
}

async function handleCaptureCover() {
  coverBusy.value = true
  try {
    const res = await captureProjectCover(props.project.id)
    if (res.result?.cancelled) return
    if (res.project) app.upsertProject(res.project)
    app.bumpCoverRev()
    toast.success('已截取屏幕区域并设为封面（手动锁定）')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '框选截屏设封面失败')
  } finally {
    coverBusy.value = false
  }
}

async function handleClearCover() {
  coverBusy.value = true
  try {
    const res = await deleteProjectCover(props.project.id)
    if (res.project) app.upsertProject(res.project)
    app.bumpCoverRev()
    toast.success('已清除封面')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '清除封面失败')
  } finally {
    coverBusy.value = false
  }
}

onMounted(() => window.addEventListener('paste', onWindowPaste))
onBeforeUnmount(() => window.removeEventListener('paste', onWindowPaste))
</script>

<template>
  <div class="space-y-4">
    <!-- 顶部游戏 Hero：封面 + 标题 + 开始游戏 + 挂载开关 + 版本切换 -->
    <DetailHeroBanner
      :project="project"
      :favorite="favorite"
      @toggle-favorite="handleToggleFavorite"
      @open-meta="metaOpen = true"
      @open-cover="coverPanelOpen = true"
    />

    <!-- 折叠区 1：作品资料与标签编辑 -->
    <details
      :open="metaOpen"
      class="kt-surface kt-border rounded-xl border"
      @toggle="metaOpen = ($event.target as HTMLDetailsElement).open"
    >
      <summary class="kt-text-sec flex cursor-pointer select-none items-center justify-between px-5 py-3 text-xs font-semibold hover:text-[var(--text-primary)]">
        <span>作品资料与标签编辑（译名 / 原名 / 社团 / 别名 / 备注）</span>
        <span class="kt-text-muted font-normal">
          {{ metaOpen ? '点击收起' : '点击展开编辑' }}
        </span>
      </summary>

      <div class="kt-border space-y-3 border-t p-5">
        <div class="grid gap-3 sm:grid-cols-2">
          <div>
            <div class="mb-1 flex items-center justify-between gap-2">
              <label class="kt-text-sec text-xs">中文译名（游戏库优先显示）</label>
              <button
                type="button"
                :disabled="translatingTitle"
                title="自动检索 Steam/DLsite/Bangumi 公认译名或调用 AI 生成自然中文名"
                class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-[var(--accent)] hover:bg-[var(--accent)]/12 disabled:opacity-50"
                @click="handleAutoTranslateTitle"
              >
                <Loader2 v-if="translatingTitle" class="h-3 w-3 animate-spin" />
                <Sparkles v-else class="h-3 w-3" />
                <span>{{ translatingTitle ? '获取中...' : '智能获取中文名' }}</span>
              </button>
            </div>
            <input v-model="titleZhInput" type="text" placeholder="例如：冬日狂想曲" class="kt-border w-full rounded-lg border bg-transparent px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]" />
            <IdentityReviewPanel :id="project.id" :installation="project.active_installation_id" />
            <TitleProvenance v-if="project.title_zh && titleZhInput === project.title_zh" :item="project" />
          </div>
          <div>
            <label class="kt-text-sec mb-1 block text-xs">日文 / 英文原名</label>
            <input v-model="originalTitleInput" type="text" placeholder="例如：あまえんぼ冬" class="kt-border w-full rounded-lg border bg-transparent px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]" />
          </div>
          <div>
            <label class="kt-text-sec mb-1 block text-xs">默认显示名 / 目录简称</label>
            <input v-model="nameInput" type="text" class="kt-border w-full rounded-lg border bg-transparent px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]" />
          </div>
          <div class="grid grid-cols-2 gap-2">
            <div>
              <label class="kt-text-sec mb-1 block text-xs">开发商 / 社团</label>
              <input v-model="developerInput" type="text" placeholder="社团名" class="kt-border w-full rounded-lg border bg-transparent px-2.5 py-1.5 text-sm outline-none focus:border-[var(--accent)]" />
            </div>
            <div>
              <label class="kt-text-sec mb-1 block text-xs">作品号（RJ/VJ）</label>
              <input v-model="rjCodeInput" type="text" placeholder="RJ01234567" class="kt-border w-full rounded-lg border bg-transparent px-2.5 py-1.5 font-mono text-sm uppercase outline-none focus:border-[var(--accent)]" />
            </div>
          </div>
          <div>
            <div class="mb-1 flex items-center justify-between gap-2">
              <label class="kt-text-sec text-xs">游戏引擎（误判时可手动修正）</label>
              <button
                type="button"
                :disabled="redetectingEngine"
                class="text-[11px] font-medium text-[var(--accent)] hover:underline disabled:opacity-50"
                @click="handleRedetectEngine"
              >
                {{ redetectingEngine ? '识别中...' : '重新识别引擎' }}
              </button>
            </div>
            <select v-model="engineInput" class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 font-mono text-xs outline-none focus:border-[var(--accent)]">
              <option v-for="opt in ENGINE_OPTIONS" :key="opt.key" :value="opt.key">{{ opt.label }}</option>
            </select>
          </div>
          <div>
            <label class="kt-text-sec mb-1 block text-xs">游玩状态</label>
            <select v-model="playStatus" class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]">
              <option v-for="s in PLAY_STATUS_LIST" :key="s.key" :value="s.key">{{ s.label }}</option>
            </select>
          </div>
          <div>
            <label class="kt-text-sec mb-1 block text-xs">语言 / 汉化定位</label>
            <select v-model="translationMode" class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]">
              <option value="auto">需要汉化 / 使用译文包</option>
              <option value="official_zh">自带官方中文（仅管理与启动）</option>
            </select>
          </div>
        </div>

        <div class="grid gap-3 sm:grid-cols-2">
          <div>
            <label class="kt-text-sec mb-1 block text-xs">别名（逗号分隔，用于版本识别与搜索）</label>
            <input v-model="aliasesInput" type="text" placeholder="简称、旧译名..." class="kt-border w-full rounded-lg border bg-transparent px-3 py-1.5 text-xs outline-none focus:border-[var(--accent)]" />
          </div>
          <div>
            <label class="kt-text-sec mb-1 block text-xs">隐藏中文检索词（仅用于搜索，界面不显示）</label>
            <input v-model="searchTitleZhInput" type="text" placeholder="自动补全或手动追加俗称（如：黑魂2、牛头人足球）" class="kt-border w-full rounded-lg border bg-transparent px-3 py-1.5 text-xs outline-none focus:border-[var(--accent)]" />
          </div>
          <div class="sm:col-span-2">
            <label class="kt-text-sec mb-1 block text-xs">个人备注</label>
            <input v-model="noteInput" type="text" placeholder="攻略进度、标签备注..." class="kt-border w-full rounded-lg border bg-transparent px-3 py-1.5 text-xs outline-none focus:border-[var(--accent)]" />
          </div>
        </div>

        <div class="flex justify-end pt-1">
          <button
            type="button"
            :disabled="savingMeta"
            class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-xs font-medium disabled:opacity-50"
            @click="handleSaveMeta"
          >
            <Loader2 v-if="savingMeta" class="h-3.5 w-3.5 animate-spin" />
            <Save v-else class="h-3.5 w-3.5" />
            <span>保存作品资料</span>
          </button>
        </div>
      </div>
    </details>

    <!-- 折叠区 2：封面管理与多源在线搜图画廊 -->
    <details
      :open="coverPanelOpen"
      class="kt-surface kt-border rounded-xl border"
      @toggle="coverPanelOpen = ($event.target as HTMLDetailsElement).open"
    >
      <summary class="kt-text-sec flex cursor-pointer select-none items-center justify-between gap-2 px-5 py-3 text-xs font-semibold hover:text-[var(--text-primary)]">
        <span class="flex flex-wrap items-center gap-2">
          <span>封面管理与多源在线搜图（支持页面内直接 Ctrl+V 粘贴图片）</span>
          <span class="kt-elevated kt-border rounded px-1.5 py-0.5 text-[10px] font-medium text-[var(--accent)]">来源：{{ coverSourceLabel }}</span>
        </span>
        <span class="kt-text-muted shrink-0 font-normal">{{ coverPanelOpen ? '点击收起' : '点击展开换图 / 搜图' }}</span>
      </summary>

      <div class="kt-border space-y-4 border-t p-5">
        <div class="flex flex-wrap items-center gap-2 text-xs">
          <button type="button" :disabled="coverBusy" class="kt-border inline-flex items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 hover:bg-[var(--bg-hover)] disabled:opacity-50" @click="handlePickCover">
            <ImageIcon class="h-3.5 w-3.5" /><span>选择本地图片</span>
          </button>
          <button type="button" :disabled="coverBusy" title="在浏览器右键“复制图像”或截图后点此（也可直接按 Ctrl+V）" class="inline-flex items-center justify-center gap-1.5 rounded-lg border border-[var(--accent)]/35 bg-[var(--accent)]/10 px-3 py-1.5 text-[var(--accent)] hover:bg-[var(--accent)]/18 disabled:opacity-50" @click="handlePasteClipboardButton">
            <ClipboardPaste class="h-3.5 w-3.5" /><span>粘贴剪贴板图</span>
          </button>
          <button type="button" :disabled="coverBusy" title="弹出全屏框选遮罩，截取正在运行的游戏标题画面设为手动锁定封面" class="kt-border inline-flex items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 hover:bg-[var(--bg-hover)] disabled:opacity-50" @click="handleCaptureCover">
            <Camera class="h-3.5 w-3.5 text-[var(--emerald)]" /><span>框选截屏设封面</span>
          </button>
          <button type="button" :disabled="coverBusy" class="kt-border inline-flex items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 hover:bg-[var(--bg-hover)] disabled:opacity-50" @click="handleAutoExtractCover">
            <Sparkles class="h-3.5 w-3.5 text-[var(--amber)]" /><span>提取目录/EXE图</span>
          </button>
          <button type="button" :disabled="coverBusy || !(project.cover || project.has_cover)" class="kt-border inline-flex items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 text-[var(--rose)] hover:bg-[var(--rose)]/10 disabled:opacity-40" @click="handleClearCover">
            <Trash2 class="h-3.5 w-3.5" /><span>清除封面</span>
          </button>
          <div class="flex min-w-[220px] flex-1 gap-1.5">
            <input v-model="coverUrlInput" type="text" placeholder="或粘贴任意网页图片 URL..." class="kt-border min-w-0 flex-1 rounded-lg border bg-transparent px-2.5 py-1.5 text-xs outline-none focus:border-[var(--accent)]" @keydown.enter.prevent="handleApplyCoverUrl" />
            <button type="button" :disabled="coverBusy || !coverUrlInput.trim()" class="kt-elevated kt-border inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-40" @click="handleApplyCoverUrl">
              <Link2 class="h-3 w-3" /><span>设为封面</span>
            </button>
          </div>
        </div>

        <CoverScrapeGallery :project="project" @applied="syncFromProject" />
      </div>
    </details>
  </div>
</template>
