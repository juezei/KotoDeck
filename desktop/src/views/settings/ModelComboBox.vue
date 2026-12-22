<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Check, ChevronDown } from 'lucide-vue-next'

const props = defineProps<{
  modelValue: string
  models: string[]
  placeholder?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const rootRef = ref<HTMLElement | null>(null)
const open = ref(false)
const showAll = ref(false)
const activeIndex = ref(-1)

const filteredModels = computed(() => {
  const list = props.models || []
  if (showAll.value) return list
  const q = (props.modelValue || '').trim().toLowerCase()
  if (!q) return list
  const hits = list.filter((m) => m.toLowerCase().includes(q))
  return hits.length > 0 ? hits : list
})

function openDropdown(all = false) {
  if (props.models.length === 0) return
  showAll.value = all
  open.value = true
  activeIndex.value = filteredModels.value.indexOf(props.modelValue)
}

function toggleDropdown() {
  if (open.value) {
    open.value = false
    return
  }
  openDropdown(true)
}

function handleInput(ev: Event) {
  const val = (ev.target as HTMLInputElement).value
  emit('update:modelValue', val)
  if (props.models.length > 0) {
    showAll.value = false
    open.value = true
    activeIndex.value = -1
  }
}

function selectModel(m: string) {
  emit('update:modelValue', m)
  open.value = false
  showAll.value = false
}

function handleKeydown(ev: KeyboardEvent) {
  if (!open.value) {
    if (ev.key === 'ArrowDown' && props.models.length > 0) {
      ev.preventDefault()
      openDropdown(true)
    }
    return
  }
  const len = filteredModels.value.length
  if (ev.key === 'Escape') {
    ev.preventDefault()
    open.value = false
  } else if (ev.key === 'ArrowDown' && len > 0) {
    ev.preventDefault()
    activeIndex.value = (activeIndex.value + 1) % len
  } else if (ev.key === 'ArrowUp' && len > 0) {
    ev.preventDefault()
    activeIndex.value = (activeIndex.value - 1 + len) % len
  } else if (ev.key === 'Enter' && activeIndex.value >= 0 && activeIndex.value < len) {
    ev.preventDefault()
    selectModel(filteredModels.value[activeIndex.value])
  }
}

function handleDocClick(ev: MouseEvent) {
  if (!open.value || !rootRef.value) return
  if (!rootRef.value.contains(ev.target as Node)) {
    open.value = false
  }
}

defineExpose({ openDropdown })

onMounted(() => {
  document.addEventListener('mousedown', handleDocClick)
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', handleDocClick)
})
</script>

<template>
  <div ref="rootRef" class="relative min-w-0 flex-1">
    <input
      :value="modelValue"
      type="text"
      :placeholder="placeholder || '输入或下拉选择模型名称'"
      autocomplete="off"
      role="combobox"
      :aria-expanded="open"
      class="kt-elevated kt-border w-full rounded-lg border py-2 pl-3 font-mono text-sm outline-none focus:border-[var(--accent)]"
      :class="models.length > 0 ? 'pr-9' : 'pr-3'"
      @input="handleInput"
      @focus="models.length > 0 && openDropdown(true)"
      @keydown="handleKeydown"
    />

    <button
      v-if="models.length > 0"
      type="button"
      aria-label="展开模型列表"
      :title="`选择已拉取的模型（共 ${models.length} 个）`"
      class="kt-text-muted absolute top-1/2 right-1.5 -translate-y-1/2 rounded p-1 hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
      @click="toggleDropdown"
    >
      <ChevronDown
        class="h-4 w-4 transition-transform"
        :class="{ 'rotate-180': open }"
      />
    </button>

    <div
      v-if="open && filteredModels.length > 0"
      role="listbox"
      class="kt-surface kt-border-strong absolute right-0 left-0 z-30 mt-1 max-h-60 overflow-y-auto rounded-lg border py-1 shadow-xl"
    >
      <button
        v-for="(m, idx) in filteredModels"
        :key="m"
        type="button"
        role="option"
        :aria-selected="m === modelValue"
        class="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left font-mono text-xs transition-colors"
        :class="
          idx === activeIndex || m === modelValue
            ? 'bg-[var(--accent)]/15 text-[var(--accent)]'
            : 'hover:bg-[var(--bg-hover)]'
        "
        @mousedown.prevent="selectModel(m)"
      >
        <span class="truncate">{{ m }}</span>
        <Check v-if="m === modelValue" class="h-3.5 w-3.5 shrink-0" />
      </button>
    </div>
  </div>
</template>
