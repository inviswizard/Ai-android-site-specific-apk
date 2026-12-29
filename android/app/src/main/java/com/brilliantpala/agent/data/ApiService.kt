package com.brilliantpala.agent.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.isActive
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query
import java.io.IOException
import java.util.concurrent.TimeUnit

val apiJson: Json = Json {
    ignoreUnknownKeys = true
    isLenient = true
    encodeDefaults = true
}

/**
 * REST surface of the BrilliantPala backend (backend/app/api/routes.py).
 * Provider API keys never live here — they stay on the backend (see Settings screen).
 */
interface ApiService {
    @GET("healthz") suspend fun health(): Map<String, String>

    @GET("models") suspend fun models(@Query("refresh") refresh: Boolean = false): List<ModelInfo>

    @POST("agent/run") suspend fun runAgent(@Body body: AgentRunWire): AgentRunResponse
    @GET("agent") suspend fun listTasks(): List<AgentListItem>
    @GET("agent/{taskId}") suspend fun taskState(@Path("taskId") taskId: String): AgentStateWire
    @POST("agent/{taskId}/cancel") suspend fun cancel(@Path("taskId") taskId: String): OkWire
    @POST("agent/{taskId}/pause") suspend fun pause(@Path("taskId") taskId: String): OkWire
    @POST("agent/{taskId}/resume") suspend fun resume(@Path("taskId") taskId: String): OkWire
    @POST("agent/{taskId}/approve") suspend fun approve(@Path("taskId") taskId: String, @Body body: ApproveWire): OkWire

    @POST("research") suspend fun research(@Body body: ResearchWire): ResearchResponseWire

    @POST("browser/crawl") suspend fun crawl(@Body body: CrawlWire): CrawlResponseWire

    @POST("github/connect") suspend fun githubConnect(@Body body: GitHubConnectWire): Map<String, String>
    @GET("github/repositories") suspend fun githubRepos(@Query("limit") limit: Int = 30): GitHubReposWire
    @GET("github/file") suspend fun githubFile(
        @Query("repo") repo: String, @Query("path") path: String, @Query("ref") ref: String? = null
    ): GitHubFileWire
    @GET("github/pull-requests") suspend fun githubPrs(@Query("repo") repo: String): Map<String, List<JsonElementHolder>>

    @GET("skills") suspend fun skills(): SkillsWire
    @POST("skills/import") suspend fun importSkill(@Body body: SkillImportWire): SkillWire
    @DELETE("skills/{id}") suspend fun deleteSkill(@Path("id") id: String): Map<String, Boolean>

    @GET("plugins") suspend fun plugins(): PluginsWire
    @GET("plugins/mcp") suspend fun mcpStatus(): McpStatusWire
    @POST("plugins/mcp/connect") suspend fun mcpConnect(@Body body: McpConnectWire): McpConnectionWire
    @POST("plugins/mcp/{name}/disconnect") suspend fun mcpDisconnect(@Path("name") name: String): OkWire

    @GET("memory") suspend fun memoryList(@Query("type") type: String? = null): MemoryListWire
    @POST("memory") suspend fun memoryStore(@Body body: MemoryWriteWire): MemoryItemWire
    @POST("memory/search") suspend fun memorySearch(@Body body: MemorySearchRequest): MemorySearchWire
    @DELETE("memory/{id}") suspend fun memoryDelete(@Path("id") id: String): Map<String, Boolean>

    @POST("benchmark") suspend fun benchmark(@Body body: BenchmarkWire): kotlinx.serialization.json.JsonObject
}

/** PR list payloads are rendered generically; keep a loose holder type. */
@kotlinx.serialization.Serializable
data class JsonElementHolder(val number: Int = 0, val title: String = "", val state: String = "")

/** OkHttp client shared by Retrofit and the raw SSE readers below. */
object HttpClients {
    val okHttp: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.SECONDS) // long-lived SSE streams: no read timeout
        .writeTimeout(30, TimeUnit.SECONDS)
        .build()

    fun api(baseUrl: String): ApiService {
        val base = if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/"
        return Retrofit.Builder()
            .baseUrl(base)
            .client(okHttp)
            .addConverterFactory(apiJson.asConverterFactory("application/json".toMediaType()))
            .build()
            .create(ApiService::class.java)
    }
}

/**
 * Server-Sent Events reader. The backend emits `data: {json}\n\n` frames; each non-empty
 * payload is handed to [onPayload] as raw JSON text. Cancelling the collecting coroutine
 * closes the HTTP call, which is how Stop works for chat and agent streams.
 */
fun sseFlow(url: String, jsonBody: String?): Flow<String> = flow {
    val requestBuilder = Request.Builder().url(url).header("Accept", "text/event-stream")
    if (jsonBody != null) {
        requestBuilder.post(jsonBody.toRequestBody("application/json".toMediaType()))
    }
    val call = HttpClients.okHttp.newCall(requestBuilder.build())
    try {
        call.execute().use { response ->
            if (!response.isSuccessful) throw IOException("HTTP ${response.code} from $url")
            val reader = response.body?.source() ?: throw IOException("Empty response body")
            while (currentCoroutineContext().isActive) {
                val line = reader.readUtf8Line() ?: break
                if (line.startsWith("data:")) {
                    val payload = line.removePrefix("data:").trim()
                    if (payload.isNotEmpty()) emit(payload)
                }
            }
        }
    } finally {
        call.cancel()
    }
}.flowOn(Dispatchers.IO)

/** Stream a chat completion from POST /chat as parsed events. */
fun chatStream(baseUrl: String, request: ChatWireRequest): Flow<ChatStreamEvent> = flow {
    val body = apiJson.encodeToString(ChatWireRequest.serializer(), request)
    sseFlow("$baseUrl/chat", body).collect { payload ->
        val obj = runCatching { apiJson.parseToJsonElement(payload).jsonObject }.getOrNull() ?: return@collect
        fun str(key: String) = obj[key]?.jsonPrimitive?.contentOrNull() ?: ""
        emit(
            ChatStreamEvent(
                type = str("type"),
                delta = str("content").ifEmpty { str("delta") },
                tool = str("tool"),
                finishReason = obj["finish_reason"]?.jsonPrimitive?.contentOrNull()
            )
        )
    }
}

/** Subscribe to GET /agent/{id}/events (replayed history + live events until stream_end). */
fun agentEventStream(baseUrl: String, taskId: String): Flow<AgentEventWire> = flow {
    sseFlow("$baseUrl/agent/$taskId/events", null).collect { payload ->
        val obj = runCatching { apiJson.parseToJsonElement(payload).jsonObject }.getOrNull() ?: return@collect
        val type = obj["type"]?.jsonPrimitive?.contentOrNull() ?: ""
        val data = mutableMapOf<String, String>()
        obj["data"]?.let { el ->
            runCatching {
                el.jsonObject.forEach { (k, v) ->
                    data[k] = when (v) {
                        is kotlinx.serialization.json.JsonObject -> v.toString()
                        is kotlinx.serialization.json.JsonArray -> v.joinToString("\n") { it.jsonPrimitive.content }
                        is kotlinx.serialization.json.JsonPrimitive -> v.content
                        else -> v.toString()
                    }
                }
            }
        }
        // flat events (research_done etc.) also carry fields at top level
        obj.forEach { (k, v) -> if (k != "type" && k != "data") data.putIfAbsent(k, runCatching { v.jsonPrimitive.content }.getOrDefault(v.toString())) }
        emit(AgentEventWire(type = type, data = data, raw = payload))
        if (type == "stream_end") return@collect
    }
}

private fun kotlinx.serialization.json.JsonPrimitive?.contentOrNull(): String? =
    this?.let { if (it.isString) it.content else it.content }
