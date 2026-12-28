<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Gamepad2 } from 'lucide-vue-next'

const props = withDefaults(
  defineProps<{
    src: string
    alt: string
    isIcon?: boolean
    targetRatio?: number
    iconSizeClass?: string
    iconOffsetClass?: string
    complete?: boolean
    hoverZoom?: boolean
    eager?: boolean
  }>(),
  {
    isIcon: false,
    targetRatio: 16 / 10,
    iconSizeClass: 'h-16 w-16',
    iconOffsetClass: '',
    hoverZoom: false,
    eager: false,
  },
)

const naturalRatio = ref<number | null>(null)
const loadError = ref(false)

watch(
  () => props.src,
  () => {
    naturalRatio.value = null
    loadError.value = false
  },
)

function handleLoad(ev: Event) {
  loadError.value = false
  const img = ev.target as HTMLImageElement | null
  if (img && img.naturalWidth > 0 && img.naturalHeight > 0) {
    naturalRatio.value = img.naturalWidth / img.naturalHeight
  }
}

function handleError() {
  loadError.value = true
}

const useContain = computed(() => {
  if (props.isIcon || !naturalRatio.value) return false
  const target = props.targetRatio > 0 ? props.targetRatio : 16 / 10
  const mismatch = Math.max(naturalRatio.value / target, target / naturalRatio.value)
  return props.complete || mismatch > (target === 16 / 10 ? 1.25 : 1.42)
})
</script>

<template>
  <div
    v-if="loadError"
    class="kt-text-muted flex h-full w-full items-center justify-center"
    aria-label="封面加载占位"
  >
    <Gamepad2 class="h-8 w-8" :stroke-width="1.5" />
  </div>

  <div v-else-if="isIcon" class="relative isolate flex h-full w-full items-center justify-center overflow-hidden" :class="iconOffsetClass">
    <img
      referrerpolicy="no-referrer"
      :src="src"
      alt=""
      aria-hidden="true"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      class="kt-cover-media pointer-events-none absolute inset-0 h-full w-full scale-125 object-cover opacity-25 blur-xl saturate-125"
    />
    <div
      aria-hidden="true"
      class="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_50%_40%,transparent_10%,var(--bg-app)_95%)] opacity-75"
    />
    <img
      referrerpolicy="no-referrer"
      :src="src"
      :alt="alt"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      class="kt-cover-media relative z-1 rounded-xl object-contain drop-shadow-lg transition-transform"
      :class="[iconSizeClass, hoverZoom && !complete ? 'group-hover:scale-105' : '']"
      @load="handleLoad"
      @error="handleError"
    />
  </div>

  <div v-else class="relative isolate h-full w-full overflow-hidden">
    <img
      v-if="useContain"
      referrerpolicy="no-referrer"
      :src="src"
      alt=""
      aria-hidden="true"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      class="kt-cover-media pointer-events-none absolute inset-0 h-full w-full scale-110 object-cover opacity-45 blur-xl brightness-75 saturate-110"
    />
    <img
      referrerpolicy="no-referrer"
      :src="src"
      :alt="alt"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      class="kt-cover-media relative z-1 h-full w-full transition-all"
      :class="[
        useContain ? 'object-contain drop-shadow-md' : 'object-cover object-[50%_35%]',
        hoverZoom && !complete ? 'group-hover:scale-[1.02]' : '',
      ]"
      @load="handleLoad"
      @error="handleError"
    />
  </div>
</template>
