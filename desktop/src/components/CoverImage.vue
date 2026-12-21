<script setup lang="ts">
import { computed, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    src: string
    alt: string
    isIcon?: boolean
    targetRatio?: number
    iconSizeClass?: string
    iconOffsetClass?: string
    hoverZoom?: boolean
    eager?: boolean
  }>(),
  {
    isIcon: false,
    targetRatio: 16 / 9,
    iconSizeClass: 'h-16 w-16',
    iconOffsetClass: '',
    hoverZoom: false,
    eager: false,
  },
)

const naturalRatio = ref<number | null>(null)

watch(
  () => props.src,
  () => {
    naturalRatio.value = null
  },
)

function handleLoad(ev: Event) {
  const img = ev.target as HTMLImageElement | null
  if (img && img.naturalWidth > 0 && img.naturalHeight > 0) {
    naturalRatio.value = img.naturalWidth / img.naturalHeight
  }
}

const useContain = computed(() => {
  if (props.isIcon || !naturalRatio.value) return false
  const target = props.targetRatio > 0 ? props.targetRatio : 16 / 9
  const mismatch = Math.max(naturalRatio.value / target, target / naturalRatio.value)
  return mismatch > 1.15
})
</script>

<template>
  <div v-if="isIcon" class="relative isolate flex h-full w-full items-center justify-center overflow-hidden" :class="iconOffsetClass">
    <img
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
      :src="src"
      :alt="alt"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      class="kt-cover-media relative z-1 rounded-xl object-contain drop-shadow-lg transition-transform"
      :class="[iconSizeClass, hoverZoom ? 'group-hover:scale-105' : '']"
      @load="handleLoad"
    />
  </div>

  <div v-else class="relative isolate h-full w-full overflow-hidden">
    <img
      v-if="useContain"
      :src="src"
      alt=""
      aria-hidden="true"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      class="kt-cover-media pointer-events-none absolute inset-0 h-full w-full scale-110 object-cover opacity-45 blur-xl brightness-75 saturate-110"
    />
    <img
      :src="src"
      :alt="alt"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      class="kt-cover-media relative z-1 h-full w-full transition-all"
      :class="[
        useContain ? 'object-contain drop-shadow-md' : 'object-cover object-[50%_25%]',
        hoverZoom ? 'group-hover:scale-[1.02]' : '',
      ]"
      @load="handleLoad"
    />
  </div>
</template>
