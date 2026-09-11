<template>
  <el-select
    :model-value="modelValue"
    :loading="videoGroupStore.loading"
    :placeholder="resolvedPlaceholder"
    :clearable="includeAll"
    filterable
    @update:model-value="$emit('update:modelValue', $event ?? '')"
  >
    <el-option v-if="includeAll" :label="allGroupLabel" value="">
      <el-tooltip placement="right" effect="light" :show-after="250" popper-class="video-group-tooltip">
        <template #content>
          <div class="group-tooltip-content">
            <strong>全部分组</strong>
            <span>{{ allGroupCountMeaning }}</span>
            <span>分组简介：汇总所有分组的线索。</span>
          </div>
        </template>
        <div class="group-option">
          <span class="group-option-name">全部分组</span>
          <span class="group-option-count">{{ allGroupCountText }}</span>
        </div>
      </el-tooltip>
    </el-option>
    <el-option
      v-for="group in videoGroupStore.groups"
      :key="group.id"
      :label="groupLabel(group)"
      :value="group.id"
      :disabled="isDisabledGroup(group)"
    >
      <el-tooltip placement="right" effect="light" :show-after="250" popper-class="video-group-tooltip">
        <template #content>
          <div class="group-tooltip-content">
            <strong>{{ group.name }}</strong>
            <span>{{ countMeaning(group) }}</span>
            <span>分组简介：{{ group.description || '暂无简介' }}</span>
          </div>
        </template>
        <div class="group-option">
          <span class="group-option-name">{{ group.name }}</span>
          <span class="group-option-count">{{ countText(group) }}</span>
        </div>
      </el-tooltip>
    </el-option>
  </el-select>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import { useVideoGroupStore } from '@/stores/videoGroup'

const props = defineProps({
  modelValue: { type: [Number, String], default: '' },
  includeAll: { type: Boolean, default: false },
  placeholder: { type: String, default: '' },
  scope: { type: String, default: 'active' },
  disabledGroupId: { type: [Number, String], default: null }
})

defineEmits(['update:modelValue'])

const videoGroupStore = useVideoGroupStore()
const resolvedPlaceholder = computed(() => props.placeholder || (props.includeAll ? '全部分组' : '选择线索分组'))
const resolvedScope = computed(() => ['history', 'total'].includes(props.scope) ? props.scope : 'active')
const isDisabledGroup = (group) => (
  props.disabledGroupId !== null
  && props.disabledGroupId !== ''
  && Number(props.disabledGroupId) === Number(group.id)
)

const countText = (group) => {
  const activeCount = Number(group.activeVideoCount ?? group.videoCount ?? 0)
  const historyCount = Number(group.historyVideoCount ?? 0)
  const totalCount = Number(group.totalVideoCount ?? group.videoCount ?? 0)
  if (resolvedScope.value === 'history') return `${historyCount} / ${totalCount}`
  if (resolvedScope.value === 'total') return `${totalCount}`
  return `${activeCount} / ${totalCount}`
}

const groupLabel = (group) => `${group.name} ${countText(group)}`
const countMeaning = (group) => {
  const count = countText(group)
  if (resolvedScope.value === 'total') return `${count}：该分组的全部线索数`
  const scopeLabel = resolvedScope.value === 'history' ? '历史线索数' : '当前可用线索数'
  return `${count}：${scopeLabel} / 该分组全部线索数`
}
const allGroupLabel = computed(() => {
  const activeTotal = videoGroupStore.groups.reduce((sum, group) => sum + Number(group.activeVideoCount ?? group.videoCount ?? 0), 0)
  const historyTotal = videoGroupStore.groups.reduce((sum, group) => sum + Number(group.historyVideoCount ?? 0), 0)
  const total = videoGroupStore.groups.reduce((sum, group) => sum + Number(group.totalVideoCount ?? group.videoCount ?? 0), 0)
  if (resolvedScope.value === 'history') return `全部分组 ${historyTotal} / ${total}`
  if (resolvedScope.value === 'total') return `全部分组 ${total}`
  return `全部分组 ${activeTotal} / ${total}`
})
const allGroupCountText = computed(() => allGroupLabel.value.replace(/^全部分组\s*/, ''))
const allGroupCountMeaning = computed(() => {
  if (resolvedScope.value === 'total') return `${allGroupCountText.value}：所有分组的全部线索数`
  const scopeLabel = resolvedScope.value === 'history' ? '历史线索数' : '当前可用线索数'
  return `${allGroupCountText.value}：所有分组的${scopeLabel} / 全部线索数`
})

onMounted(() => videoGroupStore.load())
</script>

<style scoped>
.group-option { display: flex; width: 100%; align-items: center; justify-content: space-between; gap: 12px; }
.group-option-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; font-weight: 600; color: var(--vf-text-primary); }
.group-option-count { float: right; color: #7b8799; font-size: 12px; }
.group-tooltip-content { display: grid; gap: 4px; max-width: 300px; line-height: 1.5; }
.group-tooltip-content strong { color: var(--vf-text-primary); }
:global(.video-group-tooltip) { max-width: 340px; }
</style>
