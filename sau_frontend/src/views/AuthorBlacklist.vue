<template>
  <section class="blacklist-page">
    <header class="page-header">
      <div>
        <h1>我的黑名单</h1>
        <p>名单仅对当前账号生效，命中的原作者视频不会导入线索库。</p>
      </div>
      <el-button type="primary" @click="openCreate">添加作者</el-button>
    </header>

    <el-alert
      title="按作者账号名称精确匹配"
      description="系统会忽略大小写及多余空格，但作者改名或不同作者同名仍可能导致漏拦截或误拦截。"
      type="warning"
      show-icon
      :closable="false"
    />

    <el-table v-loading="loading" :data="items" empty-text="暂无黑名单作者">
      <el-table-column prop="authorName" label="作者账号名称" min-width="240" />
      <el-table-column prop="note" label="备注" min-width="260">
        <template #default="{ row }">{{ row.note || '-' }}</template>
      </el-table-column>
      <el-table-column label="更新时间" min-width="180">
        <template #default="{ row }">{{ formatBeijingTime(row.updatedAt) || '-' }}</template>
      </el-table-column>
      <el-table-column label="操作" width="150" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
          <el-button link type="danger" @click="removeItem(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="dialogVisible" :title="editing ? '编辑黑名单作者' : '添加黑名单作者'" width="min(480px, calc(100vw - 32px))">
      <el-form label-position="top">
        <el-form-item label="作者账号名称" required>
          <el-input v-model="form.authorName" maxlength="200" show-word-limit placeholder="例如 The Fisher-Zhangs in China" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.note" type="textarea" :rows="3" maxlength="500" show-word-limit placeholder="记录加入黑名单的原因" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" :disabled="!form.authorName.trim()" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { authorBlacklistApi } from '@/api/authorBlacklist'
import { formatBeijingTime } from '@/utils/time'

const items = ref([])
const loading = ref(false)
const saving = ref(false)
const dialogVisible = ref(false)
const editing = ref(null)
const form = reactive({ authorName: '', note: '' })

const load = async () => {
  loading.value = true
  try {
    items.value = (await authorBlacklistApi.list()).data?.items || []
  } finally {
    loading.value = false
  }
}

const openCreate = () => {
  editing.value = null
  Object.assign(form, { authorName: '', note: '' })
  dialogVisible.value = true
}

const openEdit = row => {
  editing.value = row
  Object.assign(form, { authorName: row.authorName, note: row.note || '' })
  dialogVisible.value = true
}

const save = async () => {
  saving.value = true
  try {
    const payload = { authorName: form.authorName.trim(), note: form.note.trim() }
    if (editing.value) await authorBlacklistApi.update(editing.value.id, payload)
    else await authorBlacklistApi.create(payload)
    ElMessage.success(editing.value ? '黑名单已更新' : '作者已加入黑名单')
    dialogVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

const removeItem = async row => {
  await ElMessageBox.confirm(`确定将「${row.authorName}」移出黑名单吗？`, '删除黑名单作者', { type: 'warning' })
  await authorBlacklistApi.remove(row.id)
  ElMessage.success('已移出黑名单')
  await load()
}

onMounted(load)
</script>

<style scoped>
.blacklist-page { min-width: 0; }
.page-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; margin-bottom: 18px; }
h1 { margin: 0 0 6px; font-size: 24px; letter-spacing: 0; }
p { margin: 0; color: var(--vf-text-regular); }
.el-alert { margin-bottom: 18px; }
@media (max-width: 640px) {
  .page-header { align-items: stretch; flex-direction: column; }
  .page-header .el-button { align-self: flex-start; }
}
</style>
