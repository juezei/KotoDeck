<script setup lang="ts">
import { ref } from 'vue'
import { Check, Globe, Image as ImageIcon, Loader2, Search } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import {
  applyProjectMetadata,
  searchProjectMetadata,
  type MetadataCandidate,
} from '@/api/projects'
import { useAppStore } from '@/stores/app'
import { cleanQueryTitle } from '@/utils/metadataQuery'
import { useToastStore } from '@/stores/toast'
import TitleProvenance from '@/components/TitleProvenance.vue'
import CoverProvenance from '@/components/CoverProvenance.vue'

const props = defineProps<{ project: ProjectSummary }>()
const emit = defineEmits<{ applied: [project: ProjectSummary] }>()

const app = useAppStore()
const toast = useToastStore()

const query = ref(cleanQueryTitle(props.project.original_title || props.project.name || props.project.title_zh || ''))
const rjCode = ref(props.project.rj_code || '')
const selectedSources = ref<string[]>([
  'local',
  'ymgal',
  'bangumi',
  'steam',
  'dlsite',
  'vndb',
  'booth',
  'itchio',
])
const searching = ref(false)
const applyingKey = ref('')
const results = ref<MetadataCandidate[]>([])
const errors = ref<Record<string, string>>({})
const hasSearched = ref(false)
const enableExperimentalBing = ref(true)

const sourceOptions = [
  { key: 'ymgal', label: '月幕', tag: '直连', tagClass: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400' },
  { key: 'bangumi', label: 'Bangumi', tag: '直连', tagClass: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400' },
  { key: 'local', label: '本地库', tag: '本地', tagClass: 'bg-zinc-500/15 text-zinc-500 dark:text-zinc-400' },
  { key: 'steam', label: 'Steam', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'dlsite', label: 'DLsite', tag: '需日区', tagClass: 'bg-rose-500/15 text-rose-600 dark:text-rose-400' },
  { key: 'vndb', label: 'VNDB', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'booth', label: 'Booth', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'itchio', label: 'itch.io', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
]

function toggleExperimentalBing() {
  enableExperimentalBing.value = !enableExperimentalBing.value
}

function toggleSource(key: string) {
  if (selectedSources.value.includes(key)) {
    if (selectedSources.value.length > 1) {
      selectedSources.value = selectedSources.value.filter((x) => x !== key)
    }
  } else {
    selectedSources.value = [...selectedSources.value, key]
  }
}

function sourceLabel(src: string): string {
  const m: Record<string, string> = {
    local: '本地库',
    ymgal: '月幕',
    bangumi: 'Bangumi',
    bing_img: 'Bing 搜图',
    steam: 'Steam',
    dlsite: 'DLsite',
    vndb: 'VNDB',
    booth: 'Booth',
    itchio: 'itch.io',
  }
  return m[src] || src
}

async function handleSearch() {
  if (!query.value.trim() && !rjCode.value.trim()) {
    toast.info('请输入作品名或 RJ 号')
    return
  }
  searching.value = true
  hasSearched.value = true
  try {
    const primarySources = selectedSources.value.filter((x) => x !== 'bing_img')
    const res = await searchProjectMetadata(props.project.id, {
      query: query.value.trim(),
      rj_code: rjCode.value.trim(),
      sources: primarySources.length ? primarySources : ['local', 'ymgal', 'bangumi'],
    })
    let mergedResults = res.results || []
    let mergedErrors: Record<string, string> = { ...(res.errors || {}) }
    const hasBestMatch = mergedResults.some((item) => item.relation === 'same')
    if (!hasBestMatch && enableExperimentalBing.value && query.value.trim()) {
      try {
        const bingRes = await searchProjectMetadata(props.project.id, {
          query: query.value.trim(),
          rj_code: '',
          sources: ['bing_img'],
        })
        if (bingRes.results?.length) {
          mergedResults = [...mergedResults, ...bingRes.results]
        }
        if (bingRes.errors) {
          mergedErrors = { ...mergedErrors, ...bingRes.errors }
        }
      } catch (bingErr) {
        mergedErrors.bing_img = bingErr instanceof Error ? bingErr.message : 'Bing 搜图兜底失败'
      }
    }
    results.value = mergedResults
    errors.value = mergedErrors
    if (results.value.length === 0) {
      toast.info('未找到匹配候选，可尝试调整关键词或输入 RJ 号')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '元数据刮削失败')
  } finally {
    searching.value = false
  }
}

async function handleApply(item: MetadataCandidate, applyCover: boolean) {
  const key = `${item.source}:${item.external_id}:${applyCover ? '1' : '0'}`
  applyingKey.value = key
  try {
    const res = await applyProjectMetadata(props.project.id, {
      ...item,
      apply_cover: applyCover,
    })
    if (res.project) {
      app.upsertProject(res.project)
      emit('applied', res.project)
    }
    if (applyCover && res.result?.cover) {
      app.bumpCoverRev()
    }
    if (res.result?.cover_error) {
      toast.info(`已应用作品信息，但封面下载失败：${res.result.cover_error}`)
    } else {
      toast.success(applyCover && item.cover_url ? '已应用译名、原名并更新封面' : '已应用作品元数据')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '应用元数据失败')
  } finally {
    applyingKey.value = ''
  }
}
</script>

<template>
  <section class="kt-border space-y-3 border-t pt-5">
    <div>
      <h4 class="kt-text-sec flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider">
        <Globe class="h-3.5 w-3.5 text-[var(--accent)]" />
        <span>多源元数据刮削（月幕 / Bangumi / Steam / DLsite / VNDB / Booth / itch.io）</span>
      </h4>
      <p class="kt-text-muted mt-0.5 text-xs">
        一键搜寻中文译名、原名、社团与高清封面，应用后自动沉淀进本地名称库
      </p>
    </div>

    <div class="flex flex-wrap gap-2">
      <input
        v-model="query"
        type="text"
        placeholder="输入游戏原名或中文名..."
        class="kt-border min-w-[160px] flex-1 rounded-lg border bg-transparent px-3 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
        @keydown.enter.prevent="handleSearch"
      />
      <input
        v-model="rjCode"
        type="text"
        placeholder="RJ号（可选）"
        class="kt-border w-32 rounded-lg border bg-transparent px-2.5 py-1.5 font-mono text-xs uppercase outline-none focus:border-[var(--accent)]"
        @keydown.enter.prevent="handleSearch"
      />
      <button
        type="button"
        :disabled="searching"
        class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
        @click="handleSearch"
      >
        <Loader2 v-if="searching" class="h-3.5 w-3.5 animate-spin" />
        <Search v-else class="h-3.5 w-3.5" />
        <span>搜寻</span>
      </button>
    </div>

    <div class="flex flex-wrap items-center gap-1.5">
      <button
        v-for="s in sourceOptions"
        :key="s.key"
        type="button"
        class="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition-colors"
        :class="
          selectedSources.includes(s.key)
            ? 'border-[var(--accent)]/40 bg-[var(--accent)]/12 text-[var(--accent)]'
            : 'kt-border kt-text-muted hover:bg-[var(--bg-hover)]'
        "
        @click="toggleSource(s.key)"
      >
        <span>{{ s.label }}</span>
        <span class="rounded px-1 text-[10px] font-medium" :class="s.tagClass">{{ s.tag }}</span>
      </button>
      <label class="kt-text-muted inline-flex cursor-pointer items-center gap-1 pl-1 text-[11px] hover:text-[var(--text-secondary)]">
        <input
          type="checkbox"
          :checked="enableExperimentalBing"
          class="accent-[var(--accent)]"
          @change="toggleExperimentalBing"
        />
        <span>Bing 搜图兜底（无最佳匹配时自动触发）</span>
      </label>
      <span v-if="Object.keys(errors).length > 0" class="ml-auto text-[11px] text-[var(--amber)]">
        部分数据源请求超时/失败（{{ Object.keys(errors).join(', ') }}）
      </span>
    </div>

    <div v-if="hasSearched && !searching && results.length === 0" class="rounded-lg border border-dashed border-zinc-200 py-4 text-center text-xs text-zinc-400 dark:border-white/10">
      暂无匹配结果
    </div>

    <div v-if="results.length > 0" class="max-h-64 space-y-2 overflow-y-auto pr-1">
      <div
        v-for="item in results"
        :key="`${item.source}:${item.external_id}`"
        class="flex items-center gap-3 rounded-lg border border-zinc-200 p-2.5 text-xs dark:border-white/10"
      >
        <div class="h-14 w-18 shrink-0 overflow-hidden rounded border border-zinc-200 bg-zinc-100 dark:border-white/10 dark:bg-zinc-800">
          <img
            v-if="item.cover_url"
            :src="item.cover_url"
            :alt="item.title_zh || item.original_title"
            class="h-full w-full object-cover"
            referrerpolicy="no-referrer"
          />
          <div v-else class="flex h-full w-full items-center justify-center text-zinc-400">
            <ImageIcon class="h-4 w-4" />
          </div>
        </div>

        <div class="min-w-0 flex-1 space-y-0.5">
          <div class="flex items-center gap-1.5">
            <span class="rounded bg-[var(--accent)]/15 px-1.5 py-0.5 text-[10px] font-medium text-[var(--accent)]">
              {{ sourceLabel(item.source) }}
            </span>
            <span v-if="item.rj_code" class="font-mono text-[10px] text-zinc-400">
              {{ item.rj_code }}
            </span>
            <span class="truncate font-medium">
              {{ item.title_zh || item.original_title || item.canonical_title }}
            </span>
          </div>
          <TitleProvenance v-if="item.title_zh" :item="item" />
          <CoverProvenance :item="item" />
          <p v-if="item.title_zh && item.original_title" class="truncate text-[11px] text-zinc-400">
            {{ item.original_title }}
          </p>
          <p v-if="item.developer" class="truncate text-[11px] text-zinc-500">
            社团/开发：{{ item.developer }}
          </p>
          <p v-if="item.relation && item.relation !== 'same'" class="truncate text-[11px] text-[var(--amber)]" :title="item.reasons?.join('、')">
            {{ item.relation === 'conflict' ? '身份冲突' : '待确认' }} · {{ item.reasons?.[0] }}
          </p>
        </div>

        <div class="flex shrink-0 flex-col gap-1">
          <button
            type="button"
            :disabled="Boolean(applyingKey)"
            class="kt-accent-btn inline-flex items-center justify-center gap-1 rounded px-2.5 py-1 text-[11px] font-medium disabled:opacity-50"
            @click="handleApply(item, true)"
          >
            <Loader2
              v-if="applyingKey === `${item.source}:${item.external_id}:1`"
              class="h-3 w-3 animate-spin"
            />
            <Check v-else class="h-3 w-3" />
            <span>{{ item.cover_url ? '应用(含封面)' : '应用' }}</span>
          </button>
          <button
            v-if="item.cover_url"
            type="button"
            :disabled="Boolean(applyingKey)"
            class="kt-border rounded border px-2 py-0.5 text-[10px] kt-text-muted hover:bg-[var(--bg-hover)] disabled:opacity-50"
            @click="handleApply(item, false)"
          >
            仅应用名称
          </button>
        </div>
      </div>
    </div>
  </section>
</template>
