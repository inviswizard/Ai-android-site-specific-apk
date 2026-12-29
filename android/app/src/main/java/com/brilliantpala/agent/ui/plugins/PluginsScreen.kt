package com.brilliantpala.agent.ui.plugins

import android.app.Application
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Block
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.Icon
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
import com.brilliantpala.agent.data.McpConnectWire
import com.brilliantpala.agent.data.SkillImportWire
import com.brilliantpala.agent.data.McpConnectionWire
import com.brilliantpala.agent.data.PluginToolWire
import com.brilliantpala.agent.ui.components.EmptyState
import com.brilliantpala.agent.ui.components.SectionTitle
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

class PluginsViewModel(app: Application) : AndroidViewModel(app) {
    private val settings = AppGraph.settings(app)
    val tools = mutableStateOf<List<PluginToolWire>>(emptyList())
    val connections = mutableStateOf<List<McpConnectionWire>>(emptyList())
    val error = mutableStateOf<String?>(null)
    val notice = mutableStateOf<String?>(null)

    init { load() }

    fun load() {
        viewModelScope.launch {
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                tools.value = api.plugins().tools
                connections.value = api.mcpStatus().connections
                error.value = null
            } catch (e: Exception) {
                error.value = e.message
            }
        }
    }

    fun connectStdio(name: String, command: String, args: String) {
        viewModelScope.launch {
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                val res = api.mcpConnect(
                    McpConnectWire(
                        name = name.trim(),
                        transport = "stdio",
                        command = command.trim(),
                        args = args.split(",").map { it.trim() }.filter { it.isNotEmpty() }
                    )
                )
                notice.value = "Connected ${res.name}: ${res.tools.size} tools exposed (approval-gated)."
                load()
            } catch (e: Exception) {
                error.value = "MCP connect failed: ${e.message}"
            }
        }
    }

    fun connectHttp(name: String, url: String) {
        viewModelScope.launch {
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                val res = api.mcpConnect(McpConnectWire(name = name.trim(), transport = "http", url = url.trim()))
                notice.value = "Connected ${res.name}: ${res.tools.size} tools exposed (approval-gated)."
                load()
            } catch (e: Exception) {
                error.value = "MCP connect failed: ${e.message}"
            }
        }
    }

    fun importSkill(content: String, githubUrl: String) {
        viewModelScope.launch {
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                val res = api.importSkill(
                    SkillImportWire(
                        content = content.ifBlank { null },
                        githubUrl = githubUrl.ifBlank { null }
                    )
                )
                notice.value = "Skill imported: ${res.name} (${res.id}). Pick it on the Agent tab."
                error.value = null
            } catch (e: Exception) {
                error.value = "Skill import failed: ${e.message}"
            }
        }
    }

    fun disconnect(name: String) {
        viewModelScope.launch {
            runCatching {
                AppGraph.api(getApplication(), settings.backendUrl.first()).mcpDisconnect(name)
            }
            load()
        }
    }
}

private data class McpPreset(val serverName: String, val label: String, val command: String, val args: String)

/** Free, official open-source MCP servers — one tap connects (runs on the backend host). */
private val FREE_MCP_PRESETS = listOf(
    McpPreset("memory", "Memory", "npx", "-y,@modelcontextprotocol/server-memory"),
    McpPreset("seqthink", "Sequential Thinking", "npx", "-y,@modelcontextprotocol/server-sequential-thinking"),
    McpPreset("fetch", "Fetch", "uvx", "mcp-server-fetch"),
    McpPreset("fs", "Filesystem /workspaces", "npx", "-y,@modelcontextprotocol/server-filesystem,/workspaces"),
    McpPreset("everything", "Everything (demo)", "npx", "-y,@modelcontextprotocol/server-everything")
)

/** Plugin manager: built-in tools plus MCP servers (stdio on the backend host, or Streamable HTTP). */
@Composable
fun PluginsScreen(vm: PluginsViewModel = viewModel()) {
    var serverName by remember { mutableStateOf("") }
    var command by remember { mutableStateOf("") }
    var args by remember { mutableStateOf("") }
    var httpUrl by remember { mutableStateOf("") }
    var skillContent by remember { mutableStateOf("") }
    var skillGithubUrl by remember { mutableStateOf("") }

    Column(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Plugins", style = MaterialTheme.typography.headlineSmall)
        Text(
            "MCP tools run on the backend and every remote tool call passes the approval gate. Stdio servers launch on the backend host; HTTP servers use Streamable HTTP.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        vm.notice.value?.let { Text(it, color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.bodySmall) }
        vm.error.value?.let { Text("Error: $it", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }

        SectionTitle("Free MCP servers — one tap")
        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            items(FREE_MCP_PRESETS) { preset ->
                AssistChip(
                    onClick = { vm.connectStdio(preset.serverName, preset.command, preset.args) },
                    label = { Text("+ ${preset.label}") }
                )
            }
        }
        Text(
            "Official open-source servers (free). They run on the backend host and need Node 24 (npx) / uv (uvx) — both included in the backend Docker image.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )

        SectionTitle("Connect MCP server")
        OutlinedTextField(serverName, { serverName = it }, label = { Text("Server name") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
        OutlinedTextField(command, { command = it }, label = { Text("Stdio command (e.g. npx -y @modelcontextprotocol/server-filesystem)") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
        OutlinedTextField(args, { args = it }, label = { Text("Args (comma separated)") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Button(onClick = { vm.connectStdio(serverName, command, args) }, enabled = serverName.isNotBlank() && command.isNotBlank()) {
                Text("Connect stdio")
            }
        }
        OutlinedTextField(httpUrl, { httpUrl = it }, label = { Text("Streamable HTTP URL (https://…/mcp)") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Button(onClick = { vm.connectHttp(serverName, httpUrl) }, enabled = serverName.isNotBlank() && httpUrl.startsWith("http")) {
                Text("Connect HTTP")
            }
            Button(onClick = { vm.load() }) { Text("Refresh") }
        }

        LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item { SectionTitle("Import a skill (SKILL.md)") }
            item {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedTextField(
                        skillGithubUrl, { skillGithubUrl = it },
                        label = { Text("GitHub URL of SKILL.md (repo or blob)") },
                        modifier = Modifier.fillMaxWidth(), singleLine = true
                    )
                    OutlinedTextField(
                        skillContent, { skillContent = it },
                        label = { Text("…or paste SKILL.md markdown") },
                        modifier = Modifier.fillMaxWidth(), minLines = 3, maxLines = 6
                    )
                    Button(
                        onClick = { vm.importSkill(skillContent, skillGithubUrl) },
                        enabled = skillContent.isNotBlank() || skillGithubUrl.startsWith("http")
                    ) { Text("Import skill") }
                    Text(
                        "Imported skills join the built-in free skills on the Agent tab. Use the Skill Creator skill to draft one.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
            }
            if (vm.connections.value.isNotEmpty()) {
                item { SectionTitle("Connected MCP servers") }
                items(vm.connections.value) { conn ->
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Row(modifier = Modifier.padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(conn.name, style = MaterialTheme.typography.bodyMedium)
                                Text("${conn.transport} · ${conn.status} · tools: ${conn.tools.joinToString()}", style = MaterialTheme.typography.bodySmall)
                            }
                            Button(onClick = { vm.disconnect(conn.name) }) { Text("Disconnect") }
                        }
                    }
                }
            }
            item { SectionTitle("Installed tools (${vm.tools.value.size})") }
            items(vm.tools.value) { tool ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(tool.name, style = MaterialTheme.typography.bodyMedium)
                            AssistChip(onClick = {}, label = { Text(tool.category) })
                            if (tool.permissionRequired) {
                                Icon(Icons.Default.Lock, contentDescription = "Requires approval", modifier = Modifier.padding(start = 4.dp))
                                Text("approval required", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                            }
                        }
                        Text(tool.description, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
            if (vm.tools.value.isEmpty()) {
                item { EmptyState("No tools loaded — is the backend reachable?") }
            }
        }
    }
}
