<script setup lang="ts">
import { ref } from 'vue'
import { Check, Layers, Play, Plus, Trash2 } from 'lucide-vue-next'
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
  <section class="space-y-3 border-t border-zinc-200 pt-5 dark:border-white/10">
    <div class="flex items-center justify-between gap-2">
      <div>
        <h4 class="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-500">
          <Layers class="h-3.5 w-3.5" />
          <span>多版本安装目录 ({{ project.installations?.length || 1 }})</span>
        </h4>
        <p class="mt-0.5 text-xs text-zinc-400">
          同一作品的不同版本可在此共存并共享翻译词库，随时切换当前启动目录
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

    <div class="space-y-2">
      <div
        v-for="inst in project.installations || []"
        :key="inst.id"
        class="flex items-center justify-between gap-3 rounded-lg border px-3 py-2 text-xs"
        :class="
          inst.id === project.active_installation_id
            ? 'border-indigo-500/40 bg-indigo-500/10'
            : 'border-zinc-200 dark:border-white/10'
        "
      >
        <div class="min-w-0 flex-1">
          <div class="flex items-center gap-2">
            <span class="font-medium">{{ formatInstallLabel(inst) }}</span>
            <span
              v-if="inst.id === project.active_installation_id"
              class="rounded bg-indigo-600 px-1.5 py-0.5 text-[10px] text-white"
            >
              当前激活
            </span>
          </div>
          <p class="mt-0.5 truncate font-mono text-[11px] text-zinc-400" :title="inst.game_dir">
            {{ inst.game_dir }}
          </p>
        </div>

        <div class="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            :disabled="busy"
            class="inline-flex items-center gap-1 rounded border border-emerald-500/40 px-2 py-1 text-[11px] text-emerald-700 hover:bg-emerald-500/10 disabled:opacity-50 dark:text-emerald-300"
            @click="handleLaunchInstall(inst)"
          >
            <Play class="h-3 w-3" />
            <span>启动</span>
          </button>
          <button
            v-if="inst.id !== project.active_installation_id"
            type="button"
            :disabled="busy"
            class="inline-flex items-center gap-1 rounded border border-zinc-200 px-2 py-1 text-[11px] hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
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
            class="rounded p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
            @click="handleRemoveInstall(inst)"
          >
            <Trash2 class="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  </section>
</template>
