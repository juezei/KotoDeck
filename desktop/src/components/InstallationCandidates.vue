<script setup lang="ts">
import { useId } from 'vue'
import type { ProjectSummary } from '@/api/client'
import { formatProjectIdentity, getProjectDisplayTitle } from '@/api/projects'

defineProps<{ candidates: ProjectSummary[]; disabled: boolean }>()
const selectedId = defineModel<string>()
const group = useId()
</script>

<template>
  <fieldset class="min-w-0 space-y-1.5" :disabled="disabled">
    <legend class="kt-text-sec mb-1">选择要归入的作品，或单独入库</legend>
    <label
      v-for="project in candidates"
      :key="project.id"
      class="kt-elevated kt-border flex items-center gap-2 rounded-lg border p-2"
    >
      <input
        v-model="selectedId"
        type="radio"
        :name="group"
        :value="project.id"
        :disabled="Boolean(project.conflict_reason)"
        class="shrink-0 accent-[var(--accent)]"
      />
      <span class="min-w-0">
        <span class="block truncate font-medium">{{ getProjectDisplayTitle(project) }} · {{ project.id }}</span>
        <span class="kt-text-sec block truncate" :title="formatProjectIdentity(project)">{{ formatProjectIdentity(project) }}</span>
        <span class="kt-text-muted block truncate font-mono" :title="project.game_dir">{{ project.game_dir }}</span>
        <span v-if="project.conflict_reason" class="text-[var(--rose)]">{{ project.conflict_reason }}，无法归入</span>
      </span>
    </label>
  </fieldset>
</template>
