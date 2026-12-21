<script setup lang="ts">
import { onMounted, ref } from 'vue'
import {
  Check,
  Cloud,
  Loader2,
  Save,
} from 'lucide-vue-next'
import { browsePath } from '@/api/projects'
import { registerGlobalOcrHotkey, syncMinimizeToTray } from '@/api/overlay'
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
import { useAppStore, type ThemePresetKey } from '@/stores/app'
import { useToastStore } from '@/stores/toast'

type SettingsTab = 'llm' | 'ui' | 'general'

const app = useAppStore()
const toast = useToastStore()

const activeTab = ref<SettingsTab>(app.settingsInitialTab || 'llm')
const loading = ref(false)
const saving = ref(false)
const testingCloud = ref(false)
const defaultVaultDir = ref('')

const form = ref<Partial<AppSettings>>({
  fallback_profile_id: '',
  font_family: 'Microsoft YaHei',
  hotkey_ocr: 'Alt+Q',
  title_display_mode: currentTitleDisplayMode.value,
  auto_translate_titles: false,
  minimize_to_tray: true,
  auto_mount_on_launch: true,
  auto_font: true,
  auto_backup_on_launch: false,
  save_backup_dir: '',
  webdav_url: '',
  webdav_user: '',
  webdav_pass: '',
  webdav_dir: 'NextTrans_Saves',
  update_channel: 'stable',
  auto_check_update: true,
  llm_profiles: [],
  active_profile_id: '',
})

const presets = ref<ProviderPreset[]>([])
const versionInfo = ref({ version: '', is_frozen: false })

const fontChoices = ['Microsoft YaHei', 'SimHei', 'Noto Sans SC', 'Source Han Sans SC', 'PingFang SC']

const themePresets: { key: ThemePresetKey; label: string; desc: string; swatch: string }[] = [
  { key: 'obsidian', label: '深曜石 Obsidian', desc: '默认高对比深色工作台，低眩光', swatch: '#090b0f' },
  { key: 'warm-ink', label: '暖墨炭 Warm Ink', desc: '低蓝光暖墨底，适合长文词典校对', swatch: '#191916' },
  { key: 'paper', label: '暖纸白 Paper', desc: '日系作品编目图录感浅色模式', swatch: '#f7f5f0' },
]

async function loadAll() {
  loading.value = true
  try {
    const [stRes, preRes, verRes] = await Promise.all([
      fetchSettings(),
      fetchLlmPresets().catch(() => ({ presets: [] })),
      fetchUpdateInfo().catch(() => ({ version: app.backendVersion, is_frozen: false })),
    ])
    defaultVaultDir.value = String(stRes.settings?.default_save_backup_dir || '')
    form.value = {
      ...form.value,
      ...stRes.settings,
      save_backup_dir: stRes.settings?.save_backup_dir || defaultVaultDir.value,
    }
    if (stRes.settings?.title_display_mode) {
      setTitleDisplayMode(stRes.settings.title_display_mode)
    }
    if (stRes.settings?.auto_translate_titles !== undefined) {
      app.autoTranslateTitles = Boolean(stRes.settings.auto_translate_titles)
    }
    if (stRes.settings?.minimize_to_tray !== undefined) {
      syncMinimizeToTray(Boolean(stRes.settings.minimize_to_tray)).catch(() => {})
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
    const rawVault = (form.value.save_backup_dir || '').trim()
    const customVault = !rawVault || rawVault === defaultVaultDir.value ? '' : rawVault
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
      save_backup_dir: customVault,
      webdav_url: form.value.webdav_url,
      webdav_user: form.value.webdav_user,
      webdav_pass: form.value.webdav_pass,
      webdav_dir: form.value.webdav_dir,
      update_channel: form.value.update_channel,
      auto_check_update: form.value.auto_check_update,
    })
    if (res.settings?.default_save_backup_dir) {
      defaultVaultDir.value = String(res.settings.default_save_backup_dir)
    }
    form.value = {
      ...form.value,
      ...res.settings,
      save_backup_dir: res.settings?.save_backup_dir || defaultVaultDir.value,
    }
    if (res.settings?.title_display_mode) {
      setTitleDisplayMode(res.settings.title_display_mode)
    }
    if (res.settings?.minimize_to_tray !== undefined) {
      syncMinimizeToTray(Boolean(res.settings.minimize_to_tray)).catch(() => {})
    }
    if (res.settings?.auto_translate_titles !== undefined) {
      const nextAutoMt = Boolean(res.settings.auto_translate_titles)
      const enabledNow = nextAutoMt && !app.autoTranslateTitles
      app.autoTranslateTitles = nextAutoMt
      if (enabledNow) app.autoResolveMissingTitles({ forceRetryTitles: true })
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
  <div class="mx-auto max-w-3xl space-y-5">
    <div class="flex items-center justify-between gap-4">
      <h1 class="text-lg font-semibold">设置</h1>
      <button
        type="button"
        :disabled="saving || loading"
        class="kt-accent-btn inline-flex items-center gap-1.5 rounded-lg px-4 py-1.5 text-sm font-semibold disabled:opacity-50"
        @click="handleSave"
      >
        <Loader2 v-if="saving" class="h-4 w-4 animate-spin" />
        <Save v-else class="h-4 w-4" />
        <span>保存全局设置</span>
      </button>
    </div>

    <!-- 3 个横排 Tab -->
    <div class="kt-border flex items-center gap-1 border-b">
      <button
        v-for="t in [
          { key: 'ui', label: '外观与快捷键' },
          { key: 'llm', label: '大模型配置' },
          { key: 'general', label: '通用与更新' },
        ]"
        :key="t.key"
        type="button"
        class="-mb-px border-b-2 px-4 py-2 text-sm transition-colors"
        :class="
          activeTab === t.key
            ? 'border-[var(--accent)] font-medium text-[var(--text-primary)]'
            : 'kt-text-sec border-transparent hover:text-[var(--text-primary)]'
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
    <div v-else-if="activeTab === 'ui'" class="kt-surface kt-border space-y-4 rounded-xl border p-5">
      <div class="space-y-2.5">
        <div>
          <p class="text-sm font-medium">内置三套外观主题预设</p>
          <p class="kt-text-muted text-xs">即时切换深曜石、暖墨炭护眼或暖纸白浅色主题（顶栏调色盘亦可快切）</p>
        </div>
        <div class="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
          <button
            v-for="tp in themePresets"
            :key="tp.key"
            type="button"
            class="rounded-lg border p-3 text-left transition-colors"
            :class="
              app.themePreset === tp.key
                ? 'border-[var(--accent)] bg-[var(--accent)]/12'
                : 'kt-elevated kt-border hover:kt-border-strong'
            "
            @click="app.setThemePreset(tp.key)"
          >
            <div class="flex items-center justify-between gap-2">
              <span class="inline-flex items-center gap-2 text-xs font-semibold">
                <span
                  class="inline-block h-3.5 w-3.5 rounded-full border border-white/25"
                  :style="{ backgroundColor: tp.swatch }"
                />
                <span>{{ tp.label }}</span>
              </span>
              <Check
                v-if="app.themePreset === tp.key"
                class="h-3.5 w-3.5 shrink-0 text-[var(--accent)]"
                :stroke-width="2.2"
              />
            </div>
            <div class="kt-text-muted mt-1 text-[11px]">{{ tp.desc }}</div>
          </button>
        </div>
      </div>

      <!-- 游戏名称显示偏好 -->
      <div class="kt-border space-y-3 border-t pt-4">
        <div>
          <p class="text-sm font-medium">游戏名称显示方式</p>
          <p class="kt-text-muted text-xs">控制游戏库卡片与列表的主副标题展示（详情页始终完整显示中文名、原名与目录信息）</p>
        </div>
        <div class="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <button
            v-for="opt in TITLE_DISPLAY_OPTIONS"
            :key="opt.key"
            type="button"
            class="rounded-lg border p-3 text-left transition-colors"
            :class="
              (form.title_display_mode || 'zh_primary') === opt.key
                ? 'border-[var(--accent)] bg-[var(--accent)]/12'
                : 'kt-elevated kt-border hover:kt-border-strong'
            "
            @click="handlePickTitleMode(opt.key)"
          >
            <div class="text-xs font-semibold">{{ opt.label }}</div>
            <div class="kt-text-muted mt-0.5 text-[11px]">{{ opt.desc }}</div>
          </button>
        </div>
        <label class="flex cursor-pointer items-center gap-2.5 pt-1 text-sm">
          <input v-model="form.auto_translate_titles" type="checkbox" class="h-4 w-4 accent-[var(--accent)]" />
          <span>权威库（Steam / DLsite / Bangumi / 月幕）未收录中文译名时，允许使用 AI / 在线机翻自动兜底（默认关闭，保留原名）</span>
        </label>
      </div>

      <div class="kt-border grid grid-cols-1 gap-4 border-t pt-4 sm:grid-cols-2">
        <label class="space-y-1 text-xs">
          <span class="kt-text-sec">游戏汉化推荐字体</span>
          <select
            v-model="form.font_family"
            class="kt-surface kt-border w-full rounded-lg border px-3 py-2 text-sm outline-none focus:border-[var(--accent)]"
          >
            <option v-for="f in fontChoices" :key="f" :value="f">{{ f }}</option>
          </select>
        </label>

        <label class="space-y-1 text-xs">
          <span class="kt-text-sec">全局截屏 OCR 快捷键</span>
          <input
            v-model="form.hotkey_ocr"
            type="text"
            placeholder="例如 Alt+Q"
            class="kt-border w-full rounded-lg border bg-transparent px-3 py-2 font-mono text-sm outline-none focus:border-[var(--accent)]"
          />
        </label>
      </div>

      <div
        class="kt-elevated kt-border rounded-lg border p-3 text-sm"
        :style="{ fontFamily: form.font_family || 'sans-serif' }"
      >
        字体实时预览：愿你在每一个夏夜的星光下，读懂每一句心动的对白。123456
      </div>

      <div class="kt-border space-y-2.5 border-t pt-4 text-sm">
        <label class="flex cursor-pointer items-center gap-2.5">
          <input v-model="form.auto_mount_on_launch" type="checkbox" class="h-4 w-4 accent-[var(--accent)]" />
          <span>启动游戏时自动挂载最新词库</span>
        </label>
        <label class="flex cursor-pointer items-center gap-2.5">
          <input v-model="form.auto_font" type="checkbox" class="h-4 w-4 accent-[var(--accent)]" />
          <span>Ren'Py 挂载时自动注入中文字体防方块乱码</span>
        </label>
        <label class="flex cursor-pointer items-center gap-2.5">
          <input v-model="form.minimize_to_tray" type="checkbox" class="h-4 w-4 accent-[var(--accent)]" />
          <span>关闭主窗口时最小化至系统托盘（取消勾选则直接退出 KotoDeck）</span>
        </label>
      </div>
    </div>

    <!-- Tab 3: 通用与更新 -->
    <div v-else class="space-y-4">
      <div class="kt-surface kt-border space-y-4 rounded-xl border p-5">
        <h3 class="text-sm font-semibold">存档备份库与 WebDAV 云同步</h3>

        <div class="space-y-1 text-xs">
          <span class="kt-text-muted">本地存档备份库目录（默认位于安装目录下，可自定义修改）</span>
          <div class="flex gap-2">
            <input
              v-model="form.save_backup_dir"
              type="text"
              :placeholder="defaultVaultDir"
              class="kt-elevated kt-border min-w-0 flex-1 rounded-lg border px-3 py-1.5 font-mono text-sm outline-none focus:border-[var(--accent)]"
            />
            <button
              v-if="defaultVaultDir && form.save_backup_dir && form.save_backup_dir !== defaultVaultDir"
              type="button"
              class="kt-elevated kt-border hover:kt-border-strong shrink-0 rounded-lg border px-3 py-1.5 text-xs"
              @click="form.save_backup_dir = defaultVaultDir"
            >
              恢复默认
            </button>
            <button
              type="button"
              class="kt-elevated kt-border hover:kt-border-strong shrink-0 rounded-lg border px-3 py-1.5 text-xs"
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
