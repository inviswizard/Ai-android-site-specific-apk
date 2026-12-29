package com.brilliantpala.agent.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement

/** DTOs mirror the backend's Pydantic schemas (backend/app/schemas.py) one-to-one. */

@Serializable
data class ModelInfo(
    val id: String,
    val vendor: String = "",
    @SerialName("display_name") val displayName: String = "",
    val description: String = "",
    @SerialName("context_window") val contextWindow: Int = 0,
    val capabilities: List<String> = emptyList(),
    val available: Boolean = true,
    val source: String = ""
)

@Serializable
data class ChatWireMessage(val role: String, val content: String = "")

@Serializable
data class ChatWireRequest(
    val messages: List<ChatWireMessage>,
    val model: String? = null,
    val stream: Boolean = true,
    val temperature: Double = 0.5,
    @SerialName("max_tokens") val maxTokens: Int = 4096,
    val tools: List<JsonElement>? = null,
    @SerialName("reasoning_effort") val reasoningEffort: String? = null
)

/** Parsed SSE payload from /chat: {"type":"delta"|"tool_call"|"done", ...} */
data class ChatStreamEvent(
    val type: String,
    val delta: String = "",
    val tool: String = "",
    val finishReason: String? = null
)

@Serializable
data class AgentRunWire(
    val task: String,
    @SerialName("task_id") val taskId: String? = null,
    val model: String? = null,
    val specialist: String? = null,
    @SerialName("max_iterations") val maxIterations: Int? = null,
    @SerialName("budget_tokens") val budgetTokens: Int? = null,
    @SerialName("require_approval") val requireApproval: Boolean = true,
    @SerialName("allow_tools") val allowTools: List<String>? = null,
    @SerialName("skill_id") val skillId: String? = null
)

@Serializable
data class AgentRunResponse(@SerialName("task_id") val taskId: String, val status: String = "")

@Serializable
data class AgentStateWire(
    @SerialName("task_id") val taskId: String = "",
    val task: String = "",
    val status: String = "",
    val model: String = "",
    val specialist: String? = null,
    val plan: List<String> = emptyList(),
    val iteration: Int = 0,
    @SerialName("max_iterations") val maxIterations: Int = 0,
    @SerialName("final_answer") val finalAnswer: String? = null,
    val error: String? = null,
    val usage: Map<String, Int> = emptyMap()
)

@Serializable
data class AgentListItem(
    @SerialName("task_id") val taskId: String,
    val status: String = "",
    val specialist: String? = null,
    val model: String = ""
)

/** Generic agent SSE event: type + free-form data map (status/plan/step/tool_call/tool_result/message/approval_required/error/done). */
data class AgentEventWire(
    val type: String,
    val data: Map<String, String> = emptyMap(),
    val raw: String = ""
)

@Serializable
data class ApproveWire(
    @SerialName("approval_id") val approvalId: String? = null,
    val approve: Boolean
)

@Serializable
data class ResearchWire(
    val question: String,
    @SerialName("max_sources") val maxSources: Int = 8,
    @SerialName("max_searches") val maxSearches: Int = 5,
    val stream: Boolean = false,
    val model: String? = null
)

@Serializable
data class CitationWire(val index: Int = 0, val url: String = "", val title: String = "")

@Serializable
data class ResearchResponseWire(
    val question: String = "",
    val answer: String = "",
    val citations: List<CitationWire> = emptyList(),
    val gaps: List<String> = emptyList()
)

@Serializable
data class CrawlWire(
    @SerialName("start_url") val startUrl: String,
    @SerialName("allowed_domain") val allowedDomain: String? = null,
    @SerialName("max_pages") val maxPages: Int = 50,
    @SerialName("max_depth") val maxDepth: Int = 3,
    @SerialName("include_paths") val includePaths: List<String> = emptyList(),
    @SerialName("exclude_paths") val excludePaths: List<String> = emptyList(),
    val concurrency: Int = 4,
    @SerialName("delay_seconds") val delaySeconds: Double = 0.5,
    val export: String = "markdown"
)

@Serializable
data class CrawlPageWire(
    val url: String = "", val title: String = "", val status: Int = 0,
    val challenge: Boolean = false, val depth: Int = 0
)

@Serializable
data class CrawlResponseWire(
    val format: String = "",
    val export: String = "",
    val pages: List<CrawlPageWire> = emptyList(),
    @SerialName("challenge_pages") val challengePages: List<String> = emptyList(),
    @SerialName("stopped_for_challenge") val stoppedForChallenge: Boolean = false
)

@Serializable
data class PluginToolWire(
    val name: String,
    val description: String = "",
    val category: String = "",
    @SerialName("permission_required") val permissionRequired: Boolean = false,
    @SerialName("input_schema") val inputSchema: JsonElement? = null
)

@Serializable
data class PluginsWire(val tools: List<PluginToolWire> = emptyList())

@Serializable
data class McpConnectionWire(
    val name: String = "", val transport: String = "", val status: String = "", val tools: List<String> = emptyList()
)

@Serializable
data class McpStatusWire(val connections: List<McpConnectionWire> = emptyList())

@Serializable
data class McpConnectWire(
    val name: String,
    val transport: String = "stdio",
    val command: String? = null,
    val args: List<String> = emptyList(),
    val env: Map<String, String> = emptyMap(),
    val url: String? = null,
    val headers: Map<String, String> = emptyMap()
)

@Serializable
data class MemoryItemWire(
    val id: String = "",
    val type: String = "",
    val content: String = "",
    val key: String? = null,
    val tags: List<String> = emptyList(),
    val created: Double = 0.0,
    val updated: Double = 0.0
)

@Serializable
data class MemoryListWire(val items: List<MemoryItemWire> = emptyList())

@Serializable
data class MemorySearchWire(val results: List<MemoryItemWire> = emptyList())

@Serializable
data class MemoryWriteWire(
    val type: String,
    val content: String,
    val key: String? = null,
    val tags: List<String> = emptyList()
)

@Serializable
data class MemorySearchRequest(val query: String, val type: String? = null, @SerialName("top_k") val topK: Int = 5)

@Serializable
data class GitHubRepoWire(@SerialName("full_name") val fullName: String, @SerialName("default_branch") val defaultBranch: String = "")

@Serializable
data class GitHubReposWire(val repos: List<GitHubRepoWire> = emptyList())

@Serializable
data class GitHubFileWire(val content: String = "")

@Serializable
data class GitHubConnectWire(@SerialName("auth_kind") val authKind: String = "pat", val token: String? = null)

@Serializable
data class OkWire(val ok: Boolean = true, val error: String? = null)

@Serializable
data class SkillWire(
    val id: String = "",
    val name: String = "",
    val description: String = "",
    val specialist: String? = null,
    @SerialName("allow_tools") val allowTools: List<String>? = null,
    val builtin: Boolean = false,
    @SerialName("system_prompt") val systemPrompt: String = ""
)

@Serializable
data class SkillsWire(val skills: List<SkillWire> = emptyList())

@Serializable
data class SkillImportWire(
    val name: String? = null,
    val content: String? = null,
    @SerialName("github_url") val githubUrl: String? = null
)

@Serializable
data class BenchmarkWire(
    val configs: List<String> = listOf("nvidia_baseline", "nvidia_full_harness"),
    @SerialName("include_opus") val includeOpus: Boolean = false,
    @SerialName("max_tasks") val maxTasks: Int? = null,
    val suite: String? = "default"
)
