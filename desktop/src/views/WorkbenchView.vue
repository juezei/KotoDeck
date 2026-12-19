<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  ArrowLeft,
  Gamepad2,
  Languages,
  Loader2,
  Play,
  Plug,
  Star,
  Unplug,
} from 'lucide-vue-next'
import { getCoverUrl, type ProjectSummary } from '@/api/client'
import {
  formatInstallLabel,
  getProjectDisplayTitle,
  launchProject,
  manageProjectInstallations,
  mountProject,
  unmountProject,
  updateProjectMeta,
} from '@/api/projects'
import ProjectHealthModal from '@/components/ProjectHealthModal.vue'
import {
  PLAY_STATUS_LIST,
  normalizePlayStatus,
  type PlayStatusKey,
} from '@/constants/playStatus'
import DetailHealthTab from '@/views/detail/DetailHealthTab.vue'
import DetailOverviewTab from '@/views/detail/DetailOverviewTab.vue'
import DetailVersionsTab from '@/views/detail/DetailVersionsTab.vue'
import TabDict from '@/views/workbench/TabDict.vue'
import TabExport from '@/views/workbench/TabExport.vue'
import TabMeta from '@/views/workbench/TabMeta.vue'
import TabOcr from '@/views/workbench/TabOcr.vue'
import TabPipeline from '@/views/workbench/TabPipeline.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()

type DetailTabKey = 'overview' | 'versions' | 'health'
type TranslateTabKey = 'pipeline' | 'dict' | 'meta' | 'ocr' | 'export'

const activeDetailTab = ref<DetailTabKey>('overview')
const activeTranslateTab = ref<TranslateTabKey>('pipeline')
const launching = ref(false)
const togglingMount = ref(false)
const updatingStatus = ref(false)
const switchingVersion = ref(false)
const showHealthModal = ref(false)

const detailTabs: { key: DetailTabKey; label: string }[] = [
  { key: 'overview', label: '封面与资料' },
  { key: 'versions', label: '多版本与启动' },
  { key: 'health', label: '存档、体检与维护' },
]

const translateTabs: { key: TranslateTabKey; label: string }[] = [
  { key: 'pipeline', label: '翻译流水线' },
  { key: 'dict', label: '词典校对' },
  { key: 'meta', label: '人设与术语' },
  { key: 'ocr', label: '图片 OCR' },
  { key: 'export', label: '导出工具' },
]

const isOfficialZh = computed(() => props.project.translation_mode === 'official_zh')

const detailSecondaryItems = computed(() => {
  const p = props.project
  const main = getProjectDisplayTitle(p).trim().toLowerCase()
  const zh = (p.title_zh || '').trim()
  const orig = (p.original_title || '').trim()
  const dirName = (p.name || '').trim()
  const dev = (p.developer || '').trim()
  const items: Array<{ label: string; value: string; highlight?: boolean }> = []
  if (zh && zh.toLowerCase() !== main) {
    items.push({ label: '中文名', value: zh, highlight: true })
  }
  if (orig && orig.toLowerCase() !== main && orig.toLowerCase() !== zh.toLowerCase()) {
    items.push({ label: '原名', value: orig })
  }
  if (
    dirName &&
    dirName.toLowerCase() !== main &&
    dirName.toLowerCase() !== zh.toLowerCase() &&
    dirName.toLowerCase() !== orig.toLowerCase()
  ) {
    items.push({ label: '目录名', value: dirName })
  }
  if (dev) {
    items.push({ label: '社团/开发商', value: dev })
  }
  return items
})

const currentStatus = computed<PlayStatusKey>(() =>
  normalizePlayStatus(props.project.play_status)
)

const progressPct = computed(() => {
  const total = Number(props.project.total_lines || 0)
  const done = Number(props.project.translated_lines || 0)
  if (!total) return 0
  return Math.min(100, Math.round((done / total) * 100))
})

function formatHours(sec?: number): string {
  if (!sec || sec <= 0) return '0.0 小时'
  return `${(sec / 3600).toFixed(1)} 小时`
}

async function handleSwitchVersion(ev: Event) {
  const installId = (ev.target as HTMLSelectElement).value
  if (!installId) return
  switchingVersion.value = true
  try {
    const res = await manageProjectInstallations(props.project.id, {
      action: 'activate',
      install_id: installId,
    })
    if (res.project) app.upsertProject(res.project)
    toast.success('已切换当前运行版本目录')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '切换版本失败')
  } finally {
    switchingVersion.value = false
  }
}

async function handleStatusChange(ev: Event) {
  const val = (ev.target as HTMLSelectElement).value as PlayStatusKey
  updatingStatus.value = true
  try {
    const res = await updateProjectMeta(props.project.id, { play_status: val })
    if (res.project) app.upsertProject(res.project)
    const label = PLAY_STATUS_LIST.find((x) => x.key === val)?.label || val
    toast.success(`游玩状态已设为「${label}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '更新状态失败')
  } finally {
    updatingStatus.value = false
  }
}

async function handleLaunch(vanilla = false) {
  launching.value = true
  try {
    const res = await launchProject(props.project.id, vanilla ? { vanilla: true } : {})
    if (res.project) app.upsertProject(res.project)
    const title = getProjectDisplayTitle(props.project)
    toast.success(vanilla ? `已原版启动：${title}` : `已启动：${title}`)
    app.refreshStatus()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动游戏失败')
  } finally {
    launching.value = false
  }
}

async function handleToggleMount() {
  togglingMount.value = true
  try {
    const res = props.project.hook_installed
      ? await unmountProject(props.project.id)
      : await mountProject(props.project.id)
    if (res.project) app.upsertProject(res.project)
    toast.success(res.project?.hook_installed ? '已挂载汉化补丁' : '已卸载还原')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '挂载操作失败')
  } finally {
    togglingMount.value = false
  }
}
</script>

<template>
  <div class="space-y-4">
    <!-- 顶部返回 + 一级双大菜单切换条 -->
    <div class="flex flex-wrap items-center justify-between gap-3">
      <button
        type="button"
        class="inline-flex items-center gap-1.5 text-xs text-zinc-500 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
        @click="app.backToLibrary()"
      >
        <ArrowLeft class="h-3.5 w-3.5" />
        <span>返回游戏库</span>
      </button>

      <!-- 一级双大菜单：自带中文游戏自动隐藏翻译工作台，保持极简纯粹 -->
      <div
        v-if="!isOfficialZh"
        class="inline-flex rounded-xl border border-zinc-200 bg-zinc-100 p-1 dark:border-white/10 dark:bg-zinc-900"
      >
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-xs font-medium transition-colors"
          :class="
            app.workbenchSection === 'detail'
              ? 'bg-white text-indigo-600 shadow-xs dark:bg-indigo-600 dark:text-white'
              : 'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100'
          "
          @click="app.workbenchSection = 'detail'"
        >
          <Gamepad2 class="h-3.5 w-3.5" />
          <span>游戏详情</span>
        </button>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-xs font-medium transition-colors"
          :class="
            app.workbenchSection === 'translate'
              ? 'bg-white text-indigo-600 shadow-xs dark:bg-indigo-600 dark:text-white'
              : 'text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100'
          "
          @click="app.workbenchSection = 'translate'"
        >
          <Languages class="h-3.5 w-3.5" />
          <span>翻译工作台</span>
        </button>
      </div>
    </div>

    <!-- 紧凑高频操作横幅 -->
    <div class="flex flex-wrap items-center gap-4 rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
      <button
        type="button"
        title="查看封面与资料"
        class="h-16 w-22 shrink-0 overflow-hidden rounded-lg border border-zinc-200 bg-zinc-100 transition-opacity hover:opacity-85 dark:border-white/10 dark:bg-zinc-800"
        @click="app.workbenchSection = 'detail'; activeDetailTab = 'overview'"
      >
        <img
          v-if="project.cover || project.has_cover"
          :src="getCoverUrl(project.id, `${project.updated_at || 0}_${app.coverRev}`)"
          :alt="project.name"
          class="h-full w-full object-cover"
        />
        <div v-else class="flex h-full w-full items-center justify-center text-zinc-400">
          <Gamepad2 class="h-6 w-6" :stroke-width="1.5" />
        </div>
      </button>

      <div class="min-w-0 flex-1 space-y-1.5">
        <div class="flex flex-wrap items-center gap-2">
          <h1 class="truncate text-lg font-bold tracking-tight text-zinc-950 dark:text-white">
            {{ getProjectDisplayTitle(project) }}
          </h1>
          <Star v-if="project.favorite" class="h-3.5 w-3.5 shrink-0 fill-amber-400 text-amber-400" />
          <span class="rounded-md bg-zinc-100 px-2 py-0.5 font-mono text-[11px] text-zinc-600 dark:bg-white/10 dark:text-zinc-300">
            {{ project.engine }}
          </span>
          <span v-if="project.rj_code" class="rounded-md bg-indigo-500/10 px-2 py-0.5 font-mono text-[11px] text-indigo-600 dark:text-indigo-300">
            {{ project.rj_code }}
          </span>
          <select
            v-if="(project.installations?.length || 0) > 1"
            :value="project.active_installation_id"
            :disabled="switchingVersion"
            aria-label="切换版本"
            class="max-w-[200px] rounded-md border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 font-mono text-xs text-indigo-700 outline-none focus:border-indigo-500 disabled:opacity-50 dark:text-indigo-300"
            @change="handleSwitchVersion"
          >
            <option v-for="inst in project.installations" :key="inst.id" :value="inst.id">
              {{ formatInstallLabel(inst) }}
            </option>
          </select>
          <span
            v-else-if="project.installations?.[0]?.version"
            class="rounded-md bg-indigo-500/10 px-2 py-0.5 font-mono text-[11px] text-indigo-600 dark:text-indigo-300"
          >
            v{{ project.installations[0].version }}
          </span>
          <span
            v-if="project.translation_mode === 'official_zh'"
            class="rounded-md bg-emerald-500/15 px-2 py-0.5 text-[11px] text-emerald-600 dark:text-emerald-400"
          >
            自带官中
          </span>
          <select
            :value="currentStatus"
            :disabled="updatingStatus"
            aria-label="游玩状态"
            class="rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-xs text-zinc-700 outline-none focus:border-indigo-500 disabled:opacity-50 dark:border-white/10 dark:bg-zinc-950 dark:text-zinc-200"
            @change="handleStatusChange"
          >
            <option v-for="st in PLAY_STATUS_LIST" :key="st.key" :value="st.key">
              {{ st.label }}
            </option>
          </select>
        </div>
        <div
          v-if="detailSecondaryItems.length > 0"
          class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-zinc-500 dark:text-zinc-400"
        >
          <span
            v-for="it in detailSecondaryItems"
            :key="it.label"
            :class="it.highlight ? 'font-medium text-indigo-600 dark:text-indigo-300' : ''"
          >
            <span class="opacity-70">{{ it.label }}：</span>{{ it.value }}
          </span>
        </div>
        <p class="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-xs tabular-nums text-zinc-500 dark:text-zinc-400">
          <span>游玩时长：{{ formatHours(project.play_seconds) }}</span>
          <template v-if="isOfficialZh">
            <span v-if="project.chinese_detect_reason">·</span>
            <span v-if="project.chinese_detect_reason" class="text-emerald-600 dark:text-emerald-400">
              {{ project.chinese_detect_reason }}
            </span>
          </template>
          <template v-else>
            <span>·</span>
            <span>翻译进度：{{ progressPct }}%</span>
            <span>·</span>
            <span :class="project.hook_installed ? 'text-emerald-600 dark:text-emerald-400' : ''">
              挂载：{{ project.hook_installed ? '已挂载' : '未挂载' }}
            </span>
          </template>
        </p>
      </div>

      <!-- 仅保留最核心启动与挂载按钮，告别杂乱 -->
      <div class="flex items-center gap-2">
        <button
          type="button"
          :disabled="launching"
          class="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
          @click="handleLaunch(false)"
        >
          <Loader2 v-if="launching" class="h-4 w-4 animate-spin" />
          <Play v-else class="h-4 w-4" />
          <span>开始游戏</span>
        </button>

        <button
          v-if="!isOfficialZh"
          type="button"
          :disabled="launching"
          title="不挂载汉化补丁直接启动原版游戏（退出后自动恢复原挂载状态）"
          class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-3 py-2 text-xs text-zinc-600 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
          @click="handleLaunch(true)"
        >
          <span>原版启动</span>
        </button>

        <button
          v-if="project.engine !== 'generic' && !isOfficialZh"
          type="button"
          :disabled="togglingMount"
          class="inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-2 text-sm font-medium disabled:opacity-50"
          :class="
            project.hook_installed
              ? 'border-rose-500/30 text-rose-600 hover:bg-rose-500/10 dark:text-rose-400'
              : 'border-zinc-200 text-zinc-700 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-200 dark:hover:bg-white/5'
          "
          @click="handleToggleMount"
        >
          <Loader2 v-if="togglingMount" class="h-4 w-4 animate-spin" />
          <Unplug v-else-if="project.hook_installed" class="h-4 w-4" />
          <Plug v-else class="h-4 w-4" />
          <span>{{ project.hook_installed ? '卸载还原' : '一键挂载' }}</span>
        </button>
      </div>
    </div>

    <!-- 一级菜单 A：游戏详情（自带官中游戏始终处于此模式） -->
    <template v-if="isOfficialZh || app.workbenchSection === 'detail'">
      <div class="flex items-center gap-1 border-b border-zinc-200 dark:border-white/10">
        <button
          v-for="tab in detailTabs"
          :key="tab.key"
          type="button"
          class="-mb-px border-b-2 px-4 py-2.5 text-sm transition-colors"
          :class="
            activeDetailTab === tab.key
              ? 'border-indigo-500 font-medium text-indigo-600 dark:text-indigo-400'
              : 'border-transparent text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200'
          "
          @click="activeDetailTab = tab.key"
        >
          {{ tab.label }}
        </button>
      </div>

      <DetailOverviewTab v-if="activeDetailTab === 'overview'" :project="project" />
      <DetailVersionsTab v-else-if="activeDetailTab === 'versions'" :project="project" />
      <DetailHealthTab v-else-if="activeDetailTab === 'health'" :project="project" @open-health="showHealthModal = true" />
    </template>

    <!-- 一级菜单 B：翻译工作台及其 5 个细分页签 -->
    <template v-else>
      <div class="flex items-center gap-1 border-b border-zinc-200 dark:border-white/10">
        <button
          v-for="tab in translateTabs"
          :key="tab.key"
          type="button"
          class="-mb-px border-b-2 px-4 py-2.5 text-sm transition-colors"
          :class="
            activeTranslateTab === tab.key
              ? 'border-indigo-500 font-medium text-indigo-600 dark:text-indigo-400'
              : 'border-transparent text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200'
          "
          @click="activeTranslateTab = tab.key"
        >
          {{ tab.label }}
        </button>
      </div>

      <TabPipeline v-if="activeTranslateTab === 'pipeline'" :project="project" />
      <TabDict v-else-if="activeTranslateTab === 'dict'" :project="project" />
      <TabMeta v-else-if="activeTranslateTab === 'meta'" :project="project" />
      <TabOcr v-else-if="activeTranslateTab === 'ocr'" :project="project" />
      <TabExport v-else-if="activeTranslateTab === 'export'" :project="project" />
    </template>

    <ProjectHealthModal
      v-if="showHealthModal"
      :project="project"
      @close="showHealthModal = false"
      @navigate="(t) => {
        showHealthModal = false
        if (t === 'info') {
          app.workbenchSection = 'detail'
          activeDetailTab = 'versions'
        } else if (t === 'saves') {
          app.navigate('saves')
        } else if (t === 'settings') {
          app.openSettingsTab('ui')
        }
      }"
    />
  </div>
</template>
