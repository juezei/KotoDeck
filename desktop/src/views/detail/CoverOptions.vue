<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ProjectSummary } from '@/api/client'
import { fetchArt, fetchReleases, type LocalArt, type ReleaseChoice } from '@/api/projectMetadata'
import { updateProjectMeta } from '@/api/projects'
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

async function perform(task: () => Promise<ProjectSummary | undefined>) {
  busy.value = true
  try {
    const updated = await task()
    if (updated) {
      app.upsertProject(updated)
      emit('applied', updated)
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
</script>

<template>
  <fieldset :disabled="busy" class="space-y-2 text-xs">
    <div class="flex flex-wrap items-center gap-4">
      <label class="flex items-center gap-1.5"><input type="checkbox" :checked="project.cover_contain" @change="contain" />完整显示</label>
      <button v-if="['renpy', 'tyrano'].includes(project.engine || '')" class="text-[var(--accent)]" @click="local()">查看安装内候选</button>
      <button v-if="project.external_ids?.vndb" class="text-[var(--accent)]" @click="releases()">核对发行版 {{ project.release_id }}</button>
      <span v-if="busy">处理中…</span>
    </div>
    <p v-if="evidence?.source" class="kt-text-muted break-all" :title="evidence.sha256">
      {{ evidence.source }} {{ evidence.external_id }} {{ evidence.release_id }} · {{ evidence.role }} {{ evidence.language }}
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
    </button>
  </fieldset>
</template>
