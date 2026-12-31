<script setup lang="ts">
import { computed, ref, watch } from 'vue'

const DEFAULT_RATIO = 16 / 10
// A 15% aspect mismatch crops about 13% of the image along one axis.
const MAX_CROP_RATIO = 1.15

const props = withDefaults(
  defineProps<{
    src?: string
    alt: string
    engine?: string
    isIcon?: boolean
    targetRatio?: number
    titleRegions?: number[][]
    evidenceSize?: { width: number; height: number }
    complete?: boolean
    hoverZoom?: boolean
    eager?: boolean
  }>(),
  {
    targetRatio: DEFAULT_RATIO,
  },
)

const naturalSize = ref<{ width: number; height: number }>()
const loadError = ref(false)

watch(() => props.src, () => {
  naturalSize.value = undefined
  loadError.value = false
})

function handleLoad(event: Event) {
  const img = event.currentTarget as HTMLImageElement
  if (img.naturalWidth > 0 && img.naturalHeight > 0) {
    naturalSize.value = { width: img.naturalWidth, height: img.naturalHeight }
  } else {
    loadError.value = true
  }
}

const useContain = computed(() => {
  if (props.complete) return true
  const size = naturalSize.value
  if (!size) return false
  const target = props.targetRatio > 0 ? props.targetRatio : DEFAULT_RATIO
  const ratio = size.width / size.height
  if (ratio === target) return false
  // A replacement image can load before its measured title regions arrive.
  const measured = props.evidenceSize
  if (measured && (measured.width !== size.width || measured.height !== size.height)) return true
  const boxes = props.titleRegions
  // Old covers and cross-origin gallery previews have no measured safe area.
  if (!Array.isArray(boxes) || !boxes.length || Math.max(ratio / target, target / ratio) > MAX_CROP_RATIO) return true
  // Match object-position and cover_visibility.cover_layout for either orientation.
  const dx = Math.max(0, 1 - target / ratio)
  const dy = Math.max(0, 1 - ratio / target)
  return boxes.some(box => {
    if (!Array.isArray(box) || box.length !== 4 || !box.every(Number.isFinite)) return true
    const [left, top, right, bottom] = box
    return left >= right || top >= bottom || left < dx * 0.5 || right > 1 - dx * 0.5
      || top < dy * 0.35 || bottom > 1 - dy * 0.65
  })
})
const showImage = computed(() => Boolean(props.src && !loadError.value && naturalSize.value))
const title = computed(() => props.alt.trim() || '未命名游戏')
</script>

<template>
  <div
    class="cover-frame relative isolate flex h-full w-full items-center justify-center overflow-hidden"
    :data-engine="engine"
  >
    <div v-if="!showImage" class="cover-placeholder absolute inset-0 grid place-items-center px-[10%]" role="img" :aria-label="title">
      <span class="kt-cover-media cover-title line-clamp-2 text-center font-bold leading-tight [overflow-wrap:anywhere]">{{ title }}</span>
    </div>
    <img
      v-if="showImage && (isIcon || useContain)"
      :src="src"
      alt=""
      aria-hidden="true"
      referrerpolicy="no-referrer"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      class="kt-cover-media pointer-events-none absolute inset-0 h-full w-full scale-110 object-cover opacity-45 blur-xl brightness-75"
    />
    <img
      v-if="src && !loadError"
      :key="src"
      :src="src"
      :alt="alt"
      referrerpolicy="no-referrer"
      :loading="eager ? 'eager' : 'lazy'"
      decoding="async"
      class="kt-cover-media relative transition-transform"
      :class="[
        !showImage && 'invisible',
        isIcon ? 'h-[65%] w-auto max-w-[90%] rounded-xl object-contain drop-shadow-lg' : 'h-full w-full',
        !isIcon && (useContain ? 'object-contain' : 'object-cover object-[50%_35%]'),
        hoverZoom && !complete && isIcon && 'group-hover:scale-105',
      ]"
      @load="handleLoad"
      @error="loadError = true"
    />
  </div>
</template>

<style scoped>
.cover-frame {
  --cover-accent: var(--accent);
  container-type: inline-size;
  background-color: color-mix(in srgb, var(--cover-accent) 16%, var(--bg-elevated));
}

.cover-frame[data-engine='renpy'],
.cover-frame[data-engine='kirikiri'] {
  --cover-accent: var(--rose);
}

.cover-frame[data-engine='rpgmaker'],
.cover-frame[data-engine='rpgmaker_rgss'],
.cover-frame[data-engine='wolf'] {
  --cover-accent: var(--emerald);
}

.cover-frame[data-engine='tyrano'],
.cover-frame[data-engine='nscripter'] {
  --cover-accent: var(--amber);
}

.cover-placeholder {
  background: radial-gradient(ellipse at 50% 30%, color-mix(in srgb, var(--cover-accent) 24%, var(--bg-surface)), var(--bg-elevated));
  color: var(--text-primary);
}

.cover-title {
  font-size: clamp(0.75rem, 9cqw, 1.75rem);
}
</style>
