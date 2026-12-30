<script setup lang="ts">
import { ref, watch } from 'vue'
import { Check, Globe, Image as ImageIcon, Loader2, Search } from 'lucide-vue-next'
import type { ProjectSummary, TitleCandidate } from '@/api/client'
import { applyProjectMetadata, searchProjectMetadata, type MetadataCandidate } from '@/api/projects'
import type { CoverAsset } from '@/api/projectCovers'
import { setProjectCoverData } from '@/api/libraryOrg'
import { useAppStore } from '@/stores/app'
import { cleanQueryTitle } from '@/utils/metadataQuery'
import { useToastStore } from '@/stores/toast'
import CoverImage from '@/components/CoverImage.vue'
import CoverOptions from './CoverOptions.vue'
import TitleProvenance from '@/components/TitleProvenance.vue'
import TitleCandidates from './TitleCandidates.vue'

const props = defineProps<{ project: ProjectSummary }>()
const emit = defineEmits<{ applied: [project: ProjectSummary] }>()

const app = useAppStore()
const toast = useToastStore()

const query = ref(props.project.internal_title || cleanQueryTitle(props.project.original_title || props.project.name || props.project.title_zh || ''))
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
  'steamgriddb',
])
const searching = ref(false)
const applyingKey = ref('')
const results = ref<MetadataCandidate[]>([])
const titleCandidates = ref<TitleCandidate[]>([])
const errors = ref<Record<string, string>>({})
const hasSearched = ref(false)
const enableExperimentalBing = ref(true)
const selectedArt = ref<Record<string, string>>({})
let searchRevision = 0

const sourceOptions = [
  { key: 'ymgal', label: '月幕 Galgame', tag: '直连', tagClass: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400' },
  { key: 'bangumi', label: 'Bangumi', tag: '直连', tagClass: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400' },
  { key: 'local', label: '本地名称库', tag: '本地', tagClass: 'bg-zinc-500/15 text-zinc-500 dark:text-zinc-400' },
  { key: 'steam', label: 'Steam (官方简中)', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'dlsite', label: 'DLsite (RJ号)', tag: '需日区', tagClass: 'bg-rose-500/15 text-rose-600 dark:text-rose-400' },
  { key: 'vndb', label: 'VNDB', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'booth', label: 'Booth.pm', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'itchio', label: 'itch.io', tag: '需代理', tagClass: 'bg-amber-500/15 text-amber-600 dark:text-amber-400' },
  { key: 'steamgriddb', label: 'SteamGridDB', tag: '可选', tagClass: 'kt-text-muted' },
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
    steamgriddb: 'SteamGridDB',
    vndb_release: 'VNDB 发行版',
  }
  return m[src] || src
}

function itemKey(item: MetadataCandidate) {
  return [item.source, item.external_id, item.release_id].join(':')
}

function activeAsset(item: MetadataCandidate): CoverAsset {
  return item.cover_assets?.find(asset => asset.cover_url === selectedArt.value[itemKey(item)])
    ?? item.cover_assets?.[0]
    ?? { cover_url: item.cover_url || '', cover_source: item.cover_source || item.source,
      cover_external_id: item.cover_external_id, cover_role: item.cover_role || '主图',
      cover_release_id: item.cover_release_id, cover_edition_title: item.cover_edition_title,
      cover_width: item.cover_width, cover_height: item.cover_height, cover_reason: item.cover_reason }
}

function toggleSource(key: string) {
  if (selectedSources.value.includes(key)) {
    if (selectedSources.value.length > 1) selectedSources.value = selectedSources.value.filter((x) => x !== key)
  } else {
    selectedSources.value = [...selectedSources.value, key]
  }
}

async function handleSearch() {
  if (searching.value) return
  const searchQuery = query.value.trim()
  const rj = rjCode.value.trim()
  if (!searchQuery && !rj) {
    toast.info('请输入游戏名称或 RJ 号')
    return
  }
  searching.value = true
  hasSearched.value = true
  selectedArt.value = {}
  const revision = ++searchRevision
  const projectId = props.project.id
  try {
    const res = await searchProjectMetadata(projectId, {
      query: searchQuery,
      rj_code: rj,
      sources: selectedSources.value,
      include_cover_channels: true,
    })
    if (revision !== searchRevision) return
    let mergedResults = (res.results || []).map(item => ({ ...item, cover_lookup_token: item.cover_lookup_token ?? res.cover_lookup_token }))
    if (res.cover_assets?.length) {
      mergedResults.push({ source: 'steamgriddb', external_id: '',
        original_title: props.project.original_title || props.project.name, cover_only: true,
        cover_assets: res.cover_assets, cover_lookup_token: res.cover_lookup_token })
    }
    let mergedErrors: Record<string, string> = { ...res.errors, ...res.cover_source_errors }
    const hasBestMatch = mergedResults.some(item => item.relation === 'same' && activeAsset(item).cover_url)
    if (!hasBestMatch && enableExperimentalBing.value && searchQuery) {
      try {
        const bingRes = await searchProjectMetadata(projectId, {
          query: searchQuery,
          rj_code: '',
          sources: ['bing_img'],
          include_cover_channels: true,
        })
        mergedResults.push(...(bingRes.results || []).map(item => ({ ...item, cover_lookup_token: item.cover_lookup_token ?? bingRes.cover_lookup_token })))
        mergedErrors = { ...mergedErrors, ...bingRes.errors, ...bingRes.cover_source_errors }
      } catch (bingErr) {
        mergedErrors.bing_img = bingErr instanceof Error ? bingErr.message : 'Bing 搜图兜底失败'
      }
    }
    if (revision !== searchRevision) return
    results.value = mergedResults
    titleCandidates.value = res.title_candidates || []
    errors.value = mergedErrors
    if (!results.value.length && !titleCandidates.value.length) {
      toast.info('未找到匹配候选，可尝试缩短日文原名或填写 RJ 号')
    }
  } catch (err) {
    if (revision === searchRevision) toast.error(err instanceof Error ? err.message : '搜索封面与资料失败')
  } finally {
    if (revision === searchRevision) searching.value = false
  }
}

defineExpose({ searchTitles: handleSearch })

async function handleApplyFull(item: MetadataCandidate) {
  if (applyingKey.value || item.cover_only) return
  const key = `full:${item.source}:${item.external_id}`
  const projectId = props.project.id
  const installation = props.project.active_installation_id
  applyingKey.value = key
  try {
    const cover = activeAsset(item)
    const res = await applyProjectMetadata(projectId, { ...item, ...cover, apply_cover: Boolean(cover.cover_url), apply_title: false })
    if (res.project) {
      const updated = app.upsertProject(res.project)
      if (projectId === props.project.id && installation === props.project.active_installation_id) emit('applied', updated)
    }
    if (res.result?.cover) {
      app.bumpCoverRev()
    }
    if (res.result?.cover_error) {
      toast.error(`资料已写入，但远程封面下载失败：${res.result.cover_error}`)
    } else {
      toast.success(cover.cover_url ? '已更新封面与作品资料' : '已应用作品资料')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '应用资料失败')
  } finally {
    applyingKey.value = ''
  }
}

async function handleApplyCoverOnly(item: MetadataCandidate, asset = activeAsset(item)) {
  if (applyingKey.value || !asset.cover_url) return
  const key = `cov:${item.source}:${item.external_id}`
  const projectId = props.project.id
  const installation = props.project.active_installation_id
  applyingKey.value = key
  try {
    const scope = item.cover_lookup_token ? { cover_lookup_token: item.cover_lookup_token } : {}
    const res = await setProjectCoverData(projectId, { ...asset, ...scope, source: item.source, external_id: item.external_id })
    if (res.project) {
      const updated = app.upsertProject(res.project)
      if (projectId === props.project.id && installation === props.project.active_installation_id) emit('applied', updated)
    }
    app.bumpCoverRev()
    toast.success('已更换为此封面')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '下载封面失败')
  } finally {
    applyingKey.value = ''
  }
}

watch(
  [() => props.project.id, () => props.project.active_installation_id || props.project.game_dir, () => props.project.release_id],
  () => {
    searchRevision++
    searching.value = false
    query.value = props.project.internal_title || cleanQueryTitle(props.project.original_title || props.project.name || props.project.title_zh || '')
    rjCode.value = props.project.rj_code || ''
    results.value = []
    selectedArt.value = {}
    titleCandidates.value = []
    errors.value = {}
    hasSearched.value = false
  }
)
</script>

<template>
  <section class="kt-surface kt-border space-y-4 rounded-xl border p-5">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h3 class="flex items-center gap-2 text-sm font-semibold">
          <Globe class="h-4 w-4 text-[var(--accent)]" />
          <span>在线搜封面与作品资料画廊</span>
        </h3>
      </div>
    </div>

    <div class="flex flex-wrap gap-2">
      <input
        v-model="query"
        type="text"
        placeholder="输入游戏日文原名、英文名或中文名（回车搜索）..."
        class="kt-border min-w-[200px] flex-1 rounded-lg border bg-transparent px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]"
        @keydown.enter.prevent="handleSearch"
      />
      <input
        v-model="rjCode"
        type="text"
        placeholder="RJ/VJ号（可选）"
        class="kt-border w-36 rounded-lg border bg-transparent px-3 py-1.5 font-mono text-sm uppercase outline-none focus:border-[var(--accent)]"
        @keydown.enter.prevent="handleSearch"
      />
      <button
        type="button"
        :disabled="searching"
        class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-sm font-medium disabled:opacity-50"
        @click="handleSearch"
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
        {{ Object.entries(errors).map(([k, v]) => sourceLabel(k) + ' · ' + v).join('；') }}
      </span>
    </div>

    <TitleCandidates :project="project" :candidates="titleCandidates" @adopted="emit('applied', $event)" />
    <CoverOptions :key="project.id + ':' + project.active_installation_id" :project="project" @applied="emit('applied', $event)" />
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
        :key="itemKey(item)"
        class="kt-elevated kt-border flex flex-col overflow-hidden rounded-xl border"
      >
        <div class="kt-surface relative aspect-[4/3] w-full overflow-hidden">
          <div v-if="activeAsset(item).cover_url" class="flex h-full items-center gap-2 px-2 pt-6">
            <div class="aspect-[16/10] min-w-0 flex-[2] overflow-hidden rounded" title="横卡预览">
              <CoverImage :src="activeAsset(item).cover_url" :alt="item.original_title || '横卡'" :complete="project.cover_contain" />
            </div>
            <div class="aspect-[3/4] min-w-0 flex-1 overflow-hidden rounded" title="竖卡预览">
              <CoverImage :src="activeAsset(item).cover_url" :alt="item.original_title || '竖卡'" :target-ratio="3 / 4" :complete="project.cover_contain" />
            </div>
          </div>
          <div v-else class="flex h-full w-full items-center justify-center text-zinc-400">
            <ImageIcon class="h-7 w-7" />
          </div>
          <div class="absolute top-2 left-2 flex items-center gap-1">
            <span class="rounded bg-black/70 px-1.5 py-0.5 text-[10px] font-medium text-white backdrop-blur-xs">
              {{ sourceLabel(item.source) }}
            </span>
            <span v-if="item.relation === 'same'" class="kt-play-btn rounded px-1.5 py-0.5 text-[10px] font-medium">
              ★ 最佳匹配
            </span>
          </div>
          <span v-if="item.rj_code" class="kt-accent-btn absolute top-2 right-2 rounded px-1.5 py-0.5 font-mono text-[10px]">
            {{ item.rj_code }}
          </span>
        </div>

        <div class="flex flex-1 flex-col justify-between gap-2 p-3 text-xs">
          <div class="space-y-0.5">
            <p class="line-clamp-2 font-medium">
              {{ item.title_zh || item.original_title || item.canonical_title }}
            </p>
            <p v-if="!item.cover_only" class="kt-text-muted text-[11px]">{{ item.external_id }} · {{ item.matched_query || query }}</p>
            <p v-if="activeAsset(item).cover_url" class="kt-text-muted text-[11px]">
              {{ activeAsset(item).cover_role }} · {{ activeAsset(item).cover_release_id || item.release_id || '发行版未标注' }}
              <span v-if="activeAsset(item).cover_edition_title"> · {{ activeAsset(item).cover_edition_title }}</span>
              <span v-if="activeAsset(item).cover_width && activeAsset(item).cover_height"> · {{ activeAsset(item).cover_width }}×{{ activeAsset(item).cover_height }}</span>
              <span v-if="activeAsset(item).cover_reason"> · {{ activeAsset(item).cover_reason }}</span>
            </p>
            <p v-if="activeAsset(item).cover_url && activeAsset(item).cover_source" class="kt-text-muted text-[11px]">
              {{ sourceLabel(activeAsset(item).cover_source || '') }}<span v-if="activeAsset(item).cover_external_id"> · {{ activeAsset(item).cover_external_id }}</span>
            </p>
            <label v-if="(item.cover_assets?.length ?? 0) > 1" class="kt-text-sec flex flex-wrap items-center gap-1 pt-1">
              封面素材
              <select :value="activeAsset(item).cover_url" class="kt-surface kt-border min-w-0 rounded border px-1 py-0.5"
                @change="selectedArt[itemKey(item)] = ($event.target as HTMLSelectElement).value">
                <option v-for="asset in item.cover_assets" :key="asset.cover_url" :value="asset.cover_url">
                  {{ asset.cover_role }}{{ asset.cover_width && asset.cover_height ? ' · ' + asset.cover_width + '×' + asset.cover_height : '' }}
                </option>
              </select>
            </label>
            <TitleProvenance v-if="item.title_zh" :item="item" />
            <p v-if="item.title_zh && item.original_title" class="kt-text-muted line-clamp-1 text-[11px]">
              {{ item.original_title }}
            </p>
            <p v-if="item.developer" class="kt-text-sec truncate text-[11px]">
              {{ item.developer }}
            </p>
            <p v-if="item.relation && item.relation !== 'same'" class="truncate text-[11px] text-[var(--amber)]" :title="item.reasons?.join('、')">
              {{ item.relation === 'conflict' ? '身份冲突' : '待确认' }} · {{ item.reasons?.[0] }}
            </p>
          </div>

          <div class="flex items-center gap-1.5 pt-1">
            <button
              v-if="!item.cover_only"
              type="button"
              :disabled="Boolean(applyingKey)"
              class="kt-accent-btn inline-flex flex-1 items-center justify-center gap-1 rounded-lg px-2.5 py-1.5 text-[11px] font-medium disabled:opacity-50"
              @click="handleApplyFull(item)"
            >
              <Loader2 v-if="applyingKey === `full:${item.source}:${item.external_id}`" class="h-3 w-3 animate-spin" />
              <Check v-else class="h-3 w-3" />
              <span>{{ activeAsset(item).cover_url ? '用此封面与资料' : '应用资料' }}</span>
            </button>
            <button
              v-if="activeAsset(item).cover_url"
              type="button"
              :disabled="Boolean(applyingKey)"
              class="kt-border kt-text-sec rounded-lg border px-2 py-1.5 text-[11px] hover:bg-[var(--bg-hover)] disabled:opacity-50"
              @click="handleApplyCoverOnly(item)"
            >
              仅换图
            </button>
          </div>

          <div v-if="item.sample_covers?.length" class="space-y-1 pt-1">
            <p class="kt-text-muted text-[10px]">官方样品 CG（点击设为封面）：</p>
            <div class="grid grid-cols-4 gap-1">
              <button
                v-for="(su, si) in item.sample_covers.slice(0, 4)"
                :key="`${item.external_id}_smp_${si}`"
                type="button"
                :disabled="Boolean(applyingKey)"
                title="使用此样品 CG 作为封面"
                class="kt-border aspect-video overflow-hidden rounded border hover:border-[var(--accent)] disabled:opacity-50"
                @click="handleApplyCoverOnly(item, { cover_role: '样品图', cover_url: su })"
              >
                <img :src="su" :alt="`${item.original_title || item.title_zh} 样品图 ${si + 1}`" referrerpolicy="no-referrer" class="h-full w-full object-cover" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
