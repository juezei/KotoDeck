<script setup lang="ts">
import { computed, ref } from 'vue'
import { FileArchive, FileCode2, FileJson, FolderOpen, Loader2, Package, Upload } from 'lucide-vue-next'
import { getProjectTotalLines, getProjectTranslatedLines, type ProjectSummary } from '@/api/client'
import { browsePath, getProjectCapabilities } from '@/api/projects'
import {
  exportMtool,
  exportNtpack,
  exportRenpyTl,
  exportStandalonePatch,
  importNtpack,
  openProjectDir,
  type TranslationExportResult,
} from '@/api/workbench'
import { useAppStore } from '@/stores/app'
import { guideExtractionKey, useFirstGuide } from '@/stores/firstGuide'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()

const emit = defineEmits<{ importMtool: [] }>()
const guide = useFirstGuide()
const app = useAppStore()
const toast = useToastStore()
const busyKey = ref<string | null>(null)

const caps = computed(() => getProjectCapabilities(props.project))
const totalLines = computed(() => getProjectTotalLines(props.project))
const translatedLines = computed(() => getProjectTranslatedLines(props.project))
const cacheSize = computed(() => Number(props.project.cache_size ?? translatedLines.value ?? 0))
const hasTranslated = computed(() => translatedLines.value > 0 || cacheSize.value > 0)

const canExportPatch = computed(() => caps.value.canExportPatch && hasTranslated.value)
const patchDisabledReason = computed(() => {
  if (!caps.value.canExportPatch) return caps.value.drawerNotice || '当前引擎暂不支持独立补丁 ZIP 导出'
  if (!hasTranslated.value) return '当前词库为 0 条译文，请先翻译后再导出独立补丁'
  return ''
})

const canExportRenpyTl = computed(() => props.project.engine === 'renpy' && hasTranslated.value)
const canExportNtpack = computed(() => hasTranslated.value)
const mtoolIncludeEmpty = ref(getProjectTranslatedLines(props.project) === 0)
const canExportMtool = computed(() => {
  if (!caps.value.canExportMtool) return false
  if (totalLines.value === 0) return false
  return mtoolIncludeEmpty.value || translatedLines.value > 0
})
const mtoolDisabledReason = computed(() => {
  if (!caps.value.canExportMtool) return '当前引擎暂不支持导出 MTool JSON'
  if (totalLines.value === 0) return '当前已提取 0 句原文，暂无可导出词条'
  if (!mtoolIncludeEmpty.value && translatedLines.value === 0) {
    return '当前已译 0 句；可勾选「包含未翻译原文」导出待翻模板'
  }
  return ''
})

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

function showExportResult(label: string, result: TranslationExportResult) {
  const matched = result.matched_extracted_count ?? result.translated
  const total = result.entries_count ?? result.entries ?? result.total ?? result.count
  const details = []
  if (matched !== undefined) details.push(`本作命中 ${matched} 条`)
  if (result.extra_entries_count) details.push(`额外 ${result.extra_entries_count} 条`)
  if (result.untranslated_count) details.push(`待翻原文 ${result.untranslated_count} 条`)
  if (total !== undefined && total !== matched) details.push(`共 ${total} 条`)
  const counts = details.length ? `（${details.join('，')}）` : ''
  const path = result.out || result.zip_path || result.path
  if (result.skipped || result.error || result.ok === false || !path?.trim() || total === 0) {
    toast.info(String(result.reason || result.error || '未确认导出结果，请检查项目数据目录'))
    return
  }
  const template = Number(result.untranslated_count) > 0 && !matched
  if (guide.active && totalLines.value > 0 && Number(total) > 0 && (Number(matched) > 0 || template)) {
    guide.exportsByExtraction.set(guideExtractionKey(props.project), {
      label: template ? '待翻模板' : label.trim(),
      path,
    })
  }
  toast.success(`${label}已导出${counts}${path ? `：${path}` : ''}`)
}

function handleExportPatch() {
  return runAction('patch', async () => {
    const res = await exportStandalonePatch(props.project.id)
    showExportResult('独立补丁 ZIP ', res.result)
  })
}

function handleExportRenpyTl() {
  return runAction('renpy', async () => {
    const res = await exportRenpyTl(props.project.id, 'schinese')
    showExportResult("Ren'Py tl/schinese ", res.result)
  })
}

function handleExportNtpack() {
  return runAction('ntpack_out', async () => {
    const res = await exportNtpack(props.project.id)
    showExportResult('译文包', res.result)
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

function handleExportMtool() {
  return runAction('mtool', async () => {
    const res = await exportMtool(props.project.id, { include_empty: mtoolIncludeEmpty.value })
    showExportResult('MTool JSON ', res.result)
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
      <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-5">
        <div>
          <div class="flex items-center gap-2 text-sm font-semibold">
            <FileArchive class="h-4 w-4 text-[var(--accent)]" />
            <span>导出独立补丁 ZIP</span>
          </div>
          <p class="kt-text-sec mt-1.5 text-xs leading-relaxed">
            {{
              caps.canExportPatch
                ? '将非侵入式 Loader 与当前词库打包成绿色补丁包，解压到游戏目录即可直接游玩，方便分享给朋友。'
                : (caps.drawerNotice || '当前引擎暂不支持运行期挂载与独立补丁 ZIP 导出，请使用词库导出或局内 OCR。')
            }}
          </p>
        </div>
        <div class="mt-4">
          <button
            type="button"
            :disabled="busyKey !== null || !canExportPatch"
            :aria-label="patchDisabledReason || '导出补丁 ZIP'"
            class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-45"
            @click="handleExportPatch"
          >
            <Loader2 v-if="busyKey === 'patch'" class="h-3.5 w-3.5 animate-spin" />
            <span>{{ !caps.canExportPatch ? '当前引擎不支持补丁 ZIP' : !hasTranslated ? '暂无译文（0 条）' : '导出补丁 ZIP' }}</span>
          </button>
        </div>
      </div>

      <!-- 2. Ren'Py tl/schinese -->
      <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-5">
        <div>
          <div class="flex items-center gap-2 text-sm font-semibold">
            <FileCode2 class="h-4 w-4 text-[var(--accent)]" />
            <span>导出 Ren'Py tl/schinese</span>
          </div>
          <p class="kt-text-sec mt-1.5 text-xs leading-relaxed">
            生成标准 Ren'Py 原生翻译目录结构，便于在游戏语言设置中无缝切换简体中文。
          </p>
        </div>
        <div class="mt-4">
          <button
            type="button"
            :disabled="busyKey !== null || !canExportRenpyTl"
            :aria-label="project.engine !== 'renpy' ? '仅限 Ren\'Py 引擎' : (!hasTranslated ? '当前词库为空（0 条译文）' : '')"
            class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-1.5 text-xs font-medium hover:bg-[var(--bg-hover)] disabled:cursor-not-allowed disabled:opacity-40"
            @click="handleExportRenpyTl"
          >
            <Loader2 v-if="busyKey === 'renpy'" class="h-3.5 w-3.5 animate-spin" />
            <span>{{ project.engine !== 'renpy' ? '仅限 Ren\'Py 引擎' : !hasTranslated ? '暂无译文（0 条）' : '导出 tl/schinese' }}</span>
          </button>
        </div>
      </div>

      <!-- 3. .ntpack 译文包 -->
      <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-5">
        <div>
          <div class="flex items-center gap-2 text-sm font-semibold">
            <Package class="h-4 w-4 text-[var(--accent)]" />
            <span>导入 / 导出 .ntpack 译文包</span>
          </div>
          <p class="kt-text-sec mt-1.5 text-xs leading-relaxed">
            默认合并。完整恢复仅适用于带完整快照标记的新包，不含图片 OCR 全局词条。
          </p>
          <label class="mt-3 flex items-center gap-2 text-xs">
            导入方式
            <select v-model="importMode" :disabled="busyKey !== null" class="kt-elevated kt-border rounded border p-1">
              <option value="merge">合并导入</option>
              <option value="overwrite">覆盖合并</option>
              <option value="restore">完整恢复</option>
            </select>
          </label>
        </div>
        <div class="mt-4 flex items-center gap-2">
          <button
            type="button"
            :disabled="busyKey !== null || !canExportNtpack"
            :title="canExportNtpack ? '' : '当前词库为空（0 条译文），暂无可导出的 .ntpack'"
            class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-1.5 text-xs font-medium hover:bg-[var(--bg-hover)] disabled:cursor-not-allowed disabled:opacity-45"
            @click="handleExportNtpack"
          >
            <Loader2 v-if="busyKey === 'ntpack_out'" class="h-3.5 w-3.5 animate-spin" />
            <span>{{ canExportNtpack ? '导出 .ntpack' : '暂无译文（0 条）' }}</span>
          </button>
          <button
            type="button"
            :disabled="busyKey !== null"
            class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-1.5 text-xs font-medium hover:bg-[var(--bg-hover)] disabled:opacity-50"
            @click="handleImportNtpack"
          >
            <Upload class="h-3.5 w-3.5" />
            <span>导入 .ntpack</span>
          </button>
        </div>
      </div>

      <!-- 4. MTool JSON -->
      <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-5">
        <div>
          <div class="flex items-center gap-2 text-sm font-semibold">
            <FileJson class="h-4 w-4 text-[var(--accent)]" />
            <span>MTool ManualTransFile.json</span>
          </div>
          <p class="kt-text-sec mt-1.5 text-xs leading-relaxed">
            {{
              caps.canExportMtool
                ? '可合并导入已有译文，也可导出校对后的词典或待翻模板。'
                : '当前引擎暂不支持导出 MTool JSON 词典。'
            }}
          </p>
          <label v-if="caps.canExportMtool" class="kt-text-sec mt-2.5 inline-flex cursor-pointer items-center gap-1.5 text-xs">
            <input v-model="mtoolIncludeEmpty" type="checkbox" class="accent-[var(--accent)]" />
            <span>包含未翻译原文（导出原文待翻模板）</span>
          </label>
        </div>
        <div class="mt-4 flex flex-wrap gap-2">
          <button type="button" class="kt-border rounded-lg border px-3.5 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-45"
            :disabled="busyKey !== null" @click="emit('importMtool')">导入 MTool JSON</button>
          <button
            type="button"
            :disabled="busyKey !== null || !canExportMtool"
            :title="mtoolDisabledReason"
            class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-1.5 text-xs font-medium hover:bg-[var(--bg-hover)] disabled:cursor-not-allowed disabled:opacity-45"
            @click="handleExportMtool"
          >
            <Loader2 v-if="busyKey === 'mtool'" class="h-3.5 w-3.5 animate-spin" />
            <span>{{ !caps.canExportMtool ? '当前引擎不支持 MTool 导出' : totalLines === 0 ? '暂无原文（0 条）' : '导出 MTool JSON' }}</span>
          </button>
        </div>
      </div>
    </div>

    <!-- 快捷目录打开（项目导出与数据目录，避免与下方存档卡片的「打开游戏目录」重复） -->
    <div class="flex flex-wrap items-center gap-2 text-xs">
      <button
        type="button"
        class="kt-border kt-text-sec inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 hover:bg-[var(--bg-hover)]"
        @click="handleOpenDir('project')"
      >
        <FolderOpen class="h-3.5 w-3.5" />
        <span>打开项目数据目录（导出文件所在位置）</span>
      </button>
      <button
        type="button"
        class="kt-border kt-text-sec inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 hover:bg-[var(--bg-hover)]"
        @click="handleOpenDir('game')"
      >
        <FolderOpen class="h-3.5 w-3.5" />
        <span>打开游戏安装目录</span>
      </button>
    </div>
  </div>
</template>
