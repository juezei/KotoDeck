<script setup lang="ts">
import { onMounted, ref } from 'vue'
import {
  CheckCircle2,
  Cloud,
  Cpu,
  Download,
  Loader2,
  Moon,
  RefreshCw,
  Save,
  Sun,
} from 'lucide-vue-next'
import { browsePath } from '@/api/projects'
import {
  checkUpdate,
  detectLocalLlm,
  fetchLlmModels,
  fetchLlmPresets,
  fetchSettings,
  fetchUpdateInfo,
  saveSettings,
  testCloudConnection,
  testLlmConnection,
  type AppSettings,
  type LocalLlmService,
  type ProviderPreset,
} from '@/api/system'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

type SettingsTab = 'llm' | 'ui' | 'general'

const app = useAppStore()
const toast = useToastStore()

const activeTab = ref<SettingsTab>('llm')
const loading = ref(false)
const saving = ref(false)
const testingLlm = ref(false)
const fetchingModels = ref(false)
const detectingLocal = ref(false)
const testingCloud = ref(false)
const checkingUpdate = ref(false)

const form = ref<Partial<AppSettings>>({
  protocol: 'openai',
  api_base: 'https://api.openai.com/v1',
  api_key: '',
  model: 'gpt-4o-mini',
  temperature: 0.3,
  batch_size: 30,
  workers: 4,
  fallback_profile_id: '',
  font_family: 'Microsoft YaHei',
  hotkey_ocr: 'Alt+Q',
  minimize_to_tray: true,
  auto_mount_on_launch: true,
  auto_font: true,
  auto_backup_on_launch: false,
  save_backup_dir: '',
  webdav_url: '',
  webdav_user: '',
  webdav_pass: '',
  webdav_dir: 'NextTrans_Saves',
  llm_profiles: [],
})

const presets = ref<ProviderPreset[]>([])
const localServices = ref<LocalLlmService[]>([])
const availableModels = ref<string[]>([])
const versionInfo = ref({ version: '', is_frozen: false })
const updateResult = ref<{ has_update?: boolean; latest_version?: string; release_notes?: string } | null>(null)

const fontChoices = ['Microsoft YaHei', 'SimHei', 'Noto Sans SC', 'Source Han Sans SC', 'PingFang SC']

async function loadAll() {
  loading.value = true
  try {
    const [stRes, preRes, verRes] = await Promise.all([
      fetchSettings(),
      fetchLlmPresets().catch(() => ({ presets: [] })),
      fetchUpdateInfo().catch(() => ({ version: app.backendVersion, is_frozen: false })),
    ])
    form.value = { ...form.value, ...stRes.settings }
    const rawPre = preRes.presets
    presets.value = Array.isArray(rawPre)
      ? rawPre
      : Object.entries(rawPre || {}).map(([id, v]) => ({ id, ...v }))
    versionInfo.value = verRes
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '加载设置失败')
  } finally {
    loading.value = false
  }
}

function applyPreset(ev: Event) {
  const idx = Number((ev.target as HTMLSelectElement).value)
  const p = presets.value[idx]
  if (!p) return
  if (p.protocol) form.value.protocol = p.protocol
  if (p.api_base) form.value.api_base = p.api_base
  if (p.default_model) form.value.model = p.default_model
}

async function handleSave() {
  saving.value = true
  try {
    const res = await saveSettings(form.value)
    form.value = { ...form.value, ...res.settings }
    toast.success('设置已保存')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存设置失败')
  } finally {
    saving.value = false
  }
}

async function handleTestLlm() {
  testingLlm.value = true
  try {
    const res = await testLlmConnection({
      protocol: form.value.protocol,
      api_base: form.value.api_base,
      api_key: form.value.api_key,
      model: form.value.model,
    })
    if (res.ok === false || res.error) {
      toast.error(res.error || '连接测试失败')
    } else {
      toast.success(`大模型连通正常${res.latency_ms ? ` (${res.latency_ms}ms)` : ''}`)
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
      protocol: form.value.protocol,
      api_base: form.value.api_base,
      api_key: form.value.api_key,
    })
    availableModels.value = res.models || []
    toast.success(`已拉取 ${availableModels.value.length} 个可用模型`)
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
  form.value.protocol = svc.protocol || 'ollama'
  form.value.api_base = svc.api_base
  if (svc.models && svc.models.length > 0) {
    form.value.model = svc.models[0]
    availableModels.value = svc.models
  }
  toast.info(`已填入本地服务：${svc.name}`)
}

async function handlePickVaultDir() {
  try {
    const res = await browsePath('folder')
    if (res.path) form.value.save_backup_dir = res.path
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '选择目录失败')
  }
}

async function handleTestCloud() {
  testingCloud.value = true
  try {
    const res = await testCloudConnection({
      webdav_url: form.value.webdav_url,
      webdav_user: form.value.webdav_user,
      webdav_pass: form.value.webdav_pass,
      webdav_dir: form.value.webdav_dir,
    })
    if (res.ok === false || res.error) {
      toast.error(res.error || 'WebDAV 连接失败')
    } else {
      toast.success(res.message || 'WebDAV 连接测试通过')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : 'WebDAV 连接失败')
  } finally {
    testingCloud.value = false
  }
}

async function handleCheckUpdate() {
  checkingUpdate.value = true
  try {
    const res = await checkUpdate()
    updateResult.value = res
    if (res.error) {
      toast.error(res.error)
    } else if (res.has_update) {
      toast.success(`发现新版本：v${res.latest_version}`)
    } else {
      toast.info('当前已是最新版本')
    }
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '检查更新失败')
  } finally {
    checkingUpdate.value = false
  }
}

onMounted(loadAll)
</script>

<template>
  <div class="max-w-3xl space-y-5">
    <div class="flex items-center justify-between gap-4">
      <h1 class="text-lg font-semibold">设置</h1>
      <button
        type="button"
        :disabled="saving || loading"
        class="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
        @click="handleSave"
      >
        <Loader2 v-if="saving" class="h-4 w-4 animate-spin" />
        <Save v-else class="h-4 w-4" />
        <span>保存设置</span>
      </button>
    </div>

    <!-- 3 个横排 Tab -->
    <div class="flex items-center gap-1 border-b border-zinc-200 dark:border-white/10">
      <button
        v-for="t in [
          { key: 'llm', label: '大模型配置' },
          { key: 'ui', label: '界面与快捷键' },
          { key: 'general', label: '通用与更新' },
        ]"
        :key="t.key"
        type="button"
        class="-mb-px border-b-2 px-4 py-2 text-sm transition-colors"
        :class="
          activeTab === t.key
            ? 'border-indigo-500 font-medium text-indigo-600 dark:text-indigo-400'
            : 'border-transparent text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200'
        "
        @click="activeTab = t.key as SettingsTab"
      >
        {{ t.label }}
      </button>
    </div>

    <div v-if="loading" class="flex items-center justify-center py-12 text-sm text-zinc-500">
      <Loader2 class="mr-2 h-4 w-4 animate-spin" />
      <span>加载配置中...</span>
    </div>

    <!-- Tab 1: 大模型配置 -->
    <div v-else-if="activeTab === 'llm'" class="space-y-4">
      <div class="space-y-4 rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900">
        <div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <label class="space-y-1 text-xs">
            <span class="text-zinc-500">快速填入服务商预设</span>
            <select
              class="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
              @change="applyPreset"
            >
              <option value="">-- 选择预设 --</option>
              <option v-for="(p, idx) in presets" :key="idx" :value="idx">{{ p.name }}</option>
            </select>
          </label>

          <label class="space-y-1 text-xs">
            <span class="text-zinc-500">接口协议</span>
            <select
              v-model="form.protocol"
              class="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
            >
              <option value="openai">OpenAI 兼容</option>
              <option value="ollama">本地 Ollama / SakuraLLM</option>
              <option value="anthropic">Anthropic</option>
            </select>
          </label>
        </div>

        <label class="block space-y-1 text-xs">
          <span class="text-zinc-500">API Base URL</span>
          <input
            v-model="form.api_base"
            type="text"
            class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-2 font-mono text-sm outline-none focus:border-indigo-500 dark:border-white/10"
          />
        </label>

        <label class="block space-y-1 text-xs">
          <span class="text-zinc-500">API Key（已脱敏，留空或保持星号不覆盖）</span>
          <input
            v-model="form.api_key"
            type="password"
            autocomplete="off"
            class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-2 font-mono text-sm outline-none focus:border-indigo-500 dark:border-white/10"
          />
        </label>

        <div class="space-y-1 text-xs">
          <span class="text-zinc-500">模型名称</span>
          <div class="flex gap-2">
            <input
              v-model="form.model"
              type="text"
              list="kotodeck-models"
              class="min-w-0 flex-1 rounded-lg border border-zinc-200 bg-transparent px-3 py-2 font-mono text-sm outline-none focus:border-indigo-500 dark:border-white/10"
            />
            <datalist id="kotodeck-models">
              <option v-for="m in availableModels" :key="m" :value="m" />
            </datalist>
            <button
              type="button"
              :disabled="fetchingModels"
              class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-2 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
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
              v-model.number="form.workers"
              type="number"
              min="1"
              max="16"
              class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 font-mono text-sm outline-none focus:border-indigo-500 dark:border-white/10"
            />
          </label>
          <label class="space-y-1 text-xs">
            <span class="text-zinc-500">每批句数 (batch_size)</span>
            <input
              v-model.number="form.batch_size"
              type="number"
              min="5"
              max="100"
              class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 font-mono text-sm outline-none focus:border-indigo-500 dark:border-white/10"
            />
          </label>
          <label class="space-y-1 text-xs">
            <span class="text-zinc-500">防风控备用方案</span>
            <select
              v-model="form.fallback_profile_id"
              class="w-full rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
            >
              <option value="">不启用</option>
              <option v-for="p in form.llm_profiles || []" :key="p.id" :value="p.id">
                {{ p.name }} ({{ p.model }})
              </option>
            </select>
          </label>
        </div>
      </div>

      <!-- 本地 Ollama / SakuraLLM 一键探测 -->
      <div class="rounded-xl border border-zinc-200 bg-white p-4 dark:border-white/10 dark:bg-zinc-900">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 text-sm font-medium">
            <Cpu class="h-4 w-4 text-indigo-500" />
            <span>本地离线模型服务探测（Ollama / llama.cpp / SakuraLLM）</span>
          </div>
          <button
            type="button"
            :disabled="detectingLocal"
            class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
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
            class="rounded-lg border border-indigo-500/30 bg-indigo-500/10 px-3 py-1.5 text-xs text-indigo-600 hover:bg-indigo-500/20 dark:text-indigo-300"
            @click="useLocalService(svc)"
          >
            {{ svc.name }} · {{ svc.api_base }}
          </button>
        </div>
      </div>
    </div>

    <!-- Tab 2: 界面与快捷键 -->
    <div v-else-if="activeTab === 'ui'" class="space-y-4 rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900">
      <div class="flex items-center justify-between">
        <div>
          <p class="text-sm font-medium">外观主题</p>
          <p class="text-xs text-zinc-500">切换清爽浅色或护眼深色界面</p>
        </div>
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
          @click="app.toggleTheme()"
        >
          <Sun v-if="app.isDark" class="h-3.5 w-3.5" />
          <Moon v-else class="h-3.5 w-3.5" />
          <span>当前：{{ app.isDark ? '深色' : '浅色' }}</span>
        </button>
      </div>

      <div class="grid grid-cols-1 gap-4 border-t border-zinc-200 pt-4 sm:grid-cols-2 dark:border-white/10">
        <label class="space-y-1 text-xs">
          <span class="text-zinc-500">游戏汉化推荐字体</span>
          <select
            v-model="form.font_family"
            class="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-sm outline-none focus:border-indigo-500 dark:border-white/10 dark:bg-zinc-950"
          >
            <option v-for="f in fontChoices" :key="f" :value="f">{{ f }}</option>
          </select>
        </label>

        <label class="space-y-1 text-xs">
          <span class="text-zinc-500">全局截屏 OCR 快捷键</span>
          <input
            v-model="form.hotkey_ocr"
            type="text"
            placeholder="例如 Alt+Q"
            class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-2 font-mono text-sm outline-none focus:border-indigo-500 dark:border-white/10"
          />
        </label>
      </div>

      <div
        class="rounded-lg border border-zinc-200 bg-zinc-50 p-3 text-sm dark:border-white/10 dark:bg-zinc-950"
        :style="{ fontFamily: form.font_family || 'sans-serif' }"
      >
        字体实时预览：愿你在每一个夏夜的星光下，读懂每一句心动的对白。123456
      </div>

      <div class="space-y-2.5 border-t border-zinc-200 pt-4 text-sm dark:border-white/10">
        <label class="flex cursor-pointer items-center gap-2.5">
          <input v-model="form.auto_mount_on_launch" type="checkbox" class="h-4 w-4 accent-indigo-600" />
          <span>启动游戏时自动挂载最新词库</span>
        </label>
        <label class="flex cursor-pointer items-center gap-2.5">
          <input v-model="form.auto_font" type="checkbox" class="h-4 w-4 accent-indigo-600" />
          <span>Ren'Py 挂载时自动注入中文字体防方块乱码</span>
        </label>
        <label class="flex cursor-pointer items-center gap-2.5">
          <input v-model="form.minimize_to_tray" type="checkbox" class="h-4 w-4 accent-indigo-600" />
          <span>关闭主窗口时最小化至系统托盘</span>
        </label>
      </div>
    </div>

    <!-- Tab 3: 通用与更新 -->
    <div v-else class="space-y-4">
      <div class="space-y-4 rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900">
        <h3 class="text-sm font-semibold">存档备份库与 WebDAV 云同步</h3>

        <div class="space-y-1 text-xs">
          <span class="text-zinc-500">本地存档备份库目录（留空使用默认路径）</span>
          <div class="flex gap-2">
            <input
              v-model="form.save_backup_dir"
              type="text"
              class="min-w-0 flex-1 rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 font-mono text-sm outline-none focus:border-indigo-500 dark:border-white/10"
            />
            <button
              type="button"
              class="rounded-lg border border-zinc-200 px-3 py-1.5 text-xs hover:bg-zinc-100 dark:border-white/10 dark:hover:bg-white/5"
              @click="handlePickVaultDir"
            >
              浏览
            </button>
          </div>
        </div>

        <label class="flex cursor-pointer items-center gap-2 text-sm">
          <input v-model="form.auto_backup_on_launch" type="checkbox" class="h-4 w-4 accent-indigo-600" />
          <span>启动与退出游戏时自动备份存档快照</span>
        </label>

        <div class="grid grid-cols-1 gap-3 border-t border-zinc-200 pt-4 sm:grid-cols-2 dark:border-white/10">
          <label class="space-y-1 text-xs sm:col-span-2">
            <span class="text-zinc-500">WebDAV 地址</span>
            <input
              v-model="form.webdav_url"
              type="text"
              placeholder="例如 https://dav.jianguoyun.com/dav/"
              class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 font-mono text-sm outline-none focus:border-indigo-500 dark:border-white/10"
            />
          </label>
          <label class="space-y-1 text-xs">
            <span class="text-zinc-500">账号</span>
            <input
              v-model="form.webdav_user"
              type="text"
              class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 text-sm outline-none focus:border-indigo-500 dark:border-white/10"
            />
          </label>
          <label class="space-y-1 text-xs">
            <span class="text-zinc-500">应用密码</span>
            <input
              v-model="form.webdav_pass"
              type="password"
              autocomplete="off"
              class="w-full rounded-lg border border-zinc-200 bg-transparent px-3 py-1.5 font-mono text-sm outline-none focus:border-indigo-500 dark:border-white/10"
            />
          </label>
        </div>

        <button
          type="button"
          :disabled="testingCloud"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3 py-1.5 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleTestCloud"
        >
          <Loader2 v-if="testingCloud" class="h-3.5 w-3.5 animate-spin" />
          <Cloud v-else class="h-3.5 w-3.5 text-indigo-500" />
          <span>测试 WebDAV 连接</span>
        </button>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-200 bg-white p-5 dark:border-white/10 dark:bg-zinc-900">
        <div>
          <p class="text-sm font-semibold">
            KotoDeck <span class="font-mono text-indigo-500">v{{ versionInfo.version || app.backendVersion }}</span>
          </p>
          <p v-if="updateResult?.has_update" class="mt-1 text-xs text-emerald-600 dark:text-emerald-400">
            发现新版本 v{{ updateResult.latest_version }}
          </p>
          <p v-else class="mt-1 text-xs text-zinc-500">
            当前后端运行模式：{{ versionInfo.is_frozen ? '打包独立版' : '源码开发版' }}
          </p>
        </div>
        <button
          type="button"
          :disabled="checkingUpdate"
          class="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-3.5 py-1.5 text-xs hover:bg-zinc-100 disabled:opacity-50 dark:border-white/10 dark:hover:bg-white/5"
          @click="handleCheckUpdate"
        >
          <Loader2 v-if="checkingUpdate" class="h-3.5 w-3.5 animate-spin" />
          <Download v-else class="h-3.5 w-3.5" />
          <span>检查更新</span>
        </button>
      </div>
    </div>
  </div>
</template>
