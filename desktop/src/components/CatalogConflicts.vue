<script setup lang="ts">
import { ref } from 'vue'
import { fetchCatalogConflicts, type CatalogConflict } from '@/api/batchScrape'

const conflicts = ref<CatalogConflict[] | null>(null)
const loading = ref(false)
const error = ref('')

async function load() {
  loading.value = true
  error.value = ''
  try {
    conflicts.value = (await fetchCatalogConflicts()).conflicts
  } catch (err) {
    error.value = err instanceof Error ? err.message : '读取名称库失败'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <section class="kt-border space-y-2 rounded-lg border p-3">
    <button type="button" class="text-[var(--accent)] disabled:opacity-60" :disabled="loading" @click="load">
      {{ loading ? '正在检查名称库…' : conflicts ? '刷新名称库冲突清单' : '查看名称库冲突清单' }}
    </button>
    <p v-if="error" role="alert" class="break-all text-[var(--amber)]">{{ error }}</p>
    <template v-else-if="conflicts">
      <p class="kt-text-sec" role="status">
        {{ conflicts.length ? `已从候选中排除 ${conflicts.length} 条编号冲突记录` : '未发现编号冲突' }}
      </p>
      <ul v-if="conflicts.length" class="max-h-44 space-y-2 overflow-y-auto">
        <li v-for="row in conflicts" :key="row.id" class="break-all">
          <p class="truncate" :title="row.canonical_title">{{ row.canonical_title }}</p>
          <span class="kt-text-sec font-mono">{{ row.id }}</span>
          <p v-for="issue in row.conflicts" :key="issue.source" class="font-mono">
            {{ issue.source }} · {{ issue.external_ids.join(' / ') }}
            <span v-if="issue.other_work_ids.length">与 {{ issue.other_work_ids.join('、') }} 重号</span>
          </p>
        </li>
      </ul>
    </template>
  </section>
</template>
