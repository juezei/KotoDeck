<script setup lang="ts">
import type { SaveSyncResult } from '@/api/system'
import { syncSummary } from './saveSnapshots'

defineProps<{ result?: SaveSyncResult; error: string }>()
</script>

<template>
  <p v-if="error" role="alert" class="rounded-lg border border-[var(--rose)]/40 px-3 py-2 text-xs break-all text-[var(--rose)]">
    WebDAV 同步失败。{{ error }}
  </p>
  <div
    v-else-if="result"
    :role="result.warnings?.length ? 'alert' : 'status'"
    class="kt-border space-y-1 rounded-lg border px-3 py-2 text-xs break-all"
    :class="{ 'border-[var(--amber)]/60': result.warnings?.length }"
  >
    <p class="font-medium">{{ syncSummary(result) }}</p>
    <ul v-if="result.warnings?.length" class="max-h-40 list-disc space-y-1 overflow-auto pl-4 whitespace-pre-wrap">
      <li v-for="(warning, index) in result.warnings" :key="index">{{ warning }}</li>
    </ul>
    <details v-if="result.uploaded.length || result.downloaded.length" class="kt-text-sec">
      <summary class="cursor-pointer">已同步的快照</summary>
      <ul class="max-h-36 overflow-auto font-mono">
        <li v-for="path in result.uploaded" :key="'up-' + path">上传 {{ path }}</li>
        <li v-for="path in result.downloaded" :key="'down-' + path">下载 {{ path }}</li>
      </ul>
    </details>
  </div>
</template>
