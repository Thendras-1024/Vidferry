<template>
          <section v-if="showPage" class="agent-page">
            <div class="agent-panel">
              <div v-if="agentSessionId" class="agent-context-status">
                <el-button text size="small" class="agent-context-toggle" @click="agentContextDetailsVisible = !agentContextDetailsVisible">
                  {{ agentContextUsageLabel }} · {{ agentCurrentSession?.messageCount || 0 }} 条消息
                </el-button>
                <el-tooltip content="压缩上下文" placement="bottom">
                  <el-button text circle size="small" aria-label="压缩上下文" :loading="agentCompaction.state === 'running'" @click="compactCurrentAgentSession">
                    <el-icon><RefreshRight /></el-icon>
                  </el-button>
                </el-tooltip>
              </div>
              <div v-if="agentContextDetailsVisible && agentContextStats" class="agent-context-details">
                <span>预估输入 {{ agentContextStats.estimatedInputTokens }} tokens</span>
                <span>最近实际 {{ agentContextStats.lastPromptTokens || '暂无' }} tokens</span>
                <span>摘要覆盖至 #{{ agentContextStats.summaryThroughId || 0 }}</span>
                <span>冷区 {{ agentContextStats.coldTurnCount || 0 }} 回合 · 阈值 {{ agentContextStats.compactionTriggerTokens }} tokens</span>
              </div>
              <div v-if="agentCompaction.state !== 'idle'" class="agent-compaction-activity" :class="`is-${agentCompaction.state}`" aria-live="polite">
                <el-icon v-if="agentCompaction.state === 'running'" class="is-loading"><Loading /></el-icon>
                <span>{{ agentCompaction.message }}</span>
                <small>{{ agentCompactionElapsedSeconds }} 秒</small>
              </div>
              <div ref="agentMessagesRef" class="agent-messages" :class="{ 'is-empty': agentMessages.length === 0 && !agentSessionReadonly }" @scroll.passive="handleAgentMessagesScroll">
                <div v-if="!agentSessionReadonly && agentMessages.length === 0" class="agent-quick-panel">
                  <h2 class="agent-empty-title">有什么我能帮你的吗？</h2>
                  <div class="agent-quick-actions">
                    <el-button v-for="question in agentQuickQuestions" :key="question" size="small" plain @click="sendAgentMessage(question)">{{ question }}</el-button>
                  </div>
                </div>
                <div v-if="agentOlderMessagesLoading" class="agent-older-loading" aria-live="polite">
                  <el-icon class="is-loading"><Loading /></el-icon><span>正在加载更早消息</span>
                </div>
                <div v-for="message in agentMessages" :key="message.id" class="agent-message" :class="`is-${message.role}`">
                  <div class="agent-message-role">
                    <img v-if="message.role === 'assistant'" :src="agentAvatarUrl" alt="Evelyn 头像">
                    <span>{{ message.role === 'user' ? '你' : 'Evelyn' }}</span>
                  </div>
                  <div class="agent-message-content">
                    <div v-if="message.thinking" class="agent-thinking" aria-live="polite">
                      <el-icon class="agent-thinking-icon is-loading"><Loading /></el-icon><span>{{ message.statusMessage || '正在思考' }}</span>
                  </div>
                  <AgentProcessBlocks v-if="message.role === 'assistant'" :blocks="message.processBlocks || []" :duration-ms="message.durationMs || 0" />
                  <div v-if="message.content || message.isTyping" class="agent-final-answer"><span>{{ message.content }}</span><span v-if="message.isTyping" class="agent-typing-caret" aria-hidden="true">▍</span></div>
                  </div>
                  <AgentTaskPlan :task-plan="message.taskPlan" :visible="message.taskPlanVisible !== false" />
                  <AgentApprovalDialog
                    v-if="message.approvalRequest && isCurrentAgentApproval(message)"
                    :request="message.approvalRequest"
                    :submitting="message.approvalSubmitting"
                    @resolve="resolveAgentApproval(message, $event)"
                  />
                  <AgentVideoStatusCard
                    v-for="card in (message.cards || []).filter(item => item.type === 'video_status')"
                    :key="`${message.id}-${card.cardId}`"
                    :card="card"
                    :selection="agentVideoSelectionForCard(card)"
                    :loading="agentLoading"
                    @update:selection="updateAgentVideoSelection"
                    @page="loadAgentVideoStatusCardPage(message, card, $event)"
                  />
                  <AgentResultCard v-for="card in (message.cards || []).filter(item => item.type !== 'video_status' && !(message.importProposal && ['youtube_candidate', 'youtube_candidates'].includes(item.type)))" :key="`${message.id}-${card.type}-${card.title}`" :card="card" @select-video="selectAgentVideoCard" />
                  <AgentCopywritingProposal
                    v-if="message.copywritingProposal"
                    :proposal="message.copywritingProposal"
                    :session-id="agentSessionId"
                    :readonly="agentSessionReadonly"
                    @update="updateAgentCopywritingProposal(message, $event)"
                    @saved="handleAgentCopywritingSaved(message, $event)"
                  />
                  <section v-if="message.importProposal" class="agent-proposal">
                    <div class="agent-proposal-title">
                      <span>待确认线索 · {{ message.importProposal.groupName || '未分类' }}</span><strong>{{ message.importProposal.items?.length || 0 }}</strong>
                    </div>
                    <p v-if="message.importProposal.status === 'pending'" class="agent-proposal-expiry">确认有效期为 30 分钟；后端重启后，仍可在剩余有效时间内继续确认。</p>
                    <el-checkbox-group v-if="message.importProposal.status === 'pending'" v-model="message.selectedCandidateIds" class="agent-proposal-list">
                      <el-checkbox v-for="item in message.importProposal.items || []" :key="item.id" :value="item.id" class="agent-proposal-item">
                        <span class="agent-proposal-copy">
                          <strong>{{ item.translatedTitle || item.title }}</strong>
                          <small v-if="item.translatedTitle && item.originalTitle !== item.translatedTitle">原视频标题：{{ item.originalTitle }}</small>
                          <small>{{ [item.channel, item.duration].filter(Boolean).join(' · ') }}</small>
                        </span>
                        <span v-if="videoGroupStore.groups.length" class="agent-proposal-group-label">导入到：</span>
                        <VideoGroupSelect
                          v-if="videoGroupStore.groups.length"
                          v-model="message.importGroupAssignments[item.id]"
                          size="small"
                          class="agent-proposal-group"
                          @click.stop
                          @mousedown.stop
                        />
                      </el-checkbox>
                    </el-checkbox-group>
                    <el-checkbox-group v-else-if="message.importProposal.status === 'confirmed'" v-model="message.selectedCandidateIds" class="agent-proposal-list is-readonly">
                      <el-checkbox v-for="item in message.importProposal.items || []" :key="item.id" :value="item.id" disabled class="agent-proposal-item">
                        <el-tooltip v-if="item.metadataScore !== undefined" :content="candidateMetadataScoreHint(item)" placement="top" :show-after="300">
                          <small class="candidate-metadata-score">同批热度 {{ item.metadataScore }}/100</small>
                        </el-tooltip>
                        <span class="agent-proposal-copy">
                          <strong>{{ item.translatedTitle || item.title }}</strong>
                          <small v-if="item.translatedTitle && item.originalTitle !== item.translatedTitle">原视频标题：{{ item.originalTitle }}</small>
                          <small>{{ [item.channel, item.duration].filter(Boolean).join(' · ') }}</small>
                        </span>
                        <small class="agent-proposal-group-readonly">导入到：{{ item.groupName || message.importProposal.groupName || '未分类' }}</small>
                      </el-checkbox>
                    </el-checkbox-group>
                    <el-checkbox-group v-if="message.importProposal.status === 'pending' && message.importProposal.requiresTargets" v-model="message.selectedImportAccountIds" class="agent-proposal-targets" @change="normalizeImportAccountSelection(message)">
                      <el-checkbox v-for="account in message.importProposal.availableAccounts || []" :key="account.id" :value="account.id">{{ account.platformName }} · {{ account.name }}</el-checkbox>
                    </el-checkbox-group>
                    <el-checkbox-group v-else-if="message.importProposal.status === 'confirmed' && message.importProposal.requiresTargets" v-model="message.selectedImportAccountIds" class="agent-proposal-targets is-readonly">
                      <el-checkbox v-for="account in message.importProposal.availableAccounts || []" :key="account.id" :value="account.id" disabled>{{ account.platformName }} · {{ account.name }}</el-checkbox>
                    </el-checkbox-group>
                    <el-date-picker v-if="message.importProposal.status === 'pending' && message.importProposal.requiresSchedule" v-model="message.importScheduledAt" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" placeholder="选择定时发布时间" class="agent-proposal-schedule" />
                    <el-date-picker v-else-if="message.importProposal.status === 'confirmed' && message.importProposal.requiresSchedule" v-model="message.importScheduledAt" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" class="agent-proposal-schedule" disabled />
                    <p v-if="message.importProposal.status === 'pending' && message.importProposal.scheduleNotice" class="agent-proposal-result">{{ message.importProposal.scheduleNotice }}</p>
                    <div v-if="message.importProposal.requiresProcessingOptions" class="agent-processing-options" :class="{ 'is-readonly': message.importProposal.status !== 'pending' }">
                      <span>处理选项</span>
                      <label class="agent-processing-option">
                        <el-switch v-model="message.importProcessingOptions.watermarkEnabled" size="small" :aria-label="`水印：${message.importProcessingOptions.watermarkEnabled ? '开启' : '关闭'}`" :disabled="message.importProposal.status !== 'pending'" />
                        <span>水印：{{ message.importProcessingOptions.watermarkEnabled ? '开启' : '关闭' }}</span>
                      </label>
                      <label class="agent-processing-option">
                        <el-switch v-model="message.importProcessingOptions.commentBurnEnabled" size="small" :aria-label="`评论烧制：${message.importProcessingOptions.commentBurnEnabled ? '开启' : '关闭'}`" :disabled="message.importProposal.status !== 'pending'" />
                        <span>评论烧制：{{ message.importProcessingOptions.commentBurnEnabled ? '开启' : '关闭' }}</span>
                      </label>
                    </div>
                    <div v-if="message.candidateAnalysisProposal" class="candidate-analysis-panel">
                      <p>音频深度分析会结合公开元数据与字幕结构；只下载临时音频，不导入或下载完整视频。</p>
                      <div v-if="message.candidateAnalysisProposal.status === 'pending'" class="agent-proposal-action">
                        <el-button size="small" :loading="message.analyzingCandidates" :disabled="!canConfirmCandidateAnalysis(message)" @click="confirmCandidateAnalysis(message)">
                          深度分析所选 {{ (message.selectedCandidateIds || []).length }} 条
                        </el-button>
                      </div>
                      <p v-else-if="message.candidateAnalysisProposal.status === 'expired'" class="agent-proposal-result">该候选分析确认已失效，请重新检索。</p>
                      <div v-for="task in message.candidateAnalysisProposal.analysisJobs || []" :key="task.id" class="candidate-analysis-result">
                        <strong>{{ task.title || task.videoId }}</strong>
                        <span v-if="task.result?.score !== undefined">传播潜力 {{ task.result.score }}/100 · 内容 {{ task.result.contentScore }}/100 · 置信度{{ task.result.confidence }}</span>
                        <span v-else>{{ task.message || '等待分析' }}</span>
                        <small v-if="task.result?.summary">{{ task.result.summary }}</small>
                        <small v-else-if="task.errorReason" class="is-error">{{ task.errorReason }}</small>
                      </div>
                      <p v-if="message.candidateAnalysisResult" class="agent-proposal-result">{{ message.candidateAnalysisResult }}</p>
                    </div>
                    <div v-if="message.importProposal.status === 'pending'" class="agent-proposal-action">
                      <el-button type="primary" size="small" :loading="message.importing" :disabled="!canConfirmAgentImport(message)" @click="confirmAgentImport(message)">
                        确认{{ message.importProposal.actionLabel || '导入' }} {{ (message.selectedCandidateIds || []).length }} 个线索
                      </el-button>
                    </div>
                    <p v-else-if="message.importProposal.status === 'expired'" class="agent-proposal-result">此导入确认已超过 30 分钟有效期，尚未导入任何视频。请重新发送原链接或重新检索，系统会生成新的确认卡片。</p>
                    <p v-if="message.importResult" class="agent-proposal-result">{{ message.importResult }}</p>
                  </section>
                  <section v-if="message.executionProposal" class="agent-proposal">
                    <div class="agent-proposal-title"><span>待确认操作</span><strong>{{ message.executionProposal.actionLabel }}</strong></div>
                    <el-checkbox-group v-if="message.executionProposal.status === 'pending'" v-model="message.selectedExecutionVideoIds" class="agent-proposal-list agent-execution-video-list">
                      <el-checkbox v-for="video in message.executionProposal.videos || []" :key="video.id" :value="video.id" class="agent-proposal-item">
                        <span class="agent-proposal-copy">
                          <strong>{{ video.chineseTitle || video.title || video.originalTitle || video.id }}</strong>
                          <small>原视频标题：{{ video.originalTitle || video.title || '未知' }}</small>
                          <small>{{ [video.channel, video.duration].filter(Boolean).join(' · ') }}</small>
                        </span>
                      </el-checkbox>
                    </el-checkbox-group>
                    <el-checkbox-group v-else-if="message.executionProposal.status === 'confirmed'" v-model="message.selectedExecutionVideoIds" class="agent-proposal-list agent-execution-video-list is-readonly">
                      <el-checkbox v-for="video in (message.executionProposal.videos || []).filter(item => (message.executionProposal.selectedIds || message.executionProposal.videoIds || []).includes(item.id))" :key="video.id" :value="video.id" disabled class="agent-proposal-item">
                        <span class="agent-proposal-copy">
                          <strong>{{ video.chineseTitle || video.title || video.originalTitle || video.id }}</strong>
                          <small>原视频标题：{{ video.originalTitle || video.title || '未知' }}</small>
                          <small>{{ [video.channel, video.duration].filter(Boolean).join(' · ') }}</small>
                        </span>
                      </el-checkbox>
                    </el-checkbox-group>
                    <el-checkbox-group v-if="message.executionProposal.status === 'pending' && message.executionProposal.requiresTargets" v-model="message.selectedExecutionAccountIds" class="agent-proposal-targets" @change="normalizeExecutionAccountSelection(message)">
                      <el-checkbox v-for="account in message.executionProposal.availableAccounts || []" :key="account.id" :value="account.id" :disabled="(message.executionProposal.publishedPlatformTypes || []).includes(account.platformType)">{{ account.platformName }} · {{ account.name }}<small v-if="(message.executionProposal.publishedPlatformTypes || []).includes(account.platformType)">（已发布）</small></el-checkbox>
                    </el-checkbox-group>
                    <el-checkbox-group v-else-if="message.executionProposal.status === 'confirmed' && message.executionProposal.requiresTargets" v-model="message.selectedExecutionAccountIds" class="agent-proposal-targets is-readonly">
                      <el-checkbox v-for="account in message.executionProposal.availableAccounts || []" :key="account.id" :value="account.id" disabled>{{ account.platformName }} · {{ account.name }}</el-checkbox>
                    </el-checkbox-group>
                    <el-date-picker v-if="message.executionProposal.status === 'pending' && message.executionProposal.requiresSchedule" v-model="message.executionScheduledAt" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" placeholder="选择发布时间" class="agent-proposal-schedule" />
                    <el-date-picker v-else-if="message.executionProposal.status === 'confirmed' && message.executionProposal.requiresSchedule" v-model="message.executionScheduledAt" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" class="agent-proposal-schedule" disabled />
                    <AgentProcessingOptions
                      v-if="message.executionProposal.requiresProcessingOptions"
                      v-model="message.executionProcessingOptions"
                      :capabilities="message.executionProposal.processingOptionCapabilities"
                      :readonly="message.executionProposal.status !== 'pending'"
                    />
                    <div v-if="message.executionProposal.status === 'pending'" class="agent-proposal-action">
                      <el-button type="primary" size="small" :loading="message.executing" :disabled="!canConfirmAgentExecution(message)" @click="confirmAgentExecution(message)">
                        确认{{ message.executionProposal.actionLabel }}
                      </el-button>
                    </div>
                    <p v-else-if="message.executionProposal.status === 'expired'" class="agent-proposal-result">该确认已失效，请重新让 Agent 生成提案。</p>
                    <p v-if="message.executionResult" class="agent-proposal-result">{{ message.executionResult }}</p>
                  </section>
                  <section v-if="message.agentTasks?.length || message.workflowRun?.id" class="agent-task-progress">
                    <div class="agent-proposal-title">
                      <span>任务进度</span>
                      <div class="agent-workflow-controls">
                        <el-tag v-if="message.workflowRun?.status" size="small" effect="plain">工作流 {{ message.workflowRun.status }}</el-tag>
                        <el-button
                          v-if="workflowControlAction(message)"
                          size="small"
                          plain
                          :loading="Boolean(message.workflowControlling)"
                          @click="controlAgentWorkflow(message, workflowControlAction(message).action)"
                        >{{ workflowControlAction(message).label }}</el-button>
                        <el-button
                          v-if="message.workflowRun?.id && !['success', 'failed', 'cancelled'].includes(message.workflowRun.status)"
                          size="small"
                          text
                          :disabled="Boolean(message.workflowControlling)"
                          @click="controlAgentWorkflow(message, 'cancel')"
                        >取消</el-button>
                        <strong>{{ message.agentTasks?.length || 0 }}</strong>
                      </div>
                    </div>
                    <div v-for="task in message.agentTasks" :key="task.id" class="agent-task-progress-item">
                      <div><strong>{{ task.title || task.videoId || '视频任务' }}</strong><span>{{ agentWorkflowStageLabel(task) }} · {{ agentWorkflowStatusLabel(task) }}</span></div>
                      <el-progress :percentage="Math.max(0, Math.min(100, task.progress || 0))" :status="task.status === 'failed' || task.status === 'abnormal' ? 'exception' : task.status === 'success' ? 'success' : ''" :stroke-width="5" />
                      <p :class="{ 'is-error': task.errorReason || task.status === 'failed' || task.status === 'abnormal' }">{{ task.errorReason || task.message }}</p>
                      <div v-if="agentTaskNeedsPublishConfirmation(task)" class="agent-task-confirmation">
                        <span>内容存在发布风险，请确认是否继续发布。</span>
                        <el-button type="primary" size="small" :loading="task.confirming" @click="resolveAgentTaskPublishConfirmation(message, task, true)">继续发布</el-button>
                        <el-button size="small" :disabled="task.confirming" @click="resolveAgentTaskPublishConfirmation(message, task, false)">暂不发布</el-button>
                      </div>
                    </div>
                  </section>
                  <div v-if="message.actions?.length" class="agent-actions">
                    <el-button v-for="action in message.actions" :key="`${message.id}-${action.label}`" size="small" plain @click="confirmAgentAction(action)">{{ action.label }}</el-button>
                  </div>
                  <div v-if="showAgentMessageTools(message)" class="agent-message-tools">
                    <el-tooltip content="复制" placement="bottom">
                      <el-button text circle aria-label="复制消息" @click="copyAgentMessage(message)"><el-icon><DocumentCopy /></el-icon></el-button>
                    </el-tooltip>
                    <el-tooltip v-if="message.role === 'user' && !agentLoading" content="重试" placement="bottom">
                      <el-button text circle aria-label="重试问题" @click="prepareAgentRetry(message)"><el-icon><RefreshRight /></el-icon></el-button>
                    </el-tooltip>
                  </div>
                </div>
                <div v-if="agentMessages.length === 0 && agentSessionReadonly" class="agent-empty">
                  <el-icon><ChatDotRound /></el-icon><strong>开始一个新对话</strong><span>询问当前视频工作流、账号状态或发布进度。</span>
                </div>
              </div>
              <div class="agent-input">
                <div v-if="agentSessionReadonly" class="agent-readonly-note">此会话由飞书端继续对话；网页端仅可查看。</div>
                <div v-if="agentVideoContext" class="agent-video-context" :class="{ 'is-disabled': !agentIncludeVideoContext }">
                  <el-checkbox v-model="agentIncludeVideoContext">视频上下文</el-checkbox>
                  <span :title="agentVideoContext.title">{{ agentVideoContext.title || '未命名视频' }}</span>
                  <el-tag size="small" effect="plain">{{ agentVideoContext.publishedPlatforms?.length || 0 }} 个平台</el-tag>
                </div>
                <AgentVideoSelectionTray
                  v-if="agentVideoSelection.length"
                  :count="agentVideoSelection.length"
                  :videos="agentVideoSelectionItems"
                  :disabled="agentLoading || agentSessionReadonly"
                  @remove="removeAgentVideoSelection"
                  @clear="clearAgentVideoSelection"
                />
                <div class="agent-composer">
                  <el-input ref="agentInputRef" v-model="agentInput" type="textarea" :rows="3" :disabled="agentSessionReadonly" :placeholder="agentSessionReadonly ? '飞书会话仅可查看' : '询问视频采集、处理、素材或发布状态'" @input="limitAgentInput" @keydown="handleAgentInputKeydown" />
                  <el-button class="agent-send-button" type="primary" :loading="agentLoading" :disabled="agentSessionReadonly || !agentInput.trim()" circle aria-label="发送" @click="sendAgentMessage()">
                    <el-icon><Promotion /></el-icon>
                  </el-button>
                </div>
              </div>
            </div>
          </section>
    <el-drawer
      v-model="agentDrawerVisible"
      direction="rtl"
      size="min(1120px, 96vw)"
      class="agent-drawer"
      append-to-body
      @open="openAgentWorkbench"
    >
      <template #header>
        <div class="agent-drawer-header">
          <div>
            <span class="agent-drawer-kicker">PROJECT AGENT</span>
            <strong>Vidferry Agent</strong>
          </div>
          <el-tag size="small" effect="plain" :type="agentConfigWarning ? 'warning' : 'success'">
            受控操作
          </el-tag>
          <el-tooltip content="历史会话" placement="bottom">
            <el-button text circle title="历史会话" aria-label="历史会话" @click="openAgentHistory">
              <el-icon><Clock /></el-icon>
            </el-button>
          </el-tooltip>
          <el-tooltip content="管理长期记忆" placement="bottom">
            <el-button text circle aria-label="管理长期记忆" @click="emit('open-memory')"><el-icon><CollectionTag /></el-icon></el-button>
          </el-tooltip>
          <el-button text circle title="新建对话" aria-label="新建对话" @click="newAgentConversation">
            <el-icon><Plus /></el-icon>
          </el-button>
        </div>
      </template>
      <div class="agent-workbench">
        <aside class="agent-session-sidebar">
          <el-button class="agent-new-session" type="primary" plain @click="newAgentConversation">
            <el-icon><Plus /></el-icon>
            新对话
          </el-button>
          <AgentVideoSelectionTray
            v-if="agentVideoSelection.length"
            :count="agentVideoSelection.length"
            :videos="agentVideoSelectionItems"
            :disabled="agentLoading || agentSessionReadonly"
            @remove="removeAgentVideoSelection"
            @clear="clearAgentVideoSelection"
          />
          <el-input
            v-model="agentHistoryQuery"
            class="agent-session-search"
            clearable
            placeholder="搜索会话"
            @keyup.enter="loadAgentHistory"
            @clear="loadAgentHistory"
          >
            <template #prefix><el-icon><Search /></el-icon></template>
          </el-input>
          <el-radio-group v-model="agentHistorySource" class="agent-source-filter" size="small" @change="loadAgentHistory">
            <el-radio-button label="">全部</el-radio-button>
            <el-radio-button label="web">本地</el-radio-button>
            <el-radio-button label="feishu">手机</el-radio-button>
          </el-radio-group>
          <el-date-picker
            v-model="agentHistoryRange"
            class="agent-session-date"
            type="daterange"
            size="small"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            unlink-panels
            @change="loadAgentHistory"
          />
          <div class="agent-session-sidebar-title">
            <span>会话</span>
            <el-button text circle title="刷新会话" aria-label="刷新会话" :loading="agentHistoryLoading" @click="loadAgentHistory">
              <el-icon><RefreshRight /></el-icon>
            </el-button>
          </div>
          <el-scrollbar class="agent-session-list">
            <div v-if="!agentHistoryLoading && agentHistory.length === 0" class="agent-session-empty">暂无匹配会话</div>
            <div
              v-for="session in agentHistory"
              :key="session.id"
              class="agent-session-item"
              :class="{ 'is-current': session.id === agentSessionId }"
              @click="selectAgentSession(session)"
            >
              <div class="agent-session-item-main">
                <div class="agent-session-title-row">
                  <strong>{{ session.title || session.preview || 'Vidferry Agent' }}</strong>
                  <el-tag size="small" effect="plain" :type="session.source === 'feishu' ? 'success' : 'info'">
                    {{ session.source === 'feishu' ? '手机端' : '本地' }}
                  </el-tag>
                </div>
                <span>{{ session.preview || '暂无用户消息' }}</span>
                <small>{{ formatAgentSessionTime(session.updatedAt) }} · {{ session.messageCount || 0 }} 条</small>
              </div>
              <el-button text circle type="danger" title="删除会话" aria-label="删除会话" @click.stop="removeAgentSession(session)">
                <el-icon><Delete /></el-icon>
              </el-button>
            </div>
          </el-scrollbar>
        </aside>
        <div class="agent-panel">
        <div class="agent-context-card">
          <div class="agent-avatar">
            <img :src="agentAvatarUrl" alt="Evelyn 头像">
          </div>
          <div class="agent-context-copy">
            <strong>Evelyn</strong>
            <span>受控项目助手 · {{ agentContextLabel }} · {{ agentConfigWarning ? '等待视觉模型' : '在线' }}</span>
          </div>
          <el-tag size="small" effect="plain" :type="agentSessionSource === 'feishu' ? 'success' : 'info'">
            {{ agentSessionSourceLabel }}
          </el-tag>
        </div>
        <div v-if="agentSessionId" class="agent-context-status">
          <el-button text size="small" class="agent-context-toggle" @click="agentContextDetailsVisible = !agentContextDetailsVisible">
            {{ agentContextUsageLabel }} · {{ agentCurrentSession?.messageCount || 0 }} 条消息
          </el-button>
          <el-tooltip content="压缩上下文" placement="bottom">
            <el-button text circle size="small" aria-label="压缩上下文" :loading="agentCompaction.state === 'running'" @click="compactCurrentAgentSession">
              <el-icon><RefreshRight /></el-icon>
            </el-button>
          </el-tooltip>
        </div>
        <div v-if="agentContextDetailsVisible && agentContextStats" class="agent-context-details">
          <span>预估输入 {{ agentContextStats.estimatedInputTokens }} tokens</span>
          <span>最近实际 {{ agentContextStats.lastPromptTokens || '暂无' }} tokens</span>
          <span>摘要覆盖至 #{{ agentContextStats.summaryThroughId || 0 }}</span>
          <span>冷区 {{ agentContextStats.coldTurnCount || 0 }} 回合 · 阈值 {{ agentContextStats.compactionTriggerTokens }} tokens</span>
        </div>
        <div v-if="agentCompaction.state !== 'idle'" class="agent-compaction-activity" :class="`is-${agentCompaction.state}`" aria-live="polite">
          <el-icon v-if="agentCompaction.state === 'running'" class="is-loading"><Loading /></el-icon>
          <span>{{ agentCompaction.message }}</span>
          <small>{{ agentCompactionElapsedSeconds }} 秒</small>
        </div>
        <div v-if="!agentSessionReadonly" class="agent-quick-panel">
          <div class="agent-section-title">快捷问题</div>
          <div class="agent-quick-actions">
            <el-button
              v-for="question in agentQuickQuestions"
              :key="question"
              size="small"
              plain
              @click="sendAgentMessage(question)"
            >
              {{ question }}
            </el-button>
          </div>
        </div>
        <div ref="agentMessagesRef" class="agent-messages" @scroll.passive="handleAgentMessagesScroll">
          <div v-if="agentOlderMessagesLoading" class="agent-older-loading" aria-live="polite">
            <el-icon class="is-loading"><Loading /></el-icon>
            <span>正在加载更早消息</span>
          </div>
          <div
            v-for="message in agentMessages"
            :key="message.id"
            class="agent-message"
            :class="`is-${message.role}`"
          >
            <div class="agent-message-role">
              <img v-if="message.role === 'assistant'" :src="agentAvatarUrl" alt="Evelyn 头像">
              <span>{{ message.role === 'user' ? '你' : 'Evelyn' }}</span>
            </div>
            <div class="agent-message-content">
              <div v-if="message.thinking" class="agent-thinking" aria-live="polite">
                <el-icon class="agent-thinking-icon is-loading"><Loading /></el-icon>
                <span>{{ message.statusMessage || '正在思考' }}</span>
              </div>
              <AgentProcessBlocks v-if="message.role === 'assistant'" :blocks="message.processBlocks || []" :duration-ms="message.durationMs || 0" />
              <div v-if="message.content || message.isTyping" class="agent-final-answer"><span>{{ message.content }}</span><span v-if="message.isTyping" class="agent-typing-caret" aria-hidden="true">▍</span></div>
            </div>
            <AgentTaskPlan :task-plan="message.taskPlan" :visible="message.taskPlanVisible !== false" />
            <AgentVideoStatusCard
              v-for="card in (message.cards || []).filter(item => item.type === 'video_status')"
              :key="`${message.id}-${card.cardId}`"
              :card="card"
              :selection="agentVideoSelectionForCard(card)"
              :loading="agentLoading"
              @update:selection="updateAgentVideoSelection"
              @page="loadAgentVideoStatusCardPage(message, card, $event)"
            />
            <AgentResultCard v-for="card in (message.cards || []).filter(item => item.type !== 'video_status')" :key="`${message.id}-${card.type}-${card.title}`" :card="card" @select-video="selectAgentVideoCard" />
            <AgentCopywritingProposal
              v-if="message.copywritingProposal"
              :proposal="message.copywritingProposal"
              :session-id="agentSessionId"
              :readonly="agentSessionReadonly"
              @update="updateAgentCopywritingProposal(message, $event)"
              @saved="handleAgentCopywritingSaved(message, $event)"
            />
            <div v-if="message.actions?.length" class="agent-actions">
              <el-button v-for="action in message.actions" :key="`${message.id}-${action.label}`" size="small" plain @click="confirmAgentAction(action)">{{ action.label }}</el-button>
            </div>
            <div v-if="showAgentMessageTools(message)" class="agent-message-tools">
              <el-tooltip content="复制" placement="bottom">
                <el-button text circle aria-label="复制消息" @click="copyAgentMessage(message)">
                  <el-icon><DocumentCopy /></el-icon>
                </el-button>
              </el-tooltip>
              <el-tooltip v-if="message.role === 'user' && !agentLoading" content="重试" placement="bottom">
                <el-button text circle aria-label="重试问题" @click="prepareAgentRetry(message)">
                  <el-icon><RefreshRight /></el-icon>
                </el-button>
              </el-tooltip>
            </div>
          </div>
          <div v-if="agentMessages.length === 0" class="agent-empty">
            <el-icon><ChatDotRound /></el-icon>
            <strong>还没有对话</strong>
            <span>从一个快捷问题开始。</span>
          </div>
        </div>
        <div class="agent-input">
          <div v-if="agentSessionReadonly" class="agent-readonly-note">
            此会话由手机端继续对话；在飞书中发送消息或使用 /sessions、/use、/new 管理会话。
          </div>
          <div
            v-if="agentVideoContext"
            class="agent-video-context"
            :class="{ 'is-disabled': !agentIncludeVideoContext }"
          >
            <el-checkbox v-model="agentIncludeVideoContext">视频上下文</el-checkbox>
            <span :title="agentVideoContext.title">{{ agentVideoContext.title || '未命名视频' }}</span>
            <el-tag size="small" effect="plain">{{ agentVideoContext.publishedPlatforms?.length || 0 }} 个平台</el-tag>
          </div>
          <AgentVideoSelectionTray v-if="agentVideoSelection.length" :count="agentVideoSelection.length" :videos="agentVideoSelectionItems" :disabled="agentLoading || agentSessionReadonly" @remove="removeAgentVideoSelection" @clear="clearAgentVideoSelection" />
          <el-input
            ref="agentInputRef"
            v-model="agentInput"
            type="textarea"
            :rows="3"
            :disabled="agentSessionReadonly"
            :placeholder="agentSessionReadonly ? '手机端会话仅可查看' : (agentVideoContext && agentIncludeVideoContext ? '询问这个视频的发布或处理信息' : '例如：已处理但还没发布的视频有哪些？')"
            @input="limitAgentInput"
            @keydown="handleAgentInputKeydown"
          />
          <el-button type="primary" :loading="agentLoading" :disabled="agentSessionReadonly || !agentInput.trim()" @click="sendAgentMessage()">
            发送
          </el-button>
        </div>
      </div>
      </div>
    </el-drawer>
    <el-dialog
      v-model="agentHistoryVisible"
      title="历史会话"
      width="min(560px, calc(100vw - 32px))"
      append-to-body
    >
      <div class="agent-history-toolbar">
        <span>{{ agentHistoryLoading ? '正在读取' : `共 ${agentHistory.length} 个会话` }}</span>
        <div class="agent-history-filter">
          <el-date-picker
            v-model="agentHistoryRange"
            type="daterange"
            size="small"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            unlink-panels
            @change="loadAgentHistory"
          />
          <el-button text type="primary" :loading="agentHistoryLoading" @click="loadAgentHistory">刷新</el-button>
        </div>
      </div>
      <el-empty v-if="!agentHistoryLoading && agentHistory.length === 0" description="暂无历史会话" :image-size="72" />
      <el-scrollbar v-else max-height="420px">
        <div class="agent-history-list">
          <div
            v-for="session in agentHistory"
            :key="session.id"
            class="agent-history-item"
            :class="{ 'is-current': session.id === agentSessionId }"
            @click="selectAgentSession(session)"
          >
            <div class="agent-history-item-main">
              <strong>{{ session.title || session.preview || 'Vidferry Agent' }}</strong>
              <span>{{ session.preview || '暂无用户消息' }}</span>
            </div>
            <div class="agent-history-item-meta">
              <span>{{ formatAgentSessionTime(session.updatedAt) }}</span>
              <span>{{ session.messageCount || 0 }} 条消息</span>
            </div>
            <el-button
              text
              circle
              type="danger"
              title="删除会话"
              aria-label="删除会话"
              @click.stop="removeAgentSession(session)"
            >
              <el-icon><Delete /></el-icon>
            </el-button>
          </div>
        </div>
      </el-scrollbar>
    </el-dialog>
</template>
<script setup>
import { onMounted, reactive, toRefs } from 'vue'
import { ChatDotRound, Clock, CollectionTag, Delete, DocumentCopy, Loading, Plus, Promotion, RefreshRight, Search } from '@element-plus/icons-vue'
import AgentCopywritingProposal from '@/components/AgentCopywritingProposal.vue'
import AgentApprovalDialog from '@/components/AgentApprovalDialog.vue'
import AgentProcessingOptions from '@/components/AgentProcessingOptions.vue'
import AgentProcessBlocks from '@/components/AgentProcessBlocks.vue'
import AgentResultCard from '@/components/AgentResultCard.vue'
import AgentTaskPlan from '@/components/AgentTaskPlan.vue'
import AgentVideoStatusCard from '@/components/AgentVideoStatusCard.vue'
import AgentVideoSelectionTray from '@/components/AgentVideoSelectionTray.vue'
import VideoGroupSelect from '@/components/VideoGroupSelect.vue'
import { useVideoGroupStore } from '@/stores/videoGroup'

const props = defineProps({
  workspace: { type: Object, required: true },
  showPage: { type: Boolean, default: false },
  agentConfigWarning: { type: String, default: '' },
  agentAvatarUrl: { type: String, default: '/cat-avatars/4.jpg' },
  formatAgentSessionTime: { type: Function, required: true }
})
const emit = defineEmits(['open-memory'])
const videoGroupStore = useVideoGroupStore()
onMounted(() => { void videoGroupStore.load() })

const {
  agentDrawerVisible, agentLoading, agentInput, agentSessionId, agentMessages, agentMessagesRef,
  agentOlderMessagesLoading, agentHasOlderMessages, agentMessagesBeforeId, agentSessionRestoreLoading,
  agentInputRef, agentRetryContext, agentVideoContext, agentIncludeVideoContext, agentVideoSelection, agentVideoSelectionItems, agentHistoryVisible,
  agentHistoryLoading, agentHistory, agentHistoryRange, agentHistorySource, agentHistoryQuery,
  agentFiltersVisible, agentCurrentSession, agentContextStats, agentContextDetailsVisible, agentCompaction, agentContextUsageLabel, agentCompactionElapsedSeconds, agentSessionSource, agentSessionSourceLabel, agentSessionReadonly,
  agentQuickQuestions, workspaceTitle, currentAgentTitle, hasPendingAgentApproval, isCurrentAgentApproval, sortedAgentHistory, agentContextLabel, currentAgentContext, agentVideoSelectionForCard,
  scrollAgentMessages, loadOlderAgentMessages, handleAgentMessagesScroll, newAgentConversation, startAgentConversation,
  sendAgentMessage, limitAgentInput, selectAgentVideoCard, updateAgentVideoSelection, removeAgentVideoSelection, clearAgentVideoSelection, loadAgentVideoStatusCardPage, showAgentMessageTools, copyAgentMessage, loadAgentHistory, openAgentHistory, openAgentWorkbench,
  selectAgentSession, compactCurrentAgentSession, handleAgentSessionCommand, removeAgentSession, prepareAgentRetry, handleAgentInputKeydown,
  confirmAgentAction, resolveAgentApproval, handleAskAgentEvent,
  normalizeImportAccountSelection, canConfirmAgentImport, confirmAgentImport, canConfirmCandidateAnalysis, confirmCandidateAnalysis,
  normalizeExecutionAccountSelection, canConfirmAgentExecution, confirmAgentExecution,
  agentWorkflowStatusLabel, agentWorkflowStageLabel, agentTaskNeedsPublishConfirmation, resolveAgentTaskPublishConfirmation,
  workflowControlAction, controlAgentWorkflow,
  updateAgentCopywritingProposal, handleAgentCopywritingSaved,
} = toRefs(reactive(props.workspace))

const candidateMetadataScoreHint = item => {
  const signals = Array.isArray(item?.metadataSignals) ? item.metadataSignals.filter(Boolean) : []
  return ['仅用于本次候选排序，不代表题材整体热度。', ...signals].join('；')
}

</script>

<style scoped>
.agent-typing-caret {
  display: inline-block;
  margin-left: 2px;
  animation: agent-typing-blink 0.9s steps(1, end) infinite;
}

@keyframes agent-typing-blink {
  50% { opacity: 0; }
}

.agent-proposal {
  margin-top: 10px;
  padding: 10px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  background: var(--el-fill-color-blank);
}

.agent-proposal-title {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
  font-size: 13px;
}

.agent-proposal-list,
.agent-proposal-targets {
  display: grid;
  gap: 6px;
  margin: 8px 0;
}

.agent-proposal-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
  height: auto;
  padding: 5px 0;
  min-width: 0;
}

.agent-proposal-item :deep(.el-checkbox__label) {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  flex: 1;
  min-width: 0;
  padding-left: 6px;
  white-space: normal;
}

.agent-proposal-item :deep(.el-checkbox__input) { margin-top: 2px; }

.agent-proposal-copy {
  display: grid;
  flex: 1;
  min-width: 0;
  gap: 2px;
}

.agent-proposal-copy strong,
.agent-proposal-copy small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-proposal-copy small,
.agent-proposal-result {
  color: var(--el-text-color-secondary);
}
.agent-proposal-expiry { margin: -2px 0 8px; color: var(--el-text-color-secondary); font-size: 12px; }
.agent-proposal-group-label { align-self: center; color: var(--el-text-color-secondary); white-space: nowrap; }
.agent-proposal-group { width: 140px; max-width: 140px; margin-left: auto; flex: 0 0 140px; }
.agent-proposal-group-readonly { color: var(--el-text-color-secondary); white-space: nowrap; }

@media (max-width: 680px) {
  .agent-proposal-item :deep(.el-checkbox__label) { flex-wrap: wrap; }
  .agent-proposal-group-label { margin-left: 26px; }
  .agent-proposal-group { margin-left: 0; }
}

.agent-execution-video-list .agent-proposal-item {
  align-items: flex-start;
  height: auto;
  min-height: 0;
  padding: 3px 0;
  white-space: normal;
}

.agent-execution-video-list :deep(.el-checkbox__label) {
  display: block;
  flex: 1;
  min-width: 0;
  white-space: normal;
}

.agent-execution-video-list .agent-proposal-copy {
  width: 100%;
  gap: 4px;
}

.agent-execution-video-list .agent-proposal-copy strong,
.agent-execution-video-list .agent-proposal-copy small {
  overflow: visible;
  text-overflow: clip;
  white-space: normal;
  overflow-wrap: anywhere;
  line-height: 1.45;
}

.agent-proposal-result {
  margin: 0 0 8px;
  font-size: 12px;
}

.agent-proposal-schedule {
  width: 100%;
  margin: 0 0 8px;
}

.agent-processing-options {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin: 0 0 8px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.agent-processing-options > span {
  min-width: 52px;
}

.agent-processing-option {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}

.agent-processing-option > span {
  min-width: 76px;
}

.candidate-metadata-score {
  color: var(--el-color-primary);
  white-space: nowrap;
}

.is-readonly {
  opacity: 0.7;
}

.agent-proposal-action {
  display: flex;
  width: 100%;
}

.candidate-analysis-panel {
  display: grid;
  gap: 8px;
  margin: 8px 0;
}

.candidate-analysis-panel > p,
.candidate-analysis-result small {
  margin: 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.candidate-analysis-result {
  display: grid;
  gap: 3px;
  padding: 7px 0;
  border-top: 1px solid var(--el-border-color-lighter);
  font-size: 12px;
}

.candidate-analysis-result strong,
.candidate-analysis-result span,
.candidate-analysis-result small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.candidate-analysis-result .is-error {
  color: var(--el-color-danger);
}

.agent-task-progress {
  display: grid;
  gap: 8px;
  margin-top: 10px;
  padding: 10px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
}

.agent-task-progress-item {
  display: grid;
  gap: 5px;
}

.agent-workflow-controls {
  display: flex;
  align-items: center;
  gap: 6px;
}

.agent-task-progress-item > div {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  min-width: 0;
  font-size: 12px;
}

.agent-task-progress-item strong,
.agent-task-progress-item span,
.agent-task-progress-item p {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-task-confirmation {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 6px;
  color: var(--el-color-warning-dark-2);
  font-size: 12px;
}

.agent-task-confirmation > span {
  flex: 1 1 100%;
  overflow: visible;
  text-overflow: clip;
  white-space: normal;
}

.agent-task-progress-item span,
.agent-task-progress-item p {
  margin: 0;
  color: var(--el-text-color-secondary);
}

.agent-task-progress-item p.is-error {
  color: var(--el-color-danger);
}
</style>
