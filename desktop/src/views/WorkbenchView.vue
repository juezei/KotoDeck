<script setup lang="ts">
import { computed, provide, ref, watch } from 'vue'
import {
  ArrowLeft,
  Loader2,
  PanelRightClose,
  PanelRightOpen,
  Play,
  Plug,
  ShieldCheck,
  Star,
  Unplug,
} from 'lucide-vue-next'
import { getProjectTotalLines, type ProjectSummary } from '@/api/client'
import {
  describeMountResponse,
  formatInstallLabel,
  getProjectDisplayTitle,
  getProjectSubtitle,
  getProjectCapabilities,
  launchMessage,
  launchProject,
  manageProjectInstallations,
  mountProject,
  unmountProject,
  updateProjectMeta,
} from '@/api/projects'
import {
  PLAY_STATUS_LIST,
  normalizePlayStatus,
  type PlayStatusKey,
} from '@/constants/playStatus'
import { reportLaunchFailure } from '@/api/launchHelper'
import { useAppStore, type WorkbenchTabKey } from '@/stores/app'
import { guideExtractionKey, guideProjectKey, onDictionaryShown, useFirstGuide } from '@/stores/firstGuide'
import WorkbenchGuide from '@/components/WorkbenchGuide.vue'
import { useToastStore } from '@/stores/toast'
import DetailHealthTab from '@/views/detail/DetailHealthTab.vue'
import DetailOverviewTab from '@/views/detail/DetailOverviewTab.vue'
import DetailVersionsTab from '@/views/detail/DetailVersionsTab.vue'
import ProjectSavesCard from '@/views/detail/ProjectSavesCard.vue'
import { namedAsync } from '@/components/asyncView'

const ProjectHealthModal = namedAsync('ProjectHealthModal', () => import('@/components/ProjectHealthModal.vue'))
const TabDict = namedAsync('TabDict', () => import('@/views/workbench/TabDict.vue'))
const TabExport = namedAsync('TabExport', () => import('@/views/workbench/TabExport.vue'))
const TabMeta = namedAsync('TabMeta', () => import('@/views/workbench/TabMeta.vue'))
const TabOcr = namedAsync('TabOcr', () => import('@/views/workbench/TabOcr.vue'))
const TabPipeline = namedAsync('TabPipeline', () => import('@/views/workbench/TabPipeline.vue'))

const props = defineProps<{ project: ProjectSummary }>()

defineEmits<{ toggleOverlay: [] }>()
const guide = useFirstGuide()
provide(onDictionaryShown, () => {
  if (guide.active && getProjectTotalLines(props.project) > 0) {
    guide.viewed.add(guideExtractionKey(props.project))
  }
})
const pipelineMode = ref<'existing' | 'autonomous'>()
watch(() => guideProjectKey(props.project), () => { pipelineMode.value = undefined })
const app = useAppStore()
const toast = useToastStore()

const launching = ref(false)
const showHealthModal = ref(false)
const showMetaDrawer = ref(typeof window === 'undefined' ? true : window.innerWidth >= 768)
const switchingVersion = ref(false)
const updatingStatus = ref(false)
const togglingMount = ref(false)

const isOfficialZh = computed(() => props.project.translation_mode === 'official_zh')
const caps = computed(() => getProjectCapabilities(props.project))

const flattenedTabs = computed<{ key: WorkbenchTabKey; label: string; badge?: string }[]>(() => {
  if (isOfficialZh.value) {
    return [
      { key: 'overview', label: '概览、多版本与启动' },
      { key: 'export', label: '存档、体检与维护' },
    ]
  }
  const total = getProjectTotalLines(props.project)
  return [
    { key: 'overview', label: '1. 概览与启动' },
    {
      key: 'pipeline',
      label: '2. 翻译流水线',
      badge: props.project.translation_mode === 'pack_only' ? '离线包' : undefined,
    },
    {
      key: 'proofread',
      label: '3. 校对工作台',
      badge: total > 0 ? `${total}` : undefined,
    },
    { key: 'ocr', label: '4. 图片 OCR' },
    { key: 'export', label: '5. 导出与存档' },
  ]
})

watch(
  isOfficialZh,
  (official) => {
    if (official && app.workbenchTab !== 'overview' && app.workbenchTab !== 'export') {
      app.workbenchTab = 'overview'
    }
  },
  { immediate: true }
)

const currentStatus = computed<PlayStatusKey>(() => normalizePlayStatus(props.project.play_status))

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
    toast.success(launchMessage(res.result, vanilla ? `已原版启动：${title}` : `已启动：${title}`))
    app.refreshStatus()
  } catch (err) {
    reportLaunchFailure(err, toast, app, '启动游戏失败')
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
    if (res.project) {
      app.upsertProject(res.project)
      if (guide.active && res.project.hook_installed && getProjectTotalLines(props.project) > 0) {
        guide.mountedByExtraction.add(guideExtractionKey(res.project))
      }
    }
    const fb = describeMountResponse(res, wasInstalled, props.project.engine)
    if (fb.kind === 'info') toast.info(fb.message)
    else toast.success(fb.message)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '挂载操作失败')
  } finally {
    togglingMount.value = false
  }
}
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <!-- 单行紧凑头（取代旧版「游戏详情/翻译工作台」双层模式头） -->
    <div class="kt-bar kt-border flex shrink-0 flex-wrap items-center gap-2.5 border-b px-5 py-2">
      <button
        type="button"
        class="kt-text-sec inline-flex h-8 items-center gap-1.5 rounded-lg px-2 text-xs font-medium transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
        @click="app.backToLibrary()"
      >
        <ArrowLeft class="h-3.5 w-3.5" />
        <span>游戏库</span>
      </button>

      <span class="kt-border h-4 w-px border-l" />

      <div class="min-w-0 max-w-sm">
        <div class="flex items-center gap-1.5">
          <h1 class="truncate text-sm font-semibold">
            {{ getProjectDisplayTitle(project) }}
          </h1>
          <Star
            v-if="project.favorite"
            class="h-3.5 w-3.5 shrink-0 fill-amber-400 text-amber-400"
          />
          <span
            class="kt-elevated kt-border shrink-0 rounded border px-1.5 py-0.2 font-mono text-[10.5px]"
          >
            {{ project.engine }}
          </span>
          <span
            v-if="project.rj_code"
            class="shrink-0 rounded bg-[var(--accent)]/14 px-1.5 py-0.2 font-mono text-[10.5px] text-[var(--accent)]"
          >
            {{ project.rj_code }}
          </span>
        </div>
        <p v-if="getProjectSubtitle(project)" class="kt-text-muted truncate text-[11px]">
          {{ getProjectSubtitle(project) }}
          <span v-if="project.developer"> · {{ project.developer }}</span>
        </p>
      </div>

      <!-- 多版本切换或单版本号胶囊 -->
      <select
        v-if="(project.installations?.length || 0) > 1"
        :value="project.active_installation_id"
        :disabled="switchingVersion"
        aria-label="切换版本"
        class="kt-elevated kt-border h-7.5 max-w-[190px] rounded-lg border px-2 font-mono text-xs outline-none focus:border-[var(--accent)] disabled:opacity-50"
        @change="handleSwitchVersion"
      >
        <option v-for="inst in project.installations" :key="inst.id" :value="inst.id">
          {{ formatInstallLabel(inst) }}
        </option>
      </select>
      <span
        v-else-if="project.installations?.[0]?.version"
        class="kt-elevated kt-border rounded-md border px-2 py-0.5 font-mono text-[11px]"
      >
        v{{ project.installations[0].version.replace(/^v/i, '') }}
      </span>

      <select
        :value="currentStatus"
        :disabled="updatingStatus"
        aria-label="游玩状态"
        class="kt-elevated kt-border h-7.5 rounded-lg border px-2 text-xs outline-none focus:border-[var(--accent)] disabled:opacity-50"
        @change="handleStatusChange"
      >
        <option v-for="st in PLAY_STATUS_LIST" :key="st.key" :value="st.key">
          {{ st.label }}
        </option>
      </select>

      <div class="ml-auto flex items-center gap-2">
        <button
          type="button"
          title="6 项只读环境健康体检与安全修复"
          class="kt-elevated kt-border hover:kt-border-strong inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium"
          @click="showHealthModal = true"
        >
          <ShieldCheck class="h-3.5 w-3.5 text-[var(--emerald)]" />
          <span class="hidden sm:inline">项目体检</span>
        </button>

        <button
          v-if="caps.canMount && !isOfficialZh"
          type="button"
          :disabled="togglingMount"
          class="kt-elevated inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium disabled:opacity-50"
          :class="
            project.hook_installed
              ? 'border-[var(--emerald)]/40 text-[var(--emerald)] hover:bg-[var(--emerald)]/10'
              : 'kt-border kt-text-sec hover:kt-border-strong'
          "
          @click="handleToggleMount"
        >
          <Loader2 v-if="togglingMount" class="h-3.5 w-3.5 animate-spin" />
          <Unplug v-else-if="project.hook_installed" class="h-3.5 w-3.5" />
          <Plug v-else class="h-3.5 w-3.5" />
          <span>{{ project.hook_installed ? '已挂载' : '一键挂载' }}</span>
        </button>
        <span
          v-else-if="isOfficialZh"
          class="rounded-md bg-[var(--emerald)]/15 px-2 py-1 text-xs font-medium text-[var(--emerald)]"
        >
          自带官中
        </span>

        <button
          v-if="!isOfficialZh && !project.mount_block_reason"
          type="button"
          :disabled="launching"
          :title="caps.canMount ? '临时卸载启动原版游戏，退出后自动恢复原挂载状态' : '启动原版游戏'"
          class="kt-elevated kt-border hover:kt-border-strong h-8 rounded-lg border px-2.5 text-xs font-medium disabled:opacity-50"
          @click="handleLaunch(true)"
        >
          原版启动
        </button>

        <button
          type="button"
          :disabled="launching"
          class="kt-play-btn inline-flex h-8 items-center gap-1.5 rounded-lg px-3.5 text-xs font-semibold disabled:opacity-50"
          @click="handleLaunch(false)"
        >
          <Loader2 v-if="launching" class="h-3.5 w-3.5 animate-spin" />
          <Play v-else class="h-3.5 w-3.5 fill-current" />
          <span :title="project.mount_block_reason">{{ project.mount_block_reason ? '原版启动' : '开始游戏' }}</span>
        </button>
      </div>
    </div>

    <!-- 5 个一级平铺标签栏 -->
    <div class="kt-bar kt-border flex shrink-0 items-center justify-between border-b px-5">
      <div
        role="tablist"
        class="kt-no-scrollbar flex min-w-0 items-center gap-1 overflow-x-auto overflow-y-hidden"
      >
        <button
          v-for="tab in flattenedTabs"
          :key="tab.key"
          type="button"
          role="tab"
          :aria-selected="app.workbenchTab === tab.key"
          class="inline-flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-medium whitespace-nowrap transition-colors"
          :class="
            app.workbenchTab === tab.key
              ? 'border-[var(--accent)] text-[var(--text-primary)]'
              : 'kt-text-sec border-transparent hover:text-[var(--text-primary)]'
          "
          @click="app.workbenchTab = tab.key"
        >
          <span>{{ tab.label }}</span>
          <span
            v-if="tab.badge"
            class="kt-elevated kt-border rounded-full border px-1.5 py-0.2 font-mono text-[10px]"
          >
            {{ tab.badge }}
          </span>
        </button>
      </div>

      <!-- 校对工作台专属：右侧「人设 · 术语 · 规则」同屏抽屉折叠开关 -->
      <button
        v-if="!isOfficialZh && app.workbenchTab === 'proofread'"
        type="button"
        class="kt-elevated kt-border hover:kt-border-strong my-1.5 inline-flex h-7 items-center gap-1.5 rounded-md border px-2.5 text-[11.5px] font-medium"
        @click="showMetaDrawer = !showMetaDrawer"
      >
        <PanelRightClose v-if="showMetaDrawer" class="h-3.5 w-3.5 text-[var(--accent)]" />
        <PanelRightOpen v-else class="h-3.5 w-3.5 text-[var(--accent)]" />
        <span>{{ showMetaDrawer ? '收起人设·术语栏' : '展开人设·术语同屏栏' }}</span>
      </button>
    </div>

    <WorkbenchGuide
      v-if="guide.active && app.backendReady"
      v-model:pipeline-mode="pipelineMode"
      :project="project"
      :launching="launching"
      :mounting="togglingMount"
      @toggle-overlay="$emit('toggleOverlay')"
      @launch="handleLaunch"
      @toggle-mount="handleToggleMount"
    />

    <!-- 标签主内容区 -->
    <div class="min-h-0 flex-1 overflow-hidden">
      <!-- Tab 1: 概览、多版本与启动（合并原 3 个详情子页的核心能力） -->
      <div v-if="app.workbenchTab === 'overview'" class="h-full overflow-y-auto p-5 sm:p-6">
        <div class="mx-auto max-w-6xl space-y-6">
          <DetailOverviewTab :project="project" />
          <DetailVersionsTab :project="project" />
          <DetailHealthTab
            v-if="!isOfficialZh"
            :project="project"
            @open-health="showHealthModal = true"
          />
        </div>
      </div>

      <!-- Tab 2: 翻译流水线 -->
      <div v-else-if="app.workbenchTab === 'pipeline'" class="h-full overflow-y-auto p-5 sm:p-6">
        <div class="mx-auto max-w-5xl">
          <TabPipeline :key="guideProjectKey(project)" v-model:work-mode="pipelineMode" :project="project" @toggle-overlay="$emit('toggleOverlay')" />
        </div>
      </div>

      <!-- Tab 3: 校对工作台（左词典/场景 + 右侧可折叠人设·术语·规则同屏抽屉） -->
      <div v-else-if="app.workbenchTab === 'proofread'" class="flex h-full min-h-0">
        <div class="min-h-0 min-w-0 flex-1 overflow-y-auto p-5">
          <TabDict :key="guideExtractionKey(project)" :project="project" />
        </div>
        <aside
          v-if="showMetaDrawer"
          aria-label="人设与术语同屏参考栏"
          class="kt-bar kt-border block w-[320px] shrink-0 overflow-y-auto border-l p-4 xl:w-[360px]"
        >
          <div class="mb-3 flex items-center justify-between">
            <span class="text-xs font-semibold">人设 · 术语 · 条件规则速查</span>
            <span class="kt-text-muted text-[11px]">同屏联动</span>
          </div>
          <TabMeta :project="project" compact />
        </aside>
      </div>

      <!-- Tab 4: 图片 OCR -->
      <div v-else-if="app.workbenchTab === 'ocr'" class="h-full overflow-y-auto p-5 sm:p-6">
        <div class="mx-auto max-w-6xl">
          <TabOcr :project="project" />
        </div>
      </div>

      <!-- Tab 5: 导出与存档 -->
      <div v-else class="h-full overflow-y-auto p-5 sm:p-6">
        <div class="mx-auto max-w-5xl space-y-6">
          <TabExport v-if="!isOfficialZh" :key="guideExtractionKey(project)" :project="project" />
          <DetailHealthTab
            v-if="isOfficialZh"
            :project="project"
            @open-health="showHealthModal = true"
          />
          <ProjectSavesCard v-else :project="project" />
        </div>
      </div>
    </div>

    <ProjectHealthModal
      v-if="showHealthModal"
      :project="project"
      @close="showHealthModal = false"
      @navigate="
        (t) => {
          showHealthModal = false
          if (t === 'info') {
            app.workbenchTab = 'overview'
          } else if (t === 'saves') {
            app.navigate('saves')
          } else if (t === 'settings') {
            app.openSettingsTab('ui')
          }
        }
      "
    />
  </div>
</template>
