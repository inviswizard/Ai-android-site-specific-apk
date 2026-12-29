package com.brilliantpala.agent.ui.agent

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
import androidx.compose.material.icons.filled.Cancel
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.RestartAlt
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
import com.brilliantpala.agent.data.AgentListItem
import com.brilliantpala.agent.data.AgentRunWire
import com.brilliantpala.agent.data.AgentStateWire
import com.brilliantpala.agent.data.ApproveWire
import com.brilliantpala.agent.data.AppGraph
import com.brilliantpala.agent.data.SkillWire
import com.brilliantpala.agent.data.agentEventStream
import com.brilliantpala.agent.ui.components.ApprovalDialog
import com.brilliantpala.agent.ui.components.EmptyState
import com.brilliantpala.agent.ui.components.MarkdownText
import com.brilliantpala.agent.ui.components.PendingApproval
import com.brilliantpala.agent.ui.components.SectionTitle
import com.brilliantpala.agent.ui.components.ToolCallRow
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

data class ToolActivity(val name: String, val output: String? = null, val ok: Boolean = true)

class AgentViewModel(app: Application) : AndroidViewModel(app) {
    private val settings = AppGraph.settings(app)

    val plan = mutableStateOf<List<String>>(emptyList())
    val logLines = mutableStateOf<List<String>>(emptyList())
    val tools = mutableStateOf<List<ToolActivity>>(emptyList())
    val finalAnswer = mutableStateOf<String?>(null)
    val status = mutableStateOf("idle")
    val taskId = mutableStateOf<String?>(null)
    val pendingApproval = mutableStateOf<PendingApproval?>(null)
    val error = mutableStateOf<String?>(null)
    val history = mutableStateOf<List<AgentListItem>>(emptyList())
    val skills = mutableStateOf<List<SkillWire>>(emptyList())
    val connected = mutableStateOf<Boolean?>(null)

    private var streamJob: Job? = null
    private var lastTaskText = ""
    private var lastSpecialist: String? = null
    private var lastSkillId: String? = null

    init {
        refreshHistory()
        loadSkills()
        viewModelScope.launch {
            runCatching {
                val api = AppGraph.api(app, settings.backendUrl.first())
                api.health()
                connected.value = true
            }.onFailure { connected.value = false }
        }
    }

    fun refreshHistory() {
        viewModelScope.launch {
            runCatching {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                history.value = api.listTasks()
            }
        }
    }

    fun openTask(id: String) {
        taskId.value = id
        reset()
        status.value = "reconnecting…"
        viewModelScope.launch {
            runCatching {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                val st = api.taskState(id)
                taskId.value = st.taskId
                status.value = st.status
                plan.value = st.plan
                finalAnswer.value = st.finalAnswer
                error.value = st.error
                if (st.status in listOf("running", "paused", "planned")) subscribe(id)
            }.onFailure { error.value = it.message }
        }
    }

    fun loadSkills() {
        viewModelScope.launch {
            runCatching {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                skills.value = api.skills().skills
            }
        }
    }

    fun start(task: String, specialist: String?, skillId: String? = null) {
        if (task.isBlank()) return
        lastTaskText = task
        lastSpecialist = specialist
        lastSkillId = skillId
        reset()
        viewModelScope.launch {
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                val res = api.runAgent(
                    AgentRunWire(
                        task = task,
                        model = settings.selectedModel.first().ifBlank { null },
                        specialist = specialist,
                        maxIterations = settings.maxIterations.first(),
                        budgetTokens = settings.budgetTokens.first().takeIf { it > 0 },
                        requireApproval = settings.requireApproval.first(),
                        skillId = skillId
                    )
                )
                taskId.value = res.taskId
                status.value = "running"
                subscribe(res.taskId)
                refreshHistory()
            } catch (e: Exception) {
                error.value = e.message
            }
        }
    }

    fun retry() = start(lastTaskText, lastSpecialist, lastSkillId)

    fun cancel() {
        val id = taskId.value ?: return
        viewModelScope.launch {
            runCatching { AppGraph.api(getApplication(), settings.backendUrl.first()).cancel(id) }
            status.value = "cancelling…"
        }
    }

    fun pause() {
        val id = taskId.value ?: return
        viewModelScope.launch {
            runCatching { AppGraph.api(getApplication(), settings.backendUrl.first()).pause(id) }
        }
    }

    fun resume() {
        val id = taskId.value ?: return
        viewModelScope.launch {
            runCatching { AppGraph.api(getApplication(), settings.backendUrl.first()).resume(id) }
            subscribe(id)
        }
    }

    fun decideApproval(approve: Boolean) {
        val id = taskId.value ?: return
        val approval = pendingApproval.value ?: return
        pendingApproval.value = null
        viewModelScope.launch {
            runCatching {
                AppGraph.api(getApplication(), settings.backendUrl.first())
                    .approve(id, ApproveWire(approvalId = approval.approvalId, approve = approve))
            }.onFailure { error.value = it.message }
        }
    }

    private fun reset() {
        streamJob?.cancel()
        plan.value = emptyList()
        logLines.value = emptyList()
        tools.value = emptyList()
        finalAnswer.value = null
        error.value = null
        pendingApproval.value = null
    }

    private fun subscribe(id: String) {
        streamJob?.cancel()
        streamJob = viewModelScope.launch {
            try {
                val base = settings.backendUrl.first()
                agentEventStream(base, id).collect { ev ->
                    when (ev.type) {
                        "status" -> status.value = ev.data["status"] ?: status.value
                        "plan" -> plan.value = (ev.data["plan"] ?: "").split("\n").filter { it.isNotBlank() }
                        "step" -> logLines.value = logLines.value + "Step ${ev.data["iteration"] ?: ""}"
                        "tool_call" -> tools.value = tools.value + ToolActivity(ev.data["name"] ?: "tool")
                        "tool_result" -> {
                            val name = ev.data["name"] ?: "tool"
                            val ok = ev.data["ok"] != "false"
                            tools.value = tools.value.map { if (it.name == name && it.output == null) it.copy(output = ev.data["output"], ok = ok) else it } +
                                if (tools.value.none { it.name == name && it.output == null }) listOf(ToolActivity(name, ev.data["output"], ok)) else emptyList()
                        }
                        "message" -> ev.data["delta"]?.let { if (it.isNotEmpty()) logLines.value = logLines.value }
                        "approval_required" -> pendingApproval.value = PendingApproval(
                            approvalId = ev.data["approval_id"] ?: "",
                            tool = ev.data["tool"] ?: "tool",
                            argumentsJson = ev.data["arguments"] ?: ""
                        )
                        "error" -> error.value = ev.data["error"]
                        "done" -> {
                            status.value = "done"
                            finalAnswer.value = ev.data["answer"]
                            refreshHistory()
                        }
                        "stream_end" -> { /* server closed the stream; state remains queryable */ }
                    }
                }
            } catch (e: Exception) {
                if (e is kotlinx.coroutines.CancellationException) throw e
                logLines.value = logLines.value + "(stream ended: ${e.message}) — task keeps running on the backend; tap history to reconnect."
            }
        }
    }
}

private val SPECIALISTS = listOf("general", "planner", "researcher", "browser", "coder", "repo_analyst", "reviewer", "verifier", "summarizer")

@Composable
fun AgentScreen(vm: AgentViewModel = viewModel()) {
    var taskText by remember { mutableStateOf("") }
    var specialist by remember { mutableStateOf("general") }
    var skillId by remember { mutableStateOf<String?>(null) }
    val running = vm.status.value == "running"

    vm.pendingApproval.value?.let { approval ->
        ApprovalDialog(
            approval = approval,
            onApprove = { vm.decideApproval(true) },
            onDeny = { vm.decideApproval(false) }
        )
    }

    Column(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Agent activity", style = MaterialTheme.typography.headlineSmall)
            AssistChip(onClick = {}, label = { Text(vm.status.value) })
            vm.connected.value?.let { ok ->
                AssistChip(onClick = {}, label = { Text(if (ok) "backend online" else "backend unreachable") })
            }
        }

        OutlinedTextField(
            value = taskText,
            onValueChange = { taskText = it },
            modifier = Modifier.fillMaxWidth(),
            placeholder = { Text("Describe the task for the agent…") },
            minLines = 2,
            maxLines = 5
        )
        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            items(SPECIALISTS) { s ->
                AssistChip(onClick = { specialist = s }, label = { Text(s, color = if (specialist == s) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface) })
            }
        }
        if (vm.skills.value.isNotEmpty()) {
            Text("Skills (free built-ins + imported)", style = MaterialTheme.typography.labelLarge)
            LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                item {
                    AssistChip(
                        onClick = { skillId = null },
                        label = { Text("No skill", color = if (skillId == null) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface) }
                    )
                }
                items(vm.skills.value) { skill ->
                    AssistChip(
                        onClick = { skillId = skill.id },
                        label = { Text("★ ${skill.name}", color = if (skillId == skill.id) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface) }
                    )
                }
            }
            vm.skills.value.firstOrNull { it.id == skillId }?.let { selected ->
                Text(selected.description, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Button(onClick = { vm.start(taskText, specialist, skillId) }, enabled = !running && taskText.isNotBlank()) {
                Text("Run task")
            }
            IconButton(onClick = { vm.pause() }, enabled = running) { Icon(Icons.Default.Pause, "Pause") }
            IconButton(onClick = { vm.resume() }) { Icon(Icons.Default.PlayArrow, "Resume") }
            IconButton(onClick = { vm.cancel() }, enabled = running) { Icon(Icons.Default.Cancel, "Cancel") }
            IconButton(onClick = { vm.retry() }, enabled = !running && taskText.isNotBlank()) { Icon(Icons.Default.RestartAlt, "Retry") }
        }

        if (vm.plan.value.isNotEmpty()) {
            SectionTitle("Plan")
            vm.plan.value.filter { it.isNotBlank() }.forEachIndexed { i, step ->
                Text("${i + 1}. $step", style = MaterialTheme.typography.bodyMedium)
            }
        }
        if (vm.error.value != null) {
            Card(modifier = Modifier.fillMaxWidth()) {
                Text("Error: ${vm.error.value}", modifier = Modifier.padding(10.dp), color = MaterialTheme.colorScheme.error)
            }
        }

        LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (vm.tools.value.isNotEmpty()) {
                item { SectionTitle("Tool activity") }
                items(vm.tools.value) { t -> ToolCallRow(t.name, t.output, t.ok) }
            }
            vm.finalAnswer.value?.let { answer ->
                item {
                    SectionTitle("Result")
                    Card(modifier = Modifier.fillMaxWidth()) {
                        MarkdownText(answer, modifier = Modifier.padding(12.dp))
                    }
                }
            }
            if (vm.history.value.isNotEmpty()) {
                item { SectionTitle("Task history (reconnect anytime)") }
                items(vm.history.value) { t ->
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Row(
                            modifier = Modifier.padding(10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(t.taskId, style = MaterialTheme.typography.bodyMedium)
                                Text("${t.status} · ${t.specialist ?: ""} · ${t.model}", style = MaterialTheme.typography.bodySmall)
                            }
                            Button(onClick = { vm.openTask(t.taskId) }) { Text("Open") }
                        }
                    }
                }
            }
            if (vm.tools.value.isEmpty() && vm.finalAnswer.value == null && vm.history.value.isEmpty()) {
                item { EmptyState("No tasks yet. Long-running tasks keep running on the backend even if you close the app — reconnect from history.") }
            }
        }
    }
}
