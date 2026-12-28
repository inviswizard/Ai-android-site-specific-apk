package com.brilliantpala.agent.ui.memory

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
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import com.brilliantpala.agent.data.AppGraph
import com.brilliantpala.agent.data.MemoryItemWire
import com.brilliantpala.agent.data.MemorySearchRequest
import com.brilliantpala.agent.data.MemoryWriteWire
import com.brilliantpala.agent.ui.components.EmptyState
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

class MemoryViewModel(app: Application) : AndroidViewModel(app) {
    private val settings = AppGraph.settings(app)
    val items = mutableStateOf<List<MemoryItemWire>>(emptyList())
    val error = mutableStateOf<String?>(null)
    val filter = mutableStateOf<String?>(null)

    init { load(null) }

    fun load(type: String?) {
        filter.value = type
        viewModelScope.launch {
            runCatching {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                items.value = api.memoryList(type).items
                error.value = null
            }.onFailure { error.value = it.message }
        }
    }

    fun search(query: String) {
        viewModelScope.launch {
            runCatching {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                items.value = api.memorySearch(MemorySearchRequest(query = query)).results
            }.onFailure { error.value = it.message }
        }
    }

    fun add(type: String, content: String, key: String?) {
        if (content.isBlank()) return
        viewModelScope.launch {
            runCatching {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                api.memoryStore(MemoryWriteWire(type = type, content = content, key = key?.ifBlank { null }))
                load(filter.value)
            }.onFailure { error.value = it.message }
        }
    }

    fun delete(item: MemoryItemWire) {
        viewModelScope.launch {
            runCatching {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                api.memoryDelete(item.id)
                items.value = items.value.filter { it.id != item.id }
            }.onFailure { error.value = it.message }
        }
    }
}

private val MEMORY_TYPES = listOf("user", "project", "knowledge", "conversation", "task")

@Composable
fun MemoryScreen(vm: MemoryViewModel = viewModel()) {
    var query by remember { mutableStateOf("") }
    var draft by remember { mutableStateOf("") }
    var draftType by remember { mutableStateOf("user") }
    var draftKey by remember { mutableStateOf("") }

    Column(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Memory", style = MaterialTheme.typography.headlineSmall)
        Text(
            "Typed, persistent memory on the backend (keyword + semantic retrieval). The agent reads the most relevant items per task; settings can disable remembering entirely.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(query, { query = it }, label = { Text("Search memory") }, modifier = Modifier.weight(1f), singleLine = true)
            IconButton(onClick = { vm.search(query) }) { Icon(Icons.Default.Search, "Search") }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            AssistChip(onClick = { vm.load(null) }, label = { Text("All") })
            MEMORY_TYPES.forEach { t ->
                AssistChip(onClick = { vm.load(t) }, label = { Text(t) })
            }
        }
        vm.error.value?.let { Text("Error: $it", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }

        SectionTitleRow()
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(draft, { draft = it }, label = { Text("New memory…") }, modifier = Modifier.weight(1f), maxLines = 3)
            OutlinedTextField(draftKey, { draftKey = it }, label = { Text("Key (optional)") }, modifier = Modifier.weight(1f), singleLine = true)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            MEMORY_TYPES.forEach { t ->
                AssistChip(onClick = { draftType = t }, label = { Text(if (draftType == t) "● $t" else t) })
            }
            Button(onClick = {
                vm.add(draftType, draft, draftKey)
                draft = ""
            }) { Text("Save") }
        }

        LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(vm.items.value) { item ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Row(modifier = Modifier.padding(10.dp), verticalAlignment = Alignment.Top) {
                        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                AssistChip(onClick = {}, label = { Text(item.type) })
                                item.key?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                            }
                            Text(item.content, style = MaterialTheme.typography.bodyMedium)
                        }
                        IconButton(onClick = { vm.delete(item) }) {
                            Icon(Icons.Default.Delete, "Delete memory")
                        }
                    }
                }
            }
            if (vm.items.value.isEmpty()) {
                item { EmptyState("No memories match. Add one above — stable keys upsert instead of duplicating.") }
            }
        }
    }
}

@Composable
private fun SectionTitleRow() {
    Text("Add memory", style = MaterialTheme.typography.titleSmall)
}
