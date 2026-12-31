<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Loader2, Plus, Save, Sparkles, Trash2 } from 'lucide-vue-next'
import type { ProjectSummary } from '@/api/client'
import { wolfModelActionBlock } from '@/api/wolf'
import {
  buildProjectProfiles,
  extractProjectTerms,
  fetchGlossary,
  fetchTerms,
  saveGlossary,
  saveTerms,
  type GlossaryItem,
  type CharacterField,
} from '@/api/workbench'
import RulesPanel from '@/views/workbench/RulesPanel.vue'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary; compact?: boolean }>()
const aiBlock = computed(() => wolfModelActionBlock(props.project))
const toast = useToastStore()

const glossary = ref<GlossaryItem[]>([])
const termRows = ref<{ src: string; dst: string }[]>([])
const loading = ref(false)
const savingGlossary = ref(false)
const savingTerms = ref(false)
let revision: string | undefined
let generation = 0
let edited = false
const loadError = ref(false)
const newCards = new Set<string>()
const labels: Record<CharacterField, string> = {
  name: '原名', zh: '中文译名', style: '说话语气', note: '备注', relations: '称谓关系',
  aliases: '别名', manual_aliases: '手工合并变量',
}

function identify(item: GlossaryItem) {
  return { ...item, card_id: item.card_id || crypto.randomUUID() }
}

async function loadData() {
  const request = ++generation
  loading.value = true
  loadError.value = false
  edited = false
  newCards.clear()
  try {
    const [g, t] = await Promise.all([
      fetchGlossary(props.project.id),
      fetchTerms(props.project.id),
    ])
    if (request !== generation) return
    glossary.value = (g.glossary || []).map(identify)
    revision = g.revision
    termRows.value = Object.entries(t.terms || {}).map(([src, dst]) => ({ src, dst }))
  } catch (err) {
    if (request !== generation) return
    loadError.value = true
    toast.error(err instanceof Error ? err.message : '加载人设与术语失败')
  } finally {
    if (request === generation) loading.value = false
  }
}

function markManual(item: GlossaryItem, key: CharacterField) {
  edited = true
  if (key === 'name') item.manual_name = true
  item.manual_fields ??= []
  if (!item.manual_fields.includes(key)) item.manual_fields.push(key)
  if (item.field_conflicts) delete item.field_conflicts[key]
}

function changeAliases(item: GlossaryItem, event: Event) {
  item.manual_aliases = (event.target as HTMLInputElement).value.split(/[,，]/).map(value => value.trim()).filter(Boolean)
  markManual(item, 'manual_aliases')
}

function addGlossaryRow() {
  const item = identify({ var: '', name: '', zh: '', style: '', note: '', relations: '' })
  newCards.add(item.card_id)
  glossary.value.push(item)
  edited = true
}

function removeGlossaryRow(idx: number) {
  glossary.value.splice(idx, 1)
  edited = true
}

async function handleSaveGlossary() {
  const request = generation
  savingGlossary.value = true
  try {
    const clean = glossary.value.filter(item => !newCards.has(item.card_id || '') ||
      [item.name, item.zh, item.style, item.note, item.relations].some(value => value?.trim()))
    const result = await saveGlossary(props.project.id, clean, revision)
    if (request !== generation) return
    glossary.value = result.glossary || clean
    revision = result.revision
    edited = false
    newCards.clear()
    toast.success(`已保存 ${clean.length} 条角色人设`)
  } catch (err) {
    if (request === generation) toast.error(err instanceof Error ? err.message : '保存角色人设失败')
  } finally {
    savingGlossary.value = false
  }
}

function addTermRow() {
  termRows.value.push({ src: '', dst: '' })
}

function removeTermRow(idx: number) {
  termRows.value.splice(idx, 1)
}

async function handleSaveTerms() {
  savingTerms.value = true
  try {
    const obj: Record<string, string> = {}
    for (const row of termRows.value) {
      const k = row.src.trim()
      if (k) obj[k] = row.dst.trim()
    }
    await saveTerms(props.project.id, obj)
    toast.success(`已保存 ${Object.keys(obj).length} 条固定术语`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存术语失败')
  } finally {
    savingTerms.value = false
  }
}

async function handleAutoProfiles() {
  if (aiBlock.value) return
  try {
    await buildProjectProfiles(props.project.id)
    toast.success('已启动 AI 自动抽样生成角色人设任务（可在任务中心查看进度）')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动人设提取失败')
  }
}

async function handleAutoTerms() {
  if (aiBlock.value) return
  try {
    await extractProjectTerms(props.project.id)
    toast.success('已启动 AI 自动提取专有术语任务（可在任务中心查看进度）')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '启动术语提取失败')
  }
}

watch([() => props.project.id, () => props.project.last_extract_at], ([id], [previousId]) => {
  if (id !== previousId || !edited) void loadData()
})
onMounted(loadData)
</script>

<template>
  <div v-if="loading" class="flex items-center justify-center py-14 text-sm text-zinc-500">
    <Loader2 class="mr-2 h-4 w-4 animate-spin" />
    <span>加载中...</span>
  </div>

  <button v-else-if="loadError" class="text-sm text-[var(--accent)]" @click="loadData">重新加载人设与术语</button>
  <div v-else class="space-y-5">
  <!-- 左右双栏（在同屏抽屉 compact 模式下纵向堆叠，避免窄栏挤压竖排） -->
  <div class="grid grid-cols-1 gap-5" :class="compact ? '' : 'lg:grid-cols-2'">
    <!-- 左栏：角色人设卡 -->
    <fieldset :disabled="savingGlossary" class="kt-surface kt-border flex min-w-0 flex-col rounded-xl border">
      <div class="kt-border flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
        <h3 class="whitespace-nowrap text-sm font-semibold">角色人设卡 ({{ glossary.length }})</h3>
        <div class="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            class="kt-border inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs hover:bg-[var(--bg-hover)]"
            @click="handleAutoProfiles"
            :disabled="!!aiBlock" :title="aiBlock"
          >
            <Sparkles class="h-3.5 w-3.5 text-[var(--accent)]" />
            <span>AI 生成</span>
          </button>
          <button
            type="button"
            class="kt-border inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs hover:bg-[var(--bg-hover)]"
            @click="addGlossaryRow"
          >
            <Plus class="h-3.5 w-3.5" />
            <span>新增</span>
          </button>
          <button
            type="button"
            :disabled="savingGlossary"
            class="kt-accent-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium disabled:opacity-50"
            @click="handleSaveGlossary"
          >
            <Save class="h-3.5 w-3.5" />
            <span>保存</span>
          </button>
        </div>
      </div>

      <div class="max-h-[540px] divide-y divide-[var(--border-subtle)] overflow-y-auto p-3">
        <div v-if="glossary.length === 0" class="py-10 text-center text-xs text-zinc-400">
          暂无角色人设，可点击「AI 生成」或手动新增
        </div>
        <div v-for="(item, idx) in glossary" :key="item.card_id" class="space-y-2 py-2.5 first:pt-0">
          <div v-for="(candidate, field) in item.field_conflicts" :key="field"
            class="break-words text-xs text-[var(--amber)]">
            {{ labels[field] }}冲突，原值「{{ item[field]?.toString() || '空' }}」，提取值「{{ candidate?.toString() || '空' }}」
            <button type="button" class="underline" @click="markManual(item, field)">保留原值</button>
          </div>
          <div class="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] gap-2">
            <input
              v-model="item.name" @input="markManual(item, 'name')"
              placeholder="原名"
              class="kt-elevated kt-border rounded-lg border px-2.5 py-1 text-xs outline-none focus:border-[var(--accent)]"
            />
            <input
              v-model="item.zh" @input="markManual(item, 'zh')"
              placeholder="中文译名"
              class="kt-elevated kt-border rounded-lg border px-2.5 py-1 text-xs outline-none focus:border-[var(--accent)]"
            />
            <button
              type="button"
              class="rounded-lg p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
              @click="removeGlossaryRow(idx)"
            >
              <Trash2 class="h-3.5 w-3.5" />
            </button>
          </div>
          <input v-for="field in (['style', 'relations', 'note'] as const)" :key="field"
            v-model="item[field]" :placeholder="labels[field]" @input="markManual(item, field)"
            class="kt-elevated kt-border w-full rounded-lg border px-2.5 py-1 text-xs kt-text-sec outline-none focus:border-[var(--accent)]"
          />
          <label v-if="project.engine === 'renpy' && item.var" class="kt-text-muted block text-xs">
            合并其他角色变量（保存后重提）
            <input :value="item.manual_aliases?.join(', ')" placeholder="以逗号分隔" class="kt-elevated kt-border ml-2 rounded border px-2 py-1"
              @change="changeAliases(item, $event)" />
          </label>
          <details v-if="item.previous_edits?.length" class="kt-text-muted text-xs">
            <summary class="cursor-pointer">合并前的其他人设编辑</summary>
            <p v-for="(edit, i) in item.previous_edits" :key="i" class="select-text">{{ Object.values(edit).join(' · ') }}</p>
          </details>
        </div>
      </div>
    </fieldset>

    <!-- 右栏：固定术语表 -->
    <section class="kt-surface kt-border flex flex-col rounded-xl border">
      <div class="kt-border flex items-center justify-between gap-2 border-b px-4 py-3">
        <h3 class="text-sm font-semibold">固定术语表 ({{ termRows.length }})</h3>
        <div class="flex items-center gap-1.5">
          <button
            type="button"
            class="kt-border inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs hover:bg-[var(--bg-hover)]"
            @click="handleAutoTerms"
            :disabled="!!aiBlock" :title="aiBlock"
          >
            <Sparkles class="h-3.5 w-3.5 text-[var(--accent)]" />
            <span>AI 提取</span>
          </button>
          <button
            type="button"
            class="kt-border inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs hover:bg-[var(--bg-hover)]"
            @click="addTermRow"
          >
            <Plus class="h-3.5 w-3.5" />
            <span>新增</span>
          </button>
          <button
            type="button"
            :disabled="savingTerms"
            class="kt-accent-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium disabled:opacity-50"
            @click="handleSaveTerms"
          >
            <Save class="h-3.5 w-3.5" />
            <span>保存</span>
          </button>
        </div>
      </div>

      <div class="max-h-[540px] space-y-2 overflow-y-auto p-3">
        <div v-if="termRows.length === 0" class="py-10 text-center text-xs text-zinc-400">
          暂无固定术语，可点击「AI 提取」或手动新增
        </div>
        <div v-for="(row, idx) in termRows" :key="idx" class="grid grid-cols-[1fr_1fr_auto] gap-2">
          <input
            v-model="row.src"
            placeholder="原文术语"
            class="kt-elevated kt-border rounded-lg border px-2.5 py-1 text-xs outline-none focus:border-[var(--accent)]"
          />
          <input
            v-model="row.dst"
            placeholder="统一译名"
            class="kt-elevated kt-border rounded-lg border px-2.5 py-1 text-xs outline-none focus:border-[var(--accent)]"
          />
          <button
            type="button"
            class="rounded-lg p-1 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
            @click="removeTermRow(idx)"
          >
            <Trash2 class="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </section>
  </div>

  <!-- 下方：三层翻译规则 -->
  <RulesPanel :project="project" />
  </div>
</template>
