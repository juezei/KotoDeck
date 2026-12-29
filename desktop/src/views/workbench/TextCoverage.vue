<script setup lang="ts">
import { useAppStore } from '@/stores/app'
import { previewScript, readObservations, readRenpyScripts, type Observation, type ScriptPreview } from '@/api/textReview'
import { computed, ref } from 'vue'
import type { ProjectSummary } from '@/api/client'
import { useToastStore } from '@/stores/toast'

const props = defineProps<{ project: ProjectSummary }>()
const report = computed(() => props.project.coverage_summary)
const totalPositions = computed(() => {
  const data = report.value
  return data?.total_positions ?? Object.values(data?.source_counts ?? {}).reduce((total, n) => total + n, 0)
})
const preview = ref<ScriptPreview>()
const loading = ref(false)
const toast = useToastStore()
const app = useAppStore()
const observations = ref<Awaited<ReturnType<typeof readObservations>>>()
const scripts = ref<Awaited<ReturnType<typeof readRenpyScripts>>>()
const offset = ref(0)
async function inspect(start = 0, row?: Observation) {
  loading.value = true
  try {
    const result = await readObservations(props.project.id, start, observations.value?.installation, row)
    if (result.project) app.upsertProject(result.project)
    observations.value = result
    offset.value = start
  } catch (error) { toast.error(String(error)) }
  finally { loading.value = false }
}
async function readSources() {
  loading.value = true
  try { scripts.value = await readRenpyScripts(props.project.id) }
  catch (error) { toast.error(String(error)) }
  finally { loading.value = false }
}
const role = ref('')
const page = ref(0)
const rows = computed(() => preview.value?.rows.filter(row => !role.value || row.role === role.value) || [])
async function read() {
  loading.value = true
  try { preview.value = await previewScript(props.project.id) }
  catch (error) { toast.error(String(error)) }
  finally { loading.value = false }
}
function download() {
  const url = URL.createObjectURL(new Blob([JSON.stringify(preview.value, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.download = '0.txt.preview.json'
  link.href = url
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>

<template>
  <section class="kt-surface kt-border space-y-2 rounded-xl border p-3 text-xs" aria-label="原文覆盖情况">
    <template v-if="report">
      <p class="tabular-nums">对白 {{ report.dialogue }} · 旁白 {{ report.narration }} · 选项 {{ report.choices }} · 系统 {{ report.system }} · 续句 {{ report.continuation }} · 消息 {{ report.messages }} · 界面 {{ report.ui }}</p>
      <p v-if="report.unity_text">Unity 原文去重 {{ report.unity_text.unique }} 条 · XUnity 运行期词典 {{ report.unity_text.xunity }} · MTool 词典 {{ report.unity_text.mtool }} · TextAsset 位置 {{ report.unity_text.text_asset }}</p>
      <p v-if="report.added_sources">本次新增 {{ report.added_sources }} 条 · {{ report.added_characters }} 字符</p>
      <p v-if="project.last_extract_reason">{{ project.last_extract_reason }}</p>
      <p v-if="report.compiled != null">编译脚本总数 {{ report.compiled }} · 成功 {{ report.read }} · 失败 {{ report.failed }} · 源码补回 {{ report.recovered?.length }} · 仍未读 {{ report.unread?.length }} · 疑似漏句 {{ report.missed ?? '未审计' }}</p>
      <p v-if="!totalPositions && !project.total_unique" class="text-[var(--amber)]">未提取到可翻译文本，请核对来源。</p>
      <details v-if="report.failed || report.unknown_speaker || report.missed !== 0 || report.gaps?.length || report.excluded?.length || report.differences?.length" class="break-all">
        <summary class="cursor-pointer text-[var(--amber)]">失败脚本 {{ report.failed || 0 }} · 疑似漏抓 {{ report.missed ?? '未独立审计' }} · 未知人物 {{ report.unknown_speaker || 0 }} · 预览来源差异</summary>
        <p v-for="(row, i) in report.unknown_samples" :key="'who' + i">未判定 · {{ row.file }} · {{ row.position }} {{ row.name }}</p>
        <p v-for="item in report.failures" :key="item.file">{{ item.file }} · {{ report.recovered?.includes(item.file) ? '源码补回' : item.reason }}</p>
        <p v-for="file in report.excluded" :key="file">单独排除 · {{ file }}</p>
        <p v-for="(item, i) in report.samples" :key="i">{{ item }}</p>
        <p v-if="report.audit_note">{{ report.audit_note }}</p>
        <p v-for="(gap, i) in report.gaps" :key="'gap' + i">{{ gap.kind === 'truncated' ? '截断' : '未解析段' }} · {{ gap.file }} {{ gap.line }} {{ gap.reason }} {{ gap.count }} {{ gap.sample }}</p>
        <p v-for="(item, i) in report.differences" :key="'diff' + i">{{ item.file }} · {{ item.reason }}（未送翻）· {{ item.text }}</p>
      </details>
      <details class="break-all">
        <summary class="cursor-pointer text-[var(--accent)]">按人物和文件查看位置数</summary>
        <div class="max-h-52 overflow-auto">
          <span v-for="(n, id) in report.by_speaker || report.actors" :key="id" class="mr-3 inline-block">{{ report.speaker_names?.[id] || id }} · {{ n }}</span>
          <p v-for="(n, file) in report.source_counts" :key="file">{{ file }} · {{ n }}</p>
          <p v-for="(value, key) in report.scan" :key="key">{{ key }} · {{ value }}</p>
        </div>
      </details>
    </template>
    <p v-else>{{ project.last_extract_reason || '该版本待提取' }}</p>
    <button v-if="project.engine === 'renpy'" class="mr-3 text-[var(--accent)]" :disabled="loading" @click="readSources">预览包内及散件源码</button>
    <button class="mr-3 text-[var(--accent)]" :disabled="loading" @click="inspect()">运行期查漏</button>
    <div v-if="observations" class="max-h-64 space-y-2 overflow-auto break-words">
      <div class="flex gap-3">
        <span>共 {{ observations.total }} 个位置</span>
        <button :disabled="!offset || loading" @click="inspect(offset - 50)">上一页</button>
        <button :disabled="offset + 50 >= observations.total || loading" @click="inspect(offset + 50)">下一页</button>
      </div>
      <p v-for="(row, index) in observations.items" :key="index" class="select-text">
        <span class="kt-text-muted">{{ row.source }} {{ row.region }} · {{ row.count }} 次 · {{ row.action }}</span> {{ row.text }}
        <span v-if="row.similar">相近原文 · {{ row.similar }}</span>
        <button v-if="row.review" class="text-[var(--accent)]" :disabled="loading" @click="inspect(offset, row)">确认收录此原文</button>
      </p>
    </div>
    <div v-if="scripts" class="max-h-64 overflow-auto">
      源码 {{ scripts.total }} 份 · 角色定义 {{ scripts.characters }} 个
      <details v-for="file in scripts.files" :key="file.file">
        <summary class="cursor-pointer">{{ file.file }} · {{ file.lines }} 行</summary>
        <pre class="whitespace-pre-wrap select-text">{{ file.sample }}</pre>
      </details>
    </div>
    <button v-if="project.engine === 'nscripter'" class="text-[var(--accent)]" :disabled="loading" @click="read">只读预览 0.txt</button>
    <template v-if="preview">
      <p>明文 {{ preview.rows.length }} 行 · 去重 {{ preview.unique }} · 续行合并后 {{ preview.segments?.length }} 段 · 姓名标签 {{ preview.labels }} · 未读封包 {{ preview.archives.join('、') }}</p>
      <p v-if="preview.associated_labels != null">姓名标签已关联 {{ preview.associated_labels }} 处 · 留空 {{ preview.unassociated_labels }} 处</p>
      <details><summary>解码失败 {{ preview.failed_lines.length }} 行 · 命令及表达式 {{ preview.command_lines.length }} 行</summary>{{ preview.failed_lines.join('、') }}</details>
      <div class="flex flex-wrap gap-3">
        <select v-model="role" aria-label="预览人物" @change="page = 0">
          <option value="">全部</option><option>未署名</option>
          <option v-for="(count, name) in preview.actors" :key="name" :value="name">{{ name }} · {{ count }}</option>
        </select>
        <button :disabled="!page" @click="page--">上一页</button>{{ page + 1 }}/{{ Math.ceil(rows.length / 50) }}
        <button :disabled="(page + 1) * 50 >= rows.length" @click="page++">下一页</button>
        <button class="text-[var(--accent)]" @click="download">导出带位置的 JSON</button>
      </div>
      <div class="max-h-80 space-y-2 overflow-auto break-words select-text">
        <p v-for="row in rows.slice(page * 50, page * 50 + 50)" :key="row.line">
          <span class="kt-text-sec">{{ row.label }} · L{{ row.line }} · {{ row.role }} · {{ row.boundary }}</span> {{ row.text }}
        </p>
      </div>
    </template>
  </section>
</template>
