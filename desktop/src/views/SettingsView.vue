<script setup lang="ts">
import { onMounted, ref } from 'vue'
import {
  Cloud,
  Loader2,
  Moon,
  Save,
  Sun,
} from 'lucide-vue-next'
import { browsePath } from '@/api/projects'
import { registerGlobalOcrHotkey } from '@/api/overlay'
import {
  fetchLlmPresets,
  fetchSettings,
  fetchUpdateInfo,
  saveSettings,
  testCloudConnection,
  type AppSettings,
  type ProviderPreset,
} from '@/api/system'
import TabLlm from '@/views/settings/TabLlm.vue'
import UpdateCard from '@/views/settings/UpdateCard.vue'
import {
  TITLE_DISPLAY_OPTIONS,
  currentTitleDisplayMode,
  setTitleDisplayMode,
  type TitleDisplayMode,
} from '@/constants/titleDisplay'
import { useAppStore } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

type SettingsTab = 'llm' | 'ui' | 'general'

const app = useAppStore()
const toast = useToastStore()

const activeTab = ref<SettingsTab>(app.settingsInitialTab || 'llm')
const loading = ref(false)
const saving = ref(false)
const testingCloud = ref(false)

const form = ref<Partial<AppSettings>>({
  fallback_profile_id: '',
  font_family: 'Microsoft YaHei',
  hotkey_ocr: 'Alt+Q',
  title_display_mode: currentTitleDisplayMode.value,
  auto_translate_titles: true,
  minimize_to_tray: true,
  auto_mount_on_launch: true,
  auto_font: true,
  auto_backup_on_launch: false,
  save_backup_dir: '',
  webdav_url: '',
  webdav_user: '',
  webdav_pass: '',
  webdav_dir: 'NextTrans_Saves',
  update_channel: 'beta',
  update_proxy_prefix: '',
  auto_check_update: true,
  llm_profiles: [],
  active_profile_id: '',
})

const presets = ref<ProviderPreset[]>([])
const versionInfo = ref({ version: '', is_frozen: false })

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
    if (stRes.settings?.title_display_mode) {
      setTitleDisplayMode(stRes.settings.title_display_mode)
    }
    if (stRes.settings?.auto_translate_titles !== undefined) {
      app.autoTranslateTitles = Boolean(stRes.settings.auto_translate_titles)
    }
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

function handleSettingsUpdated(next: AppSettings) {
  form.value = { ...form.value, ...next }
}

function handlePickTitleMode(mode: TitleDisplayMode) {
  form.value.title_display_mode = mode
  setTitleDisplayMode(mode)
}

async function handleSave() {
  saving.value = true
  try {
    const res = await saveSettings({
      fallback_profile_id: form.value.fallback_profile_id,
      font_family: form.value.font_family,
      hotkey_ocr: form.value.hotkey_ocr,
      title_display_mode: form.value.title_display_mode,
      auto_translate_titles: form.value.auto_translate_titles,
      minimize_to_tray: form.value.minimize_to_tray,
      auto_mount_on_launch: form.value.auto_mount_on_launch,
      auto_font: form.value.auto_font,
      auto_backup_on_launch: form.value.auto_backup_on_launch,
      save_backup_dir: form.value.save_backup_dir,
      webdav_url: form.value.webdav_url,
      webdav_user: form.value.webdav_user,
      webdav_pass: form.value.webdav_pass,
      webdav_dir: form.value.webdav_dir,
      update_channel: form.value.update_channel,
      update_proxy_prefix: form.value.update_proxy_prefix,
      auto_check_update: form.value.auto_check_update,
    })
    form.value = { ...form.value, ...res.settings }
    if (res.settings?.title_display_mode) {
      setTitleDisplayMode(res.settings.title_display_mode)
    }
    if (res.settings?.auto_translate_titles !== undefined) {
      app.autoTranslateTitles = Boolean(res.settings.auto_translate_titles)
      if (app.autoTranslateTitles) app.autoResolveMissingTitles()
    }
    if (res.settings?.hotkey_ocr !== undefined) {
      try {
        await registerGlobalOcrHotkey(res.settings.hotkey_ocr || '')
      } catch (hkErr) {
        toast.info(hkErr instanceof Error ? hkErr.message : '全局热键注册失败')
      }
    }
    toast.success('全局设置已保存')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '保存设置失败')
  } finally {
    saving.value = false
  }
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
        <span>保存全局设置</span>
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

    <!-- Tab 1: 大模型配置（含多方案管理） -->
    <TabLlm
      v-else-if="activeTab === 'llm'"
      :form="form"
      :presets="presets"
      @settings-updated="handleSettingsUpdated"
    />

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

      <!-- 游戏名称显示偏好 -->
      <div class="space-y-3 border-t border-zinc-200 pt-4 dark:border-white/10">
        <div>
          <p class="text-sm font-medium">游戏名称显示方式</p>
          <p class="text-xs text-zinc-500">控制游戏库卡片与列表的主副标题展示（详情页始终完整显示中文名、原名与目录信息）</p>
        </div>
        <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <button
            v-for="opt in TITLE_DISPLAY_OPTIONS"
            :key="opt.key"
            type="button"
            class="rounded-lg border p-3 text-left transition-colors"
            :class="
              (form.title_display_mode || 'zh_primary') === opt.key
                ? 'border-indigo-500 bg-indigo-500/10 text-indigo-700 dark:text-indigo-300'
                : 'border-zinc-200 hover:bg-zinc-50 dark:border-white/10 dark:hover:bg-white/5'
            "
            @click="handlePickTitleMode(opt.key)"
          >
            <div class="text-xs font-semibold">{{ opt.label }}</div>
            <div class="mt-0.5 text-[11px] text-zinc-500 dark:text-zinc-400">{{ opt.desc }}</div>
          </button>
        </div>
        <label class="flex cursor-pointer items-center gap-2.5 pt-1 text-sm">
          <input v-model="form.auto_translate_titles" type="checkbox" class="h-4 w-4 accent-indigo-600" />
          <span>入库与启动时默认自动补全全部游戏的中文译名（优先 Steam/DLsite/Bangumi 公认译名，未收录时用 AI 译名）</span>
        </label>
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

      <UpdateCard :form="form" :version-info="versionInfo" />
    </div>
  </div>
</template>
