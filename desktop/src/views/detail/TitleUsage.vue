<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import type { ProjectSummary, TitleCandidate, TitleUsageEvidence } from '@/api/client'
import { updateTitleUsage } from '@/api/titleUsage'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'
import { titleRegions } from '@/utils/communityTitles'

const props = defineProps<{
  project: ProjectSummary
  item: TitleCandidate
  summary?: { label: string; items: TitleCandidate[]; duplicates: Set<TitleUsageEvidence> }
}>()
const categories = { guide: '攻略', review: '评测', translation: '汉化发布', discussion: '讨论' }
const app = useAppStore()
const toast = useToastStore()
const busy = ref(false)
const draft = ref<TitleUsageEvidence>()
let disposed = false
onBeforeUnmount(() => { disposed = true })

async function save(removeUrl?: string) {
  if (busy.value) return
  const change = removeUrl ? { remove_url: removeUrl } : { evidence: { ...draft.value } }
  const current = props.project
  busy.value = true
  try {
    const { project } = await updateTitleUsage(current, props.item.id, change)
    if (disposed || current.id !== props.project.id || current.release_id !== props.project.release_id ||
      (current.active_installation_id || current.game_dir) !== (props.project.active_installation_id || props.project.game_dir)) return
    app.upsertProject(project)
    if (!removeUrl) draft.value = undefined
    toast.success(removeUrl ? '已移除出处' : '已记录译名用法')
  } catch (error) {
    if (!disposed) toast.error(error instanceof Error ? error.message : '保存用法失败')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <details v-if="summary" class="mt-1 space-y-2">
    <summary class="cursor-pointer text-[var(--accent)]">{{ summary.label }}</summary>
    <p class="kt-text-sec">同版简繁写法合计。原发用法按站点去重，排除转载和资料条目。至少两个独立原发出处才标为惯用名候选，采用仍需确认。</p>
    <div v-for="peer in summary.items" :key="peer.id" class="space-y-1">
      <p v-if="summary.items.length > 1" class="kt-text-sec truncate">{{ peer.text }} · {{ peer.source }} {{ peer.external_id }}</p>
      <div v-for="row in peer.usage_evidence" :key="row.url" class="kt-elevated space-y-1 rounded p-2">
        <div class="flex flex-wrap justify-between gap-1">
          <span>{{ row.category && categories[row.category] }} · {{ titleRegions[row.locale || ''] || '地区未知' }}</span>
          <span v-if="row.collected" class="kt-text-sec">自动采集 · 待核对</span>
          <span v-if="row.mirror_keys?.length" class="kt-text-sec">已合并 {{ row.mirror_keys.length }} 条疑似转载</span>
          <span v-if="summary.duplicates.has(row)" class="text-[var(--amber)]">疑似转载 · 已合并计数</span>
          <button v-if="peer.id === item.id && row.url" type="button" class="text-[var(--rose)] disabled:opacity-50"
            :disabled="busy" @click="save(row.url)">移除出处</button>
        </div>
        <p class="line-clamp-3 break-words" :title="row.excerpt">{{ row.excerpt }}</p>
        <p class="kt-text-sec truncate select-text" :title="row.url">{{ row.url }}</p>
        <p v-if="row.origin_url" class="kt-text-sec truncate select-text" :title="row.origin_url">原发 {{ row.origin_url }}</p>
      </div>
    </div>
    <button v-if="!draft" type="button" class="text-[var(--accent)]" :disabled="busy"
      @click="draft = { category: 'guide', locale: 'zh' }">补充用法</button>
    <div v-else class="space-y-2">
      <div class="flex flex-wrap gap-2">
        <select v-model="draft.category" class="kt-elevated rounded p-1" aria-label="用法类别">
          <option v-for="(label, key) in categories" :key="key" :value="key">{{ label }}</option>
        </select>
        <select v-model="draft.locale" class="kt-elevated rounded p-1" aria-label="出处地区">
          <option value="zh">地区未知</option>
          <option v-for="(label, key) in titleRegions" :key="key" :value="key">{{ label }}</option>
        </select>
      </div>
      <input v-model.trim="draft.url" class="kt-elevated w-full rounded p-1" aria-label="出处链接" placeholder="出处链接" maxlength="1024" />
      <label class="flex items-center gap-1">
        <input v-model="draft.repost" type="checkbox" @change="draft.origin_url = ''" />转载、镜像或聚合页
      </label>
      <input v-if="draft.repost" v-model.trim="draft.origin_url" class="kt-elevated w-full rounded p-1"
        aria-label="原发链接" placeholder="原发链接" maxlength="1024" />
      <textarea v-model.trim="draft.excerpt" class="kt-elevated w-full rounded p-1" aria-label="用法摘录"
        :placeholder="'含「' + item.text + '」的文章标题或原句'" maxlength="240" />
      <p v-if="item.relation === 'uncertain'" class="text-[var(--amber)]">请核对这条用法和候选均属于当前发行版。</p>
      <div class="flex flex-wrap justify-end gap-2">
        <button type="button" :disabled="busy" @click="draft = undefined">取消</button>
        <button type="button" class="kt-accent-btn rounded px-2 py-1 disabled:opacity-50"
          :disabled="busy || !draft.url || !draft.excerpt || (draft.repost && !draft.origin_url)" @click="save()">
          {{ busy ? '正在保存…' : '已核对，记录用法' }}
        </button>
      </div>
    </div>
  </details>
</template>
