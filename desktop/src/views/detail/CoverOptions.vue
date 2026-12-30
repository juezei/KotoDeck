<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ProjectSummary } from '@/api/client'
import { coverChannelLabel, fetchArt, fetchReleases, type LocalArt, type ReleaseChoice } from '@/api/projectMetadata'
import { updateProjectMeta } from '@/api/projects'
import { updateCover } from '@/api/projectCovers'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const emit = defineEmits<{ applied: [project: ProjectSummary] }>()
const app = useAppStore()
const toast = useToastStore()
const art = ref<LocalArt[]>([])
const editions = ref<ReleaseChoice[]>([])
const evidence = computed(() => props.project.cover_evidence)
const busy = ref(false)
const binding = ref(props.project.steamgriddb_game_id || '')

async function perform(task: () => Promise<ProjectSummary | undefined>) {
  busy.value = true
  try {
    const updated = await task()
    if (updated) {
      emit('applied', app.upsertProject(updated))
      if (updated.cover !== props.project.cover) app.bumpCoverRev()
    }
  } catch (err) { toast.error(String(err)) }
  finally { busy.value = false }
}
function local(digest?: string) {
  return perform(async () => {
    const res = await fetchArt(props.project.id, digest)
    art.value = res.items
    if (!digest && !art.value.length) toast.info('没有通过质检的本地候选')
    return res.project
  })
}
function releases(choice?: ReleaseChoice) {
  return perform(async () => {
    const res = await fetchReleases(props.project.id, choice)
    editions.value = choice ? [] : res.items
    if (!res.items.length) toast.info('未找到适用的 Windows 完整发行记录')
    return res.project
  })
}
function contain() {
  return perform(async () => (await updateProjectMeta(props.project.id, { cover_contain: !props.project.cover_contain })).project)
}
function saveBinding() {
  return perform(async () => (await updateCover(props.project.id, { action: 'bind_steamgriddb', game_id: binding.value.trim() })).project)
}
function restore() {
  return perform(async () => {
    const { project } = await updateCover(props.project.id, { action: 'restore_auto' })
    toast.success('已恢复自动补图')
    return project
  })
}
</script>

<template>
  <fieldset :disabled="busy" class="space-y-2 text-xs">
    <div class="flex flex-wrap items-center gap-4">
      <label class="flex items-center gap-1.5"><input type="checkbox" :checked="project.cover_contain" @change="contain" />完整显示</label>
      <button v-if="project.game_dir" class="text-[var(--accent)]" @click="local()">查看安装内候选</button>
      <button v-if="project.cover_manually_cleared" class="text-[var(--accent)]" @click="restore()">恢复自动补图</button>
      <button v-if="project.external_ids?.vndb" class="text-[var(--accent)]" @click="releases()">核对发行版 {{ project.release_id }}</button>
      <span v-if="busy">处理中…</span>
    </div>
    <p v-if="project.cover_manually_cleared" class="kt-text-muted">已手工清空封面</p>
    <details class="kt-text-sec">
      <summary class="cursor-pointer">SteamGridDB 作品绑定{{ project.steamgriddb_game_id ? ' · ' + project.steamgriddb_game_id : '' }}</summary>
      <div class="mt-2 flex flex-wrap items-end gap-2">
        <label class="flex flex-col gap-1">SteamGridDB 作品 ID
          <input v-model="binding" inputmode="numeric" maxlength="12" class="kt-border w-44 rounded border bg-transparent px-2 py-1" />
        </label>
        <button type="button" class="text-[var(--accent)]" @click="saveBinding">{{ binding.trim() ? '确认绑定' : '清除绑定' }}</button>
      </div>
    </details>
    <p v-if="evidence?.source" class="kt-text-muted break-all" :title="evidence.sha256">
      当前封面 · {{ coverChannelLabel(evidence.source) }} {{ evidence.external_id }} · {{ evidence.role }} {{ evidence.language }}
      <span v-if="evidence.release_id || evidence.edition"> · 发行版 {{ evidence.release_id }} {{ evidence.edition }}</span>
      · {{ evidence.width }}×{{ evidence.height }} · {{ evidence.method === 'manual' ? '手选' : '自动' }} · {{ evidence.reason }}
    </p>
    <div v-if="art.length" class="flex flex-wrap gap-3">
      <button v-for="item in art" :key="item.external_id" class="kt-elevated kt-border w-48 rounded-lg border p-2" @click="local(item.sha256)">
        <img :src="item.preview" class="mb-1 h-28 w-full object-contain" :alt="item.external_id" />
        选用{{ item.role }} {{ item.language }} · {{ item.width }}×{{ item.height }}<br />{{ item.reason }}
      </button>
    </div>
    <button v-for="item in editions" :key="item.release_id + item.external_id" class="block text-left text-[var(--accent)] disabled:opacity-60"
      :disabled="!!item.reason" @click="releases(item)">
      {{ item.reason || '确认发行版' }} · {{ item.release_id }} {{ item.title }} · {{ item.languages.join('/') }} · {{ item.site }} {{ item.external_id }}
      <span v-for="link in item.release_links" :key="link.release_id + '/' + link.external_id" class="kt-text-sec block break-all" :title="link.url">
        {{ link.relation === 'same_release' ? '同一发行记录' : '相关发行版 · 待独立核验' }} · {{ link.release_id }} {{ link.site }} {{ link.external_id }}
      </span>
    </button>
  </fieldset>
</template>
