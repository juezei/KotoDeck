<script setup lang="ts">
import { ref } from 'vue'
import { FolderSync, Loader2, Play, Save, Terminal } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { migrateProjectDir } from '@/api/libraryOrg'
import { browsePath, launchProject, updateProjectMeta } from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()

const launchArgs = ref(props.project.launch_args || '')
const backupOnExit = ref<'global' | 'on' | 'off'>(
  props.project.backup_on_exit === true ? 'on' : props.project.backup_on_exit === false ? 'off' : 'global'
)
const migrateDirInput = ref('')
const migrateMode = ref<'relocate' | 'move'>('relocate')
const busy = ref<'launch_cfg' | 'vanilla' | 'migrate' | null>(null)

async function handleSaveLaunchOpts() {
  busy.value = 'launch_cfg'
  try {
    const bkVal = backupOnExit.value === 'global' ? null : backupOnExit.value === 'on'
    const res = await updateProjectMeta(props.project.id, {
      launch_args: launchArgs.value.trim(),
      backup_on_exit: bkVal,
    })
    if (res.project) app.upsertProject(res.project)
    toast.success('已保存启动参数与退出备份策略')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    busy.value = null
  }
}

async function handleVanillaLaunch() {
  busy.value = 'vanilla'
  try {
    const res = await launchProject(props.project.id, { vanilla: true })
    if (res.project) app.upsertProject(res.project)
    toast.success('已以原版模式启动（若原本已挂载，退出后将自动恢复）')
    app.refreshStatus()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '原版启动失败')
  } finally {
    busy.value = null
  }
}

async function pickMigrateDir() {
  try {
    const picked = await browsePath('folder')
    if (picked.path) migrateDirInput.value = picked.path
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '选择目录失败')
  }
}

async function handleMigrateDir() {
  if (!migrateDirInput.value.trim()) {
    toast.info('请先填写目标目录路径')
    return
  }
  busy.value = 'migrate'
  try {
    const res = await migrateProjectDir({
      project_id: props.project.id,
      new_game_dir: migrateDirInput.value.trim(),
      mode: migrateMode.value,
    })
    if (res.project) app.upsertProject(res.project)
    migrateDirInput.value = ''
    toast.success(
      migrateMode.value === 'move' ? '游戏目录已移动并同步记录' : '已重新绑定游戏目录路径'
    )
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '目录迁移失败')
  } finally {
    busy.value = null
  }
}
</script>

<template>
  <section class="space-y-3 border-t border-zinc-200 pt-5 text-xs dark:border-white/10">
    <div class="flex items-center justify-between gap-2">
      <h4 class="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-500">
        <Terminal class="h-3.5 w-3.5" />
        <span>{{ project.translation_mode === 'official_zh' ? '启动参数、退出备份与目录迁移' : '启动参数、原版启动与目录迁移' }}</span>
      </h4>
      <button
        v-if="project.translation_mode !== 'official_zh'"
        type="button"
        :disabled="busy !== null"
        class="inline-flex items-center gap-1 rounded-lg border border-zinc-200 px-2.5 py-1 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
        @click="handleVanillaLaunch"
      >
        <Loader2 v-if="busy === 'vanilla'" class="h-3.5 w-3.5 animate-spin" />
        <Play v-else class="h-3.5 w-3.5 text-zinc-500" />
        <span>原版启动</span>
      </button>
    </div>

    <div class="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
      <label class="space-y-1">
        <span class="text-zinc-500">自定义启动参数（空格分隔）</span>
        <input
          v-model="launchArgs"
          type="text"
          placeholder="例如：--windowed -popupwindow"
          class="w-full rounded-lg border border-zinc-200 bg-transparent px-2.5 py-1.5 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10"
        />
      </label>

      <label class="space-y-1">
        <span class="text-zinc-500">退出游戏后自动备份存档</span>
        <select
          v-model="backupOnExit"
          aria-label="退出备份策略"
          class="w-full rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
        >
          <option value="global">沿用全局设置</option>
          <option value="on">始终在退出后自动备份</option>
          <option value="off">此游戏不自动备份</option>
        </select>
      </label>
    </div>

    <div class="flex justify-end">
      <button
        type="button"
        :disabled="busy !== null"
        class="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
        @click="handleSaveLaunchOpts"
      >
        <Loader2 v-if="busy === 'launch_cfg'" class="h-3.5 w-3.5 animate-spin" />
        <Save v-else class="h-3.5 w-3.5" />
        <span>保存启动设置</span>
      </button>
    </div>

    <!-- 目录迁移 -->
    <div class="space-y-2 rounded-lg border border-zinc-200 bg-zinc-50 p-3 dark:border-white/10 dark:bg-zinc-950">
      <div class="flex items-center justify-between gap-2">
        <span class="inline-flex items-center gap-1 font-medium text-zinc-700 dark:text-zinc-200">
          <FolderSync class="h-3.5 w-3.5 text-indigo-500" />
          <span>游戏目录迁移</span>
        </span>
        <select
          v-model="migrateMode"
          aria-label="目录迁移方式"
          class="rounded border border-zinc-200 bg-white px-2 py-0.5 text-[11px] outline-none dark:border-white/10 dark:bg-zinc-900"
        >
          <option value="relocate">仅重绑路径（已手动移动）</option>
          <option value="move">物理移动目录到新路径</option>
        </select>
      </div>
      <div class="flex gap-2">
        <input
          v-model="migrateDirInput"
          type="text"
          placeholder="目标新目录路径"
          class="min-w-0 flex-1 rounded-lg border border-zinc-200 bg-white px-2.5 py-1 font-mono text-xs outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-900"
        />
        <button
          type="button"
          class="rounded-lg border border-zinc-200 px-2.5 py-1 hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
          @click="pickMigrateDir"
        >
          浏览
        </button>
        <button
          type="button"
          :disabled="busy !== null || !migrateDirInput.trim()"
          class="rounded-lg bg-indigo-600 px-3 py-1 font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
          @click="handleMigrateDir"
        >
          执行迁移
        </button>
      </div>
    </div>
  </section>
</template>
