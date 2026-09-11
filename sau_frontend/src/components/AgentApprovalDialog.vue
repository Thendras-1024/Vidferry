<template>
  <el-dialog
    v-model="visible"
    title="需要你的确认"
    width="min(680px, calc(100vw - 32px))"
    append-to-body
    :close-on-click-modal="false"
    :close-on-press-escape="false"
    :show-close="false"
  >
    <div class="approval-dialog">
      <h3>{{ request?.question || '请选择下一步操作' }}</h3>
      <p v-if="request?.reason" class="approval-reason">{{ request.reason }}</p>
      <pre v-if="request?.plan" class="approval-plan">{{ request.plan }}</pre>
      <el-radio-group v-model="choice" class="approval-options">
        <el-radio v-for="option in request?.options || []" :key="option.id" :value="option.id" class="approval-option">
          <span><strong>{{ option.label }}</strong><small v-if="option.description">{{ option.description }}</small></span>
        </el-radio>
      </el-radio-group>
      <el-input
        v-if="needsInput"
        v-model="inputValue"
        maxlength="30"
        show-word-limit
        clearable
        :placeholder="inputPlaceholder"
      />
    </div>
    <template #footer>
      <el-button type="primary" :loading="submitting" :disabled="!canSubmit" @click="submit">下一步</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

const props = defineProps({
  request: { type: Object, default: null },
  submitting: { type: Boolean, default: false }
})
const emit = defineEmits(['resolve'])
const visible = ref(false)
const choice = ref('')
const inputValue = ref('')

watch(() => props.request, request => {
  if (!request || request.status !== 'pending') {
    visible.value = false
    return
  }
  choice.value = ''
  inputValue.value = ''
  visible.value = true
}, { immediate: true })

const selectedOption = computed(() => (props.request?.options || []).find(item => item.id === choice.value))
const needsInput = computed(() => Boolean(selectedOption.value?.requiresInput) || choice.value === 'refine_plan')
const inputPlaceholder = computed(() => (
  props.request?.type === 'youtube_group_clarification' && choice.value === 'create_other'
    ? '请输入要创建的新分组名称'
    : '请输入已有分组名称或修改意见'
))
const canSubmit = computed(() => Boolean(choice.value) && (!needsInput.value || inputValue.value.trim()) && !props.submitting)

const submit = () => {
  if (!canSubmit.value) return
  emit('resolve', { choice: choice.value, input: inputValue.value.trim() })
}
</script>

<style scoped>
.approval-dialog { display: grid; gap: 12px; }
.approval-dialog h3 { margin: 0; font-size: 16px; line-height: 1.5; }
.approval-reason { margin: 0; color: var(--el-text-color-secondary); }
.approval-plan { max-height: 240px; overflow: auto; margin: 0; padding: 12px; border: 1px solid var(--el-border-color-lighter); background: var(--el-fill-color-light); white-space: pre-wrap; line-height: 1.55; font: inherit; font-size: 13px; }
.approval-options { display: grid; gap: 8px; }
.approval-option { display: flex; align-items: flex-start; margin: 0; white-space: normal; }
.approval-option span { display: grid; gap: 2px; }
.approval-option small { color: var(--el-text-color-secondary); }
</style>
