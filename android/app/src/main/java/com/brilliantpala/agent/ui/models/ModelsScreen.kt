package com.brilliantpala.agent.ui.models

import android.app.Application
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import com.brilliantpala.agent.data.AppGraph
import com.brilliantpala.agent.data.ModelInfo
import com.brilliantpala.agent.ui.components.EmptyState
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

class ModelsViewModel(app: Application) : AndroidViewModel(app) {
    private val settings = AppGraph.settings(app)
    val models = mutableStateOf<List<ModelInfo>>(emptyList())
    val selected = mutableStateOf("")
    val error = mutableStateOf<String?>(null)
    val loading = mutableStateOf(false)

    init {
        viewModelScope.launch { selected.value = settings.selectedModel.first() }
        load(false)
    }

    fun load(refresh: Boolean) {
        loading.value = true
        viewModelScope.launch {
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                models.value = api.models(refresh)
                error.value = null
            } catch (e: Exception) {
                error.value = e.message
            } finally {
                loading.value = false
            }
        }
    }

    fun select(model: ModelInfo) {
        selected.value = model.id
        viewModelScope.launch { settings.setSelectedModel(model.id) }
    }

    fun clearSelection() {
        selected.value = ""
        viewModelScope.launch { settings.setSelectedModel("") }
    }
}

private val CAP_LABELS = mapOf(
    "chat" to "Chat", "vision" to "Vision", "embed" to "Embeddings", "rerank" to "Rerank",
    "reasoning" to "Reasoning", "code" to "Code", "long_context" to "Long context",
    "tool_use" to "Tool calling", "fast" to "Fast", "agentic" to "Agentic"
)

/**
 * NVIDIA catalogue: live-discovered models merged with the curated capability map.
 * Selecting none = capability-based auto-routing per specialist (recommended).
 */
@Composable
fun ModelsScreen(vm: ModelsViewModel = viewModel()) {
    Column(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Models", style = MaterialTheme.typography.headlineSmall)
            IconButton(onClick = { vm.load(true) }, enabled = !vm.loading.value) {
                Icon(Icons.Default.Refresh, "Refresh catalogue")
            }
            Text(
                if (vm.selected.value.isBlank()) "Auto-routing" else vm.selected.value,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.primary,
                modifier = Modifier.weight(1f)
            )
            if (vm.selected.value.isNotBlank()) {
                Button(onClick = { vm.clearSelection() }) { Text("Auto") }
            }
        }
        Text(
            "Discovery refreshes daily from NVIDIA /v1/models and merges with curated capabilities. Routing picks by task (planner→reasoning, coder→code, browser→vision, …) unless you pin a model.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        vm.error.value?.let { Text("Error: $it", color = MaterialTheme.colorScheme.error) }
        if (vm.loading.value) Text("Refreshing catalogue…", style = MaterialTheme.typography.bodySmall)

        LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(vm.models.value) { m ->
                val isSelected = vm.selected.value == m.id
                Card(modifier = Modifier.fillMaxWidth()) {
                    Row(modifier = Modifier.padding(10.dp), verticalAlignment = Alignment.Top) {
                        RadioButton(selected = isSelected, onClick = { vm.select(m) })
                        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                            Text(m.displayName.ifBlank { m.id }, style = MaterialTheme.typography.bodyMedium)
                            Text(
                                "${m.id} · ${if (m.available) "available" else "not in live catalogue"} · ${m.source}" +
                                    if (m.contextWindow > 0) " · ctx ${m.contextWindow}" else "",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                m.capabilities.take(5).forEach { cap ->
                                    AssistChip(onClick = {}, label = { Text(CAP_LABELS[cap] ?: cap) })
                                }
                            }
                            if (m.description.isNotBlank()) {
                                Text(m.description.take(220), style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                }
            }
            if (vm.models.value.isEmpty() && !vm.loading.value) {
                item { EmptyState("No models returned. Check the backend URL in Settings and that a valid NVIDIA_API_KEY is configured server-side.") }
            }
        }
    }
}
