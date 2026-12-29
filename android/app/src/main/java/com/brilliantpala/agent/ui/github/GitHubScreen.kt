package com.brilliantpala.agent.ui.github

import android.app.Application
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import com.brilliantpala.agent.data.AppGraph
import com.brilliantpala.agent.data.GitHubConnectWire
import com.brilliantpala.agent.data.GitHubRepoWire
import com.brilliantpala.agent.ui.components.EmptyState
import com.brilliantpala.agent.ui.components.SectionTitle
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

class GitHubViewModel(app: Application) : AndroidViewModel(app) {
    private val settings = AppGraph.settings(app)
    val repos = mutableStateOf<List<GitHubRepoWire>>(emptyList())
    val fileContent = mutableStateOf<String?>(null)
    val status = mutableStateOf<String?>(null)
    val error = mutableStateOf<String?>(null)
    val loading = mutableStateOf(false)

    fun connectPat(token: String) {
        viewModelScope.launch {
            loading.value = true
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                val res = api.githubConnect(GitHubConnectWire(authKind = "pat", token = token))
                status.value = "Connected as ${res.values.firstOrNull() ?: "user"} (token stored encrypted on backend only)"
                loadRepos()
            } catch (e: Exception) {
                error.value = "Connect failed: ${e.message}"
            } finally {
                loading.value = false
            }
        }
    }

    fun connectApp() {
        viewModelScope.launch {
            loading.value = true
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                val res = api.githubConnect(GitHubConnectWire(authKind = "app"))
                status.value = "GitHub App connected: ${res.values.firstOrNull() ?: ""}"
                loadRepos()
            } catch (e: Exception) {
                error.value = "GitHub App connect failed (configure App ID/key on backend): ${e.message}"
            } finally {
                loading.value = false
            }
        }
    }

    fun loadRepos() {
        viewModelScope.launch {
            loading.value = true
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                repos.value = api.githubRepos().repos
                error.value = null
            } catch (e: Exception) {
                error.value = "Could not list repositories — connect GitHub first. ${e.message}"
            } finally {
                loading.value = false
            }
        }
    }

    fun openRepo(repoFullName: String) {
        fileContent.value = "Loading README.md from $repoFullName …"
        viewModelScope.launch {
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                fileContent.value = api.githubFile(repoFullName, "README.md").content.take(6000)
            } catch (e: Exception) {
                fileContent.value = "No README.md or read failed: ${e.message}"
            }
        }
    }
}

/**
 * GitHub control plane. Credentials never touch the device: a PAT is forwarded once to the
 * backend secret store, or a GitHub App installation token is used. Commits/PRs created by
 * the agent always pass the approval gate on the Agent tab first.
 */
@Composable
fun GitHubScreen(vm: GitHubViewModel = viewModel()) {
    var pat by remember { mutableStateOf("") }

    Column(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("GitHub", style = MaterialTheme.typography.headlineSmall)
        Text(
            "Preferred: GitHub App (least privilege, short-lived installation tokens). PATs are stored encrypted on the backend and never shown again.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { vm.connectApp() }, enabled = !vm.loading.value) { Text("Connect GitHub App") }
            Button(onClick = { vm.loadRepos() }, enabled = !vm.loading.value) { Text("Refresh repos") }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(
                pat, { pat = it },
                label = { Text("Personal access token (sent once to backend)") },
                modifier = Modifier.weight(1f), singleLine = true
            )
            Button(onClick = { vm.connectPat(pat); pat = "" }, enabled = pat.isNotBlank() && !vm.loading.value) { Text("Connect PAT") }
        }
        vm.status.value?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary) }
        vm.error.value?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }

        LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item { SectionTitle("Repositories") }
            items(vm.repos.value) { repo ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Row(modifier = Modifier.padding(10.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(repo.fullName, style = MaterialTheme.typography.bodyMedium)
                            Text("default branch: ${repo.defaultBranch}", style = MaterialTheme.typography.bodySmall)
                        }
                        Button(onClick = { vm.openRepo(repo.fullName) }) { Text("README") }
                    }
                }
            }
            vm.fileContent.value?.let { content ->
                item {
                    SectionTitle("File preview")
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Text(content, fontFamily = FontFamily.Monospace, modifier = Modifier.padding(10.dp), style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
            if (vm.repos.value.isEmpty() && vm.fileContent.value == null) {
                item { EmptyState("Not connected or no repositories. Branch/commit/PR actions happen through the agent with your approval.") }
            }
        }
    }
}
