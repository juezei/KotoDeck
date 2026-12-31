import type { Ref } from 'vue'
import type { TranslationScope } from '@/api/workbench'
import { computed, ref, watch } from 'vue'
import type { ProjectSummary } from '@/api/client'
import { wolfRetranslateBlock, wolfSourceWarning, wolfTranslationBlock, type WolfLanguage } from '@/api/wolf'
import { guideExtractionKey } from '@/stores/firstGuide'

export function useWolfExtraction(getProject: () => ProjectSummary, scope: Ref<TranslationScope>) {
  const wolf = computed(() => getProject().engine === 'wolf')
  const summary = computed(() => wolf.value ? getProject().wolf_summary : undefined)
  const requested = computed(() => summary.value?.source_language ?? 'auto')
  const sourceLanguage = ref<WolfLanguage>('auto')
  const confirmed = ref(false)
  const warning = computed(() => wolfSourceWarning(summary.value))
  const changed = computed(() => wolf.value && requested.value !== sourceLanguage.value)
  const extractionBlock = computed(() => {
    if (summary.value?.retained) return wolfTranslationBlock(getProject())
    return changed.value ? '源语言已更改，请重新提取后再翻译。' : ''
  })
  const translationBlock = computed(() => {
    if (extractionBlock.value) return extractionBlock.value
    if (scope.value === 'missing' && getProject().mtool_excluded) return ''
    const retranslate = scope.value === 'full' || scope.value === 'changed'
    const block = retranslate ? retranslationBlock.value : wolfTranslationBlock(getProject())
    if (block) return block
    return warning.value && !confirmed.value ? '请先核对来源并确认翻译费用。' : ''
  })
  const retranslationBlock = computed(() => extractionBlock.value || wolfRetranslateBlock(summary.value))

  watch([() => guideExtractionKey(getProject()), requested], () => {
    sourceLanguage.value = requested.value
    confirmed.value = false
  }, { immediate: true })
  watch([scope, sourceLanguage, warning, () => summary.value?.untranslated], () => { confirmed.value = false })

  return { wolf, sourceLanguage, confirmed, warning, changed, translationBlock, retranslationBlock }
}
