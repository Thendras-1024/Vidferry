<template>
  <div class="viral-analysis-page">
    <section class="workspace-hero">
      <div class="hero-copy"><span class="eyebrow">VIRAL VIDEO ANALYSIS</span><h1>爆款视频分析</h1><p>关键词检索默认使用元数据模式；选中条目后可发起深度分析。</p></div>
    </section>
    <el-card shadow="never" class="command-card">
      <el-form inline @submit.prevent="search">
        <el-form-item label="关键词"><el-input v-model="keyword" clearable placeholder="例如：家庭健身" @keyup.enter="search" /></el-form-item>
        <el-button type="primary" :loading="loading" @click="search"><el-icon><Search /></el-icon>检索</el-button>
        <el-button @click="loadBatches"><el-icon><Refresh /></el-icon>刷新看板</el-button>
      </el-form>
    </el-card>
    <el-card shadow="never" class="board-card">
      <div class="board-toolbar"><strong>推荐看板</strong><span>当前勾选 {{ selectedIds.length }} 条</span><div class="board-actions"><el-button :disabled="!selectedIds.length" @click="analyze">深度分析</el-button><el-dropdown :disabled="!selectedIds.length" @command="action"><el-button :disabled="!selectedIds.length">生成提案<el-icon><ArrowDown /></el-icon></el-button><template #dropdown><el-dropdown-menu><el-dropdown-item command="import">导入</el-dropdown-item><el-dropdown-item command="download">下载</el-dropdown-item><el-dropdown-item command="process">处理</el-dropdown-item><el-dropdown-item command="import_download">导入并下载</el-dropdown-item><el-dropdown-item command="import_download_process">导入、下载并处理</el-dropdown-item></el-dropdown-menu></template></el-dropdown><el-button v-if="proposal" type="success" @click="confirmProposal">确认提案</el-button></div></div>
      <el-table :data="items" v-loading="loading" row-key="id" @selection-change="selectionChange"><el-table-column type="selection" width="48" /><el-table-column label="推荐" width="90"><template #default="{ row }">NO.{{ row.rank || '-' }}</template></el-table-column><el-table-column label="视频" min-width="360"><template #default="{ row }"><div class="video-cell"><img v-if="row.thumbnail" :src="row.thumbnail" alt=""><div><strong>{{ row.title || '未命名视频' }}</strong><small>{{ row.channel || '未知频道' }}</small></div></div></template></el-table-column><el-table-column prop="analysisStatus" label="状态" width="120" /><el-table-column prop="recommendationLevel" label="建议" width="100" /><el-table-column label="评分" width="90"><template #default="{ row }">{{ row.result?.totalScore ?? row.score ?? '-' }}</template></el-table-column><el-table-column label="文本来源" width="110"><template #default="{ row }">{{ row.transcriptSource || '-' }}</template></el-table-column><el-table-column label="数据置信度" width="110"><template #default="{ row }">{{ row.dataConfidence || '-' }}</template></el-table-column><el-table-column label="保留" width="100"><template #default="{ row }"><el-button link @click="setState(row, 'kept')">保留</el-button><el-button link @click="setState(row, 'ignored')">忽略</el-button></template></el-table-column></el-table>
      <el-empty v-if="!loading && !items.length" description="暂无看板视频" />
    </el-card>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { ArrowDown, Refresh, Search } from '@element-plus/icons-vue'
import { viralAnalysisApi } from '@/api/viralAnalysis'

const keyword = ref('')
const batches = ref([])
const selectedIds = ref([])
const loading = ref(false)
const proposal = ref(null)
const items = computed(() => batches.value.flatMap(batch => batch.items || []))

const loadBatches = async () => {
  loading.value = true
  try { batches.value = (await viralAnalysisApi.batches()).data?.data || [] } finally { loading.value = false }
}
const search = async () => {
  if (!keyword.value.trim()) return ElMessage.warning('请输入关键词')
  loading.value = true
  try { const result = await viralAnalysisApi.search({ keyword: keyword.value.trim() }); batches.value = [result.data?.data].filter(Boolean); selectedIds.value = [] } finally { loading.value = false }
}
const selectionChange = rows => { selectedIds.value = rows.map(row => row.id) }
const analyze = async () => { await viralAnalysisApi.analyze(selectedIds.value, 'deep'); ElMessage.success('深度分析任务已提交'); await loadBatches() }
const action = async command => { const result = await viralAnalysisApi.action(command, selectedIds.value); proposal.value = result.data?.data; ElMessage.success('提案已生成，请确认后执行') }
const confirmProposal = async () => {
  if (!proposal.value) return
  const result = (await viralAnalysisApi.confirmProposal(proposal.value.id)).data || {}
  proposal.value = null
  if (Number(result.blacklistedCount || 0) > 0) {
    ElMessage.warning(`${result.blacklistedCount} 条视频的原作者在你的黑名单中，视频未导入且未创建后续任务`)
  } else {
    ElMessage.success('提案已确认，既有工作流已提交')
  }
  await loadBatches()
}
const setState = async (row, state) => { await viralAnalysisApi.state([row.id], state); row.keepStatus = state; ElMessage.success(state === 'kept' ? '已保留' : '已忽略') }
onMounted(loadBatches)
</script>

<style scoped>
.viral-analysis-page { padding: 24px; }
.command-card, .board-card { margin-top: 18px; }
.board-toolbar { display: flex; align-items: center; gap: 16px; margin-bottom: 16px; }
.board-toolbar > span { color: var(--el-text-color-secondary); }
.board-actions { margin-left: auto; display: flex; gap: 8px; }
.video-cell { display: flex; gap: 10px; align-items: center; }
.video-cell img { width: 72px; aspect-ratio: 16 / 9; object-fit: cover; border-radius: 4px; }
.video-cell small { display: block; color: var(--el-text-color-secondary); margin-top: 4px; }
</style>
