import { ref, type Ref } from 'vue'
import { deleteContextOverride, retranslateSingleLine, saveContextOverride, saveOverrideEntry } from '@/api/workbench'
import type { SceneEntry, SceneSummary } from '@/api/scenes'
import { useToastStore } from '@/stores/toast'

export function useSceneEditing(projectId: () => string, activeScene: Ref<SceneSummary | null>,
  retranslationBlock: Ref<string>, installationId: () => string | undefined) {
  const toast = useToastStore()
  const editingIndex = ref<number | null>(null)
  const editingDst = ref('')
  const busyKey = ref<string | null>(null)

  function startEdit(row: SceneEntry) {
    editingIndex.value = row.index
    editingDst.value = row.dst || ''
  }

  async function commitGlobal(row: SceneEntry) {
    busyKey.value = `g:${row.index}`
    try {
      const res = await saveOverrideEntry(projectId(), row.src, editingDst.value)
      row.global_dst = res.dst
      if (!row.has_context_override) row.dst = res.dst
      row.locked = res.locked
      editingIndex.value = null
      toast.success('已保存为全局译文并锁定')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存失败')
    } finally {
      busyKey.value = null
    }
  }

  async function commitContext(row: SceneEntry) {
    if (!activeScene.value) return
    busyKey.value = `c:${row.index}`
    try {
      await saveContextOverride(projectId(), {
        src: row.src,
        dst: editingDst.value.trim(),
        speaker: row.speaker,
        scene_id: activeScene.value.id,
        prev_src: row.prev_src,
        next_src: row.next_src,
        context_hash: row.context_hash,
        locked: true,
      })
      row.context_dst = editingDst.value.trim()
      row.dst = row.context_dst
      row.has_context_override = true
      row.locked = true
      editingIndex.value = null
      toast.success('已保存上下文专属译文（仅当前语境生效）')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '保存上下文译文失败')
    } finally {
      busyKey.value = null
    }
  }

  async function revertContext(row: SceneEntry) {
    busyKey.value = `r:${row.index}`
    try {
      await deleteContextOverride(projectId(), row.context_hash)
      row.has_context_override = false
      row.context_dst = ''
      row.dst = row.global_dst
      toast.info('已撤销上下文覆盖，恢复全局译文')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '撤销失败')
    } finally {
      busyKey.value = null
    }
  }

  async function handleRetranslate(row: SceneEntry) {
    if (retranslationBlock.value) return
    busyKey.value = `ai:${row.index}`
    try {
      const res = await retranslateSingleLine(projectId(), row.src, row.dst || '', 'proofread', installationId())
      row.global_dst = res.dst
      if (!row.has_context_override) row.dst = res.dst
      toast.success('AI 重翻完成')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '重翻失败')
    } finally {
      busyKey.value = null
    }
  }

  return { editingIndex, editingDst, busyKey, startEdit, commitGlobal, commitContext, revertContext, handleRetranslate }
}
