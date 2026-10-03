<template>
  <section class="agent-video-selection-tray" aria-label="已选视频">
    <header>
      <strong>已选 {{ count }} 个视频</strong>
      <el-button text size="small" :disabled="disabled" @click="$emit('clear')">清空</el-button>
    </header>
    <div class="agent-video-selection-items">
      <article v-for="video in videos" :key="video.id" class="agent-video-selection-item">
        <el-image v-if="video.thumbnail" :src="resolveAgentAssetUrl(video.thumbnail)" :alt="`${video.title || '视频'}封面`" fit="cover" class="agent-video-selection-cover">
          <template #error><div class="agent-video-selection-cover-fallback">暂无封面</div></template>
        </el-image>
        <div v-else class="agent-video-selection-cover is-empty">暂无封面</div>
        <div class="agent-video-selection-copy">
          <strong :title="video.title">{{ video.title || '未命名视频' }}</strong>
          <small>{{ [video.channel, video.duration].filter(Boolean).join(' · ') || '作者和时长未知' }}</small>
          <small>分组：{{ video.groupName || '未分组' }}</small>
        </div>
        <el-tooltip content="移除该视频" placement="top">
          <el-button class="agent-video-selection-remove" text circle size="small" :disabled="disabled" :aria-label="`移除视频：${video.title || video.id}`" @click="$emit('remove', video.id)">
            <el-icon><Close /></el-icon>
          </el-button>
        </el-tooltip>
      </article>
    </div>
  </section>
</template>

<script setup>
import { Close } from '@element-plus/icons-vue'
import { resolveAgentAssetUrl } from '@/utils/agentAssets'

defineProps({
  count: { type: Number, default: 0 },
  videos: { type: Array, default: () => [] },
  disabled: { type: Boolean, default: false }
})

defineEmits(['remove', 'clear'])
</script>

<style scoped>
.agent-video-selection-tray {
  display: grid;
  gap: 7px;
  margin-bottom: 8px;
  padding: 7px 8px 8px;
  border-left: 3px solid var(--el-color-primary);
  background: var(--el-color-primary-light-9);
  container-type: inline-size;
}

header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
}

.agent-video-selection-items {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: calc((100% - 30px) / 4);
  gap: 10px;
  min-width: 0;
  overflow-x: auto;
  overscroll-behavior-inline: contain;
  padding-bottom: 2px;
  scroll-snap-type: inline mandatory;
  scrollbar-width: thin;
}

.agent-video-selection-item {
  position: relative;
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr);
  align-items: center;
  gap: 7px;
  min-width: 0;
  min-height: 50px;
  padding: 4px 7px 4px 4px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 5px;
  background: var(--el-bg-color);
  scroll-snap-align: start;
}

.agent-video-selection-cover {
  width: 42px;
  height: 42px;
  border-radius: 4px;
  background: var(--el-fill-color-light);
}

.agent-video-selection-cover.is-empty,
.agent-video-selection-cover-fallback {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
  color: var(--el-text-color-placeholder);
  font-size: 9px;
  line-height: 1.2;
  text-align: center;
}

.agent-video-selection-copy {
  display: grid;
  min-width: 0;
  gap: 2px;
}

.agent-video-selection-copy strong,
.agent-video-selection-copy small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-video-selection-copy strong {
  padding-right: 14px;
  font-size: 12px;
}

.agent-video-selection-copy small {
  color: var(--el-text-color-secondary);
  font-size: 11px;
}

.agent-video-selection-remove {
  position: absolute;
  top: 1px;
  right: 1px;
  opacity: 0;
  transition: opacity 0.16s ease;
}

.agent-video-selection-item:hover .agent-video-selection-remove,
.agent-video-selection-item:focus-within .agent-video-selection-remove {
  opacity: 1;
}

@container (max-width: 640px) {
  .agent-video-selection-items {
    grid-auto-columns: minmax(210px, 82%);
  }
}
</style>
