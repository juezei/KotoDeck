<script setup lang="ts">
import { computed } from 'vue'
import { ArrowRight, CheckCircle2, Loader2 } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { getMountUnsupportedReason, isEngineMountSupported } from '@/api/projects'

const props = defineProps<{
  project: ProjectSummary
  totalLines: number
  translatedLines: number
  progressPct: number
  busyStep: string | null
  running: boolean
}>()

const canMount = computed(() => isEngineMountSupported(props.project.engine))
const mountUnsupportedTip = computed(() => getMountUnsupportedReason(props.project.engine))

const emit = defineEmits<{
  (e: 'extract'): void
  (e: 'translate'): void
  (e: 'toggle-mount'): void
}>()
</script>

<template>
  <!-- 4 步横排流水线卡片（置顶，首次进入直接看懂操作路径） -->
  <div class="grid grid-cols-1 gap-3 md:grid-cols-4">
    <!-- 1. 识别 -->
    <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
      <div>
        <div class="kt-text-sec flex items-center justify-between text-xs">
          <span class="font-mono">STEP 1</span>
          <CheckCircle2 class="h-4 w-4 text-[var(--emerald)]" />
        </div>
        <h3 class="mt-1.5 text-sm font-semibold">识别引擎</h3>
        <p class="kt-text-sec mt-1 font-mono text-xs">
          已识别：{{ project.engine || 'unknown' }}
        </p>
      </div>
      <div class="kt-text-muted mt-4 flex items-center justify-between text-xs">
        <span class="truncate">{{ project.id }}</span>
        <ArrowRight class="hidden h-3.5 w-3.5 md:block" />
      </div>
    </div>

    <!-- 2. 提取 -->
    <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
      <div>
        <div class="kt-text-sec flex items-center justify-between text-xs">
          <span class="font-mono">STEP 2</span>
          <CheckCircle2 v-if="totalLines > 0" class="h-4 w-4 text-[var(--emerald)]" />
        </div>
        <h3 class="mt-1.5 text-sm font-semibold">提取文本</h3>
        <p class="kt-text-sec mt-1 font-mono text-xs tabular-nums">
          {{ totalLines > 0 ? `已提取 ${totalLines.toLocaleString()} 句` : '尚未提取文本' }}
        </p>
      </div>
      <button
        type="button"
        :disabled="busyStep !== null"
        class="kt-border mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium hover:bg-[var(--bg-hover)] disabled:opacity-50"
        @click="emit('extract')"
      >
        <Loader2 v-if="busyStep === 'extract'" class="h-3.5 w-3.5 animate-spin" />
        <span>{{ totalLines > 0 ? '重新提取' : '提取文本' }}</span>
      </button>
    </div>

    <!-- 3. 翻译 -->
    <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
      <div>
        <div class="kt-text-sec flex items-center justify-between text-xs">
          <span class="font-mono">STEP 3</span>
          <CheckCircle2 v-if="progressPct >= 100 && totalLines > 0" class="h-4 w-4 text-[var(--emerald)]" />
        </div>
        <h3 class="mt-1.5 text-sm font-semibold">智能翻译</h3>
        <p class="kt-text-sec mt-1 font-mono text-xs tabular-nums">
          进度 {{ progressPct }}% ({{ translatedLines }}/{{ totalLines }})
        </p>
      </div>
      <button
        type="button"
        :disabled="busyStep !== null || running"
        class="kt-accent-btn mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
        @click="emit('translate')"
      >
        <Loader2 v-if="busyStep === 'translate'" class="h-3.5 w-3.5 animate-spin" />
        <span>开始翻译</span>
      </button>
    </div>

    <!-- 4. 挂载 -->
    <div class="kt-surface kt-border flex flex-col justify-between rounded-xl border p-4">
      <div>
        <div class="kt-text-sec flex items-center justify-between text-xs">
          <span class="font-mono">STEP 4</span>
          <CheckCircle2 v-if="project.hook_installed" class="h-4 w-4 text-[var(--emerald)]" />
        </div>
        <h3 class="mt-1.5 text-sm font-semibold">挂载生效</h3>
        <p
          class="mt-1 text-xs"
          :class="project.hook_installed ? 'text-[var(--emerald)]' : 'kt-text-sec'"
        >
          {{ !canMount ? '暂不支持运行期挂载（可离线提取/OCR）' : project.hook_installed ? '已挂载非侵入式补丁' : '尚未挂载' }}
        </p>
      </div>
      <button
        type="button"
        :disabled="busyStep !== null || !canMount"
        :title="canMount ? '' : mountUnsupportedTip"
        class="mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium disabled:opacity-50"
        :class="
          !canMount
            ? 'kt-border kt-text-muted cursor-not-allowed'
            : project.hook_installed
              ? 'border-[var(--rose)]/35 text-[var(--rose)] hover:bg-[var(--rose)]/10'
              : 'border-[var(--emerald)]/35 text-[var(--emerald)] hover:bg-[var(--emerald)]/10'
        "
        @click="emit('toggle-mount')"
      >
        <Loader2 v-if="busyStep === 'mount'" class="h-3.5 w-3.5 animate-spin" />
        <span>{{ !canMount ? '暂不支持挂载' : project.hook_installed ? '卸载还原' : '一键挂载' }}</span>
      </button>
    </div>
  </div>
</template>
