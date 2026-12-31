<script setup lang="ts">
import { computed } from 'vue'
import type { ProjectSummary } from '@/api/client'
import { isTauriRuntime } from '@/api/overlay'
import type { RuntimeObservation } from '@/api/runtimeObservations'
import { isPendingObservation, OBSERVATION_PAGE_SIZE, useRuntimeObservations } from '@/composables/useRuntimeObservations'

const props = defineProps<{ projectId: string; installation?: string; installationLabel?: string; engine?: string; canInspectMount?: boolean }>()
const emit = defineEmits<{ project: [project: ProjectSummary]; task: [id: string]; openHealth: [] }>()
const {
  page, offset, busy, locked, error, notice, selected, quote, review, clearing, ocr,
  read, startOcr, toggleSelection, estimate, submit, confirmReview,
} = useRuntimeObservations(
  () => ({ projectId: props.projectId, installation: props.installation || '' }),
  { project: (project) => emit('project', project), task: (id) => emit('task', id) },
)
const { picking, active: capturing, status: ocrStatus } = ocr
const nativeAvailable = isTauriRuntime()
const loopbackEngine = computed(() => props.engine === 'rpgmaker' || props.engine === 'tyrano')
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'short', timeStyle: 'short' })
const actionClass = 'kt-border rounded-md border px-2.5 py-1.5 hover:bg-[var(--bg-hover)] disabled:opacity-50'
const sourceLabels: Record<string, string> = {
  runtime_missed: 'Ren’Py 漏翻文件', ocr: '本地 WinRT OCR', rpgmaker: 'RPG Maker MV/MZ 回环', tyrano: 'Tyrano 回环',
}

function sourceName(row: RuntimeObservation) {
  return sourceLabels[row.source] || row.source
}

function formatTime(value: number) {
  return dateFormat.format(value * 1000)
}

function refresh() {
  return read({ op: 'list', offset: offset.value })
}
</script>

<template>
  <section aria-label="运行期查漏" class="space-y-3 text-xs text-[var(--text-primary)]">
    <p v-if="!projectId" class="kt-text-sec">请先选择要观察的游戏。</p>
    <template v-else>
      <div class="flex flex-wrap items-center gap-1.5">
        <button type="button" :class="actionClass" :disabled="locked" @click="refresh">刷新观察</button>
        <button v-if="page?.renpy_refresh_available" type="button" :class="actionClass"
          :disabled="locked || page.paused" @click="read({ op: 'refresh', offset: 0 })">读取漏翻文件</button>
        <button v-if="capturing" type="button" :class="actionClass" @click="ocr.stop">停止 OCR</button>
        <button v-else type="button" :class="actionClass" :disabled="!nativeAvailable || locked || !page || page.paused"
          @click="startOcr">{{ picking ? '正在框选…' : '框选并开始观察 OCR' }}</button>
        <button v-if="page" type="button" :class="actionClass" :disabled="locked"
          @click="read({ op: 'pause', paused: !page.paused, offset })">{{ page.paused ? '恢复观察' : '暂停观察' }}</button>
        <button type="button" :class="actionClass" :disabled="locked || !page?.total"
          @click="read({ op: 'export', offset })">导出 JSON</button>
        <button type="button" :class="actionClass" :disabled="locked || !page?.total"
          @click="clearing = true">清空观察</button>
      </div>

      <div v-if="clearing" class="kt-elevated kt-border space-y-2 rounded-lg border p-2.5">
        <p>清空当前安装的观察记录？已收录的原文和译文会保留。</p>
        <div class="flex flex-wrap gap-2">
          <button type="button" :class="actionClass" class="text-[var(--rose)]" :disabled="locked"
            @click="read({ op: 'clear', confirm: true, offset: 0 })">确认清空观察</button>
          <button type="button" :class="actionClass" :disabled="locked" @click="clearing = false">取消清空</button>
        </div>
      </div>

      <p v-if="error" role="alert" class="break-words text-[var(--rose)]">{{ error }}</p>
      <p v-if="notice" role="status" class="break-words text-[var(--accent)]">{{ notice }}</p>
      <p v-if="busy" role="status" class="kt-text-sec">正在处理…</p>
      <p v-if="ocrStatus" role="status" class="kt-text-sec">{{ ocrStatus }}</p>
      <p v-if="!nativeAvailable" class="kt-text-sec">在 Windows 桌面端可框选并使用本地 WinRT OCR。</p>

      <template v-if="page">
        <div class="kt-text-sec flex flex-wrap gap-x-3 gap-y-1 tabular-nums">
          <span class="max-w-full break-words">安装 {{ installationLabel || page.installation }}</span>
          <span>{{ page.total }} 条观察 · {{ page.pending_count }} 条待译 · {{ page.pending_characters }} 字</span>
          <span v-if="page.paused" class="text-[var(--amber)]">观察已暂停</span>
        </div>
        <p v-if="page.loopback_available" class="kt-text-sec">已启用漏句收集的回环记录会显示在这里。</p>
        <p v-else-if="loopbackEngine" class="kt-text-sec">当前安装无法核实回环归属，可用框选 OCR 查漏。</p>
        <p v-if="!page.total" class="kt-text-sec">
          {{ page.renpy_refresh_available ? '暂无记录，可读取漏翻文件或框选游戏画面。' : '暂无观察记录，可框选游戏画面开始采集。' }}
        </p>
        <ul v-else class="space-y-1.5">
          <li v-for="row in page.items" :key="JSON.stringify([row.source, row.region, row.text])"
            class="kt-surface kt-border space-y-2 rounded-lg border p-2.5">
            <div class="kt-text-sec flex flex-wrap gap-x-2.5 gap-y-0.5 tabular-nums">
              <span>{{ sourceName(row) }}</span>
              <span :title="'首次检测 ' + formatTime(row.first)">最近检测 {{ formatTime(row.last) }}</span>
              <span>检测 {{ row.count }} 次</span>
              <span v-if="row.region" class="font-mono">区域 {{ row.region }}</span>
            </div>
            <p class="whitespace-pre-wrap break-words [overflow-wrap:anywhere]">{{ row.text }}</p>
            <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span :class="row.review ? 'text-[var(--amber)]' : 'kt-text-sec'">{{ row.action }}</span>
              <button v-if="row.status === 'check_mount' && canInspectMount" type="button"
                :class="actionClass" :disabled="locked" @click="emit('openHealth')">查看挂载检查</button>
              <label v-if="isPendingObservation(row)" class="inline-flex items-center gap-1.5">
                <input type="checkbox" class="accent-[var(--accent)]" :disabled="locked" :checked="selected.has(row.text)"
                  @change="toggleSelection(row, ($event.target as HTMLInputElement).checked)" />
                选中待译
              </label>
              <button v-if="row.review" type="button" class="text-[var(--accent)] disabled:opacity-50" :disabled="locked"
                @click="review = row">预览收录</button>
            </div>
            <div v-if="review && review.text === row.text && review.source === row.source && review.region === row.region"
              class="kt-elevated kt-border space-y-2 rounded border p-2.5">
              <p>请核对上方原文。确认后将它收进当前安装的正式原文。</p>
              <p v-if="review.similar" class="kt-text-sec break-words">可能对应的静态原文 {{ review.similar }}</p>
              <div class="flex flex-wrap gap-2">
                <button type="button" :class="actionClass" :disabled="locked" @click="confirmReview">确认收录原文</button>
                <button type="button" :class="actionClass" :disabled="locked" @click="review = null">取消收录</button>
              </div>
            </div>
          </li>
        </ul>

        <div v-if="page.total > OBSERVATION_PAGE_SIZE || offset > 0" class="flex flex-wrap items-center gap-2 tabular-nums">
          <button type="button" :class="actionClass" :disabled="locked || offset === 0"
            @click="read({ op: 'list', offset: offset - OBSERVATION_PAGE_SIZE })">上一页</button>
          <span class="kt-text-sec">第 {{ offset / OBSERVATION_PAGE_SIZE + 1 }} 页</span>
          <button type="button" :class="actionClass" :disabled="locked || offset + OBSERVATION_PAGE_SIZE >= page.total"
            @click="read({ op: 'list', offset: offset + OBSERVATION_PAGE_SIZE })">下一页</button>
        </div>

        <div v-if="selected.size" class="kt-border space-y-2 border-t pt-2.5">
          <div class="flex flex-wrap items-center gap-2">
            <span class="kt-text-sec tabular-nums">已选 {{ selected.size }} 条唯一原文</span>
            <button type="button" :class="actionClass" :disabled="locked" @click="estimate">估算所选费用</button>
          </div>
          <div v-if="quote" class="kt-elevated kt-border space-y-2 rounded-lg border p-2.5">
            <p v-if="quote.estimate.estimated.missing_lines" class="break-words tabular-nums">
              待译 {{ quote.estimate.estimated.missing_lines }} 条 · {{ quote.estimate.estimated.batches }} 批
              · 预估 ¥{{ quote.estimate.estimated.cost_cny.toFixed(4) }} · {{ quote.estimate.price_label }}
              <span v-if="quote.estimate.estimated.context_lines">
                · 含上下文 {{ quote.estimate.estimated.context_lines }} 行，约 {{ quote.estimate.estimated.context_tokens }} tokens
                <template v-if="quote.estimate.estimated.context_cost_cny != null">（¥{{ quote.estimate.estimated.context_cost_cny.toFixed(4) }}）</template>
              </span>
            </p>
            <p v-else>所选原文已有译文。</p>
            <div class="flex flex-wrap gap-2">
              <button v-if="quote.estimate.estimated.missing_lines" type="button" :disabled="locked"
                class="kt-accent-btn rounded-md px-2.5 py-1.5 disabled:opacity-50" @click="submit">确认提交翻译任务</button>
              <button type="button" :class="actionClass" :disabled="locked" @click="quote = null">关闭估价</button>
            </div>
          </div>
        </div>
      </template>
    </template>
  </section>
</template>
