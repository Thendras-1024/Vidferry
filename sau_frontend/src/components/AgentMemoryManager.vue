<template>
  <el-drawer
    :model-value="modelValue"
    title="长期记忆"
    direction="rtl"
    size="min(520px, 100vw)"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
    @open="loadMemories"
  >
    <div class="memory-toolbar">
      <span>只保存你明确确认的规则和偏好</span>
      <el-button text type="primary" :loading="loading" @click="loadMemories">刷新</el-button>
    </div>

    <el-form class="memory-form" label-position="top" @submit.prevent="saveMemory">
      <el-form-item label="类型">
        <el-select v-model="form.type">
          <el-option label="用户偏好" value="user" />
          <el-option label="工作反馈" value="feedback" />
          <el-option label="工作流规则" value="workflow" />
          <el-option label="参考信息" value="reference" />
        </el-select>
      </el-form-item>
      <el-form-item label="标题">
        <el-input v-model="form.title" maxlength="80" show-word-limit placeholder="方便以后识别" />
      </el-form-item>
      <el-form-item label="简述">
        <el-input v-model="form.description" maxlength="180" show-word-limit placeholder="什么情况下适用" />
      </el-form-item>
      <el-form-item label="内容">
        <el-input v-model="form.content" type="textarea" :rows="4" maxlength="1200" show-word-limit placeholder="例如：标题保持简洁，不使用夸张词" />
      </el-form-item>
      <div class="memory-form-actions">
        <el-button v-if="editingId" @click="resetForm">取消编辑</el-button>
        <el-button type="primary" native-type="submit" :loading="saving">{{ editingId ? '保存修改' : '保存记忆' }}</el-button>
      </div>
    </el-form>

    <el-empty v-if="!loading && memories.length === 0" description="还没有长期记忆" :image-size="72" />
    <div v-else class="memory-list">
      <article v-for="item in memories" :key="item.id" class="memory-item" :class="{ 'is-disabled': item.status === 'disabled' }">
        <div class="memory-item-head">
          <div>
            <el-tag size="small" effect="plain">{{ typeLabel(item.type) }}</el-tag>
            <strong>{{ item.title || '未命名记忆' }}</strong>
          </div>
          <div class="memory-item-actions">
            <el-tooltip content="编辑" placement="top">
              <el-button text circle aria-label="编辑长期记忆" @click="editMemory(item)"><el-icon><EditPen /></el-icon></el-button>
            </el-tooltip>
            <el-tooltip content="删除" placement="top">
              <el-button text circle type="danger" aria-label="删除长期记忆" @click="removeMemory(item)"><el-icon><Delete /></el-icon></el-button>
            </el-tooltip>
          </div>
        </div>
        <p v-if="item.description" class="memory-description">{{ item.description }}</p>
        <p class="memory-content">{{ item.content }}</p>
        <small>更新于 {{ formatTime(item.updatedAt) }} · 已使用 {{ item.usageCount || 0 }} 次</small>
      </article>
    </div>
  </el-drawer>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { Delete, EditPen } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { agentApi } from '@/api/agent'

defineProps({ modelValue: { type: Boolean, default: false } })
const emit = defineEmits(['update:modelValue'])
const loading = ref(false)
const saving = ref(false)
const memories = ref([])
const editingId = ref(0)
const editingVersion = ref(0)
const emptyForm = () => ({ type: 'feedback', title: '', description: '', content: '' })
const form = reactive(emptyForm())

const typeLabel = type => ({ user: '用户偏好', feedback: '工作反馈', workflow: '工作流规则', reference: '参考信息' }[type] || type)
const formatTime = value => String(value || '').replace('T', ' ').slice(0, 16) || '未知时间'

const resetForm = () => {
  editingId.value = 0
  editingVersion.value = 0
  Object.assign(form, emptyForm())
}

const loadMemories = async () => {
  loading.value = true
  try {
    const response = await agentApi.listMemories()
    memories.value = response?.data?.items || []
  } catch (error) {
    ElMessage.error(error?.response?.data?.msg || error?.message || '读取长期记忆失败')
  } finally {
    loading.value = false
  }
}

const editMemory = item => {
  editingId.value = Number(item.id)
  editingVersion.value = Number(item.version)
  Object.assign(form, {
    type: item.type || 'feedback',
    title: item.title || '',
    description: item.description || '',
    content: item.content || ''
  })
}

const saveMemory = async () => {
  if (!form.content.trim()) {
    ElMessage.warning('请输入记忆内容')
    return
  }
  saving.value = true
  try {
    const data = { ...form, content: form.content.trim() }
    if (editingId.value) await agentApi.updateMemory(editingId.value, { ...data, version: editingVersion.value })
    else await agentApi.createMemory(data)
    ElMessage.success(editingId.value ? '长期记忆已更新' : '长期记忆已保存')
    resetForm()
    await loadMemories()
  } catch (error) {
    ElMessage.error(error?.response?.data?.msg || error?.message || '保存长期记忆失败')
  } finally {
    saving.value = false
  }
}

const removeMemory = async item => {
  try {
    await ElMessageBox.confirm(`删除“${item.title || '这条记忆'}”后将不再注入 Agent 上下文。`, '删除长期记忆', {
      type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消'
    })
    await agentApi.deleteMemory(item.id, item.version)
    if (editingId.value === Number(item.id)) resetForm()
    ElMessage.success('长期记忆已删除')
    await loadMemories()
  } catch (error) {
    if (error === 'cancel' || error === 'close') return
    ElMessage.error(error?.response?.data?.msg || error?.message || '删除长期记忆失败')
  }
}
</script>

<style scoped>
.memory-toolbar, .memory-item-head, .memory-form-actions { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.memory-toolbar { margin-bottom: 16px; color: var(--el-text-color-secondary); font-size: 13px; }
.memory-form { padding: 14px; border: 1px solid var(--el-border-color-lighter); border-radius: 6px; }
.memory-list { display: grid; gap: 10px; margin-top: 18px; }
.memory-item { padding: 12px; border: 1px solid var(--el-border-color-lighter); border-radius: 6px; }
.memory-item.is-disabled { opacity: .58; }
.memory-item-head strong { margin-left: 8px; }
.memory-item-actions { display: flex; }
.memory-description, .memory-content { margin: 8px 0 0; white-space: pre-wrap; word-break: break-word; }
.memory-description, .memory-item small { color: var(--el-text-color-secondary); font-size: 12px; }
</style>
