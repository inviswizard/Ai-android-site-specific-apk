package com.brilliantpala.agent.ui.settings

import android.app.Application
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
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
import com.brilliantpala.agent.ui.components.SectionTitle
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

class SettingsViewModel(app: Application) : AndroidViewModel(app) {
    private val settings = AppGraph.settings(app)
    val backendUrl = mutableStateOf("")
    val model = mutableStateOf("")
    val specialist = mutableStateOf("general")
    val requireApproval = mutableStateOf(true)
    val maxIterations = mutableStateOf("25")
    val budgetTokens = mutableStateOf("0")
    val rememberMemory = mutableStateOf(true)
    val health = mutableStateOf<String?>(null)

    init {
        viewModelScope.launch {
            backendUrl.value = settings.backendUrl.first()
            model.value = settings.selectedModel.first()
            specialist.value = settings.defaultSpecialist.first()
            requireApproval.value = settings.requireApproval.first()
            maxIterations.value = settings.maxIterations.first().toString()
            budgetTokens.value = settings.budgetTokens.first().toString()
            rememberMemory.value = settings.rememberMemory.first()
        }
    }

    fun save() {
        viewModelScope.launch {
            settings.setBackendUrl(backendUrl.value)
            settings.setSelectedModel(model.value.trim())
            settings.setDefaultSpecialist(specialist.value.trim().ifBlank { "general" })
            settings.setRequireApproval(requireApproval.value)
            settings.setMaxIterations(maxIterations.value.toIntOrNull() ?: 25)
            settings.setBudgetTokens(budgetTokens.value.toIntOrNull() ?: 0)
            settings.setRememberMemory(rememberMemory.value)
            health.value = "Saved. Testing backend…"
            runCatching {
                val api = AppGraph.api(getApplication(), backendUrl.value.trim())
                val res = api.health()
                health.value = "Backend OK: ${res["status"]}"
            }.onFailure { health.value = "Backend unreachable: ${it.message}" }
        }
    }
}

/**
 * Settings. Only non-secret, device-local preferences live here (backend URL, budgets,
 * approval default). Provider keys are configured on the backend (.env / secret store)
 * and are intentionally not editable — or storable — in the app.
 */
@Composable
fun SettingsScreen(vm: SettingsViewModel = viewModel()) {
    var specialistList by remember { mutableStateOf(false) }

    Column(
        modifier = Modifier.fillMaxSize().padding(12.dp).verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Text("Settings", style = MaterialTheme.typography.headlineSmall)
        vm.health.value?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary) }

        SectionTitle("Backend")
        OutlinedTextField(
            vm.backendUrl.value, { vm.backendUrl.value = it },
            label = { Text("Backend URL") },
            supportingText = { Text("Emulator: http://10.0.2.2:8000 · LAN device: http://192.168.x.x:8000 · Production: https://your-host") },
            modifier = Modifier.fillMaxWidth(), singleLine = true
        )
        Text(
            "The NVIDIA API key lives on the backend (NVIDIA_API_KEY in backend/.env), never in the app. Rotate it there.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )

        SectionTitle("Agents & approvals")
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
            Text("Require approval for destructive / external tool calls")
            Switch(vm.requireApproval.value, { vm.requireApproval.value = it })
        }
        OutlinedTextField(
            vm.specialist.value, { vm.specialist.value = it },
            label = { Text("Default specialist") },
            supportingText = { Text(if (specialistList) "general · planner · researcher · browser · coder · repo_analyst · reviewer · verifier · summarizer" else "Tap to see specialists") },
            modifier = Modifier.fillMaxWidth(), singleLine = true
        )
        Button(onClick = { specialistList = !specialistList }) { Text(if (specialistList) "Hide specialists" else "Show specialists") }

        SectionTitle("Execution budgets")
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(vm.maxIterations.value, { vm.maxIterations.value = it }, label = { Text("Max iterations") }, modifier = Modifier.weight(1f), singleLine = true)
            OutlinedTextField(vm.budgetTokens.value, { vm.budgetTokens.value = it }, label = { Text("Token budget (0 = unlimited)") }, modifier = Modifier.weight(1f), singleLine = true)
        }

        SectionTitle("Memory")
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
            Text("Remember task outcomes in backend memory")
            Switch(vm.rememberMemory.value, { vm.rememberMemory.value = it })
        }

        SectionTitle("Model preference")
        OutlinedTextField(
            vm.model.value, { vm.model.value = it },
            label = { Text("Pinned model id (blank = auto-routing)") },
            supportingText = { Text("Exact ids are in the Models tab, e.g. nvidia/nemotron-3-super-120b-a12b") },
            modifier = Modifier.fillMaxWidth(), singleLine = true
        )

        Button(onClick = { vm.save() }, modifier = Modifier.fillMaxWidth()) { Text("Save & test backend") }

        LaunchedEffect(Unit) { /* settings VM loads initial values on init */ }
        Text(
            "Security model: backend holds all credentials encrypted at rest; tool egress is SSRF-guarded and robots-aware; destructive actions are approval-gated; tasks persist server-side so closing the app never loses work.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
    }
}
