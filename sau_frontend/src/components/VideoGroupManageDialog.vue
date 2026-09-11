<template>
  <el-dialog :model-value="modelValue" title="管理线索分组" width="520px" @update:model-value="$emit('update:modelValue', $event)">
    <div class="group-create-form">
      <el-input v-model="newGroupName" maxlength="30" placeholder="输入新分组名称" @keyup.enter="createGroup" />
      <el-input
        v-model="newGroupDescription"
        type="textarea"
        :rows="2"
        maxlength="200"
        show-word-limit
        placeholder="分组简介（可选）"
      />
      <el-button type="primary" :loading="saving" @click="createGroup">
        <el-icon><Plus /></el-icon>
        新建
      </el-button>
    </div>

    <div class="group-list" v-loading="videoGroupStore.loading">
      <div v-for="group in videoGroupStore.groups" :key="group.id" class="group-row">
        <div class="group-main">
          <strong>{{ group.name }}</strong>
          <el-tag v-if="group.isDefault" size="small" type="info">默认</el-tag>
          <span>{{ group.videoCount }} 条线索</span>
          <small v-if="group.description" :title="group.description">{{ group.description }}</small>
        </div>
        <div class="group-actions">
          <el-button text :icon="Edit" title="编辑分组" @click="editGroup(group)" />
          <el-button v-if="!group.isDefault" text type="danger" :icon="Delete" title="删除分组" @click="deleteGroup(group)" />
        </div>
      </div>
    </div>

    <el-dialog v-model="editDialogVisible" title="编辑分组" width="420px" append-to-body>
      <el-form label-position="top" @submit.prevent="saveEditGroup">
        <el-form-item label="分组名称">
          <el-input v-model="editForm.name" maxlength="30" :disabled="editingGroup?.isDefault" />
        </el-form-item>
        <el-form-item label="分组简介">
          <el-input
            v-model="editForm.description"
            type="textarea"
            :rows="4"
            maxlength="200"
            show-word-limit
            placeholder="补充这个分组的用途或内容范围（可选）"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveEditGroup">保存修改</el-button>
      </template>
    </el-dialog>
  </el-dialog>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { Delete, Edit, Plus } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useVideoGroupStore } from '@/stores/videoGroup'

defineProps({ modelValue: { type: Boolean, default: false } })
defineEmits(['update:modelValue', 'changed'])

const videoGroupStore = useVideoGroupStore()
const newGroupName = ref('')
const newGroupDescription = ref('')
const saving = ref(false)
const editDialogVisible = ref(false)
const editingGroup = ref(null)
const editForm = reactive({ name: '', description: '' })

const createGroup = async () => {
  const name = newGroupName.value.trim()
  if (!name) return ElMessage.warning('请输入分组名称')
  saving.value = true
  try {
    await videoGroupStore.create(name, newGroupDescription.value)
    newGroupName.value = ''
    newGroupDescription.value = ''
    ElMessage.success('分组已创建')
  } finally {
    saving.value = false
  }
}

const editGroup = (group) => {
  editingGroup.value = group
  editForm.name = group.name || ''
  editForm.description = group.description || ''
  editDialogVisible.value = true
}

const saveEditGroup = async () => {
  const group = editingGroup.value
  const name = editForm.name.trim()
  if (!group) return
  if (!name) return ElMessage.warning('请输入分组名称')
  saving.value = true
  try {
    await videoGroupStore.rename(group.id, name, editForm.description)
    editDialogVisible.value = false
    ElMessage.success('分组已更新')
  } finally {
    saving.value = false
  }
}

const deleteGroup = async (group) => {
  try {
    await ElMessageBox.confirm(
      `删除分组“${group.name}”后，其中 ${group.videoCount} 条线索将移到默认分组。`,
      '删除分组',
      { type: 'warning', confirmButtonText: '删除并移动', cancelButtonText: '取消' }
    )
    await videoGroupStore.remove(group.id)
    ElMessage.success('分组已删除，线索已移到默认分组')
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') console.warn('删除分组失败:', error)
  }
}
</script>

<style scoped>
.group-create-form { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 10px; margin-bottom: 16px; }
.group-create-form .el-textarea { grid-column: 1 / -1; }
.group-list { display: grid; gap: 8px; min-height: 80px; }
.group-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 12px; border: 1px solid #e4e9f0; border-radius: 8px; }
.group-main { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-width: 0; }
.group-main strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.group-main span { color: #7b8799; font-size: 12px; }
.group-main small { max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #7b8799; font-size: 12px; }
.group-actions { display: flex; align-items: center; }
@media (max-width: 560px) { .group-create-form { grid-template-columns: 1fr; } .group-create-form .el-textarea { grid-column: auto; } }
</style>
