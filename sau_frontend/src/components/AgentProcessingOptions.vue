<template>
  <section class="agent-processing-options" :class="{ 'is-readonly': readonly }">
    <div class="agent-processing-options-title">本次处理参数</div>
    <div class="agent-processing-options-grid">
      <section class="agent-processing-column">
        <h4>字幕与烧录</h4>
        <label>
          <span>处理版本</span>
          <el-select :model-value="options.processVersion" :disabled="readonly" @update:model-value="update('processVersion', $event)">
            <el-option label="处理版本一" value="translation_v1" />
            <el-option label="处理版本二" value="editing_v1" />
          </el-select>
        </label>
        <label>
          <span>字幕模式</span>
          <el-select :model-value="options.subtitleMode" :disabled="readonly" @update:model-value="update('subtitleMode', $event)">
            <el-option label="自动适配" value="auto" />
            <el-option label="强制烧录" value="force_burn" />
            <el-option label="保留原字幕" value="original" />
          </el-select>
        </label>
        <label>
          <span>字幕语言</span>
          <el-select :model-value="options.subtitleLanguage" :disabled="readonly || isOriginalSubtitle" @update:model-value="update('subtitleLanguage', $event)">
            <el-option v-for="item in subtitleLanguages" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </label>
        <label>
          <span>烧录预设</span>
          <el-select :model-value="options.burnProfile" :disabled="readonly" @update:model-value="update('burnProfile', $event)">
            <el-option label="稳定" value="stable" />
            <el-option label="快速" value="fast" />
            <el-option label="2K" value="2k" />
          </el-select>
        </label>
        <label>
          <span>字幕字号</span>
          <el-select :model-value="options.subtitleSize" :disabled="readonly" @update:model-value="update('subtitleSize', $event)">
            <el-option label="标准" value="standard" />
            <el-option label="大号" value="large" />
            <el-option label="超大号" value="douyin" />
          </el-select>
        </label>
        <label>
          <span>翻译署名</span>
          <el-input :model-value="options.translatorLabel" :disabled="readonly || isOriginalSubtitle" maxlength="20" @update:model-value="update('translatorLabel', $event)" />
        </label>
      </section>
      <section class="agent-processing-column">
        <h4>画面与封面</h4>
        <label>
          <span>封面署名</span>
          <el-input :model-value="options.coverSignature" :disabled="readonly" maxlength="20" @update:model-value="update('coverSignature', $event)" />
        </label>
        <label class="agent-processing-toggle">
          <span>水印</span>
          <el-switch :model-value="options.watermarkEnabled" :disabled="readonly" @update:model-value="update('watermarkEnabled', $event)" />
        </label>
        <label v-if="options.watermarkEnabled">
          <span>水印文案</span>
          <el-input :model-value="options.watermarkText" :disabled="readonly" maxlength="16" @update:model-value="update('watermarkText', $event)" />
        </label>
        <label class="agent-processing-toggle">
          <span>高光片段</span>
          <el-switch :model-value="options.highlightIntroEnabled" :disabled="readonly" @update:model-value="update('highlightIntroEnabled', $event)" />
        </label>
        <label v-if="options.highlightIntroEnabled">
          <span>高光数量</span>
          <el-select :model-value="options.highlightCount" :disabled="readonly" @update:model-value="update('highlightCount', $event)">
            <el-option v-for="count in [1, 2, 3]" :key="count" :label="`${count} 条`" :value="count" />
          </el-select>
        </label>
        <label class="agent-processing-toggle">
          <span>封面片头</span>
          <el-switch :model-value="options.coverIntroEnabled" :disabled="readonly" @update:model-value="update('coverIntroEnabled', $event)" />
        </label>
      </section>
      <section class="agent-processing-column">
        <h4>审核与评论</h4>
        <label class="agent-processing-toggle">
          <span>广告风险审查</span>
          <el-switch :model-value="options.contentSafetyReviewEnabled" :disabled="readonly" @update:model-value="update('contentSafetyReviewEnabled', $event)" />
        </label>
        <label class="agent-processing-toggle">
          <span>评论烧制</span>
          <el-switch :model-value="options.commentBurnEnabled" :disabled="readonly || !canUseCommentBurn" @update:model-value="update('commentBurnEnabled', $event)" />
        </label>
        <label v-if="options.commentBurnEnabled && commentBurnAvailable">
          <span>评论数量</span>
          <el-select :model-value="options.commentBurnCount" :disabled="readonly" @update:model-value="update('commentBurnCount', $event)">
            <el-option v-for="count in commentBurnCounts" :key="count" :label="`${count} 条`" :value="count" />
          </el-select>
        </label>
        <label v-if="options.commentBurnEnabled && commentBurnAvailable">
          <span>评论翻译</span>
          <el-select :model-value="options.commentTranslationMode" :disabled="readonly" @update:model-value="update('commentTranslationMode', $event)">
            <el-option label="Google + LLM" value="google_llm" />
            <el-option label="Google 翻译" value="google" />
          </el-select>
        </label>
        <label class="agent-processing-toggle">
          <span>原字幕遮挡</span>
          <el-switch :model-value="options.subtitleMaskEnabled" :disabled="readonly || !canUseSubtitleMask" @update:model-value="update('subtitleMaskEnabled', $event)" />
        </label>
        <p v-if="!commentBurnAvailable" class="agent-processing-note">当前环境不支持评论烧制。</p>
        <p v-else-if="options.processVersion !== 'editing_v1'" class="agent-processing-note">评论烧制仅支持处理版本二。</p>
        <p v-if="!subtitleMaskAvailable || options.subtitleMode !== 'force_burn'" class="agent-processing-note">原字幕遮挡仅在强制烧录且环境支持时可用。</p>
      </section>
    </div>
  </section>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  modelValue: { type: Object, default: () => ({}) },
  capabilities: { type: Object, default: () => ({}) },
  readonly: { type: Boolean, default: false }
})

const emit = defineEmits(['update:modelValue'])

const subtitleLanguages = [
  { value: 'zh-CN', label: '中文' }, { value: 'en', label: '英文' },
  { value: 'ja', label: '日文' }, { value: 'ko', label: '韩文' },
  { value: 'es', label: '西班牙语' }, { value: 'fr', label: '法语' },
  { value: 'de', label: '德语' }, { value: 'ru', label: '俄语' }
]
const commentBurnCounts = [20, 25, 30, 35, 40, 45, 50]
const options = computed(() => props.modelValue || {})
const isOriginalSubtitle = computed(() => options.value.subtitleMode === 'original')
const commentBurnAvailable = computed(() => Boolean(props.capabilities?.commentBurnAvailable))
const subtitleMaskAvailable = computed(() => Boolean(props.capabilities?.subtitleMaskAvailable))
const canUseCommentBurn = computed(() => commentBurnAvailable.value && options.value.processVersion === 'editing_v1')
const canUseSubtitleMask = computed(() => subtitleMaskAvailable.value && options.value.subtitleMode === 'force_burn')

const update = (key, value) => {
  const next = { ...options.value, [key]: value }
  if (key === 'processVersion' && value !== 'editing_v1') next.commentBurnEnabled = false
  if (key === 'subtitleMode' && value !== 'force_burn') next.subtitleMaskEnabled = false
  emit('update:modelValue', next)
}
</script>

<style scoped>
.agent-processing-options {
  display: grid;
  gap: 8px;
  margin: 8px 0;
  padding: 10px 0 4px;
  border-top: 1px solid var(--el-border-color-lighter);
}

.agent-processing-options-title {
  font-size: 13px;
  font-weight: 600;
}

.agent-processing-options-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0;
}

.agent-processing-column {
  display: grid;
  align-content: start;
  gap: 8px;
  min-width: 0;
  padding: 0 12px;
}

.agent-processing-column + .agent-processing-column {
  border-left: 1px solid var(--el-border-color-lighter);
}

.agent-processing-column h4 {
  margin: 0 0 2px;
  color: var(--el-color-primary);
  font-size: 12px;
  font-weight: 600;
}

.agent-processing-column label {
  display: grid;
  gap: 4px;
  min-width: 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.agent-processing-column :deep(.el-select),
.agent-processing-column :deep(.el-input) {
  width: 100%;
}

.agent-processing-toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.agent-processing-note {
  margin: 0;
  padding-left: 7px;
  border-left: 2px solid var(--el-color-warning-light-5);
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.45;
}

.is-readonly {
  opacity: 0.72;
}

@media (max-width: 960px) {
  .agent-processing-options-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .agent-processing-column:nth-child(3) {
    margin-top: 10px;
    padding-top: 10px;
    border-top: 1px solid var(--el-border-color-lighter);
    border-left: 0;
  }
}

@media (max-width: 620px) {
  .agent-processing-options-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .agent-processing-column + .agent-processing-column {
    margin-top: 10px;
    padding-top: 10px;
    border-top: 1px solid var(--el-border-color-lighter);
    border-left: 0;
  }
}
</style>
