<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  Clock,
  Image as ImageIcon,
  Layers,
  Loader2,
  Pencil,
  Play,
  PlugZap,
  RefreshCw,
  Star,
  Unplug,
} from 'lucide-vue-next'
import {
  getCoverUrl,
  comparisonLabel, getProjectTotalLines, getTranslationProgress,
  type ProjectSummary,
} from '@/api/client'
import {
  ENGINE_OPTIONS,
  describeMountResponse,
  formatInstallLabel,
  getProjectCapabilities,
  getEngineDisplayName,
  getProjectDisplayTitle,
  getProjectSubtitle,
  launchMessage,
  launchProject,
  manageProjectInstallations,
  mountProject,
  redetectProjectEngine,
  unmountProject,
  updateProjectMeta,
} from '@/api/projects'
import { openLogsDirectory, reportLaunchFailure } from '@/api/launchHelper'
import CoverImage from '@/components/CoverImage.vue'
import { chineseLocalizationLabel } from '@/api/chineseLocalization'
import { PLAY_STATUS_LIST, normalizePlayStatus, type PlayStatusKey } from '@/constants/playStatus'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{
  project: ProjectSummary
  favorite: boolean
}>()

const emit = defineEmits<{
  'toggle-favorite': []
  'open-meta': []
  'open-cover': []
}>()

const app = useAppStore()
const toast = useToastStore()

const launching = ref(false)
const togglingMount = ref(false)
const switchingInstall = ref(false)
const updatingStatus = ref(false)
const updatingEngine = ref(false)
const redetectingEngine = ref(false)

const installations = computed(() => props.project.installations || [])
const activeInstallId = computed(
  () => props.project.active_installation_id || installations.value[0]?.id || '',
)
const activeInstallLabel = computed(() => {
  const cur = installations.value.find((x) => x.id === activeInstallId.value) || installations.value[0]
  return cur ? formatInstallLabel(cur) : ''
})
const currentPlayStatus = computed<PlayStatusKey>(() => normalizePlayStatus(props.project.play_status))
const canMount = computed(() => getProjectCapabilities(props.project).canMount)

const progressLabel = computed(() => {
  const comparison = comparisonLabel(props.project)
  if (comparison) return comparison
  const caps = getProjectCapabilities(props.project)
  if (caps.comparisonUnknown && !getProjectTotalLines(props.project)) return caps.extractionReason
  if (!caps.canStaticExtract) return caps.tierLabel
  if (caps.extractionLabel) return [caps.tierLabel, caps.extractionLabel].join(' · ')
  const { total, done: translated, pct, status } = getTranslationProgress(props.project)
  if (status) return status
  if (total > 0) {
    if (translated <= 0) {
      return `已提取 ${total.toLocaleString()} 句 · 待翻译`
    }
    return `译文 ${pct}% (${translated.toLocaleString()}/${total.toLocaleString()})`
  }
  return props.project.has_external_translation ? '含汉化包' : '尚未提取文本'
})

function formatHours(sec?: number): string {
  if (!sec || sec <= 0) return '0.0h'
  return `${(sec / 3600).toFixed(1)}h`
}

const launchError = computed(() =>
  app.lastLaunchError?.projectId === props.project.id ? app.lastLaunchError : null
)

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

async function handleToggleMount() {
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
    toast.error(err instanceof Error ? err.message : '挂载操作失败')
  } finally {
    togglingMount.value = false
  }
}

async function handleSwitchVersion(ev: Event) {
  const nextId = (ev.target as HTMLSelectElement).value
  if (!nextId || nextId === activeInstallId.value) return
  switchingInstall.value = true
  try {
    const res = await manageProjectInstallations(props.project.id, {
      action: 'activate',
      install_id: nextId,
    })
    if (res.project) app.upsertProject(res.project)
    toast.success('已切换激活版本')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '切换版本失败')
  } finally {
    switchingInstall.value = false
  }
}

async function handleStatusChange(ev: Event) {
  const next = (ev.target as HTMLSelectElement).value as PlayStatusKey
  updatingStatus.value = true
  try {
    const res = await updateProjectMeta(props.project.id, { play_status: next })
    if (res.project) app.upsertProject(res.project)
    const label = PLAY_STATUS_LIST.find((x) => x.key === next)?.label || next
    toast.success(`游玩状态已设为「${label}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '更新游玩状态失败')
  } finally {
    updatingStatus.value = false
  }
}

async function handleEngineChange(ev: Event) {
  const next = (ev.target as HTMLSelectElement).value
  if (!next || next === props.project.engine) return
  updatingEngine.value = true
  try {
    const res = await updateProjectMeta(props.project.id, { engine: next })
    if (res.project) app.upsertProject(res.project)
    toast.success(`引擎已手动切换为「${getEngineDisplayName(next)}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '修改引擎失败')
  } finally {
    updatingEngine.value = false
  }
}

async function handleRedetectEngine() {
  redetectingEngine.value = true
  try {
    const res = await redetectProjectEngine(props.project.id)
    if (res.project) app.upsertProject(res.project)
    const r = res.result
    if (r.changed) {
      toast.success(`已重新识别为「${r.display_name || getEngineDisplayName(r.detected_engine)}」`)
    } else {
      toast.info(`重新识别结果仍为「${r.display_name || getEngineDisplayName(r.detected_engine)}」，如误判可直接在左侧手动切换`)
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '重新识别引擎失败')
  } finally {
    redetectingEngine.value = false
  }
}
</script>

<template>
  <section class="kt-surface kt-border overflow-hidden rounded-xl border p-5">
    <div class="flex flex-col gap-5 md:flex-row">
      <!-- 左侧高清封面 -->
      <div class="group relative aspect-[16/10] w-full shrink-0 overflow-hidden rounded-lg border kt-border kt-elevated md:w-72">
        <CoverImage
          :src="app.canLoadCovers ? getCoverUrl(project, app.coverRev) : undefined"
          :alt="getProjectDisplayTitle(project)"
          :engine="project.engine"
          :is-icon="Boolean(project.cover_is_icon)"
          :evidence-size="project.cover_evidence"
          :title-regions="project.cover_evidence?.title_regions"
          :complete="project.cover_contain"
          :target-ratio="16 / 10"
          eager
        />
        <button
          type="button"
          class="absolute right-2 bottom-2 inline-flex items-center gap-1 rounded-md bg-black/70 px-2 py-1 text-[11px] font-medium text-white opacity-0 backdrop-blur-xs transition-opacity group-hover:opacity-100 hover:bg-black/85"
          title="更换封面（支持 Ctrl+V 粘贴）"
          @click="emit('open-cover')"
        >
          <ImageIcon class="h-3 w-3" />
          <span>更换封面</span>
        </button>
      </div>

      <!-- 右侧标题、元数据与核心操作区 -->
      <div class="flex min-w-0 flex-1 flex-col justify-between gap-4">
        <div class="space-y-2">
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0">
              <h2 class="truncate text-lg font-bold tracking-tight">
                {{ getProjectDisplayTitle(project) }}
              </h2>
              <p v-if="getProjectSubtitle(project)" class="kt-text-muted mt-0.5 truncate text-xs">
                {{ getProjectSubtitle(project) }}
              </p>
            </div>
            <button
              type="button"
              class="inline-flex shrink-0 items-center gap-1 rounded-lg border px-2.5 py-1 text-xs transition-colors"
              :class="
                favorite
                  ? 'border-[var(--amber)]/40 bg-[var(--amber)]/12 text-[var(--amber)]'
                  : 'kt-border kt-text-sec hover:bg-[var(--bg-hover)]'
              "
              @click="emit('toggle-favorite')"
            >
              <Star class="h-3.5 w-3.5" :class="favorite ? 'fill-current' : ''" />
              <span>{{ favorite ? '已收藏' : '收藏' }}</span>
            </button>
          </div>

          <!-- 元数据徽章条（含引擎手动修正与重新识别逃生口） -->
          <div class="flex flex-wrap items-center gap-2 text-xs">
            <div class="kt-elevated kt-border inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5">
              <select
                :value="project.engine || 'generic'"
                :disabled="updatingEngine || redetectingEngine"
                aria-label="游戏引擎"
                title="引擎识别有误时可直接手动切换"
                class="bg-transparent font-mono text-[11px] outline-none"
                @change="handleEngineChange"
              >
                <option v-for="opt in ENGINE_OPTIONS" :key="opt.key" :value="opt.key">
                  {{ opt.label }}
                </option>
              </select>
              <button
                type="button"
                :disabled="updatingEngine || redetectingEngine"
                title="基于游戏目录重新识别引擎"
                class="kt-text-muted inline-flex items-center gap-0.5 rounded px-1 py-0.2 text-[10.5px] hover:bg-[var(--bg-hover)] hover:text-[var(--accent)] disabled:opacity-50"
                @click="handleRedetectEngine"
              >
                <RefreshCw class="h-3 w-3" :class="{ 'animate-spin': redetectingEngine }" />
                <span>重识</span>
              </button>
            </div>
            <span
              v-if="project.developer"
              class="kt-elevated kt-border kt-text-sec rounded-md border px-2 py-0.5 text-[11px]"
            >
              {{ project.developer }}
            </span>
            <span
              v-if="project.rj_code"
              class="kt-elevated kt-border rounded-md border px-2 py-0.5 font-mono text-[11px] text-[var(--accent)]"
            >
              {{ project.rj_code }}
            </span>
            <span class="kt-text-muted inline-flex items-center gap-1 font-mono text-[11px] tabular-nums">
              <Clock class="h-3 w-3" />
              {{ formatHours(project.play_seconds) }}
            </span>
            <span
              class="rounded-md px-2 py-0.5 text-[11px] font-medium"
              :class="
                canMount && project.hook_installed
                  ? 'bg-[var(--accent)]/15 text-[var(--accent)]'
                  : 'kt-elevated kt-text-sec'
              "
            >
              {{ progressLabel }}
            </span>
            <span class="kt-elevated kt-text-sec rounded-md px-2 py-0.5 text-[11px]">
              {{ chineseLocalizationLabel(project.chinese_localization) }}
            </span>
          </div>

          <p v-if="project.mount_block_reason" class="kt-text-sec text-xs">{{ project.mount_block_reason }}</p>
          <p v-if="project.note" class="kt-text-sec line-clamp-2 text-xs">
            {{ project.note }}
          </p>
        </div>

        <!-- 主操作栏：开始游戏 + 挂载开关 + 版本切换 + 状态切换 -->
        <div class="flex flex-wrap items-center gap-2">
          <button
            type="button"
            :disabled="launching"
            class="kt-play-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-semibold shadow-xs disabled:opacity-60"
            @click="handleLaunch(false)"
          >
            <Loader2 v-if="launching" class="h-3.5 w-3.5 animate-spin" />
            <Play v-else class="h-3.5 w-3.5 fill-current" />
            <span>{{ launching ? '启动中...' : project.mount_block_reason ? '原版启动' : '开始游戏' }}</span>
          </button>

          <button
            v-if="canMount"
            type="button"
            :disabled="togglingMount"
            class="inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition-colors disabled:opacity-50"
            :class="
              project.hook_installed
                ? 'border-[var(--rose)]/35 bg-[var(--rose)]/10 text-[var(--rose)] hover:bg-[var(--rose)]/16'
                : 'border-[var(--emerald)]/40 bg-[var(--emerald)]/10 text-[var(--emerald)] hover:bg-[var(--emerald)]/16'
            "
            @click="handleToggleMount"
          >
            <Loader2 v-if="togglingMount" class="h-3.5 w-3.5 animate-spin" />
            <Unplug v-else-if="project.hook_installed" class="h-3.5 w-3.5" />
            <PlugZap v-else class="h-3.5 w-3.5" />
            <span>{{ project.hook_installed ? '卸载补丁' : '挂载汉化' }}</span>
          </button>

          <label
            v-if="installations.length > 1"
            class="kt-elevated kt-border inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs"
          >
            <Layers class="kt-text-muted h-3.5 w-3.5 shrink-0" />
            <select
              :value="activeInstallId"
              :disabled="switchingInstall"
              class="max-w-[180px] bg-transparent font-mono text-xs outline-none"
              @change="handleSwitchVersion"
            >
              <option v-for="inst in installations" :key="inst.id" :value="inst.id">
                {{ formatInstallLabel(inst) }}
              </option>
            </select>
          </label>
          <span
            v-else-if="activeInstallLabel"
            class="kt-elevated kt-border kt-text-muted inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 font-mono text-[11px]"
          >
            <Layers class="h-3 w-3" />
            {{ activeInstallLabel }}
          </span>

          <select
            :value="currentPlayStatus"
            :disabled="updatingStatus"
            aria-label="游玩状态"
            class="kt-elevated kt-border rounded-lg border px-2.5 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
            @change="handleStatusChange"
          >
            <option v-for="s in PLAY_STATUS_LIST" :key="s.key" :value="s.key">{{ s.label }}</option>
          </select>

          <button
            type="button"
            class="kt-border kt-text-sec ml-auto inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            @click="emit('open-meta')"
          >
            <Pencil class="h-3 w-3" />
            <span>编辑资料</span>
          </button>
        </div>

        <div
          v-if="launchError"
          role="alert"
          class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--rose)]/35 bg-[var(--rose)]/10 px-3 py-2 text-xs text-[var(--rose)]"
        >
          <span class="min-w-0 flex-1 break-words">{{ launchError.message }}</span>
          <div class="flex shrink-0 items-center gap-2">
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
      </div>
    </div>
  </section>
</template>
