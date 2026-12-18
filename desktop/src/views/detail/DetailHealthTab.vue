<script setup lang="ts">
import { ref } from 'vue'
import { FilePlus2, Loader2, Stethoscope, Trash2 } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { deleteProject, getProjectDisplayTitle, importMissedTexts } from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import ProjectSavesCard from './ProjectSavesCard.vue'

const props = defineProps<{ project: ProjectSummary }>()
const emit = defineEmits<{ openHealth: [] }>()

const app = useAppStore()
const toast = useToastStore()

const importingMissed = ref(false)

async function handleImportMissed() {
  importingMissed.value = true
  try {
    const res = await importMissedTexts(props.project.id)
    if (res.project) app.upsertProject(res.project)
    const count = res.result.imported || 0
    if (count > 0) {
      toast.success(`已导入 ${count} 条运行期漏翻文本，可切换到「翻译工作台」补译`)
    } else {
      toast.info(res.result.note || '没有发现新的运行期漏翻文本')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '导入漏翻失败')
  } finally {
    importingMissed.value = false
  }
}

async function handleRemoveFromLibrary() {
  const title = getProjectDisplayTitle(props.project)
  const ok = await toast.confirm({
    title: '移出游戏库',
    message: `确定从 KotoDeck 中移出「${title}」吗？\n（仅删除 KotoDeck 内的词库与项目记录，不会删除磁盘上的游戏本体文件）`,
    confirmText: '确认移出',
    danger: true,
  })
  if (!ok) return
  try {
    await deleteProject(props.project.id)
    app.removeProject(props.project.id)
    toast.success(`已移出游戏库：${title}`)
    app.backToLibrary()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '移出失败')
  }
}
</script>

<template>
  <div class="grid gap-4 md:grid-cols-2">
    <!-- 1. 存档目录自动定位、一键备份与 WebDAV 云存档 -->
    <ProjectSavesCard :project="project" />

    <!-- 2. 游戏健康检查 -->
    <section class="flex flex-col justify-between gap-3 rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900">
      <div class="space-y-1">
        <h3 class="text-sm font-semibold">游戏环境健康体检</h3>
        <p class="text-xs text-zinc-500 dark:text-zinc-400">
          只读检查主程序与目录、版本记录、存档备份完整性及环境健康状态，支持一键修复与导出脱敏诊断报告
        </p>
      </div>
      <div>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
          @click="emit('openHealth')"
        >
          <Stethoscope class="h-3.5 w-3.5" />
          <span>运行健康检查与修复</span>
        </button>
      </div>
    </section>

    <!-- 3. 运行期漏句回收（自带官中模式下自动隐藏） -->
    <section
      v-if="project.translation_mode !== 'official_zh'"
      class="flex flex-col justify-between gap-3 rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900"
    >
      <div class="space-y-1">
        <h3 class="text-sm font-semibold">运行期漏翻文本回收</h3>
        <p class="text-xs text-zinc-500 dark:text-zinc-400">
          将游玩过程中动态捕获到的未提取对白/界面词条合并进项目文本表，随后可在「翻译工作台」统一补译
        </p>
      </div>
      <div>
        <button
          type="button"
          :disabled="importingMissed"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3.5 py-1.5 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleImportMissed"
        >
          <Loader2 v-if="importingMissed" class="h-3.5 w-3.5 animate-spin" />
          <FilePlus2 v-else class="h-3.5 w-3.5" />
          <span>导入运行期漏翻文本</span>
        </button>
      </div>
    </section>

    <!-- 4. 危险操作：移出游戏库 -->
    <section class="flex flex-col justify-between gap-3 rounded-xl border border-rose-500/25 bg-rose-500/5 p-5">
      <div class="space-y-1">
        <h3 class="text-sm font-semibold text-rose-600 dark:text-rose-400">移出游戏库</h3>
        <p class="text-xs text-zinc-500 dark:text-zinc-400">
          仅从 KotoDeck 中移除该游戏的项目记录与本地词库缓存，绝不会删除或修改磁盘上的游戏本体文件
        </p>
      </div>
      <div>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-rose-500"
          @click="handleRemoveFromLibrary"
        >
          <Trash2 class="h-3.5 w-3.5" />
          <span>从游戏库移出此游戏</span>
        </button>
      </div>
    </section>
  </div>
</template>
