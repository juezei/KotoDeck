<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowUpCircle, FolderOpen, Loader2 } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { browsePath, getProjectCapabilities, upgradeProjectVersion } from '@/api/projects'
import ProjectLaunchOptionsSection from '@/components/ProjectLaunchOptionsSection.vue'
import ProjectVersionsSection from '@/components/ProjectVersionsSection.vue'
import { upgradeInstallation, verifiedOfficial } from '@/api/chineseLocalization'
import UpgradeDiffPreview from '@/components/UpgradeDiffPreview.vue'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const caps = computed(() => getProjectCapabilities(props.project))
const manualTranslation = computed(() => ['kirikiri', 'wolf'].includes(caps.value.engine))

const app = useAppStore()
const toast = useToastStore()

const newGameDir = ref('')
const migrateSaves = ref(true)
const officialTarget = computed(() => verifiedOfficial(
  upgradeInstallation(props.project, newGameDir.value)?.chinese_localization,
))
const autoExtract = ref(true)
const autoTranslate = ref(true)
const autoMount = ref(true)
watch(officialTarget, (official) => {
  autoExtract.value = autoTranslate.value = autoMount.value = !official
}, { immediate: true })
const upgrading = ref(false)

async function handlePickNewVersionDir() {
  try {
    const picked = await browsePath('folder')
    if (picked.path) newGameDir.value = picked.path
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '选择目录失败')
  }
}

async function handleUpgradeVersion() {
  if (!newGameDir.value.trim()) {
    toast.info('请先选择新版游戏目录')
    return
  }
  upgrading.value = true
  try {
    const res = await upgradeProjectVersion(props.project.id, {
      new_game_dir: newGameDir.value.trim(),
      migrate_saves: migrateSaves.value,
      auto_extract: autoExtract.value,
      auto_translate: !manualTranslation.value && autoExtract.value && autoTranslate.value,
      auto_mount: caps.value.canMount && autoExtract.value && autoMount.value,
    })
    const warn = (res as { warning?: string }).warning
    if (warn) toast.info(warn)
    else toast.success('已启动跨版本升级任务（保留旧词库并迁移存档），可到「任务中心」查看进度')
    await app.refreshStatus()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动版本升级失败')
  } finally {
    upgrading.value = false
  }
}
</script>

<template>
  <div class="space-y-5">
    <div class="kt-surface kt-border rounded-xl border p-5">
      <ProjectVersionsSection :project="project" />
    </div>

    <section
      class="kt-surface kt-border space-y-3 rounded-xl border p-5"
    >
      <div>
        <h3 class="text-sm font-semibold">跨版本升级与词库继承</h3>
        <p v-if="caps.engine === 'wolf'" class="kt-text-sec mt-0.5 text-xs">升级后请在翻译流水线选择源语言，重新提取并核对待译条目。</p>
        <p v-else-if="manualTranslation" class="kt-text-sec mt-0.5 text-xs">升级后可在翻译流水线中选择编码，重新提取并分步翻译。</p>
        <p v-else class="kt-text-sec mt-0.5 text-xs">
          游戏出了新版本（如 v1.0 → v1.2）时，指定新版目录即可自动复用已翻词库、迁移旧存档，并只补译新增句子
        </p>
      </div>

      <div class="flex gap-2">
        <input
          v-model="newGameDir"
          type="text"
          placeholder="选择新版游戏所在目录..."
          class="kt-border min-w-0 flex-1 rounded-lg border bg-transparent px-3 py-1.5 font-mono text-xs outline-none focus:border-[var(--accent)]"
        />
        <button
          type="button"
          class="kt-border inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
          @click="handlePickNewVersionDir"
        >
          <FolderOpen class="h-3.5 w-3.5" />
          <span>浏览</span>
        </button>
      </div>

      <UpgradeDiffPreview
        :project-id="project.id"
        :new-game-dir="newGameDir"
      />

      <div class="kt-text-sec flex flex-wrap gap-4 text-xs">
        <label class="inline-flex items-center gap-1.5">
          <input v-model="migrateSaves" type="checkbox" class="accent-[var(--accent)]" />
          <span>自动迁移旧版存档</span>
        </label>
        <label class="inline-flex items-center gap-1.5">
          <input v-model="autoExtract" type="checkbox" class="accent-[var(--accent)]" />
          <span>自动提取新版原文</span>
        </label>
        <label v-if="!manualTranslation" class="inline-flex items-center gap-1.5">
          <input v-model="autoTranslate" :disabled="!autoExtract" type="checkbox" class="accent-[var(--accent)]" />
          <span>仅补翻新增文本</span>
        </label>
        <label v-if="caps.canMount" class="inline-flex items-center gap-1.5">
          <input v-model="autoMount" :disabled="!autoExtract" type="checkbox" class="accent-[var(--accent)]" />
          <span>完成后自动挂载</span>
        </label>
      </div>

      <div>
        <button
          type="button"
          :disabled="upgrading || !newGameDir.trim()"
          class="kt-play-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-xs font-medium disabled:opacity-50"
          @click="handleUpgradeVersion"
        >
          <Loader2 v-if="upgrading" class="h-3.5 w-3.5 animate-spin" />
          <ArrowUpCircle v-else class="h-3.5 w-3.5" />
          <span>{{ manualTranslation ? '升级版本' : '启动一键版本升级' }}</span>
        </button>
      </div>
    </section>

    <div class="kt-surface kt-border rounded-xl border p-5">
      <ProjectLaunchOptionsSection :project="project" />
    </div>
  </div>
</template>
