<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Image as ImageIcon, Loader2, Save, ScanSearch, Sparkles } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import {
  fetchProjectImages,
  getImageFileUrl,
  scanProjectImages,
  translateProjectImages,
  updateSingleImage,
  type ImageOcrItem,
  type ImageOcrLine,
} from '@/api/workbench'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const toast = useToastStore()

const items = ref<ImageOcrItem[]>([])
const scannedAt = ref(0)
const checkedCount = ref(0)
const selectedId = ref<string | null>(null)
const previewKind = ref<'orig' | 'preview'>('orig')
const loading = ref(false)
const saving = ref(false)
const draftLines = ref<ImageOcrLine[]>([])

const selectedItem = computed(() =>
  items.value.find((x) => x.id === selectedId.value) || null
)

async function loadImages() {
  loading.value = true
  try {
    const res = await fetchProjectImages(props.project.id) as { items?: ImageOcrItem[]; scanned_at?: number; checked?: number }
    items.value = res.items || []
    scannedAt.value = Number(res.scanned_at || 0)
    checkedCount.value = Number(res.checked || 0)
    if (items.value.length > 0 && !selectedItem.value) {
      selectImage(items.value[0])
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载图片清单失败')
  } finally {
    loading.value = false
  }
}

function selectImage(item: ImageOcrItem) {
  selectedId.value = item.id
  previewKind.value = item.status === 'rendered' ? 'preview' : 'orig'
  draftLines.value = (item.lines || []).map((l) => ({ ...l }))
}

async function handleScan() {
  try {
    await scanProjectImages(props.project.id, 'ui')
    toast.success('已启动游戏图片扫描任务（可在任务中心查看进度）')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动扫描失败')
  }
}

async function handleTranslateAll() {
  try {
    await translateProjectImages(props.project.id)
    toast.success('已启动批量图片 OCR 与回填渲染任务')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动 OCR 翻译失败')
  }
}

async function handleSaveLines() {
  if (!selectedItem.value) return
  saving.value = true
  try {
    const res = await updateSingleImage(props.project.id, selectedItem.value.id, draftLines.value)
    if (res.item) {
      const idx = items.value.findIndex((x) => x.id === res.item.id)
      if (idx >= 0) items.value[idx] = res.item
      selectImage(res.item)
    }
    toast.success('已保存译文并重新渲染预览')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    saving.value = false
  }
}

watch(() => props.project.id, () => {
  selectedId.value = null
  loadImages()
})
onMounted(loadImages)
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <span class="text-xs text-zinc-500 dark:text-zinc-400">
        共扫描到 {{ items.length }} 张游戏内图片
      </span>
      <div class="flex items-center gap-2">
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleScan"
        >
          <ScanSearch class="h-3.5 w-3.5" />
          <span>扫描 UI 图片</span>
        </button>
        <button
          type="button"
          :disabled="items.length === 0"
          class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
          @click="handleTranslateAll"
        >
          <Sparkles class="h-3.5 w-3.5" />
          <span>批量 OCR 翻译与渲染</span>
        </button>
      </div>
    </div>

    <div v-if="loading" class="flex items-center justify-center py-14 text-sm text-zinc-500">
      <Loader2 class="mr-2 h-4 w-4 animate-spin" />
      <span>加载图片列表...</span>
    </div>

    <div
      v-else-if="items.length === 0"
      class="kt-border flex flex-col items-center justify-center rounded-xl border border-dashed py-14 text-center"
    >
      <ImageIcon class="kt-text-muted h-9 w-9" :stroke-width="1.5" />
      <p v-if="scannedAt > 0" class="kt-text-sec mt-2.5 text-sm">
        已扫描 {{ checkedCount }} 张候选图片，未检测到需要翻译的外文 UI 图片
      </p>
      <p v-else class="kt-text-sec mt-2.5 text-sm">尚未扫描游戏图片，点击上方「扫描 UI 图片」开始</p>
    </div>

    <!-- 左右分栏 -->
    <div v-else class="grid grid-cols-1 gap-4 lg:grid-cols-[260px_1fr]">
      <!-- 左栏：缩略图与路径列表 -->
      <div class="kt-surface kt-border max-h-[560px] divide-y divide-[var(--border-subtle)] overflow-y-auto rounded-xl border">
        <button
          v-for="it in items"
          :key="it.id"
          type="button"
          class="flex w-full items-center gap-2.5 px-3 py-2 text-left text-xs transition-colors"
          :class="
            selectedId === it.id
              ? 'bg-[var(--accent)]/12 text-[var(--accent)]'
              : 'hover:bg-[var(--bg-hover)]'
          "
          @click="selectImage(it)"
        >
          <img
            :src="getImageFileUrl(project.id, it.id, 'orig')"
            :alt="it.rel_path"
            class="kt-border h-10 w-12 shrink-0 rounded border object-cover"
          />
          <div class="min-w-0 flex-1">
            <p class="truncate font-mono">{{ it.rel_path }}</p>
            <p class="kt-text-muted mt-0.5 text-[11px]">
              {{ it.status || 'scanned' }} · {{ (it.lines || []).length }} 处文字
            </p>
          </div>
        </button>
      </div>

      <!-- 右栏：大图预览 + OCR 文本编辑 -->
      <div
        v-if="selectedItem"
        class="kt-surface kt-border space-y-4 rounded-xl border p-4"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="kt-text-sec truncate font-mono text-xs">{{ selectedItem.rel_path }}</span>
          <div class="kt-border flex items-center gap-1 rounded-lg border p-0.5 text-xs">
            <button
              type="button"
              class="rounded px-2 py-0.5"
              :class="previewKind === 'orig' ? 'kt-accent-btn' : 'kt-text-sec'"
              @click="previewKind = 'orig'"
            >
              原图
            </button>
            <button
              type="button"
              class="rounded px-2 py-0.5"
              :class="previewKind === 'preview' ? 'kt-accent-btn' : 'kt-text-sec'"
              @click="previewKind = 'preview'"
            >
              汉化预览
            </button>
          </div>
        </div>

        <div class="kt-elevated kt-border flex max-h-72 items-center justify-center overflow-hidden rounded-lg border p-2">
          <img
            :src="getImageFileUrl(project.id, selectedItem.id, previewKind)"
            :alt="selectedItem.rel_path"
            class="max-h-68 max-w-full object-contain"
          />
        </div>

        <div class="space-y-2">
          <div class="flex items-center justify-between">
            <h4 class="text-xs font-semibold">识别结果与回填译文</h4>
            <button
              type="button"
              :disabled="saving || draftLines.length === 0"
              class="kt-accent-btn inline-flex items-center gap-1 rounded-lg px-3 py-1 text-xs font-medium disabled:opacity-50"
              @click="handleSaveLines"
            >
              <Loader2 v-if="saving" class="h-3.5 w-3.5 animate-spin" />
              <Save v-else class="h-3.5 w-3.5" />
              <span>保存并渲染</span>
            </button>
          </div>

          <div v-if="draftLines.length === 0" class="kt-text-muted py-4 text-center text-xs">
            该图片尚未识别出文字，请先运行「批量 OCR 翻译与渲染」
          </div>
          <div v-for="(line, idx) in draftLines" :key="idx" class="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <input
              v-model="line.src"
              readonly
              class="kt-elevated kt-border kt-text-sec rounded-lg border px-2.5 py-1.5 text-xs"
            />
            <input
              v-model="line.dst"
              placeholder="输入回填译文"
              class="kt-border rounded-lg border bg-transparent px-2.5 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
            />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
