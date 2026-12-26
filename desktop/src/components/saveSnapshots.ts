import { onMounted, onScopeDispose, ref, watch } from 'vue'
import {
  deleteCloudSave, deleteSaveBackup, fetchCloudSaves, fetchSettings, syncSavesCloud,
  type CloudSaveFile, type SaveBackupItem, type SaveSyncResult,
} from '@/api/system'
import { useToastStore } from '@/stores/toast'

export function formatBackupTime(val?: number | string): string {
  if (val === undefined || val === null || val === '') return '--'
  const num = typeof val === 'number' ? val : /^\d{9,13}$/.test(String(val).trim()) ? Number(val) : NaN
  if (Number.isFinite(num)) {
    const ms = num < 1e12 ? num * 1000 : num
    const d = new Date(ms)
    if (!Number.isNaN(d.getTime())) {
      const p = (n: number) => String(n).padStart(2, '0')
      return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
    }
  }
  return String(val)
}

export function syncSummary(result: SaveSyncResult) {
  const state = result.warnings?.length ? '部分同步' : '同步完成'
  return `WebDAV ${state}，上传 ${result.uploaded.length} 份，下载 ${result.downloaded.length} 份`
}

export function useSaveCloud(projectId: () => string, reload: () => Promise<void>) {
  const toast = useToastStore()
  const configured = ref(false)
  const settingsHint = ref('')
  const syncing = ref(false)
  const deleting = ref(false)
  const syncResult = ref<SaveSyncResult>()
  const cloudError = ref('')
  let revision = 0

  onMounted(async () => {
    try {
      const { settings } = await fetchSettings()
      const provider = (settings.cloud_provider || 'webdav').toLowerCase()
      configured.value = provider === 'webdav' && Boolean(settings.webdav_url?.trim())
      if (!configured.value) settingsHint.value = '请先在云存档设置中配置 WebDAV。'
    } catch {
      settingsHint.value = '无法读取 WebDAV 配置，请检查云存档设置后重试。'
    }
  })

  watch(projectId, () => {
    revision++
    syncResult.value = undefined
    cloudError.value = ''
  })
  onScopeDispose(() => { revision++ })

  async function sync() {
    if (syncing.value || deleting.value || toast.confirmState) return
    const current = revision
    syncing.value = true
    syncResult.value = undefined
    cloudError.value = ''
    try {
      const { result } = await syncSavesCloud(projectId(), 'both')
      if (current !== revision) return
      syncResult.value = result
      if (result.warnings?.length) toast.info(syncSummary(result))
      else toast.success(syncSummary(result))
      await reload()
    } catch (err) {
      if (current === revision) cloudError.value = err instanceof Error ? err.message : '请检查云存档设置后重试'
    } finally {
      syncing.value = false
    }
  }

  async function removeBackup(snap: SaveBackupItem, both = false) {
    if (syncing.value || deleting.value || toast.confirmState || (both && !configured.value)) return
    if (projectId() && snap.project_id !== projectId()) return
    const current = revision
    const ok = await toast.confirm({
      title: both ? '同步删除存档快照' : '仅删除本地快照',
      message: [
        `项目 ${snap.project_id} · ${formatBackupTime(snap.created_at)}`,
        snap.id,
        snap.note?.slice(0, 80),
        both ? '永久删除本地及 WebDAV 上的同一份快照？两端内容冲突时会停止删除。'
          : '仅删除本地快照？如果 WebDAV 有副本，下次双向同步会重新下载。',
      ].filter(Boolean).join('\n'),
      confirmText: both ? '同步删除' : '仅删除本地',
      danger: true,
    })
    if (!ok || current !== revision || syncing.value || deleting.value) return
    deleting.value = true
    try {
      await deleteSaveBackup(snap.id, both)
      toast.success(both ? '已同步删除快照' : '已删除本地快照')
      await reload()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '删除失败')
    } finally {
      deleting.value = false
    }
  }

  async function removeRemote(file: CloudSaveFile) {
    const pid = projectId()
    if (!pid || !configured.value || syncing.value || deleting.value || toast.confirmState) return
    const current = revision
    const ok = await toast.confirm({
      title: '仅删除云端快照',
      message: [
        `项目 ${pid} · WebDAV`,
        file.path,
        '永久删除这份云端快照？本地快照会保留，下次双向同步可能重新上传。',
      ].join('\n'),
      confirmText: '仅删除云端',
      danger: true,
    })
    if (!ok || current !== revision || syncing.value || deleting.value) return
    deleting.value = true
    try {
      // 无 ETag 时只能重新核对列表，避免删除确认期间已经变化的快照。
      if (!file.etag) {
        const { files } = await fetchCloudSaves(pid)
        if (current !== revision) return
        const matches = files.filter(item => item.path === file.path)
        if (matches.length !== 1 || matches[0].etag || matches[0].size !== file.size) {
          toast.error('云端快照已变化或路径重复，已停止删除，请重新核对。')
          return
        }
      }
      await deleteCloudSave(pid, file)
      toast.success('已删除云端快照')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '删除云端快照失败，请刷新后重试')
    } finally {
      deleting.value = false
    }
  }

  return { configured, settingsHint, syncing, deleting, syncResult, cloudError, sync, removeBackup, removeRemote }
}
