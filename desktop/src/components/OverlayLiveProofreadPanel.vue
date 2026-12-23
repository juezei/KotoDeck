<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Check, Loader2, Lock, RefreshCw, RotateCw } from 'lucide-vue-next'
import { fetchLiveRecent, type LiveRecentItem } from '@/api/overlay'
import { retranslateSingleLine, saveOverrideEntry } from '@/api/workbench'

const props = defineProps<{
  projectId: string
  backendReady: boolean
  active: boolean
}>()

const emit = defineEmits<{
  tip: [message: string]
}>()

const liveItems = ref<LiveRecentItem[]>([])
const loadingLive = ref(false)
const editingSrc = ref<string | null>(null)
const editingDst = ref('')
const busySrc = ref<string | null>(null)

let pollTimer: number | null = null

async function refreshLiveRecent() {
  if (!props.backendReady || !props.projectId) return
  loadingLive.value = true
  try {
    const res = await fetchLiveRecent(props.projectId)
    liveItems.value = (res.items || []).slice(0, 20)
  } catch {
    // ignore polling error
  } finally {
    loadingLive.value = false
  }
}

async function saveToDict(src: string, dst: string) {
  if (!props.projectId || !src || !dst.trim()) {
    emit('tip', '请先选择关联游戏并确保译文非空')
    return
  }
  busySrc.value = src
  try {
    const res = await saveOverrideEntry(props.projectId, src, dst.trim())
    const found = liveItems.value.find((x) => x.src === src)
    if (found) {
      found.dst = res.dst
      found.locked = res.locked
    }
    editingSrc.value = null
    emit('tip', '已保存并锁定译文（局内热生效）')
  } catch (err) {
    emit('tip', err instanceof Error ? err.message : '保存失败')
  } finally {
    busySrc.value = null
  }
}

async function retranslateItem(src: string, oldDst: string, target: { dst: string }) {
  if (!props.projectId || !src) {
    emit('tip', '请先选择关联游戏')
    return
  }
  busySrc.value = src
  try {
    const res = await retranslateSingleLine(props.projectId, src, oldDst)
    target.dst = res.dst
    emit('tip', 'AI 重翻完成')
  } catch (err) {
    emit('tip', err instanceof Error ? err.message : '重翻失败')
  } finally {
    busySrc.value = null
  }
}

function startEdit(it: LiveRecentItem) {
  editingSrc.value = it.src
  editingDst.value = it.dst || ''
}

watch(
  () => props.projectId,
  () => {
    if (props.active) refreshLiveRecent()
  },
)

watch(
  () => props.active,
  (isActive) => {
    if (isActive) refreshLiveRecent()
  },
  { immediate: true },
)

onMounted(() => {
  pollTimer = window.setInterval(() => {
    if (props.active && props.backendReady && props.projectId && !editingSrc.value) {
      refreshLiveRecent()
    }
  }, 2500)
})

onBeforeUnmount(() => {
  if (pollTimer !== null) window.clearInterval(pollTimer)
})
</script>

<template>
  <div class="space-y-2.5">
    <div class="flex items-center justify-between text-[11px] text-zinc-400">
      <span>最近游戏内出现的对白（自动刷新）</span>
      <button
        type="button"
        :disabled="loadingLive"
        class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-white/10"
        @click="refreshLiveRecent"
      >
        <RefreshCw class="h-3 w-3" :class="{ 'animate-spin': loadingLive }" />
        <span>刷新</span>
      </button>
    </div>

    <div v-if="!projectId" class="py-10 text-center text-xs text-zinc-500">
      请在上方先选择当前游玩的游戏
    </div>
    <div v-else-if="liveItems.length === 0" class="py-10 text-center text-xs text-zinc-500">
      暂无局内捕获记录（挂载补丁并进入游戏推进对白后自动出现）
    </div>
    <div v-else class="space-y-2">
      <div
        v-for="it in liveItems"
        :key="it.src"
        class="space-y-1.5 rounded-lg border border-white/10 bg-white/5 p-2.5 text-xs"
      >
        <p class="break-words text-[11px] text-zinc-400">{{ it.src }}</p>

        <div v-if="editingSrc === it.src" class="space-y-1.5">
          <textarea
            v-model="editingDst"
            rows="2"
            class="w-full rounded border border-[var(--accent)] bg-zinc-950/90 p-1.5 text-xs text-zinc-100 outline-none"
            @keydown.esc="editingSrc = null"
          />
          <div class="flex items-center justify-end gap-1.5">
            <button
              type="button"
              :disabled="busySrc === it.src"
              class="kt-accent-btn inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium"
              @click="saveToDict(it.src, editingDst)"
            >
              <Check class="h-3 w-3" />
              <span>保存锁定</span>
            </button>
            <button
              type="button"
              class="rounded border border-white/10 px-2 py-0.5 text-[11px] text-zinc-400 hover:bg-white/10"
              @click="editingSrc = null"
            >
              取消
            </button>
          </div>
        </div>

        <div v-else class="flex items-start justify-between gap-2">
          <p
            class="flex-1 cursor-text break-words text-xs leading-relaxed text-zinc-100 hover:text-[var(--accent)]"
            title="点击编辑并锁定"
            @click="startEdit(it)"
          >
            {{ it.dst || '（未翻译，点击录入）' }}
          </p>
          <div class="flex shrink-0 items-center gap-1">
            <Lock v-if="it.locked" class="h-3 w-3 text-emerald-400" />
            <button
              type="button"
              :disabled="busySrc === it.src"
              title="AI 单句重翻"
              class="rounded p-1 text-zinc-400 hover:bg-white/10 hover:text-[var(--accent)]"
              @click="retranslateItem(it.src, it.dst, it)"
            >
              <Loader2 v-if="busySrc === it.src" class="h-3 w-3 animate-spin" />
              <RotateCw v-else class="h-3 w-3" />
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
