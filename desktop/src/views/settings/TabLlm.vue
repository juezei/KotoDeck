<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Check, CheckCircle2, Cpu, Loader2, RefreshCw, Save } from 'lucide-vue-next'
import LlmProfileBar from '@/views/settings/LlmProfileBar.vue'
import ModelComboBox from '@/views/settings/ModelComboBox.vue'
import {
  activateLlmProfile,
  deleteLlmProfile,
  detectLocalLlm,
  fetchLlmModels,
  saveLlmProfile,
  testLlmConnection,
  type AppSettings,
  type LlmProfile,
  type LocalLlmService,
  type ProviderPreset,
} from '@/api/system'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{
  form: Partial<AppSettings>
  presets: ProviderPreset[]
}>()

const emit = defineEmits<{
  'settings-updated': [settings: AppSettings]
}>()

const toast = useToastStore()

const editingId = ref<string>('')
const draft = ref<LlmProfile>({
  id: '',
  name: '默认大模型接口',
  protocol: 'openai',
  api_base: 'https://api.openai.com/v1',
  api_key: '',
  model: 'gpt-4o-mini',
  temperature: 0.3,
  batch_size: 30,
  workers: 4,
  timeout: 90,
  custom_prompt: '',
})

const profileBusy = ref(false)
const testingLlm = ref(false)
const fetchingModels = ref(false)
const detectingLocal = ref(false)
const availableModels = ref<string[]>([])
const localServices = ref<LocalLlmService[]>([])
const modelComboRef = ref<InstanceType<typeof ModelComboBox> | null>(null)

const profiles = computed<LlmProfile[]>(() => props.form.llm_profiles || [])
const activeId = computed(() => props.form.active_profile_id || profiles.value[0]?.id || '')
const isNewDraft = computed(() => !draft.value.id || !profiles.value.some((p) => p.id === draft.value.id))

function loadProfileToDraft(prof?: LlmProfile) {
  if (!prof) return
  editingId.value = prof.id
  draft.value = {
    id: prof.id,
    name: prof.name || '未命名方案',
    protocol: prof.protocol || 'openai',
    api_base: prof.api_base || 'https://api.openai.com/v1',
    api_key: prof.api_key || '',
    model: prof.model || 'gpt-4o-mini',
    temperature: prof.temperature ?? 0.3,
    batch_size: prof.batch_size ?? 30,
    workers: prof.workers ?? 4,
    timeout: prof.timeout ?? 90,
    custom_prompt: prof.custom_prompt || '',
  }
}

watch(
  () => [props.form.active_profile_id, profiles.value.length] as const,
  () => {
    const target =
      profiles.value.find((p) => p.id === editingId.value) ||
      profiles.value.find((p) => p.id === activeId.value) ||
      profiles.value[0]
    if (target) loadProfileToDraft(target)
  },
  { immediate: true }
)

function handleCreateNew() {
  editingId.value = ''
  draft.value = {
    id: '',
    name: `新方案 ${profiles.value.length + 1}`,
    protocol: 'openai',
    api_base: 'https://api.openai.com/v1',
    api_key: '',
    model: 'gpt-4o-mini',
    temperature: 0.3,
    batch_size: 30,
    workers: 4,
    timeout: 90,
    custom_prompt: '',
  }
}

function applyPreset(ev: Event) {
  const rawVal = (ev.target as HTMLSelectElement).value
  if (rawVal === '') return
  const p = props.presets[Number(rawVal)]
  if (!p) return
  const label = p.label || p.name || p.id || ''
  const model = p.model || p.default_model || ''
  if (label && isNewDraft.value) draft.value.name = label
  if (p.protocol) draft.value.protocol = p.protocol
  if (p.api_base) draft.value.api_base = p.api_base
  if (model) draft.value.model = model
}

async function handleSaveProfile(activate = false) {
  if (!draft.value.name.trim()) {
    toast.info('请填写方案名称')
    return
  }
  profileBusy.value = true
  try {
    const res = await saveLlmProfile(draft.value, activate)
    emit('settings-updated', res.settings)
    if (res.profile?.id) {
      editingId.value = res.profile.id
      loadProfileToDraft(res.profile)
    }
    toast.success(activate ? `已保存并启用「${draft.value.name}」` : `已保存方案「${draft.value.name}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存方案失败')
  } finally {
    profileBusy.value = false
  }
}

async function handleActivate(prof: LlmProfile) {
  profileBusy.value = true
  try {
    const res = await activateLlmProfile(prof.id)
    emit('settings-updated', res.settings)
    loadProfileToDraft(prof)
    toast.success(`已切换主力模型为「${prof.name}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '切换方案失败')
  } finally {
    profileBusy.value = false
  }
}

async function handleDelete(prof: LlmProfile) {
  if (profiles.value.length <= 1) {
    toast.info('至少需要保留一个大模型配置方案')
    return
  }
  const ok = await toast.confirm({
    title: '删除大模型方案',
    message: `确定删除方案「${prof.name}」吗？`,
    confirmText: '确认删除',
    danger: true,
  })
  if (!ok) return
  profileBusy.value = true
  try {
    const res = await deleteLlmProfile(prof.id)
    emit('settings-updated', res.settings)
    const next = res.settings.llm_profiles.find((x) => x.id === res.settings.active_profile_id) || res.settings.llm_profiles[0]
    if (next) loadProfileToDraft(next)
    toast.success(`已删除方案「${prof.name}」`)
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '删除方案失败')
  } finally {
    profileBusy.value = false
  }
}

async function handleTestLlm() {
  testingLlm.value = true
  try {
    const res = await testLlmConnection({
      protocol: draft.value.protocol,
      api_base: draft.value.api_base,
      api_key: draft.value.api_key,
      model: draft.value.model,
      timeout: draft.value.timeout,
    })
    if (res.ok === false || res.error) {
      toast.error(res.error || '连接测试失败')
    } else {
      const ms = res.latency_ms ?? res.ms
      toast.success(`大模型连通正常${ms ? ` (${ms}ms)` : ''}`)
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '测试连接失败')
  } finally {
    testingLlm.value = false
  }
}

async function handleFetchModels() {
  fetchingModels.value = true
  try {
    const res = await fetchLlmModels({
      protocol: draft.value.protocol,
      api_base: draft.value.api_base,
      api_key: draft.value.api_key,
    })
    availableModels.value = res.models || []
    toast.success(`已拉取 ${availableModels.value.length} 个可用模型`)
    if (availableModels.value.length > 0) {
      await nextTick()
      modelComboRef.value?.openDropdown(true)
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '拉取模型列表失败')
  } finally {
    fetchingModels.value = false
  }
}

async function handleDetectLocal() {
  detectingLocal.value = true
  try {
    const res = await detectLocalLlm()
    localServices.value = res.services || []
    if (localServices.value.length === 0) {
      toast.info('未检测到正在运行的本地 Ollama / SakuraLLM 服务')
    } else {
      toast.success(`检测到 ${localServices.value.length} 个本地模型服务`)
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '本地探测失败')
  } finally {
    detectingLocal.value = false
  }
}

function useLocalService(svc: LocalLlmService) {
  draft.value.protocol = svc.protocol || 'ollama'
  draft.value.api_base = svc.api_base
  if (svc.models && svc.models.length > 0) {
    draft.value.model = svc.models[0]
    availableModels.value = svc.models
  }
  toast.info(`已填入本地服务：${svc.name}`)
}
</script>

<template>
  <div class="space-y-4">
    <!-- 默认翻译引擎模式（支持免 Key 免费 Google 机翻） -->
    <div class="kt-surface kt-border flex flex-wrap items-center justify-between gap-3 rounded-xl border p-4">
      <div>
        <h3 class="text-sm font-semibold">默认翻译引擎</h3>
        <p class="text-xs text-zinc-500">无 API Key 时可切换为免费 Google 机翻直出，无需配置密钥或本地模型</p>
      </div>
      <select
        v-model="form.engine"
        class="kt-elevated kt-border rounded-lg border px-3 py-1.5 text-xs outline-none focus:border-[var(--accent)]"
      >
        <option value="llm">大模型 AI 翻译（需 Key 或本地 Ollama）</option>
        <option value="google">免费 Google 机翻（免 Key）</option>
      </select>
    </div>

    <LlmProfileBar
      :profiles="profiles"
      :editing-id="editingId"
      :active-id="activeId"
      :profile-busy="profileBusy"
      @create-new="handleCreateNew"
      @select="loadProfileToDraft"
      @activate="handleActivate"
      @delete="handleDelete"
    />

    <!-- 当前编辑方案表单 -->
    <div class="kt-surface kt-border space-y-4 rounded-xl border p-5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="text-xs font-semibold text-zinc-500">
          {{ isNewDraft ? '正在创建新方案' : `正在编辑：${draft.name}` }}
        </span>
        <div class="flex items-center gap-2">
          <button
            type="button"
            :disabled="profileBusy"
            class="kt-border inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
            @click="handleSaveProfile(false)"
          >
            <Save class="h-3.5 w-3.5" />
            <span>仅保存方案</span>
          </button>
          <button
            type="button"
            :disabled="profileBusy"
            class="kt-accent-btn inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium disabled:opacity-50"
            @click="handleSaveProfile(true)"
          >
            <Loader2 v-if="profileBusy" class="h-3.5 w-3.5 animate-spin" />
            <Check v-else class="h-3.5 w-3.5" />
            <span>保存并设为主力</span>
          </button>
        </div>
      </div>

      <div class="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <label class="space-y-1 text-xs">
          <span class="text-zinc-500">方案名称</span>
          <input
            v-model="draft.name"
            type="text"
            placeholder="如 DeepSeek 主力"
            class="kt-elevated kt-border w-full rounded-lg border px-3 py-2 text-sm outline-none focus:border-[var(--accent)]"
          />
        </label>

        <label class="space-y-1 text-xs">
          <span class="text-zinc-500">快速填入服务商预设</span>
          <select
            class="kt-elevated kt-border w-full rounded-lg border px-3 py-2 text-sm outline-none focus:border-[var(--accent)]"
            @change="applyPreset"
          >
            <option value="">-- 选择预设 --</option>
            <option v-for="(p, idx) in presets" :key="p.id || idx" :value="idx">{{ p.label || p.name || p.id }}</option>
          </select>
        </label>

        <label class="space-y-1 text-xs">
          <span class="text-zinc-500">接口协议</span>
          <select
            v-model="draft.protocol"
            class="kt-elevated kt-border w-full rounded-lg border px-3 py-2 text-sm outline-none focus:border-[var(--accent)]"
          >
            <option value="openai">OpenAI 兼容</option>
            <option value="anthropic">Anthropic (Claude 原生)</option>
            <option value="gemini">Gemini (原生)</option>
            <option value="ollama">本地 Ollama / SakuraLLM</option>
          </select>
        </label>
      </div>

      <label class="block space-y-1 text-xs">
        <span class="text-zinc-500">API Base URL</span>
        <input
          v-model="draft.api_base"
          type="text"
          class="kt-elevated kt-border w-full rounded-lg border px-3 py-2 font-mono text-sm outline-none focus:border-[var(--accent)]"
        />
      </label>

      <label class="block space-y-1 text-xs">
        <span class="text-zinc-500">API Key（已脱敏，保持星号不覆盖原密钥）</span>
        <input
          v-model="draft.api_key"
          type="password"
          autocomplete="off"
          class="kt-elevated kt-border w-full rounded-lg border px-3 py-2 font-mono text-sm outline-none focus:border-[var(--accent)]"
        />
      </label>

      <div class="space-y-1 text-xs">
        <span class="text-zinc-500">模型名称</span>
        <div class="flex gap-2">
          <ModelComboBox
            ref="modelComboRef"
            v-model="draft.model"
            :models="availableModels"
          />
          <button
            type="button"
            :disabled="fetchingModels"
            class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
            @click="handleFetchModels"
          >
            <RefreshCw class="h-3.5 w-3.5" :class="{ 'animate-spin': fetchingModels }" />
            <span>拉取模型</span>
          </button>
          <button
            type="button"
            :disabled="testingLlm"
            class="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/30 px-3 py-2 text-xs font-medium text-emerald-600 hover:bg-emerald-500/10 disabled:opacity-50 dark:text-emerald-400"
            @click="handleTestLlm"
          >
            <Loader2 v-if="testingLlm" class="h-3.5 w-3.5 animate-spin" />
            <CheckCircle2 v-else class="h-3.5 w-3.5" />
            <span>测试连接</span>
          </button>
        </div>
      </div>

      <div class="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <label class="space-y-1 text-xs">
          <span class="text-zinc-500">并发线程 (workers)</span>
          <input
            v-model.number="draft.workers"
            type="number"
            min="1"
            max="16"
            class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 font-mono text-sm outline-none focus:border-[var(--accent)]"
          />
        </label>
        <label class="space-y-1 text-xs">
          <span class="text-zinc-500">每批句数 (batch_size)</span>
          <input
            v-model.number="draft.batch_size"
            type="number"
            min="5"
            max="100"
            class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 font-mono text-sm outline-none focus:border-[var(--accent)]"
          />
        </label>
        <label class="space-y-1 text-xs">
          <span class="text-zinc-500">防风控备用通道</span>
          <select
            v-model="form.fallback_profile_id"
            class="kt-elevated kt-border w-full rounded-lg border px-3 py-1.5 text-sm outline-none focus:border-[var(--accent)]"
          >
            <option value="">不启用</option>
            <option v-for="p in profiles" :key="p.id" :value="p.id">
              {{ p.name }} ({{ p.model }})
            </option>
          </select>
        </label>
      </div>
    </div>

    <!-- 本地 Ollama / SakuraLLM 一键探测 -->
    <div class="kt-surface kt-border rounded-xl border p-4">
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-2 text-sm font-medium">
          <Cpu class="h-4 w-4 text-[var(--accent)]" />
          <span>本地离线模型服务探测（Ollama / llama.cpp / SakuraLLM）</span>
        </div>
        <button
          type="button"
          :disabled="detectingLocal"
          class="kt-border inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs hover:bg-[var(--bg-hover)] disabled:opacity-50"
          @click="handleDetectLocal"
        >
          <Loader2 v-if="detectingLocal" class="h-3.5 w-3.5 animate-spin" />
          <span>一键探测</span>
        </button>
      </div>
      <div v-if="localServices.length > 0" class="mt-3 flex flex-wrap gap-2">
        <button
          v-for="(svc, i) in localServices"
          :key="i"
          type="button"
          class="rounded-lg border border-[var(--accent)]/30 bg-[var(--accent)]/10 px-3 py-1.5 text-xs text-[var(--accent)] hover:bg-[var(--accent)]/20"
          @click="useLocalService(svc)"
        >
          {{ svc.name }} · {{ svc.api_base }}
        </button>
      </div>
    </div>
  </div>
</template>
