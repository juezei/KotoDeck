<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ClipboardPaste, Gamepad2, Image as ImageIcon, Link2, Loader2, Save, Sparkles, Star, Trash2 } from 'lucide-vue-next'
import { getCoverUrl, type ProjectSummary } from '@/api/client'
import {
  autoFindProjectCover,
  browsePath,
  deleteProjectCover,
  setProjectCover,
  updateProjectMeta,
} from '@/api/projects'
import { setProjectCoverData, translateLibraryTitles } from '@/api/libraryOrg'
import { PLAY_STATUS_LIST, normalizePlayStatus, type PlayStatusKey } from '@/constants/playStatus'
import { useAppStore } from '@/stores/app'
import CoverImage from '@/components/CoverImage.vue'
import { useToastStore } from '@/stores/toast'
import CoverScrapeGallery from './CoverScrapeGallery.vue'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()

const nameInput = ref('')
const titleZhInput = ref('')
const originalTitleInput = ref('')
const developerInput = ref('')
const rjCodeInput = ref('')
const aliasesInput = ref('')
const noteInput = ref('')
const playStatus = ref<PlayStatusKey>('unplayed')
const translationMode = ref<'auto' | 'official_zh'>('auto')
const favorite = ref(false)

const coverUrlInput = ref('')
const savingMeta = ref(false)
const coverBusy = ref(false)
const translatingTitle = ref(false)

const SOURCE_NAMES: Record<string, string> = {
  game_files: '游戏内置配置',
  local_name: '目录中文名',
  steam: 'Steam 官方简中',
  dlsite: 'DLsite 官方中文',
  bangumi: 'Bangumi 番组计划',
  vndb: 'VNDB 中文条目',
  local: '本地名称库',
  llm: 'AI 玩家社区公认译名',
  google_fallback: '在线译名补全',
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
  originalTitleInput.value = p.original_title || ''
  developerInput.value = p.developer || ''
  rjCodeInput.value = p.rj_code || ''
  aliasesInput.value = (p.aliases || []).join(', ')
  noteInput.value = p.note || ''
  playStatus.value = normalizePlayStatus(p.play_status)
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
      title_zh: titleZhInput.value.trim(),
      original_title: originalTitleInput.value.trim(),
      developer: developerInput.value.trim(),
      rj_code: rjCodeInput.value.trim().toUpperCase(),
      aliases,
      note: noteInput.value,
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
  <div class="space-y-5">
    <div class="grid gap-5 lg:grid-cols-[300px_1fr]">
      <!-- 左栏：高清封面管理卡 -->
      <section class="space-y-3 rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
        <div class="aspect-[16/9] w-full overflow-hidden rounded-lg border border-zinc-200 bg-zinc-100 dark:border-white/10 dark:bg-zinc-800">
          <CoverImage
            v-if="project.cover || project.has_cover"
            :src="getCoverUrl(project.id, `${project.updated_at || 0}_${app.coverRev}`)"
            :alt="project.name"
            :is-icon="Boolean(project.cover_is_icon)"
            :target-ratio="16 / 9"
            icon-size-class="h-20 w-20"
            eager
          />
          <div v-else class="flex h-full w-full flex-col items-center justify-center gap-2 text-zinc-400">
            <Gamepad2 class="h-10 w-10" :stroke-width="1.5" />
            <span class="text-xs">暂无封面（支持 Ctrl+V 直接粘贴图片）</span>
          </div>
        </div>

        <div class="grid grid-cols-2 gap-2 text-xs">
          <button
            type="button"
            :disabled="coverBusy"
            class="inline-flex items-center justify-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
            @click="handlePickCover"
          >
            <ImageIcon class="h-3.5 w-3.5" />
            <span>选择本地图片</span>
          </button>
          <button
            type="button"
            :disabled="coverBusy"
            title="在浏览器右键“复制图像”或截图后点此（也可直接按 Ctrl+V）"
            class="inline-flex items-center justify-center gap-1.5 rounded-lg border border-indigo-500/35 bg-indigo-500/8 px-2.5 py-1.5 text-indigo-600 hover:bg-indigo-500/15 disabled:opacity-50 dark:text-indigo-300"
            @click="handlePasteClipboardButton"
          >
            <ClipboardPaste class="h-3.5 w-3.5" />
            <span>粘贴剪贴板图</span>
          </button>
          <button
            type="button"
            :disabled="coverBusy"
            class="inline-flex items-center justify-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
            @click="handleAutoExtractCover"
          >
            <Sparkles class="h-3.5 w-3.5 text-amber-500" />
            <span>提取目录/EXE图</span>
          </button>
          <button
            type="button"
            :disabled="coverBusy || !(project.cover || project.has_cover)"
            class="inline-flex items-center justify-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-rose-500 hover:bg-rose-500/10 disabled:opacity-40 dark:border-white/10"
            @click="handleClearCover"
          >
            <Trash2 class="h-3.5 w-3.5" />
            <span>清除封面</span>
          </button>
        </div>

        <div class="flex gap-1.5">
          <input
            v-model="coverUrlInput"
            type="text"
            placeholder="或粘贴任意网页图片 URL..."
            class="min-w-0 flex-1 rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1 text-xs outline-none focus:border-indigo-500 dark:border-white/10"
            @keydown.enter.prevent="handleApplyCoverUrl"
          />
          <button
            type="button"
            :disabled="coverBusy || !coverUrlInput.trim()"
            class="inline-flex items-center gap-1 rounded-lg bg-zinc-800 px-2.5 py-1 text-xs text-white hover:bg-zinc-700 disabled:opacity-40 dark:bg-zinc-200 dark:text-zinc-900"
            @click="handleApplyCoverUrl"
          >
            <Link2 class="h-3 w-3" />
            <span>设为封面</span>
          </button>
        </div>
      </section>

      <!-- 右栏：作品资料表单 -->
      <section class="space-y-3 rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-semibold">作品资料与标签</h3>
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition-colors"
            :class="
              favorite
                ? 'border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-400'
                : 'border-zinc-200 text-zinc-500 hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5'
            "
            @click="favorite = !favorite"
          >
            <Star class="h-3.5 w-3.5" :class="favorite ? 'fill-current' : ''" />
            <span>{{ favorite ? '已收藏' : '加入收藏' }}</span>
          </button>
        </div>

        <div class="grid gap-3 sm:grid-cols-2">
          <div>
            <div class="mb-1 flex items-center justify-between gap-2">
              <label class="text-xs text-zinc-500">中文译名（游戏库优先显示）</label>
              <button
                type="button"
                :disabled="translatingTitle"
                title="自动检索 Steam/DLsite/Bangumi 公认译名或调用 AI 生成自然中文名"
                class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-indigo-600 hover:bg-indigo-500/10 disabled:opacity-50 dark:text-indigo-400"
                @click="handleAutoTranslateTitle"
              >
                <Loader2 v-if="translatingTitle" class="h-3 w-3 animate-spin" />
                <Sparkles v-else class="h-3 w-3" />
                <span>{{ translatingTitle ? '获取中...' : '智能获取中文名' }}</span>
              </button>
            </div>
            <input v-model="titleZhInput" type="text" placeholder="例如：冬日狂想曲" class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 text-sm outline-none focus:border-indigo-500 dark:border-white/10" />
          </div>
          <div>
            <label class="mb-1 block text-xs text-zinc-500">日文 / 英文原名</label>
            <input v-model="originalTitleInput" type="text" placeholder="例如：あまえんぼ冬" class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 text-sm outline-none focus:border-indigo-500 dark:border-white/10" />
          </div>
          <div>
            <label class="mb-1 block text-xs text-zinc-500">默认显示名 / 目录简称</label>
            <input v-model="nameInput" type="text" class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 text-sm outline-none focus:border-indigo-500 dark:border-white/10" />
          </div>
          <div class="grid grid-cols-2 gap-2">
            <div>
              <label class="mb-1 block text-xs text-zinc-500">开发商 / 社团</label>
              <input v-model="developerInput" type="text" placeholder="社团名" class="w-full rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1.5 text-sm outline-none focus:border-indigo-500 dark:border-white/10" />
            </div>
            <div>
              <label class="mb-1 block text-xs text-zinc-500">作品号（RJ/VJ）</label>
              <input v-model="rjCodeInput" type="text" placeholder="RJ01234567" class="w-full rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1.5 font-mono text-sm uppercase outline-none focus:border-indigo-500 dark:border-white/10" />
            </div>
          </div>
          <div>
            <label class="mb-1 block text-xs text-zinc-500">游玩状态</label>
            <select v-model="playStatus" class="w-full rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950">
              <option v-for="s in PLAY_STATUS_LIST" :key="s.key" :value="s.key">{{ s.label }}</option>
            </select>
          </div>
          <div>
            <label class="mb-1 block text-xs text-zinc-500">语言 / 汉化定位</label>
            <select v-model="translationMode" class="w-full rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950">
              <option value="auto">需要汉化 / 使用译文包</option>
              <option value="official_zh">自带官方中文（仅管理与启动）</option>
            </select>
          </div>
        </div>

        <div class="grid gap-3 sm:grid-cols-2">
          <div>
            <label class="mb-1 block text-xs text-zinc-500">别名（逗号分隔，用于版本识别与搜索）</label>
            <input v-model="aliasesInput" type="text" placeholder="简称、旧译名..." class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 text-xs outline-none focus:border-indigo-500 dark:border-white/10" />
          </div>
          <div>
            <label class="mb-1 block text-xs text-zinc-500">个人备注</label>
            <input v-model="noteInput" type="text" placeholder="攻略进度、标签备注..." class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 text-xs outline-none focus:border-indigo-500 dark:border-white/10" />
          </div>
        </div>

        <div class="flex justify-end pt-1">
          <button
            type="button"
            :disabled="savingMeta"
            class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            @click="handleSaveMeta"
          >
            <Loader2 v-if="savingMeta" class="h-3.5 w-3.5 animate-spin" />
            <Save v-else class="h-3.5 w-3.5" />
            <span>保存作品资料</span>
          </button>
        </div>
      </section>
    </div>

    <!-- 下半区：可视化大图封面与资料在线搜刮画廊 -->
    <CoverScrapeGallery :project="project" @applied="syncFromProject" />
  </div>
</template>
