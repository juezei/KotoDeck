<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { getProjectDisplayTitle } from '@/api/projects'
import { applyWorkGroup, previewWorkGroup, unlinkWorkGroup, type WorkCard, type WorkGroupPreview } from '@/api/workGroups'
import { useAppStore } from '@/stores/app'

const props = defineProps<{ initialProjectId: string }>()
const emit = defineEmits<{ close: [] }>()
const app = useAppStore()
const dialog = ref<HTMLDialogElement>()
const initial: WorkCard | undefined = app.projects.find(project => project.id === props.initialProjectId)
const owner = initial?.work_group_owner_id || initial?.work_group_id
const primary = ref(owner && app.projects.some(project => project.id === owner) ? owner : initial?.id || '')
const projects = computed<WorkCard[]>(() => app.projects.filter(project => !project.work_group_id || project.work_group_id === project.id))
const current = computed(() => projects.value.find(project => project.id === primary.value))
const linkedOwner = computed(() => current.value?.work_group_owner_id || current.value?.work_group_id)
const selected = ref<string[]>([])
const preview = ref<WorkGroupPreview>()
const selectionPreview = ref<WorkGroupPreview>()
const busy = ref(false)
const error = ref('')
const status = ref('')

async function run(action: 'load' | 'preview' | 'apply' | 'unlink') {
  if (busy.value || !primary.value) return
  busy.value = true
  error.value = ''
  status.value = ''
  try {
    if (action === 'preview') {
      selectionPreview.value = await previewWorkGroup(primary.value, selected.value)
      return
    }
    if (action === 'apply' && selectionPreview.value && !selectionPreview.value.conflicts.length) {
      await applyWorkGroup(primary.value, selected.value, selectionPreview.value.token)
      status.value = '已归并作品卡片'
    } else if (action === 'unlink' && linkedOwner.value) {
      await unlinkWorkGroup(linkedOwner.value)
      status.value = '已取消归并'
    }
    if (action !== 'load') await app.refreshProjects({ preserveOrder: true })
    selected.value = []
    preview.value = await previewWorkGroup(primary.value)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '处理作品归并失败'
    selectionPreview.value = undefined
  } finally {
    busy.value = false
  }
}

watch(primary, () => {
  preview.value = undefined
  void run('load')
})
watch(selected, () => { selectionPreview.value = undefined })
onMounted(() => {
  dialog.value?.showModal()
  void run('load')
})

function openMember(id: string) {
  app.openWorkbench(id, 'overview')
  dialog.value?.close()
}
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" aria-labelledby="work-group-title"
      class="kt-surface kt-border fixed inset-0 m-auto max-h-[85vh] w-[calc(100%_-_2rem)] max-w-[42rem] rounded-xl border p-0 text-[var(--text-primary)] backdrop:bg-black/50"
      @close="emit('close')" @cancel="busy && $event.preventDefault()">
      <div class="flex max-h-[85vh] flex-col">
        <header class="kt-border flex items-center justify-between border-b px-5 py-3">
          <h2 id="work-group-title" class="text-base font-semibold">归并同作品卡片</h2>
          <button type="button" aria-label="关闭归并" :disabled="busy" class="kt-text-sec rounded p-1.5 disabled:opacity-45"
            @click="dialog?.close()"><X class="h-4 w-4" /></button>
        </header>
        <div class="min-h-0 space-y-3 overflow-y-auto px-5 py-3 text-sm" :aria-busy="busy">
          <label class="grid gap-1">
            主卡
            <select v-model="primary" :disabled="busy" class="kt-elevated kt-border w-full truncate rounded-md border p-2">
              <option v-for="project in projects" :key="project.id" :value="project.id">
                {{ getProjectDisplayTitle(project) }} · {{ project.game_dir }}
              </option>
            </select>
          </label>
          <p v-if="error" role="alert" class="break-words text-[var(--rose)]">{{ error }}</p>
          <p v-if="status || busy" role="status" class="kt-text-sec">{{ busy ? '正在核对项目…' : status }}</p>
          <p v-if="current?.work_group_warning && !preview?.conflicts.length && !error" role="alert"
            class="break-all text-[var(--amber)]">{{ current.work_group_warning }}</p>
          <template v-if="preview">
            <p v-for="reason in preview.conflicts" :key="reason" role="alert" class="break-all text-[var(--amber)]">{{ reason }}</p>
            <p class="kt-text-sec">归并后从主卡进入各安装的原工作台，各项目保留自己的词库和提取记录。</p>
            <ul v-if="preview.members.length > 1" aria-label="已归并项目" class="space-y-1">
              <li v-for="member in preview.members" :key="member.id" class="kt-border rounded-md border px-3 py-2">
                <button type="button" :disabled="busy" class="max-w-full truncate text-[var(--accent)]" @click="openMember(member.id)">
                  {{ member.name }} · 打开工作台
                </button>
                <p v-for="install in member.installations" :key="install.path" class="kt-text-sec break-all text-xs">
                  {{ install.version }} {{ install.path }}
                </p>
              </li>
            </ul>
            <fieldset v-if="preview.candidates.length" :disabled="busy" class="space-y-2">
              <legend class="mb-1 font-medium">核对其他卡片</legend>
              <label v-for="candidate in preview.candidates" :key="candidate.id" class="kt-border block rounded-md border px-3 py-2">
                <span class="flex items-start gap-2"><input v-model="selected" type="checkbox" :value="candidate.id" :disabled="!!candidate.conflicts.length" />
                  <span class="break-words">{{ candidate.name }}</span></span>
                <span class="kt-text-sec block text-xs">{{ candidate.evidence }}</span>
                <span v-for="install in candidate.installations" :key="install.path" class="kt-text-sec block break-all text-xs">
                  {{ install.version }} {{ install.path }}
                </span>
                <span v-for="(values, site) in candidate.ids" :key="site" class="kt-text-sec block font-mono text-xs">{{ site }} {{ values.join(' / ') }}</span>
                <span v-for="conflict in candidate.conflicts" :key="conflict" class="block break-words text-xs text-[var(--rose)]">{{ conflict }}</span>
              </label>
            </fieldset>
            <p v-else-if="preview.members.length < 2 && !linkedOwner" class="kt-text-sec">没有找到可核对的同作品卡片。</p>
            <p v-for="conflict in selectionPreview?.conflicts" :key="conflict" role="alert" class="break-words text-[var(--rose)]">{{ conflict }}</p>
          </template>
        </div>
        <footer class="kt-border flex flex-wrap justify-end gap-2 border-t px-5 py-3 text-sm">
          <button v-if="linkedOwner" type="button" :disabled="busy"
            class="kt-border rounded-md border px-3 py-1.5 disabled:opacity-45" @click="run('unlink')">取消归并</button>
          <button v-if="!selectionPreview" type="button" :disabled="busy || !selected.length"
            class="kt-border rounded-md border px-3 py-1.5 disabled:opacity-45" @click="run('preview')">核对所选</button>
          <button v-else type="button" :disabled="busy || !!selectionPreview.conflicts.length"
            class="kt-accent-btn rounded-md px-3 py-1.5 disabled:opacity-45" @click="run('apply')">确认归并 {{ selected.length }} 张卡</button>
        </footer>
      </div>
    </dialog>
  </Teleport>
</template>
