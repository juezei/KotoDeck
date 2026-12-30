<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ProjectSummary } from '@/api/client'
import { type IdentityReview, reviewIdentity } from '@/api/identityReview'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ id: string; installation?: string; project?: ProjectSummary }>()
const kinds: Record<string, string> = {
  directory: '目录标签', config: '安装配置', document: '安装文档', manual: '手工填写',
  store: '商店条目', reference: '条目引用', release: '发行记录',
}
const methods: Record<string, string> = { hint: '待核对', confirmed: '人工确认', verified: '自动核验' }
const sites: Record<string, string> = { steam: 'Steam', dlsite: 'DLsite', vndb: 'VNDB', local: '本地名称库' }
const review = ref<IdentityReview>()
const sources = computed(() => review.value?.id_sources ?? props.project?.id_sources)
const links = computed(() => review.value?.release_links ?? props.project?.release_links)
const busy = ref(false)
const app = useAppStore()
const toast = useToastStore()
watch([() => props.id, () => props.installation, () => props.project?.title_zh_revision], () => { review.value = undefined })

async function submit(decision = '', row?: object) {
  const { id, installation } = props
  busy.value = true
  try {
    const result = await reviewIdentity(id, { ...review.value, decision, row })
    if (id !== props.id || installation !== props.installation) return
    if (result.project) {
      app.upsertProject(result.project)
      const fresh = await reviewIdentity(id)
      if (id === props.id && installation === props.installation) review.value = fresh
    } else review.value = result
  } catch (error) {
    toast.error(String(error))
  } finally { busy.value = false }
}
</script>

<template>
  <div class="space-y-1 break-words text-xs">
    <p v-for="(origin, field) in sources" :key="field" class="kt-text-sec break-all" :title="origin?.url || origin?.installation_id">
      {{ field === 'rj_code' ? 'DLsite' : 'Steam AppID' }} <span class="font-mono">{{ origin?.value }}</span>
      · {{ kinds[origin?.kind || ''] || '出处未知' }} {{ origin?.file }}
      <template v-if="origin?.source && origin.source !== origin.site">
        {{ sites[origin.source] || origin.source }} {{ origin.external_id }}
      </template>
      {{ origin?.release_id }} {{ methods[origin?.method || ''] }}
    </p>
    <p v-for="link in links" :key="link.release_id + '/' + link.external_id" class="kt-text-sec break-all" :title="link.url">
      {{ link.relation === 'same_release' ? '同一发行记录' : '相关发行版 · 待独立核验' }}
      · {{ link.title }} · {{ link.release_id }} · {{ sites[link.site || ''] }} {{ link.external_id }} · {{ link.languages?.join('/') }}
    </p>
    <button class="text-[var(--accent)]" :disabled="busy" @click="submit()">{{ busy ? '核对中…' : '重新核对安装编号与中文名' }}</button>
    <template v-if="review">
      <p v-if="review.reason" class="text-[var(--amber)]">{{ review.reason }}</p>
      <div v-for="item in review.evidence" :key="item.file + item.value" class="flex flex-wrap gap-2">
        {{ sites[item.site] || item.site }} {{ item.value }} · {{ kinds[item.kind || ''] }} {{ item.file }}
        <button class="text-[var(--accent)]" :disabled="busy" @click="submit('confirm', item)">确认此编号</button>
      </div>
      <p>当前 {{ review.old || '空' }} · {{ review.file }} 读取 {{ review.proposed || '空' }}</p>
      <button v-if="review.can_repair" class="kt-accent-btn rounded px-2 py-1" :disabled="busy" @click="submit('repair')">采用核对结果</button>
      <button v-if="review.can_undo" class="text-[var(--accent)]" :disabled="busy" @click="submit('undo')">撤销译名修改</button>
    </template>
  </div>
</template>
