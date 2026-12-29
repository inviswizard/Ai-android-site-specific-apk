package com.brilliantpala.agent.ui.chat

import android.app.Application
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AttachFile
import androidx.compose.material.icons.filled.Image
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Send
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import com.brilliantpala.agent.data.AppGraph
import com.brilliantpala.agent.data.ChatWireMessage
import com.brilliantpala.agent.data.ChatWireRequest
import com.brilliantpala.agent.data.chatStream
import com.brilliantpala.agent.ui.components.MarkdownText
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

data class UiMessage(val role: String, val content: String, val isError: Boolean = false)

class ChatViewModel(app: Application) : AndroidViewModel(app) {
    private val settings = AppGraph.settings(app)

    val messages = mutableStateOf<List<UiMessage>>(listOf(UiMessage("assistant", "Ask anything. I stream answers from your backend's NVIDIA models and cite sources.")))
    val isStreaming = mutableStateOf(false)
    val availableModels = mutableStateOf<List<String>>(emptyList())
    val selectedModel = mutableStateOf("")

    private var streamJob: Job? = null
    private var lastUserPrompt = ""

    init {
        viewModelScope.launch {
            selectedModel.value = settings.selectedModel.first()
            runCatching {
                val api = AppGraph.api(app, settings.backendUrl.first())
                availableModels.value = api.models().map { it.id }
            }
        }
    }

    fun send(prompt: String) {
        if (prompt.isBlank() || isStreaming.value) return
        lastUserPrompt = prompt
        messages.value = messages.value + UiMessage("user", prompt)
        streamAnswer(prompt)
    }

    fun regenerate() {
        if (lastUserPrompt.isBlank() || isStreaming.value) return
        messages.value = messages.value.dropLastWhile { it.role == "assistant" }
        streamAnswer(lastUserPrompt)
    }

    fun stop() {
        streamJob?.cancel()
        isStreaming.value = false
    }

    suspend fun persistModel(model: String) {
        selectedModel.value = model
        settings.setSelectedModel(model)
    }

    private fun streamAnswer(prompt: String) {
        isStreaming.value = true
        val history = messages.value.map { ChatWireMessage(it.role, it.content) }
        streamJob = viewModelScope.launch {
            val idx = messages.value.size
            messages.value = messages.value + UiMessage("assistant", "")
            try {
                val base = settings.backendUrl.first()
                val req = ChatWireRequest(
                    messages = history,
                    model = selectedModel.value.ifBlank { null }
                )
                chatStream(base, req).collect { ev ->
                    if (ev.type == "delta" && ev.delta.isNotEmpty()) {
                        val cur = messages.value.toMutableList()
                        if (idx < cur.size) {
                            cur[idx] = cur[idx].copy(content = cur[idx].content + ev.delta)
                            messages.value = cur
                        }
                    }
                }
            } catch (e: Exception) {
                if (e is kotlinx.coroutines.CancellationException) throw e
                val cur = messages.value.toMutableList()
                if (idx < cur.size) cur[idx] = cur[idx].copy(content = "Error: ${e.message}", isError = true)
                messages.value = cur
            } finally {
                isStreaming.value = false
            }
        }
    }
}

@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
fun ChatScreen(vm: ChatViewModel = viewModel()) {
    val context = LocalContext.current
    val listState = rememberLazyListState()
    var input by remember { mutableStateOf("") }
    val imageLauncher = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.GetContent()
    ) { uri ->
        // Attachments are composer placeholders in v1: show the file name; upload wiring hooks
        // here (backend accepts image input via vision models when provided as data URLs).
        uri?.let { input += " [attachment: ${it.lastPathSegment ?: "image"}]" }
    }

    LaunchedEffect(vm.messages.value.size) {
        val last = vm.messages.value.lastIndex
        if (last >= 0) listState.animateScrollToItem(last)
    }

    Column(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Chat", style = MaterialTheme.typography.headlineSmall)
            androidx.compose.material3.ExposedDropdownMenuBox(
                expanded = false,
                onExpandedChange = { }
            ) {
                // Simple model picker: button cycles; full list lives on the Models tab.
                Button(onClick = {
                    val models = vm.availableModels.value
                    if (models.isNotEmpty()) {
                        val cur = vm.selectedModel.value
                        val next = models[(models.indexOf(cur) + 1).coerceAtLeast(0) % models.size]
                        vm.viewModelScope.launch { vm.persistModel(next) }
                    }
                }) {
                    Text(vm.selectedModel.value.ifBlank { "Auto model" }, maxLines = 1)
                }
            }
            IconButton(onClick = { vm.regenerate() }, enabled = !vm.isStreaming.value) {
                Icon(Icons.Default.Refresh, contentDescription = "Regenerate")
            }
        }

        LazyColumn(
            state = listState,
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            items(vm.messages.value) { msg ->
                val mine = msg.role == "user"
                Card(
                    modifier = Modifier.fillMaxWidth(),
                    colors = CardDefaults.cardColors(
                        containerColor = if (mine) MaterialTheme.colorScheme.primaryContainer
                        else MaterialTheme.colorScheme.surface
                    )
                ) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text(
                            if (mine) "You" else "Assistant",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        MarkdownText(msg.content)
                    }
                }
            }
        }

        Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            IconButton(onClick = { imageLauncher.launch("image/*") }) {
                Icon(Icons.Default.Image, contentDescription = "Attach image")
            }
            IconButton(onClick = { imageLauncher.launch("*/*") }) {
                Icon(Icons.Default.AttachFile, contentDescription = "Attach file")
            }
            OutlinedTextField(
                value = input,
                onValueChange = { input = it },
                modifier = Modifier.weight(1f),
                placeholder = { Text("Message…") },
                maxLines = 4
            )
            if (vm.isStreaming.value) {
                IconButton(onClick = { vm.stop() }) {
                    Icon(Icons.Default.Stop, contentDescription = "Stop")
                }
            } else {
                IconButton(onClick = {
                    vm.send(input)
                    input = ""
                }, enabled = input.isNotBlank()) {
                    Icon(Icons.Default.Send, contentDescription = "Send")
                }
            }
        }
        Text(
            "Attachments appear in the prompt text in this build; multimodal upload is on the roadmap (vision models are routed by capability).",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
}
