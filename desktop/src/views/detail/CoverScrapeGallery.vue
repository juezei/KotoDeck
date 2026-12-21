<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { Check, Globe, Image as ImageIcon, Loader2, Search } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { applyProjectMetadata, searchProjectMetadata, type MetadataCandidate } from '@/api/projects'
import { hasRealChineseTitle, setProjectCoverData } from '@/api/libraryOrg'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const emit = defineEmits<{ applied: [project: ProjectSummary] }>()

const app = useAppStore()
const toast = useToastStore()

function cleanQueryTitle(raw: string): string {
  return raw
    .replace(/[\[(（【][^\]\)）】]*(?:dl|汉化|漢化|中文|官中|机翻|精翻|无修|無修|步兵|完整版|正式版|体验版|pc|win|steam|patch|ver\.?\s*\d|v\s*\d|rj\d+|vj\d+|bj\d+)[^\]\)）】]*[\])）】]/gi, ' ')
    .replace(/(?:^|[\s_-])(?:ver\.?|v)\s*\d+(?:\.\d+)*[a-z]?(?=$|[\s_-])/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

const query = ref(cleanQueryTitle(props.project.original_title || props.project.name || props.project.title_zh || ''))
const rjCode = ref(props.project.rj_code || '')
const selectedSources = ref<string[]>([
  'ymgal',
  'bangumi',
  'steam',
  'dlsite',
  'vndb',
  'booth',
  'itchio',
  'local',
])
const searching = ref(false)
const applyingKey = ref('')
const results = ref<MetadataCandidate[]>([])
const errors = ref<Record<string, string>>({})
const hasSearched = ref(false)
const enableExperimentalBing = ref(true)
let didAutoApply = false

const sourceOptions = [
  { key: 'ymgal', label: '月幕 Galgame', tag: '直连', tagClass: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400' },
  { key: 'bangumi', label: 'Bangumi', tag: '直连', tagClass: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400' },
  { key: 'local', label: '本地名称库', tag: '本地', tagClass: 'bg-zinc-500/15 text-zinc-500 dark:text-zinc-400' },
  { key: 'steam', label: 'Steam (官方简中)', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'dlsite', label: 'DLsite (RJ号)', tag: '需日区', tagClass: 'bg-rose-500/15 text-rose-600 dark:text-rose-400' },
  { key: 'vndb', label: 'VNDB', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'booth', label: 'Booth.pm', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'itchio', label: 'itch.io', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
]

function toggleExperimentalBing() {
  enableExperimentalBing.value = !enableExperimentalBing.value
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

function toggleSource(key: string) {
  if (selectedSources.value.includes(key)) {
    if (selectedSources.value.length > 1) selectedSources.value = selectedSources.value.filter((x) => x !== key)
  } else {
    selectedSources.value = [...selectedSources.value, key]
  }
}

async function handleSearch(silent = false) {
  if (!query.value.trim() && !rjCode.value.trim()) {
    if (!silent) toast.info('请输入游戏名称或 RJ 号')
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
    if (!silent && results.value.length === 0) {
      toast.info('未找到匹配候选，可尝试缩短日文原名或填写 RJ 号')
    }
    // 若当前缺真实封面或缺真实中文译名，且排第一位的候选为高置信度同作品匹配，直接自动采用！
    const needRealCover = !(props.project.cover || props.project.has_cover) || Boolean(props.project.cover_is_icon)
    const needZh = !hasRealChineseTitle(props.project.title_zh)
    const first = results.value[0]
    const canImprove = (needRealCover && Boolean(first?.cover_url)) || (needZh && hasRealChineseTitle(first?.title_zh))
    if (silent && !didAutoApply && first && first.relation === 'same' && canImprove) {
      didAutoApply = true
      await handleApplyFull(first, true)
    }
  } catch (err) {
    if (!silent) toast.error(err instanceof Error ? err.message : '搜索封面与资料失败')
  } finally {
    searching.value = false
  }
}

async function handleApplyFull(item: MetadataCandidate, autoPicked = false) {
  const key = `full:${item.source}:${item.external_id}`
  applyingKey.value = key
  try {
    const res = await applyProjectMetadata(props.project.id, { ...item, apply_cover: Boolean(item.cover_url) })
    if (res.project) {
      app.upsertProject(res.project)
      emit('applied', res.project)
    }
    if (res.result?.cover) {
      app.bumpCoverRev()
    }
    if (res.result?.cover_error) {
      toast.error(`资料已写入，但远程封面下载失败：${res.result.cover_error}`)
    } else if (autoPicked) {
      toast.success(`已自动匹配并应用最佳封面：${item.title_zh || item.original_title}`)
    } else {
      toast.success(item.cover_url ? '已更新封面与作品资料' : '已应用作品资料')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '应用资料失败')
  } finally {
    applyingKey.value = ''
  }
}

async function handleApplyCoverOnly(item: MetadataCandidate) {
  if (!item.cover_url) return
  const key = `cov:${item.source}:${item.external_id}`
  applyingKey.value = key
  try {
    const res = await setProjectCoverData(props.project.id, { cover_url: item.cover_url })
    if (res.project) app.upsertProject(res.project)
    app.bumpCoverRev()
    toast.success('已更换为此封面')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '下载封面失败')
  } finally {
    applyingKey.value = ''
  }
}

watch(
  () => props.project.id,
  () => {
    didAutoApply = false
    query.value = cleanQueryTitle(props.project.original_title || props.project.name || props.project.title_zh || '')
    rjCode.value = props.project.rj_code || ''
    results.value = []
    hasSearched.value = false
    const needSearch =
      !(props.project.cover || props.project.has_cover) ||
      Boolean(props.project.cover_is_icon) ||
      !hasRealChineseTitle(props.project.title_zh)
    if (needSearch && (query.value || rjCode.value)) void handleSearch(true)
  }
)

onMounted(() => {
  const needSearch =
    !(props.project.cover || props.project.has_cover) ||
    Boolean(props.project.cover_is_icon) ||
    !hasRealChineseTitle(props.project.title_zh)
  if (needSearch && (query.value || rjCode.value)) void handleSearch(true)
})
</script>

<template>
  <section class="kt-surface kt-border space-y-4 rounded-xl border p-5">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h3 class="flex items-center gap-2 text-sm font-semibold">
          <Globe class="h-4 w-4 text-[var(--accent)]" />
          <span>在线搜封面与作品资料画廊</span>
        </h3>
        <p class="kt-text-sec mt-0.5 text-xs">
          支持直连月幕 / Bangumi，以及 Steam / DLsite / VNDB / Booth / itch.io，点选任一海报即可一键换封面或补齐译名与社团
        </p>
      </div>
    </div>

    <div class="flex flex-wrap gap-2">
      <input
        v-model="query"
        type="text"
        placeholder="输入游戏日文原名、英文名或中文名（回车搜索）..."
        class="kt-border min-w-[200px] flex-1 rounded-lg border bg-transparent px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]"
        @keydown.enter.prevent="handleSearch(false)"
      />
      <input
        v-model="rjCode"
        type="text"
        placeholder="RJ/VJ号（可选）"
        class="kt-border w-36 rounded-lg border bg-transparent px-3 py-1.5 font-mono text-sm uppercase outline-none focus:border-[var(--accent)]"
        @keydown.enter.prevent="handleSearch(false)"
      />
      <button
        type="button"
        :disabled="searching"
        class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-sm font-medium disabled:opacity-50"
        @click="handleSearch(false)"
      >
        <Loader2 v-if="searching" class="h-4 w-4 animate-spin" />
        <Search v-else class="h-4 w-4" />
        <span>{{ searching ? '搜索中...' : '搜索封面与资料' }}</span>
      </button>
    </div>

    <div class="flex flex-wrap items-center gap-1.5 text-xs">
      <button
        v-for="s in sourceOptions"
        :key="s.key"
        type="button"
        class="inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 transition-colors"
        :class="
          selectedSources.includes(s.key)
            ? 'border-[var(--accent)]/40 bg-[var(--accent)]/12 text-[var(--accent)]'
            : 'kt-border kt-text-muted hover:bg-[var(--bg-hover)]'
        "
        @click="toggleSource(s.key)"
      >
        <span>{{ s.label }}</span>
        <span class="rounded px-1 py-0.2 text-[10px] font-medium" :class="s.tagClass">{{ s.tag }}</span>
      </button>
      <label class="kt-text-muted inline-flex cursor-pointer items-center gap-1.5 pl-1 text-[11px] hover:text-[var(--text-secondary)]">
        <input
          type="checkbox"
          :checked="enableExperimentalBing"
          class="accent-[var(--accent)]"
          @change="toggleExperimentalBing"
        />
        <span>Bing 搜图兜底（无最佳匹配时自动触发）</span>
      </label>
      <span v-if="Object.keys(errors).length > 0" class="ml-auto text-[var(--amber)]">
        部分源超时/异常：{{ Object.entries(errors).map(([k, v]) => `${k} (${v})`).join('；') }}
      </span>
    </div>

    <div v-if="searching && results.length === 0" class="kt-text-muted flex items-center justify-center gap-2 py-8 text-xs">
      <Loader2 class="h-4 w-4 animate-spin text-[var(--accent)]" />
      <span>正在从多源数据库检索高清封面与作品信息...</span>
    </div>

    <div
      v-else-if="hasSearched && results.length === 0"
      class="kt-border kt-text-muted rounded-lg border border-dashed py-8 text-center text-xs"
    >
      未搜到匹配作品，建议缩短关键词（只保留核心原名）、填写 DLsite RJ 号，或勾选「Bing 搜图兜底」手动挑图
    </div>

    <!-- 大封面卡片网格 -->
    <div v-if="results.length > 0" class="grid grid-cols-[repeat(auto-fill,minmax(210px,1fr))] gap-4">
      <div
        v-for="item in results"
        :key="`${item.source}:${item.external_id}`"
        class="flex flex-col overflow-hidden rounded-xl border border-zinc-200 bg-zinc-50 dark:border-white/10 dark:bg-zinc-950"
      >
        <div class="relative aspect-[4/3] w-full overflow-hidden bg-zinc-200 dark:bg-zinc-800">
          <img
            v-if="item.cover_url"
            :src="item.cover_url"
            :alt="item.title_zh || item.original_title"
            referrerpolicy="no-referrer"
            class="h-full w-full object-cover"
          />
          <div v-else class="flex h-full w-full items-center justify-center text-zinc-400">
            <ImageIcon class="h-7 w-7" />
          </div>
          <div class="absolute top-2 left-2 flex items-center gap-1">
            <span class="rounded bg-black/70 px-1.5 py-0.5 text-[10px] font-medium text-white backdrop-blur-xs">
              {{ sourceLabel(item.source) }}
            </span>
            <span v-if="item.relation === 'same'" class="rounded bg-emerald-600/90 px-1.5 py-0.5 text-[10px] font-medium text-white">
              ★ 最佳匹配
            </span>
          </div>
          <span v-if="item.rj_code" class="absolute top-2 right-2 rounded bg-indigo-600/85 px-1.5 py-0.5 font-mono text-[10px] text-white">
            {{ item.rj_code }}
          </span>
        </div>

        <div class="flex flex-1 flex-col justify-between gap-2 p-3 text-xs">
          <div class="space-y-0.5">
            <p class="line-clamp-2 font-medium text-zinc-900 dark:text-zinc-100">
              {{ item.title_zh || item.original_title || item.canonical_title }}
            </p>
            <p v-if="item.title_zh && item.original_title" class="line-clamp-1 text-[11px] text-zinc-400">
              {{ item.original_title }}
            </p>
            <p v-if="item.developer" class="truncate text-[11px] text-zinc-500">
              {{ item.developer }}
            </p>
          </div>

          <div class="flex items-center gap-1.5 pt-1">
            <button
              type="button"
              :disabled="Boolean(applyingKey)"
              class="inline-flex flex-1 items-center justify-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-[11px] font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              @click="handleApplyFull(item)"
            >
              <Loader2 v-if="applyingKey === `full:${item.source}:${item.external_id}`" class="h-3 w-3 animate-spin" />
              <Check v-else class="h-3 w-3" />
              <span>{{ item.cover_url ? '用此封面与资料' : '应用资料' }}</span>
            </button>
            <button
              v-if="item.cover_url"
              type="button"
              :disabled="Boolean(applyingKey)"
              class="rounded-lg border border-zinc-200 px-2 py-1.5 text-[11px] text-zinc-600 hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:text-zinc-300 dark:hover:bg-white/5"
              @click="handleApplyCoverOnly(item)"
            >
              仅换图
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
