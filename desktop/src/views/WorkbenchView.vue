<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  ArrowLeft,
  Gamepad2,
  Loader2,
  Play,
  Plug,
  Settings2,
  Star,
  Stethoscope,
  Trash2,
  Unplug,
} from 'lucide-vue-next'
import { getCoverUrl, type ProjectSummary } from '@/api/client'
import {
  deleteProject,
  formatInstallLabel,
  getProjectDisplayTitle,
  getProjectSubtitle,
  launchProject,
  manageProjectInstallations,
  mountProject,
  unmountProject,
  updateProjectMeta,
} from '@/api/projects'
import ProjectHealthModal from '@/components/ProjectHealthModal.vue'
import ProjectInfoModal from '@/components/ProjectInfoModal.vue'
import {
  PLAY_STATUS_LIST,
  normalizePlayStatus,
  type PlayStatusKey,
} from '@/constants/playStatus'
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

type TabKey = 'pipeline' | 'dict' | 'meta' | 'ocr' | 'export'
const activeTab = ref<TabKey>('pipeline')
const launching = ref(false)
const togglingMount = ref(false)
const updatingStatus = ref(false)
const switchingVersion = ref(false)
const showInfoModal = ref(false)
const showHealthModal = ref(false)

const tabs: { key: TabKey; label: string }[] = [
  { key: 'pipeline', label: '翻译流水线' },
  { key: 'dict', label: '词典校对' },
  { key: 'meta', label: '人设与术语' },
  { key: 'ocr', label: '图片 OCR' },
  { key: 'export', label: '导出工具' },
]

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
    toast.success(vanilla ? `已原版启动：${props.project.name}` : `已启动：${props.project.name}`)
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

async function handleDeleteProject() {
  const ok = await toast.confirm({
    title: '移出游戏库',
    message: `确定从 KotoDeck 中删除「${props.project.name}」的词库与记录吗？\n（不会删除游戏本体文件）`,
    confirmText: '确认删除',
    danger: true,
  })
  if (!ok) return
  try {
    await deleteProject(props.project.id)
    toast.success('已移出游戏库')
    app.backToLibrary()
    await app.refreshProjects()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '删除失败')
  }
}
</script>

<template>
  <div class="space-y-5">
    <!-- 顶部返回 + 信息总控栏 -->
    <div class="space-y-3">
      <button
        type="button"
        class="inline-flex items-center gap-1.5 text-xs text-zinc-500 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
        @click="app.backToLibrary()"
      >
        <ArrowLeft class="h-3.5 w-3.5" />
        <span>返回游戏库</span>
      </button>

      <div class="flex flex-wrap items-center gap-4 rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
        <!-- 小封面（点击可打开封面与信息弹窗） -->
        <button
          type="button"
          title="点击修改封面与游戏信息"
          class="h-16 w-22 shrink-0 overflow-hidden rounded-lg border border-zinc-200 bg-zinc-100 transition-opacity hover:opacity-85 dark:border-white/10 dark:bg-zinc-800"
          @click="showInfoModal = true"
        >
          <img
            v-if="project.cover"
            :src="getCoverUrl(project.id, app.coverRev)"
            :alt="project.name"
            class="h-full w-full object-cover"
          />
          <div v-else class="flex h-full w-full items-center justify-center text-zinc-400">
            <Gamepad2 class="h-6 w-6" :stroke-width="1.5" />
          </div>
        </button>

        <!-- 标题、原名、版本切换与摘要 -->
        <div class="min-w-0 flex-1 space-y-1.5">
          <div class="flex flex-wrap items-center gap-2">
            <h1 class="truncate text-base font-semibold">{{ getProjectDisplayTitle(project) }}</h1>
            <Star
              v-if="project.favorite"
              class="h-3.5 w-3.5 shrink-0 fill-amber-400 text-amber-400"
            />
            <span class="rounded-md bg-zinc-100 px-2 py-0.5 font-mono text-[11px] text-zinc-600 dark:bg-white/10 dark:text-zinc-300">
              {{ project.engine }}
            </span>
            <select
              v-if="(project.installations?.length || 0) > 1"
              :value="project.active_installation_id"
              :disabled="switchingVersion"
              aria-label="切换版本"
              class="max-w-[200px] rounded-md border border-indigo-500/30 bg-indigo-500/10 px-2 py-0.5 font-mono text-xs text-indigo-700 outline-none focus:border-indigo-500 disabled:opacity-50 dark:text-indigo-300"
              @change="handleSwitchVersion"
            >
              <option
                v-for="inst in project.installations"
                :key="inst.id"
                :value="inst.id"
              >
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
          <p v-if="getProjectSubtitle(project)" class="truncate text-xs text-zinc-400 dark:text-zinc-500">
            {{ getProjectSubtitle(project) }}
          </p>
          <p class="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-xs tabular-nums text-zinc-500 dark:text-zinc-400">
            <span>游玩时长：{{ formatHours(project.play_seconds) }}</span>
            <span>·</span>
            <span>翻译进度：{{ progressPct }}%</span>
            <span>·</span>
            <span :class="project.hook_installed ? 'text-emerald-600 dark:text-emerald-400' : ''">
              挂载：{{ project.hook_installed ? '已挂载' : '未挂载' }}
            </span>
          </p>
        </div>

        <!-- 主操作按钮 -->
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
            type="button"
            :disabled="launching"
            title="不挂载汉化补丁直接启动原版游戏（退出后自动恢复原挂载状态）"
            class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-3 py-2 text-xs text-zinc-600 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
            @click="handleLaunch(true)"
          >
            <span>原版启动</span>
          </button>

          <button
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

          <button
            type="button"
            title="游戏健康检查与修复（主程序、版本、依赖、残留、字体、备份与脱敏诊断报告）"
            class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-2 text-sm text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
            @click="showHealthModal = true"
          >
            <Stethoscope class="h-4 w-4 text-indigo-500" />
            <span>健康检查</span>
          </button>

          <button
            type="button"
            title="游戏信息、封面与跨版本升级"
            class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-2 text-sm text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
            @click="showInfoModal = true"
          >
            <Settings2 class="h-4 w-4" />
            <span>信息 / 升级</span>
          </button>

          <button
            type="button"
            title="从游戏库移出"
            class="rounded-lg border border-zinc-200 p-2 text-zinc-400 hover:border-rose-500/30 hover:bg-rose-500/10 hover:text-rose-500 dark:border-white/10"
            @click="handleDeleteProject"
          >
            <Trash2 class="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>

    <!-- 5 个平铺下划线 Tab -->
    <div class="flex items-center gap-1 border-b border-zinc-200 dark:border-white/10">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        type="button"
        class="-mb-px border-b-2 px-4 py-2.5 text-sm transition-colors"
        :class="
          activeTab === tab.key
            ? 'border-indigo-500 font-medium text-indigo-600 dark:text-indigo-400'
            : 'border-transparent text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200'
        "
        @click="activeTab = tab.key"
      >
        {{ tab.label }}
      </button>
    </div>

    <!-- Tab 内容区 -->
    <TabPipeline v-if="activeTab === 'pipeline'" :project="project" />
    <TabDict v-else-if="activeTab === 'dict'" :project="project" />
    <TabMeta v-else-if="activeTab === 'meta'" :project="project" />
    <TabOcr v-else-if="activeTab === 'ocr'" :project="project" />
    <TabExport v-else-if="activeTab === 'export'" :project="project" />

    <ProjectInfoModal
      v-if="showInfoModal"
      :project="project"
      @close="showInfoModal = false"
    />

    <ProjectHealthModal
      v-if="showHealthModal"
      :project="project"
      @close="showHealthModal = false"
      @navigate="(t) => {
        showHealthModal = false
        if (t === 'info') showInfoModal = true
        else if (t === 'saves') app.navigate('saves')
        else if (t === 'settings') app.openSettingsTab('ui')
      }"
    />
  </div>
</template>
