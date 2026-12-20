<script setup lang="ts">
import { ref } from 'vue'
import { FileArchive, FileCode2, FileJson, FolderOpen, Loader2, Package, Upload } from 'lucide-vue-next'
import { getProjectTranslatedLines, type ProjectSummary } from '@/api/client'
import { browsePath } from '@/api/projects'
import {
  exportMtool,
  exportNtpack,
  exportRenpyTl,
  exportStandalonePatch,
  importNtpack,
  openProjectDir,
} from '@/api/workbench'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()

const app = useAppStore()
const toast = useToastStore()
const busyKey = ref<string | null>(null)

async function runAction(key: string, fn: () => Promise<void>) {
  busyKey.value = key
  try {
    await fn()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '操作失败')
  } finally {
    busyKey.value = null
  }
}

function handleExportPatch() {
  return runAction('patch', async () => {
    const res = await exportStandalonePatch(props.project.id)
    toast.success(`独立补丁 ZIP 已导出：${String(res.result.zip_path || res.result.path || '完成')}`)
  })
}

function handleExportRenpyTl() {
  return runAction('renpy', async () => {
    const res = await exportRenpyTl(props.project.id, 'schinese')
    toast.success(`Ren'Py tl/schinese 导出完成（${String(res.result.count ?? '')} 条）`)
  })
}

function handleExportNtpack() {
  return runAction('ntpack_out', async () => {
    const res = await exportNtpack(props.project.id)
    toast.success(`译文包已导出：${String(res.result.path || '完成')}`)
  })
}

const importMode = ref<'merge' | 'overwrite' | 'restore'>('merge')

function handleImportNtpack() {
  const mode = importMode.value
  const { id, name } = props.project
  return runAction('ntpack_in', async () => {
    const picked = await browsePath('file')
    if (!picked.path) return
    if (mode !== 'merge' && !await toast.confirm({
      title: mode === 'restore' ? '完整恢复译文快照' : '覆盖合并译文',
      message: `目标游戏：${name}\n文件：${picked.path}\n` + (mode === 'restore'
        ? '将先备份，再替换词库、场景、角色、术语和规则。包外译文及人工锁定也会移除。'
        : '同名词条（包括人工锁定）可能被替换，包外词条保留。'),
      confirmText: mode === 'restore' ? '备份并恢复' : '确认覆盖',
    })) return
    importMode.value = 'merge'
    const res = await importNtpack(id, picked.path, mode, mode === 'restore')
    if (res.project) app.upsertProject(res.project)
    toast.success(res.result.backup_path ? `恢复完成，原方案备份在 ${res.result.backup_path}` : '已成功导入 .ntpack 译文包')
  })
}

const mtoolIncludeEmpty = ref(getProjectTranslatedLines(props.project) === 0)

function handleExportMtool() {
  return runAction('mtool', async () => {
    const res = await exportMtool(props.project.id, { include_empty: mtoolIncludeEmpty.value })
    toast.success(`MTool JSON 已导出（${Number(res.result.total ?? 0)} 条）：${String(res.result.out || res.result.path || '完成')}`)
  })
}

function handleOpenDir(which: 'game' | 'project') {
  return runAction(`dir_${which}`, async () => {
    await openProjectDir(props.project.id, which)
  })
}
</script>

<template>
  <div class="space-y-5">
    <!-- 2x2 导出功能卡片 -->
    <div class="grid grid-cols-1 gap-4 md:grid-cols-2">
      <!-- 1. 独立补丁 ZIP -->
      <div class="flex flex-col justify-between rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900">
        <div>
          <div class="flex items-center gap-2 text-sm font-semibold">
            <FileArchive class="h-4 w-4 text-indigo-500" />
            <span>导出独立补丁 ZIP</span>
          </div>
          <p class="mt-1.5 text-xs leading-relaxed text-zinc-500 dark:text-zinc-400">
            将非侵入式 Loader 与当前词库打包成绿色补丁包，解压到游戏目录即可直接游玩，方便分享给朋友。
          </p>
        </div>
        <div class="mt-4">
          <button
            type="button"
            :disabled="busyKey !== null"
            class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            @click="handleExportPatch"
          >
            <Loader2 v-if="busyKey === 'patch'" class="h-3.5 w-3.5 animate-spin" />
            <span>导出补丁 ZIP</span>
          </button>
        </div>
      </div>

      <!-- 2. Ren'Py tl/schinese -->
      <div class="flex flex-col justify-between rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900">
        <div>
          <div class="flex items-center gap-2 text-sm font-semibold">
            <FileCode2 class="h-4 w-4 text-indigo-500" />
            <span>导出 Ren'Py tl/schinese</span>
          </div>
          <p class="mt-1.5 text-xs leading-relaxed text-zinc-500 dark:text-zinc-400">
            生成标准 Ren'Py 原生翻译目录结构，便于在游戏语言设置中无缝切换简体中文。
          </p>
        </div>
        <div class="mt-4">
          <button
            type="button"
            :disabled="busyKey !== null || project.engine !== 'renpy'"
            class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3.5 py-1.5 text-xs font-medium hover:bg-zinc-100 disabled:opacity-40 dark:border-white/10 dark:hover:bg-white/5"
            @click="handleExportRenpyTl"
          >
            <Loader2 v-if="busyKey === 'renpy'" class="h-3.5 w-3.5 animate-spin" />
            <span>{{ project.engine === 'renpy' ? '导出 tl/schinese' : '仅限 Ren\'Py 引擎' }}</span>
          </button>
        </div>
      </div>

      <!-- 3. .ntpack 译文包 -->
      <div class="flex flex-col justify-between rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900">
        <div>
          <div class="flex items-center gap-2 text-sm font-semibold">
            <Package class="h-4 w-4 text-indigo-500" />
            <span>导入 / 导出 .ntpack 译文包</span>
          </div>
          <p class="mt-1.5 text-xs leading-relaxed text-zinc-500 dark:text-zinc-400">
            默认合并。完整恢复仅适用于带完整快照标记的新包，不含图片 OCR 全局词条。
          </p>
          <label class="mt-3 flex items-center gap-2 text-xs">
            导入方式
            <select v-model="importMode" :disabled="busyKey !== null" class="rounded border p-1 dark:bg-zinc-900">
              <option value="merge">合并导入</option>
              <option value="overwrite">覆盖合并</option>
              <option value="restore">完整恢复</option>
            </select>
          </label>
        </div>
        <div class="mt-4 flex items-center gap-2">
          <button
            type="button"
            :disabled="busyKey !== null"
            class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3.5 py-1.5 text-xs font-medium hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
            @click="handleExportNtpack"
          >
            <Loader2 v-if="busyKey === 'ntpack_out'" class="h-3.5 w-3.5 animate-spin" />
            <span>导出 .ntpack</span>
          </button>
          <button
            type="button"
            :disabled="busyKey !== null"
            class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3.5 py-1.5 text-xs font-medium hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
            @click="handleImportNtpack"
          >
            <Upload class="h-3.5 w-3.5" />
            <span>导入 .ntpack</span>
          </button>
        </div>
      </div>

      <!-- 4. MTool JSON -->
      <div class="flex flex-col justify-between rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900">
        <div>
          <div class="flex items-center gap-2 text-sm font-semibold">
            <FileJson class="h-4 w-4 text-indigo-500" />
            <span>导出 MTool ManualTransFile.json</span>
          </div>
          <p class="mt-1.5 text-xs leading-relaxed text-zinc-500 dark:text-zinc-400">
            兼容 MTool 词典格式导出，适合作为备用方案与其他工具互通词库。
          </p>
          <label class="mt-2.5 inline-flex cursor-pointer items-center gap-1.5 text-xs text-zinc-600 dark:text-zinc-300">
            <input v-model="mtoolIncludeEmpty" type="checkbox" />
            <span>包含未翻译原文（导出原文待翻模板）</span>
          </label>
        </div>
        <div class="mt-4">
          <button
            type="button"
            :disabled="busyKey !== null"
            class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3.5 py-1.5 text-xs font-medium hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
            @click="handleExportMtool"
          >
            <Loader2 v-if="busyKey === 'mtool'" class="h-3.5 w-3.5 animate-spin" />
            <span>导出 MTool JSON</span>
          </button>
        </div>
      </div>
    </div>

    <!-- 快捷目录打开 -->
    <div class="flex flex-wrap items-center gap-2 text-xs">
      <button
        type="button"
        class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
        @click="handleOpenDir('game')"
      >
        <FolderOpen class="h-3.5 w-3.5" />
        <span>打开游戏目录</span>
      </button>
      <button
        type="button"
        class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-zinc-600 hover:bg-zinc-100 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
        @click="handleOpenDir('project')"
      >
        <FolderOpen class="h-3.5 w-3.5" />
        <span>打开项目数据目录</span>
      </button>
    </div>
  </div>
</template>
