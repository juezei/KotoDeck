<script setup lang="ts">
import { ref, watch } from 'vue'
import { type IdentityReview, reviewIdentity } from '@/api/identityReview'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ id: string; installation?: string }>()
const review = ref<IdentityReview>()
const busy = ref(false)
const app = useAppStore()
const toast = useToastStore()
watch(() => [props.id, props.installation], () => { review.value = undefined })

async function submit(decision = '', row?: object) {
  const { id, installation } = props
  busy.value = true
  try {
    const result = await reviewIdentity(id, { ...review.value, decision, row })
    if (id !== props.id || installation !== props.installation) return
    if (result.project) {
      app.upsertProject(result.project)
      review.value = await reviewIdentity(id)
    } else review.value = result
  } catch (error) {
    toast.error(String(error))
  } finally { busy.value = false }
}
</script>

<template>
  <div class="space-y-1 break-words text-xs">
    <button class="text-[var(--accent)]" :disabled="busy" @click="submit()">重新核对安装编号与中文名</button>
    <template v-if="review">
      <p v-if="review.reason" class="text-[var(--amber)]">{{ review.reason }}</p>
      <div v-for="item in review.evidence" :key="item.file + item.value" class="flex flex-wrap gap-2">
        {{ item.site }} {{ item.value }} · {{ item.file }}
        <button class="text-[var(--accent)]" :disabled="busy" @click="submit('confirm', item)">确认此编号</button>
      </div>
      <p>当前 {{ review.old || '空' }} · {{ review.file }} 读取 {{ review.proposed || '空' }}</p>
      <button v-if="review.can_repair" class="kt-accent-btn rounded px-2 py-1" :disabled="busy" @click="submit('repair')">采用核对结果</button>
      <button v-if="review.can_undo" class="text-[var(--accent)]" :disabled="busy" @click="submit('undo')">撤销译名修改</button>
    </template>
  </div>
</template>
