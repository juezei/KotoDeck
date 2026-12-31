<script setup lang="ts">
import { computed } from 'vue'
import type { WolfLanguage, WolfSource, WolfSummary } from '@/api/wolf'

const props = defineProps<{
  summary?: WolfSummary
  reason: string
  warning: string
  disabled: boolean
  existing: boolean
  changed: boolean
  hasLines: boolean
  retranslating?: boolean
}>()
const language = defineModel<WolfLanguage>({ required: true })
const confirmed = defineModel<boolean>('confirmed', { required: true })
defineEmits<{ toggleOverlay: []; proofread: []; showSteps: []; confirmEmpty: [confirmation: string] }>()

const labels: Record<WolfLanguage, string> = {
  auto: '自动', ja: '日文', en: '英文', ko: '韩文', zh: '中文', unlocalized: '仅通用项',
}
const sourceNames: Record<WolfSource, string> = {
  map: '地图', common_event: '公共事件', database: '数据库', mtool: 'MTool 词典', text: '通用明文', localized: '语言目录',
}
const sources = computed(() => (Object.keys(sourceNames) as WolfSource[])
  .filter(key => props.summary?.source_counts?.[key] != null)
  .map(key => sourceNames[key] + ' ' + props.summary?.source_counts?.[key]).join(' · '))
const gaps = computed(() => {
  const items: string[] = []
  for (const [key, group] of Object.entries(props.summary?.coverage ?? {})) {
    if (!group.total) continue
    const details = [
      group.skipped_language && '按语言跳过 ' + group.skipped_language,
      group.skipped_file_limit && '文件数超限跳过 ' + group.skipped_file_limit,
      group.skipped_size && '过大跳过 ' + group.skipped_size,
      group.skipped_item_limit && '条目超限跳过 ' + group.skipped_item_limit,
      group.truncated && '内容截断 ' + group.truncated,
      group.failed && '读取失败 ' + group.failed,
    ].filter(Boolean)
    const label = key === 'text' ? '明文' : sourceNames[key as WolfSource]
    items.push([label + ' ' + group.scanned + '/' + group.total, ...details].join('，'))
  }
  return items.join(' · ')
})
const directories = computed(() => Object.entries(props.summary?.languages ?? {}).map(([code, stats]) =>
  (labels[code as WolfLanguage] ?? code) + ' ' + stats.scanned + '/' + stats.total + ' 个文件，入选 ' + stats.ui_items + ' 条'
).join(' · '))
</script>

<template>
  <section aria-label="Wolf 提取来源" class="kt-surface kt-border space-y-2 rounded-xl border p-4 text-xs leading-relaxed tabular-nums">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <strong>Wolf · 当前安装</strong>
      <label class="inline-flex items-center gap-2">
        源语言
        <select v-model="language" aria-label="源语言" :disabled="disabled"
          class="kt-elevated kt-border rounded-lg border px-2 py-1 disabled:opacity-50">
          <option v-for="(label, code) in labels" :key="code" :value="code">{{ label }}</option>
        </select>
      </label>
    </div>
    <p class="kt-text-sec">自动按日文、英文、韩文、中文依次选择明文目录。「仅通用项」跳过语言目录。</p>
    <div aria-live="polite" class="space-y-1">
      <p v-if="summary?.retained" class="text-[var(--amber)]">本次未替换原文，已保留上次成功的快照。请重新选择源语言并重新提取后再翻译。</p>
      <p v-else-if="changed && hasLines" class="text-[var(--amber)]">源语言已更改，请重新提取后再翻译。</p>
      <div v-if="summary?.retained && summary.empty_confirmation && !changed" class="flex flex-wrap gap-2">
        <span>本次仅扫描通用项，结果为 0 句。确认后将重新扫描并清空当前安装的原文快照，保留词库。</span>
        <button type="button" class="text-[var(--accent)] disabled:opacity-50" :disabled="disabled"
          @click="$emit('confirmEmpty', summary.empty_confirmation)">确认采用空结果</button>
      </div>
      <template v-if="summary">
        <p>上次请求 {{ labels[summary.source_language ?? 'auto'] }} · 实际选择 {{ summary.effective_language ? labels[summary.effective_language] : '未记录' }}</p>
        <p v-if="!summary.retained" class="flex flex-wrap gap-x-3">
          <span>去重原文 {{ summary.unique_sources ?? '—' }} 条</span>
          <span>已有译文 {{ summary.existing_translations ?? '—' }} 条</span>
          <span v-if="summary.needs_review" class="text-[var(--amber)]">已有缓存未通过校验 {{ summary.needs_review }} 条</span>
          <span v-if="summary.skipped_localized">中文免送翻 {{ summary.skipped_localized }} 条</span>
          <strong>待译 {{ summary.untranslated ?? '—' }} 条</strong>
        </p>
        <p v-if="sources" class="kt-text-sec">来源（事件按位置计数，界面文本已去重） · {{ sources }}<span v-if="summary.imported_existing"> · 本次导入译文 {{ summary.imported_existing }} 条</span></p>
        <p v-if="directories" class="kt-text-sec">目录扫描 · {{ directories }}</p>
        <p v-if="gaps" class="kt-text-sec">文件扫描 · {{ gaps }}</p>
        <p v-if="summary.truncated || summary.wolf_archives" class="text-[var(--amber)]">
          <span v-if="summary.truncated">扫描已截断，部分内容未覆盖。</span>
          <span v-if="summary.wolf_archives">未读取 {{ summary.wolf_archives }} 个 .wolf 封包。</span>
        </p>
      </template>
      <p v-if="warning" class="text-[var(--amber)]">{{ warning }}</p>
      <p v-if="summary?.languages?.zh?.total && !summary.languages.zh.ui_items && summary.effective_language !== 'zh'"
        class="text-[var(--amber)]">另有中文目录，请优先检查游戏自带译文，避免重复付费。</p>
      <p v-if="reason" class="kt-text-sec break-all select-text">{{ reason }}</p>
    </div>
    <label v-if="warning && !existing && !changed && !summary?.retained && (retranslating || summary?.untranslated !== 0) && hasLines"
      class="inline-flex items-center gap-2">
      <input v-model="confirmed" type="checkbox" :disabled="disabled" class="accent-[var(--accent)]" />
      已核对来源，确认所选范围的翻译费用
    </label>
    <div class="flex flex-wrap gap-3 text-[var(--accent)]">
      <button v-if="existing" type="button" :disabled="disabled" @click="$emit('showSteps')">去自主翻译提取文本</button>
      <button v-if="hasLines" type="button" @click="$emit('proofread')">去校对</button>
      <button type="button" @click="$emit('toggleOverlay')">局内 OCR 伴随窗</button>
    </div>
  </section>
</template>
