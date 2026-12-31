<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  Activity,
  Archive,
  CheckSquare,
  Layers,
  Loader2,
  Play,
  ScanText,
  ShieldCheck,
  SlidersHorizontal,
  Star,
  Trash2,
} from 'lucide-vue-next'
import { getCoverUrl, getTranslationProgress, type ProjectSummary } from '@/api/client'
import { chineseLocalizationLabel, showChineseLocalization, verifiedOfficial } from '@/api/chineseLocalization'
import {
  describeMountResponse,
  getProjectCapabilities,
  getMountUnsupportedReason,
  getProjectDisplayTitle,
  getProjectSubtitle,
  launchMessage,
  launchProject,
  mountProject,
  unmountProject,
  updateProjectMeta,
} from '@/api/projects'
import { openLogsDirectory, reportLaunchFailure } from '@/api/launchHelper'
import CoverImage from '@/components/CoverImage.vue'
import { useAppStore, type WorkbenchTabKey } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{
  project: ProjectSummary
}>()

const emit = defineEmits<{
  deleteProject: [project: ProjectSummary]
}>()

const app = useAppStore()
const toast = useToastStore()

const launching = ref(false)
const togglingMount = ref(false)
const togglingFav = ref(false)

const isOfficialZh = computed(() => verifiedOfficial(props.project.chinese_localization))
const showChinese = computed(() => showChineseLocalization(props.project))
const engineCaps = computed(() => getProjectCapabilities(props.project))

const activeVersionLabel = computed(() => {
  const insts = props.project.installations || []
  const active = insts.find((i) => i.id === props.project.active_installation_id) || insts[0]
  if (!active?.version) return ''
  return active.version.startsWith('v') ? active.version : `v${active.version}`
})

const progress = computed(() => getTranslationProgress(props.project))

const coverageDisplay = computed(() => {
  if (!engineCaps.value.canStaticExtract) return engineCaps.value.tierLabel
  if (progress.value.status) return progress.value.status
  if (!progress.value.total) return props.project.last_extract_at || props.project.extraction_summary ? '0 句' : '未提取'
  return progress.value.pct + '%'
})

const coverageTitle = computed(() => {
  if (!engineCaps.value.canStaticExtract) return engineCaps.value.tierTitle
  const { total, done, status } = progress.value
  if (status) return engineCaps.value.extractionReason || status
  const cacheSize = Number(props.project.cache_size || 0)
  if (!total) {
    if (props.project.last_extract_at || props.project.extraction_summary) {
      return props.project.last_extract_reason || '上次提取未找到原文'
    }
    return cacheSize > 0
      ? `尚未提取原文（当前词库已有 ${cacheSize.toLocaleString()} 条，尚未计算覆盖率）`
      : '尚未提取原文且词库为空'
  }
  return `已翻译 ${done.toLocaleString()} / ${total.toLocaleString()} 句`
})

const launchError = computed(() =>
  app.lastLaunchError?.projectId === props.project.id ? app.lastLaunchError : null
)

function formatHours(sec?: number): string {
  if (!sec || sec <= 0) return '0.0h'
  return `${(sec / 3600).toFixed(1)}h`
}

async function handleLaunch(vanilla = false) {
  launching.value = true
  app.clearLastLaunchError(props.project.id)
  try {
    const res = await launchProject(props.project.id, vanilla ? { vanilla: true } : {})
    if (res.project) app.upsertProject(res.project)
    const title = getProjectDisplayTitle(props.project)
    toast.success(launchMessage(res.result, vanilla ? `已原版启动：${title}` : `已启动：${title}`))
    app.refreshStatus()
  } catch (err) {
    reportLaunchFailure(err, toast, app, '启动游戏失败', props.project.id)
  } finally {
    launching.value = false
  }
}

const canMount = computed(() => engineCaps.value.canMount)

async function handleToggleMount() {
  if (!canMount.value) {
    toast.info(engineCaps.value.drawerNotice)
    return
  }
  const wasInstalled = Boolean(props.project.hook_installed)
  togglingMount.value = true
  try {
    const res = wasInstalled
      ? await unmountProject(props.project.id)
      : await mountProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    const fb = describeMountResponse(res, wasInstalled, props.project.engine)
    if (fb.kind === 'info') toast.info(fb.message)
    else toast.success(fb.message)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '切换挂载状态失败')
  } finally {
    togglingMount.value = false
  }
}

async function handleToggleFavorite() {
  togglingFav.value = true
  try {
    const next = !props.project.favorite
    const res = await updateProjectMeta(props.project.id, { favorite: next })
    if (res.project) app.upsertProject(res.project)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '更新收藏失败')
  } finally {
    togglingFav.value = false
  }
}

function jumpTab(tab: WorkbenchTabKey) {
  app.openWorkbench(props.project.id, tab)
}
</script>

<template>
  <aside
    aria-label="快速启动与作品详情"
    class="kt-bar kt-border hidden w-[292px] shrink-0 flex-col overflow-y-auto border-l lg:flex xl:w-[308px]"
  >
    <!-- 顶部氛围封面头图 -->
    <div class="kt-elevated relative aspect-[7/4] shrink-0 overflow-hidden">
      <CoverImage
        :src="(project.cover || project.has_cover) && app.canLoadCovers ? getCoverUrl(project.id, `${project.updated_at || 0}_${app.coverRev}`) : undefined"
        :alt="getProjectDisplayTitle(project)"
        :engine="project.engine"
        :is-icon="Boolean(project.cover_is_icon)"
        :title-regions="project.cover_evidence?.title_regions"
        :complete="project.cover_contain"
        :target-ratio="7 / 4"
        eager
      />

      <div
        class="absolute inset-0 flex flex-col justify-end bg-gradient-to-t from-black/85 via-black/45 via-35% to-transparent to-65% p-3.5"
      >
        <div class="mb-1 flex items-center gap-1.5">
          <span
            class="rounded bg-black/65 px-1.5 py-0.5 font-mono text-[10.5px] text-slate-200 backdrop-blur-xs"
          >
            {{ project.engine || 'unknown' }}
          </span>
          <span
            v-if="activeVersionLabel"
            class="rounded bg-black/65 px-1.5 py-0.5 font-mono text-[10.5px] text-sky-300 backdrop-blur-xs"
          >
            {{ activeVersionLabel }}
          </span>
          <span
            v-if="project.rj_code"
            class="rounded bg-black/65 px-1.5 py-0.5 font-mono text-[10.5px] text-slate-300 backdrop-blur-xs"
          >
            {{ project.rj_code }}
          </span>
          <button
            type="button"
            :disabled="togglingFav"
            title="切换收藏"
            class="ml-auto rounded bg-black/55 p-1 text-slate-300 hover:text-amber-400"
            @click="handleToggleFavorite"
          >
            <Star
              class="h-3.5 w-3.5"
              :class="project.favorite ? 'fill-amber-400 text-amber-400' : ''"
            />
          </button>
        </div>

        <h2 class="truncate text-sm font-semibold text-white">
          {{ getProjectDisplayTitle(project) }}
        </h2>
        <p v-if="getProjectSubtitle(project)" class="truncate text-[11px] text-slate-300/85">
          {{ getProjectSubtitle(project) }}
        </p>
      </div>
    </div>

    <div class="flex flex-1 flex-col gap-3.5 p-4">
      <!-- 状态感知主操作区 -->
      <div class="flex items-center gap-2">
        <button
          type="button"
          :disabled="launching"
          class="kt-play-btn inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-semibold whitespace-nowrap disabled:opacity-50"
          @click="handleLaunch(false)"
        >
          <Loader2 v-if="launching" class="h-3.5 w-3.5 animate-spin" />
          <Play v-else class="h-3.5 w-3.5 fill-current" />
          <span>{{ project.mount_block_reason ? '原版启动' : '开始游戏' }}</span>
        </button>

        <button
          v-if="!project.mount_block_reason"
          type="button"
          :disabled="launching"
          title="临时卸载补丁启动原版，退出后自动恢复"
          class="kt-elevated kt-border hover:kt-border-strong h-9 shrink-0 rounded-lg border px-2 text-xs font-medium whitespace-nowrap transition-colors"
          @click="handleLaunch(true)"
        >
          原版
        </button>

        <button
          type="button"
          title="进入单游戏管理与工作台"
          class="kt-elevated kt-border hover:kt-border-strong inline-flex h-9 shrink-0 items-center gap-1 rounded-lg border px-2 text-xs font-medium whitespace-nowrap transition-colors"
          @click="jumpTab('overview')"
        >
          <SlidersHorizontal class="h-3.5 w-3.5" />
          <span>管理</span>
        </button>
      </div>

      <!-- 持久化启动失败诊断条（避免 Toast 消失后无报错痕迹） -->
      <div
        v-if="launchError"
        role="alert"
        class="space-y-1.5 rounded-lg border border-[var(--rose)]/35 bg-[var(--rose)]/10 p-2.5 text-xs text-[var(--rose)]"
      >
        <p class="break-words leading-snug">{{ launchError.message }}</p>
        <div class="flex items-center justify-end gap-2">
          <button
            type="button"
            class="rounded border border-current/35 px-2 py-0.5 text-[11px] font-medium hover:bg-current/10"
            @click="openLogsDirectory(launchError.logPath || '')"
          >
            打开日志
          </button>
          <button
            type="button"
            class="text-[11px] opacity-75 hover:opacity-100"
            @click="app.clearLastLaunchError(project.id)"
          >
            关闭
          </button>
        </div>
      </div>

      <div
        v-if="showChinese"
        class="kt-surface kt-border flex items-center gap-2.5 rounded-lg border p-3 text-xs"
      >
        <ShieldCheck class="h-4 w-4 shrink-0 text-[var(--emerald)]" />
        <div>
          <div class="font-medium">{{ chineseLocalizationLabel(project.chinese_localization) }}</div>
          <div class="kt-text-muted text-[11px]">
            {{ project.chinese_localization?.reason || project.chinese_detect_reason }}
            <div v-if="isOfficialZh">默认按原版运行，可在工作台手动提取。</div>
          </div>
        </div>
      </div>

      <div
        v-if="canMount"
        class="kt-surface kt-border flex items-center justify-between gap-3 rounded-lg border p-3"
      >
        <div class="min-w-0">
          <div class="flex items-center gap-1.5 text-xs font-medium">
            <span>非侵入式汉化挂载</span>
            <span
              v-if="project.translation_mode === 'pack_only'"
              class="rounded bg-[var(--accent)]/15 px-1.5 py-0.2 text-[10px] text-[var(--accent)]"
            >
              离线包
            </span>
          </div>
          <div class="kt-text-muted mt-0.5 truncate text-[11px]">
            {{ project.hook_installed ? 'Loader 生效 · 0 原文件改动' : '未挂载 · 以原版运行' }}
          </div>
        </div>

        <button
          type="button"
          role="switch"
          :aria-checked="Boolean(project.hook_installed)"
          :disabled="togglingMount"
          aria-label="切换汉化补丁挂载"
          class="relative h-5.5 w-10 shrink-0 rounded-full border transition-colors disabled:opacity-50"
          :class="
            project.hook_installed
              ? 'border-[var(--emerald)] bg-[var(--emerald)]/30'
              : 'kt-elevated kt-border-strong'
          "
          @click="handleToggleMount"
        >
          <span
            class="absolute top-0.5 left-0.5 h-4 w-4 rounded-full transition-transform"
            :class="
              project.hook_installed
                ? 'translate-x-4.5 bg-[var(--emerald)]'
                : 'bg-[var(--text-muted)]'
            "
          />
        </button>
      </div>

      <div
        v-else
        class="kt-surface kt-border rounded-lg border p-3 text-xs"
      >
        <div class="flex items-center justify-between gap-2 font-medium">
          <span>暂不支持运行期挂载</span>
          <span class="kt-elevated kt-text-sec rounded px-1.5 py-0.5 font-mono text-[10px]">
            {{ engineCaps.tierLabel }}
          </span>
        </div>
        <div class="kt-text-muted mt-0.5 text-[11px]">
          {{ engineCaps.drawerNotice || getMountUnsupportedReason(project.engine) }}
        </div>
        <p v-if="engineCaps.extractionLabel || (engineCaps.engine === 'wolf' && engineCaps.extractionReason)"
          class="kt-text-sec mt-1 line-clamp-3 break-all" :title="engineCaps.extractionReason">
          {{ engineCaps.extractionLabel }} {{ engineCaps.extractionReason }}
        </p>
      </div>

      <!-- 三格等宽指标 -->
      <div class="grid grid-cols-3 gap-2 text-center">
        <div class="kt-surface kt-border rounded-lg border p-2">
          <div class="font-mono text-sm font-semibold tabular-nums">
            {{ formatHours(project.play_seconds) }}
          </div>
          <div class="kt-text-muted text-[10.5px]">游玩时长</div>
        </div>
        <div class="kt-surface kt-border rounded-lg border p-2" :title="coverageTitle">
          <div class="font-mono text-sm font-semibold tabular-nums text-[var(--accent)]">
            {{ coverageDisplay }}
          </div>
          <div class="kt-text-muted text-[10.5px]">{{ engineCaps.canStaticExtract ? '汉化覆盖' : '翻译方式' }}</div>
        </div>
        <div class="kt-surface kt-border rounded-lg border p-2">
          <div class="font-mono text-sm font-semibold tabular-nums">
            {{ project.installations?.length || project.version_count || 1 }}
          </div>
          <div class="kt-text-muted text-[10.5px]">纳管版本</div>
        </div>
      </div>

      <!-- 直达单游戏页 5 个平铺模块 -->
      <div class="space-y-1.5">
        <div class="kt-text-muted text-[11px] font-medium">直达工作台模块（或双击卡片）</div>
        <div class="grid grid-cols-2 gap-1.5">
          <button
            type="button"
            class="kt-surface kt-border hover:kt-border-strong inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-2 text-left text-xs transition-colors"
            @click="jumpTab('overview')"
          >
            <Layers class="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
            <span class="truncate">概览与版本</span>
          </button>

            <button
              type="button"
              class="kt-surface kt-border hover:kt-border-strong inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-2 text-left text-xs transition-colors"
              @click="jumpTab('pipeline')"
            >
              <Activity class="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
              <span class="truncate">翻译流水线</span>
            </button>
            <button
              type="button"
              class="kt-surface kt-border hover:kt-border-strong inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-2 text-left text-xs transition-colors"
              @click="jumpTab('proofread')"
            >
              <CheckSquare class="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
              <span class="truncate">校对工作台</span>
            </button>
            <button
              type="button"
              class="kt-surface kt-border hover:kt-border-strong inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-2 text-left text-xs transition-colors"
              @click="jumpTab('ocr')"
            >
              <ScanText class="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
              <span class="truncate">图片 OCR</span>
            </button>

          <button
            type="button"
            class="kt-surface kt-border hover:kt-border-strong inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-2 text-left text-xs transition-colors"
            @click="jumpTab('export')"
          >
            <Archive class="h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
            <span class="truncate">导出与存档</span>
          </button>
        </div>
      </div>

      <div class="mt-auto space-y-2 pt-2">
        <div
          v-if="project.game_dir"
          :title="project.game_dir"
          class="kt-text-muted truncate font-mono text-[11px]"
        >
          {{ project.game_dir }}
        </div>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[11px] text-[var(--rose)] hover:bg-[var(--rose)]/10"
          @click="emit('deleteProject', project)"
        >
          <Trash2 class="h-3 w-3" />
          <span>移入回收站</span>
        </button>
      </div>
    </div>
  </aside>
</template>
