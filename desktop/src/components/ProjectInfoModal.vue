<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, computed, watch } from 'vue'
import {
  ArrowUpCircle,
  FilePlus2,
  FolderOpen,
  Image as ImageIcon,
  Loader2,
  Save,
  Sparkles,
  Star,
  Trash2,
  X,
} from 'lucide-vue-next'
import { getCoverUrl, type ProjectSummary } from '@/api/client'
import {
  autoFindProjectCover,
  browsePath,
  deleteProjectCover,
  importMissedTexts,
  setProjectCover,
  updateProjectMeta,
  upgradeProjectVersion,
} from '@/api/projects'
import ProjectLaunchOptionsSection from '@/components/ProjectLaunchOptionsSection.vue'
import ProjectMetadataLookup from '@/components/ProjectMetadataLookup.vue'
import TitleProvenance from '@/components/TitleProvenance.vue'
import ProjectVersionsSection from '@/components/ProjectVersionsSection.vue'
import { upgradeInstallation, verifiedOfficial } from '@/api/chineseLocalization'
import UpgradeDiffPreview from '@/components/UpgradeDiffPreview.vue'
import { PLAY_STATUS_LIST, normalizePlayStatus, type PlayStatusKey } from '@/constants/playStatus'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const emit = defineEmits<{ close: [] }>()

function onEsc(e: KeyboardEvent) {
  if (e.key === 'Escape') emit('close')
}
onMounted(() => window.addEventListener('keydown', onEsc))
onBeforeUnmount(() => window.removeEventListener('keydown', onEsc))

const app = useAppStore()
const toast = useToastStore()

const nameInput = ref(props.project.name || '')
const titleZhInput = ref(props.project.title_zh || '')
const searchTitleZhInput = ref(props.project.search_title_zh || '')
const originalTitleInput = ref(props.project.original_title || '')
const aliasesInput = ref((props.project.aliases || []).join(', '))
const noteInput = ref(props.project.note || '')
const playStatus = ref<PlayStatusKey>(normalizePlayStatus(props.project.play_status))
const favorite = ref(Boolean(props.project.favorite))

const newGameDir = ref('')
const migrateSaves = ref(true)
const officialTarget = computed(() => verifiedOfficial(
  upgradeInstallation(props.project, newGameDir.value)?.chinese_localization,
))
const autoExtract = ref(true)
const autoTranslate = ref(true)
const autoMount = ref(true)
watch(officialTarget, (official) => {
  autoExtract.value = autoTranslate.value = autoMount.value = !official
}, { immediate: true })

const savingMeta = ref(false)
const coverBusy = ref(false)
const upgrading = ref(false)
const importingMissed = ref(false)

function syncFromProject(p: ProjectSummary) {
  nameInput.value = p.name || ''
  titleZhInput.value = p.title_zh || ''
  searchTitleZhInput.value = p.search_title_zh || ''
  originalTitleInput.value = p.original_title || ''
  aliasesInput.value = (p.aliases || []).join(', ')
}

async function handleSaveMeta() {
  if (!nameInput.value.trim() && !titleZhInput.value.trim()) {
    toast.info('游戏标题不能为空')
    return
  }
  savingMeta.value = true
  try {
    const aliases = aliasesInput.value
      .split(/[,，\n]+/)
      .map((x) => x.trim())
      .filter(Boolean)
    const res = await updateProjectMeta(props.project.id, {
      name: (nameInput.value.trim() || titleZhInput.value.trim()),
      ...(titleZhInput.value !== (props.project.title_zh || '') && { title_zh: titleZhInput.value.trim() }),
      ...(searchTitleZhInput.value !== (props.project.search_title_zh || '') && {
        search_title_zh: searchTitleZhInput.value.trim(),
      }),
      original_title: originalTitleInput.value.trim(),
      aliases,
      note: noteInput.value,
      play_status: playStatus.value,
      favorite: favorite.value,
    })
    if (res.project) app.upsertProject(res.project)
    toast.success('游戏信息已保存')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingMeta.value = false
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
    toast.error(err instanceof Error ? err.message : '设置封面失败')
  } finally {
    coverBusy.value = false
  }
}

async function handleAutoCover() {
  coverBusy.value = true
  try {
    const res = await autoFindProjectCover(props.project.id)
    if (res.project) app.upsertProject(res.project)
    app.bumpCoverRev()
    toast.success('已自动匹配并更新封面')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '自动找封面失败')
  } finally {
    coverBusy.value = false
  }
}

async function handleDeleteCover() {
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

async function handlePickNewVersionDir() {
  try {
    const picked = await browsePath('folder')
    if (picked.path) newGameDir.value = picked.path
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '选择目录失败')
  }
}

async function handleUpgradeVersion() {
  if (!newGameDir.value.trim()) {
    toast.info('请先选择新版游戏目录')
    return
  }
  upgrading.value = true
  try {
    const res = await upgradeProjectVersion(props.project.id, {
      new_game_dir: newGameDir.value.trim(),
      migrate_saves: migrateSaves.value,
      auto_extract: autoExtract.value,
      auto_translate: props.project.engine !== 'wolf' && autoExtract.value && autoTranslate.value,
      auto_mount: props.project.engine !== 'wolf' && autoExtract.value && autoMount.value,
    })
    if (res?.warning) {
      toast.info(res.warning)
    }
    toast.success('已启动跨版本升级任务（保留旧词库并迁移存档），请到「任务中心」查看进度')
    await app.refreshStatus()
    emit('close')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动版本升级失败')
  } finally {
    upgrading.value = false
  }
}

async function handleImportMissed() {
  importingMissed.value = true
  try {
    const res = await importMissedTexts(props.project.id)
    if (res.project) app.upsertProject(res.project)
    const count = res.result.imported || 0
    if (count > 0) {
      toast.success(`已导入 ${count} 条运行期漏翻文本，可前往「翻译流水线」补充翻译`)
    } else {
      toast.info(res.result.note || '没有发现新的运行期漏翻文本')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '导入漏翻失败')
  } finally {
    importingMissed.value = false
  }
}
</script>

<template>
  <div
    class="fixed inset-0 z-40 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[1px]"
    @click.self="emit('close')"
  >
    <div class="kt-surface kt-border flex max-h-[85vh] w-full max-w-2xl flex-col rounded-xl border shadow-2xl">
      <div class="kt-border flex items-center justify-between border-b px-5 py-3.5">
        <h3 class="text-sm font-semibold">游戏信息、封面与版本升级</h3>
        <button
          type="button"
          class="kt-text-muted hover:text-[var(--text-primary)]"
          @click="emit('close')"
        >
          <X class="h-4 w-4" />
        </button>
      </div>

      <div class="space-y-6 overflow-y-auto p-5">
        <!-- 1. 元数据与游玩状态 -->
        <section class="space-y-3">
          <div class="flex items-center justify-between">
            <h4 class="text-xs font-semibold uppercase tracking-wider text-zinc-500">基本信息</h4>
            <button
              type="button"
              class="inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition-colors"
              :class="
                favorite
                  ? 'border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-400'
                  : 'kt-border kt-text-sec hover:bg-[var(--bg-hover)]'
              "
              @click="handleToggleFavorite"
            >
              <Star class="h-3.5 w-3.5" :class="{ 'fill-current': favorite }" />
              <span>{{ favorite ? '已收藏' : '加入收藏' }}</span>
            </button>
          </div>

          <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label class="space-y-1 text-xs">
              <span class="text-zinc-500">中文译名（优先显示）</span>
              <TitleProvenance v-if="project.title_zh && titleZhInput === project.title_zh" :item="project" />
              <input
                v-model="titleZhInput"
                type="text"
                placeholder="例如：猩红法则"
                class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]"
              />
            </label>

            <label class="space-y-1 text-xs">
              <span class="text-zinc-500">作品原名</span>
              <input
                v-model="originalTitleInput"
                type="text"
                placeholder="例如：Scarlet Law"
                class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]"
              />
            </label>

            <label class="space-y-1 text-xs">
              <span class="text-zinc-500">默认标题</span>
              <input
                v-model="nameInput"
                type="text"
                class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]"
              />
            </label>

            <label class="space-y-1 text-xs">
              <span class="text-zinc-500">别名（用于多版本识别，逗号分隔）</span>
              <input
                v-model="aliasesInput"
                type="text"
                placeholder="ScarletLaw, 【PC】Scarlet Law"
                class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
              />
            </label>

            <label class="space-y-1 text-xs">
              <span class="text-zinc-500">游玩状态</span>
              <select
                v-model="playStatus"
                class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]"
              >
                <option v-for="st in PLAY_STATUS_LIST" :key="st.key" :value="st.key">
                  {{ st.label }}
                </option>
              </select>
            </label>

            <label class="space-y-1 text-xs sm:col-span-2">
              <span class="text-zinc-500">隐藏中文检索词（仅用于搜索，界面不显示）</span>
              <input v-model="searchTitleZhInput" type="text" placeholder="自动补全或手动追加俗称（如：黑魂2、牛头人足球）" class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-xs outline-none focus:border-[var(--accent)]" />
            </label>

            <label class="space-y-1 text-xs sm:col-span-2">
              <span class="text-zinc-500">游玩备注 / 攻略提示</span>
              <textarea
                v-model="noteInput"
                rows="2"
                placeholder="例如：攻略顺序、真结局触发条件、密码记录..."
                class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
              />
            </label>
          </div>

          <div class="flex justify-end">
            <button
              type="button"
              :disabled="savingMeta"
              class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium disabled:opacity-50"
              @click="handleSaveMeta"
            >
              <Loader2 v-if="savingMeta" class="h-3.5 w-3.5 animate-spin" />
              <Save v-else class="h-3.5 w-3.5" />
              <span>保存信息</span>
            </button>
          </div>
        </section>

        <!-- 2. 多源元数据刮削（本地库 / DLsite / Bangumi / VNDB） -->
        <ProjectMetadataLookup :project="project" @applied="syncFromProject" />

        <!-- 3. 多版本安装管理 -->
        <ProjectVersionsSection :project="project" />

        <!-- 3.5 启动参数、原版启动与目录迁移 -->
        <ProjectLaunchOptionsSection :project="project" />

        <!-- 3. 封面管理 -->
        <section class="kt-border space-y-3 border-t pt-5">
          <h4 class="text-xs font-semibold uppercase tracking-wider kt-text-sec">封面管理</h4>
          <div class="flex flex-wrap items-center gap-4">
            <div class="kt-elevated kt-border h-20 w-28 shrink-0 overflow-hidden rounded-lg border">
              <img
                v-if="project.cover"
                :src="getCoverUrl(project.id, app.coverRev)"
                :alt="project.name"
                class="h-full w-full object-cover"
              />
              <div v-else class="flex h-full w-full items-center justify-center text-zinc-400">
                <ImageIcon class="h-6 w-6" />
              </div>
            </div>

            <div class="flex flex-wrap items-center gap-2">
              <button
                type="button"
                :disabled="coverBusy"
                class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
                @click="handlePickCover"
              >
                <FolderOpen class="h-3.5 w-3.5" />
                <span>选择本地图片</span>
              </button>
              <button
                type="button"
                :disabled="coverBusy"
                class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
                @click="handleAutoCover"
              >
                <Sparkles class="h-3.5 w-3.5 text-[var(--accent)]" />
                <span>自动搜寻封面</span>
              </button>
              <button
                v-if="project.cover"
                type="button"
                :disabled="coverBusy"
                class="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/30 px-3 py-1.5 text-xs text-rose-600 hover:bg-rose-500/10 disabled:opacity-50 dark:text-rose-400"
                @click="handleDeleteCover"
              >
                <Trash2 class="h-3.5 w-3.5" />
                <span>清除封面</span>
              </button>
            </div>
          </div>
        </section>

        <!-- 3. 跨版本升级 & 运行期漏翻 -->
        <section class="kt-border space-y-3 border-t pt-5">
          <div class="flex items-center justify-between gap-2">
            <div>
              <h4 class="text-xs font-semibold uppercase tracking-wider text-zinc-500">跨版本升级与补漏</h4>
              <p class="mt-0.5 text-xs text-zinc-400">
                游戏更新新版本时，指向新版目录即可无损继承旧词库并自动迁移存档
              </p>
            </div>
            <button
              type="button"
              :disabled="importingMissed"
              class="kt-border inline-flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
              @click="handleImportMissed"
            >
              <Loader2 v-if="importingMissed" class="h-3.5 w-3.5 animate-spin" />
              <FilePlus2 v-else class="h-3.5 w-3.5 text-[var(--accent)]" />
              <span>导入运行期漏翻</span>
            </button>
          </div>

          <div class="flex gap-2">
            <input
              v-model="newGameDir"
              type="text"
              placeholder="选择或粘贴新版游戏目录路径"
              class="kt-elevated kt-border min-w-0 flex-1 rounded-lg border px-3 py-1.5 font-mono text-xs outline-none focus:border-[var(--accent)]"
            />
            <button
              type="button"
              class="kt-border rounded-lg border px-3 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
              @click="handlePickNewVersionDir"
            >
              浏览目录
            </button>
          </div>

          <UpgradeDiffPreview :project-id="project.id" :new-game-dir="newGameDir" />

          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="flex flex-wrap items-center gap-4 text-xs text-zinc-600 dark:text-zinc-300">
              <label class="flex cursor-pointer items-center gap-1.5">
                <input v-model="migrateSaves" type="checkbox" class="accent-[var(--accent)]" />
                <span>迁移存档</span>
              </label>
              <label class="inline-flex items-center gap-1.5">
                <input v-model="autoExtract" type="checkbox" class="accent-[var(--accent)]" />
                <span>自动提取新版原文</span>
              </label>
              <span v-if="project.engine === 'wolf'">升级后请在翻译流水线选择源语言并重新提取。</span>
              <label v-else class="flex cursor-pointer items-center gap-1.5">
                <input v-model="autoTranslate" :disabled="!autoExtract" type="checkbox" class="accent-[var(--accent)]" />
                <span>增量翻译新增文本</span>
              </label>
              <label v-if="project.engine !== 'wolf'" class="flex cursor-pointer items-center gap-1.5">
                <input v-model="autoMount" :disabled="!autoExtract" type="checkbox" class="accent-[var(--accent)]" />
                <span>升级后自动挂载</span>
              </label>
            </div>

            <button
              type="button"
              :disabled="upgrading || !newGameDir.trim()"
              class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium disabled:opacity-50"
              @click="handleUpgradeVersion"
            >
              <Loader2 v-if="upgrading" class="h-3.5 w-3.5 animate-spin" />
              <ArrowUpCircle v-else class="h-3.5 w-3.5" />
              <span>开始版本升级</span>
            </button>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>
