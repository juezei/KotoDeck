<script setup lang="ts">
import { FilePlus2, Stethoscope, Trash2 } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { deleteProject, getProjectDisplayTitle } from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import ProjectSavesCard from './ProjectSavesCard.vue'

const props = defineProps<{ project: ProjectSummary; observationsDisabled?: boolean }>()
const emit = defineEmits<{ openHealth: []; openObservations: [] }>()

const app = useAppStore()
const toast = useToastStore()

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
    <section class="kt-surface kt-border flex flex-col justify-between gap-3 rounded-xl border p-5">
      <div class="space-y-1">
        <h3 class="text-sm font-semibold">游戏环境健康体检</h3>
        <p class="kt-text-sec text-xs">
          只读检查主程序与目录、版本记录、存档备份完整性及环境健康状态，支持一键修复与导出脱敏诊断报告
        </p>
      </div>
      <div>
        <button
          type="button"
          class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium"
          @click="emit('openHealth')"
        >
          <Stethoscope class="h-3.5 w-3.5" />
          <span>运行健康检查与修复</span>
        </button>
      </div>
    </section>

    <!-- 3. 运行期漏句回收 -->
    <section
      class="kt-surface kt-border flex flex-col justify-between gap-3 rounded-xl border p-5"
    >
      <div class="space-y-1">
        <h3 class="text-sm font-semibold">运行期漏翻文本回收</h3>
        <p class="kt-text-sec text-xs">
          查看当前安装的漏句观察记录，核对后收录原文或选句补译。
        </p>
      </div>
      <div>
        <button
          type="button"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
          :disabled="observationsDisabled"
          @click="emit('openObservations')"
        >
          <FilePlus2 class="h-3.5 w-3.5" />
          <span>查看运行期记录</span>
        </button>
      </div>
    </section>

    <!-- 4. 危险操作：移出游戏库 -->
    <section class="flex flex-col justify-between gap-3 rounded-xl border border-[var(--rose)]/25 bg-[var(--rose)]/5 p-5">
      <div class="space-y-1">
        <h3 class="text-sm font-semibold text-[var(--rose)]">移出游戏库</h3>
        <p class="kt-text-sec text-xs">
          仅从 KotoDeck 中移除该游戏的项目记录与本地词库缓存，绝不会删除或修改磁盘上的游戏本体文件
        </p>
      </div>
      <div>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg bg-[var(--rose)] px-3.5 py-1.5 text-xs font-medium text-white hover:brightness-110"
          @click="handleRemoveFromLibrary"
        >
          <Trash2 class="h-3.5 w-3.5" />
          <span>从游戏库移出此游戏</span>
        </button>
      </div>
    </section>
  </div>
</template>
