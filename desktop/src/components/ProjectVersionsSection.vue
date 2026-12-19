<script setup lang="ts">
import { ref } from 'vue'
import { Check, Layers, Pencil, Play, Plus, Trash2, X } from 'lucide-vue-next'
import type { InstallationItem, ProjectSummary } from '@/api/client'
import {
  browsePath,
  formatInstallLabel,
  launchProject,
  manageProjectInstallations,
} from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()
const busy = ref(false)
const editingId = ref('')
const editingLabel = ref('')

function formatInstallRestLabel(inst: InstallationItem): string {
  if (inst.custom_label && inst.custom_label.trim()) return inst.custom_label.trim()
  const parts: string[] = []
  if (inst.edition) parts.push(inst.edition)
  if (inst.build_date) parts.push(`构建 ${inst.build_date}`)
  if (inst.source_hint) parts.push(inst.source_hint)
  if (inst.platform) parts.push(inst.platform)
  if (parts.length > 0) return parts.join(' · ')
  return inst.version ? '' : inst.label || '默认版本'
}

function startEditLabel(inst: InstallationItem) {
  editingId.value = inst.id
  editingLabel.value = inst.custom_label || ''
}

async function saveEditLabel(inst: InstallationItem) {
  busy.value = true
  try {
    const res = await manageProjectInstallations(props.project.id, {
      action: 'rename',
      install_id: inst.id,
      custom_label: editingLabel.value.trim(),
    })
    if (res.project) app.upsertProject(res.project)
    editingId.value = ''
    toast.success('已更新版本备注名')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '修改版本名失败')
  } finally {
    busy.value = false
  }
}

async function handleAddVersionDir() {
  busy.value = true
  try {
    const picked = await browsePath('folder')
    if (!picked.path) return
    const res = await manageProjectInstallations(props.project.id, {
      action: 'add',
      game_dir: picked.path,
      activate: true,
    })
    if (res.project) app.upsertProject(res.project)
    toast.success('已添加新版本安装目录并设为当前运行版本')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '添加版本目录失败')
  } finally {
    busy.value = false
  }
}

async function handleActivateInstall(inst: InstallationItem) {
  busy.value = true
  try {
    const res = await manageProjectInstallations(props.project.id, {
      action: 'activate',
      install_id: inst.id,
    })
    if (res.project) app.upsertProject(res.project)
    toast.success(`已切换至：${formatInstallLabel(inst)}`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '切换版本失败')
  } finally {
    busy.value = false
  }
}

async function handleLaunchInstall(inst: InstallationItem) {
  busy.value = true
  try {
    const res = await launchProject(props.project.id, inst.id)
    if (res.project) app.upsertProject(res.project)
    toast.success(`已启动版本：${formatInstallLabel(inst)}`)
    app.refreshStatus()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动该版本失败')
  } finally {
    busy.value = false
  }
}

async function handleRemoveInstall(inst: InstallationItem) {
  const ok = await toast.confirm({
    title: '移除版本记录',
    message: `确定从该作品中移除版本「${formatInstallLabel(inst)}」的目录关联吗？\n（不会删除磁盘上的游戏文件）`,
    confirmText: '确认移除',
    danger: true,
  })
  if (!ok) return
  busy.value = true
  try {
    const res = await manageProjectInstallations(props.project.id, {
      action: 'remove',
      install_id: inst.id,
    })
    if (res.project) app.upsertProject(res.project)
    toast.success('已移除该版本记录')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '移除版本失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="space-y-3">
    <div class="flex items-center justify-between gap-2">
      <div>
        <h4 class="flex items-center gap-1.5 text-sm font-semibold">
          <Layers class="h-4 w-4 text-indigo-500" />
          <span>多版本安装目录 ({{ project.installations?.length || 1 }})</span>
        </h4>
        <p class="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
          自动通过底层代码编译时间、引擎版本与目录来源区分不同构建，可随时切换、独立启动或设置自定义备注名
        </p>
      </div>
      <button
        type="button"
        :disabled="busy"
        class="inline-flex shrink-0 items-center gap-1 rounded-lg border border-zinc-200 px-2.5 py-1.5 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
        @click="handleAddVersionDir"
      >
        <Plus class="h-3.5 w-3.5" />
        <span>添加版本目录</span>
      </button>
    </div>

    <div class="space-y-2.5">
      <div
        v-for="inst in project.installations || []"
        :key="inst.id"
        class="flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3 text-xs"
        :class="
          inst.id === project.active_installation_id
            ? 'border-indigo-500/45 bg-indigo-500/10'
            : 'border-zinc-200 bg-zinc-50/50 dark:border-white/10 dark:bg-zinc-950/40'
        "
      >
        <div class="min-w-0 flex-1 space-y-1">
          <!-- 标题 / 内联改名 -->
          <div v-if="editingId === inst.id" class="flex items-center gap-1.5">
            <input
              v-model="editingLabel"
              type="text"
              placeholder="输入自定义版本名（如：正式版 / 最新步兵版，留空恢复自动命名）"
              class="w-72 max-w-full rounded border border-indigo-500 bg-white px-2 py-0.5 text-xs outline-none dark:bg-zinc-900"
              @keydown.enter.prevent="saveEditLabel(inst)"
            />
            <button
              type="button"
              :disabled="busy"
              class="rounded bg-indigo-600 px-2 py-0.5 text-[11px] text-white hover:bg-indigo-500"
              @click="saveEditLabel(inst)"
            >
              保存
            </button>
            <button type="button" class="p-0.5 text-zinc-400 hover:text-zinc-200" @click="editingId = ''">
              <X class="h-3.5 w-3.5" />
            </button>
          </div>

          <div v-else class="flex flex-wrap items-center gap-1.5">
            <span
              v-if="inst.version"
              class="rounded-md bg-indigo-500/15 px-2 py-0.5 font-mono text-xs font-bold text-indigo-600 dark:text-indigo-300"
            >
              v{{ inst.version.replace(/^v/i, '') }}
            </span>
            <span
              v-if="formatInstallRestLabel(inst)"
              class="text-xs font-semibold text-zinc-900 dark:text-zinc-100"
            >
              {{ formatInstallRestLabel(inst) }}
            </span>
            <span
              v-if="inst.id === project.active_installation_id"
              class="rounded bg-indigo-600 px-1.5 py-0.5 text-[10px] font-medium text-white"
            >
              当前激活
            </span>
            <span
              v-if="inst.is_newest_build"
              class="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-600 dark:text-emerald-400"
            >
              较新构建
            </span>
            <span
              v-if="inst.dir_exists === false"
              class="rounded bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-medium text-rose-600 dark:text-rose-400"
            >
              目录不存在
            </span>
            <button
              type="button"
              title="自定义此版本的备注名称"
              class="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] text-zinc-400 hover:bg-zinc-200/60 hover:text-zinc-700 dark:hover:bg-white/10 dark:hover:text-zinc-200"
              @click="startEditLabel(inst)"
            >
              <Pencil class="h-3 w-3" />
              <span>改备注</span>
            </button>
          </div>

          <!-- 代码级版本指纹元信息行 -->
          <div
            v-if="inst.build_date || inst.tech_badge || inst.source_hint"
            class="flex flex-wrap items-center gap-x-2.5 gap-y-1 font-mono text-[11px] text-zinc-500 dark:text-zinc-400"
          >
            <span v-if="inst.build_date">编译日期：{{ inst.build_date }}</span>
            <span v-if="inst.tech_badge">· {{ inst.tech_badge }}</span>
            <span v-if="inst.source_hint">· 来源目录：{{ inst.source_hint }}</span>
          </div>

          <p class="truncate font-mono text-[11px] text-zinc-400 dark:text-zinc-500" :title="inst.game_dir">
            {{ inst.game_dir }}
          </p>
        </div>

        <div class="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            :disabled="busy"
            class="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 px-2.5 py-1 text-[11px] font-medium text-emerald-700 hover:bg-emerald-500/10 disabled:opacity-50 dark:text-emerald-300"
            @click="handleLaunchInstall(inst)"
          >
            <Play class="h-3 w-3" />
            <span>启动</span>
          </button>
          <button
            v-if="inst.id !== project.active_installation_id"
            type="button"
            :disabled="busy"
            class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-2.5 py-1 text-[11px] hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
            @click="handleActivateInstall(inst)"
          >
            <Check class="h-3 w-3" />
            <span>设为当前</span>
          </button>
          <button
            v-if="(project.installations?.length || 0) > 1"
            type="button"
            :disabled="busy"
            title="移除该版本记录"
            class="rounded-lg p-1.5 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
            @click="handleRemoveInstall(inst)"
          >
            <Trash2 class="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  </section>
</template>
