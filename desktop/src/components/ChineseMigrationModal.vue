<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { X } from 'lucide-vue-next'
import { chineseLocalizationLabel } from '@/api/chineseLocalization'
import { fetchProjects } from '@/api/projects'
import {
  applyChineseMigration, previewChineseMigration, rollbackChineseMigration,
  type ChineseMigrationPreview, type ChineseMigrationResult,
} from '@/api/chineseMigration'
import { useAppStore } from '@/stores/app'

const emit = defineEmits<{ close: [] }>()
const app = useAppStore()
const dialog = ref<HTMLDialogElement | null>(null)
const preview = ref<ChineseMigrationPreview>()
const result = ref<ChineseMigrationResult>()
const busy = ref(false)
const error = ref('')
const reviewOnly = ref(true)
const storageKey = 'kotodeck_chinese_localization_migration'
const migrationId = ref(localStorage.getItem(storageKey) || '')
const rows = computed(() => (preview.value?.projects || []).filter(p => !reviewOnly.value || p.needs_review))

async function run(action: 'preview' | 'apply' | 'rollback') {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (action === 'apply') {
      if (!preview.value) return
      result.value = await applyChineseMigration(preview.value.preview_token)
      migrationId.value = result.value.migration_id
      localStorage.setItem(storageKey, migrationId.value)
    }
    if (action === 'rollback') {
      result.value = await rollbackChineseMigration(migrationId.value)
      if (!result.value.conflicts) {
        migrationId.value = ''
        localStorage.removeItem(storageKey)
      }
    }
    if (action !== 'preview') app.setProjects((await fetchProjects()).projects)
    preview.value = await previewChineseMigration()
  } catch (err) {
    error.value = err instanceof Error ? err.message : '中文来源检查失败'
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  dialog.value?.showModal()
  void run('preview')
})
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" aria-labelledby="migration-title" class="kt-surface kt-border fixed inset-0 m-auto max-h-[85vh] w-[calc(100%_-_2rem)] max-w-[46rem] rounded-xl border p-0 text-[var(--text-primary)] backdrop:bg-black/50" @close="emit('close')">
      <div class="flex max-h-[85vh] flex-col">
        <header class="kt-border flex items-center justify-between border-b px-5 py-3">
          <h2 id="migration-title" class="text-base font-semibold">中文来源复核</h2>
          <button type="button" aria-label="关闭中文来源复核" class="kt-text-sec rounded-lg p-1.5 hover:bg-[var(--bg-hover)]" @click="dialog?.close()"><X class="h-4 w-4" /></button>
        </header>
        <div class="min-h-0 overflow-y-auto px-5 py-3 text-sm" :aria-busy="busy">
          <p v-if="error" role="alert" class="text-[var(--rose)]">{{ error }}</p>
          <p v-if="busy" role="status" class="kt-text-sec">正在处理安装记录…</p>
          <template v-if="result">
            <p role="status" class="mb-2">已更新 {{ result.updated }} 款，冲突 {{ result.conflicts }} 款。</p>
            <p v-for="item in result.items.filter(i => i.status === 'conflict')" :key="item.project_id" class="break-words text-xs text-[var(--rose)]">{{ item.project_id }} · {{ item.reason }}</p>
          </template>
          <template v-if="preview">
            <p class="kt-text-sec mb-2">检查 {{ preview.project_count }} 款，{{ preview.changed_count }} 款有更新，{{ preview.legacy_official_count }} 款曾标为官中。所有项目均可进入工作台。</p>
            <label class="flex items-center gap-2 text-xs"><input v-model="reviewOnly" type="checkbox" />仅显示待复核</label>
            <p v-for="item in preview.errors" :key="item.project_id" class="mt-2 break-words text-xs text-[var(--rose)]">{{ item.project_id }} · {{ item.reason }}</p>
            <p v-if="!rows.length" class="kt-text-sec py-4">当前列表没有项目。</p>
            <ul v-else class="mt-2 divide-y divide-[var(--border-subtle)]">
              <li v-for="row in rows" :key="row.project_id" class="space-y-1 py-2">
                <p class="truncate font-medium" :title="row.name">{{ row.name }}</p>
                <div v-for="installation in row.installations" :key="installation.installation_id" class="kt-text-sec text-xs">
                  <p>{{ installation.before ? chineseLocalizationLabel(installation.before) : row.legacy_mode === 'official_zh' ? '旧官中' : '未分档' }} → {{ chineseLocalizationLabel(installation.after) }}</p>
                  <p class="truncate" :title="installation.game_dir">{{ installation.game_dir }}</p>
                  <p class="break-words">{{ installation.after.reason }}</p>
                </div>
              </li>
            </ul>
          </template>
        </div>
        <footer class="kt-border flex flex-wrap items-center justify-end gap-2 border-t px-5 py-3 text-sm">
          <button type="button" :disabled="busy" class="kt-border rounded-lg border px-3 py-1.5 disabled:opacity-45" @click="run('preview')">刷新预览</button>
          <button v-if="migrationId" type="button" :disabled="busy" class="kt-border rounded-lg border px-3 py-1.5 disabled:opacity-45" @click="run('rollback')">回退上次迁移</button>
          <button type="button" :disabled="busy || !preview?.changed_count" class="kt-accent-btn rounded-lg px-3 py-1.5 disabled:opacity-45" @click="run('apply')">应用预览</button>
        </footer>
      </div>
    </dialog>
  </Teleport>
</template>
