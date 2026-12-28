package com.brilliantpala.agent.ui.browser

import android.app.Application
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AssistChip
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import com.brilliantpala.agent.data.AppGraph
import com.brilliantpala.agent.data.CrawlResponseWire
import com.brilliantpala.agent.data.CrawlWire
import com.brilliantpala.agent.ui.components.EmptyState
import com.brilliantpala.agent.ui.components.SectionTitle
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

class BrowserViewModel(app: Application) : AndroidViewModel(app) {
    private val settings = AppGraph.settings(app)
    val result = mutableStateOf<CrawlResponseWire?>(null)
    val loading = mutableStateOf(false)
    val error = mutableStateOf<String?>(null)
    val exportText = mutableStateOf("")

    fun crawl(startUrl: String, allowedDomain: String?, maxPages: Int, maxDepth: Int, include: String, exclude: String, format: String) {
        loading.value = true
        error.value = null
        viewModelScope.launch {
            try {
                val api = AppGraph.api(getApplication(), settings.backendUrl.first())
                val res = api.crawl(
                    CrawlWire(
                        startUrl = startUrl.trim(),
                        allowedDomain = allowedDomain?.trim()?.ifBlank { null },
                        maxPages = maxPages.coerceIn(1, 500),
                        maxDepth = maxDepth.coerceIn(0, 8),
                        includePaths = include.split(",").map { it.trim() }.filter { it.isNotEmpty() },
                        excludePaths = exclude.split(",").map { it.trim() }.filter { it.isNotEmpty() },
                        export = format
                    )
                )
                result.value = res
                exportText.value = res.export
            } catch (e: Exception) {
                error.value = e.message
            } finally {
                loading.value = false
            }
        }
    }
}

/**
 * Browser / crawl control plane. Crawling runs on the backend with robots.txt respect,
 * SSRF blocking and CAPTCHA detection; when a challenge is hit the crawl stops and
 * surfaces a "human intervention" state — we never attempt to bypass it.
 */
@Composable
fun BrowserScreen(vm: BrowserViewModel = viewModel()) {
    val context = LocalContext.current
    var url by remember { mutableStateOf("https://example.com") }
    var domain by remember { mutableStateOf("") }
    var include by remember { mutableStateOf("") }
    var exclude by remember { mutableStateOf("") }
    var format by remember { mutableStateOf("markdown") }
    var maxPages by remember { mutableStateOf("50") }
    var maxDepth by remember { mutableStateOf("3") }

    Column(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Browser", style = MaterialTheme.typography.headlineSmall)
        Text(
            "Domain-scoped crawl with robots.txt respect. CAPTCHA/login walls pause the crawl for you — solve them in your own browser, then re-run.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        OutlinedTextField(url, { url = it }, label = { Text("Start URL") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(domain, { domain = it }, label = { Text("Allowed domain (optional)") }, modifier = Modifier.weight(1f), singleLine = true)
            OutlinedTextField(maxPages, { maxPages = it }, label = { Text("Max pages") }, modifier = Modifier.weight(1f), singleLine = true)
            OutlinedTextField(maxDepth, { maxDepth = it }, label = { Text("Max depth") }, modifier = Modifier.weight(1f), singleLine = true)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(include, { include = it }, label = { Text("Include path prefixes (comma)") }, modifier = Modifier.weight(1f), singleLine = true)
            OutlinedTextField(exclude, { exclude = it }, label = { Text("Exclude substrings (comma)") }, modifier = Modifier.weight(1f), singleLine = true)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            listOf("markdown", "json", "csv").forEach { f ->
                AssistChip(onClick = { format = f }, label = { Text(f) })
            }
            Button(
                onClick = {
                    vm.crawl(url, domain, maxPages.toIntOrNull() ?: 50, maxDepth.toIntOrNull() ?: 3, include, exclude, format)
                },
                enabled = !vm.loading.value && url.isNotBlank()
            ) { Text(if (vm.loading.value) "Crawling…" else "Start crawl") }
        }
        vm.error.value?.let { Text("Error: $it", color = MaterialTheme.colorScheme.error) }

        LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            vm.result.value?.let { res ->
                if (res.stoppedForChallenge) {
                    item {
                        Card(modifier = Modifier.fillMaxWidth()) {
                            Column(modifier = Modifier.padding(12.dp)) {
                                Text("Human intervention needed", style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.error)
                                res.challengePages.forEach { u ->
                                    Text("Challenge at: $u", style = MaterialTheme.typography.bodySmall)
                                    Button(onClick = {
                                        runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(u))) }
                                    }) { Text("Open in browser") }
                                }
                            }
                        }
                    }
                }
                item { SectionTitle("Pages (${res.pages.size}) · export: ${res.format}") }
                items(res.pages) { p ->
                    Card(modifier = Modifier.fillMaxWidth()) {
                        Column(modifier = Modifier.padding(10.dp)) {
                            Text(p.title.ifBlank { p.url }, style = MaterialTheme.typography.bodyMedium)
                            Text("${p.url} · HTTP ${p.status} · depth ${p.depth}${if (p.challenge) " · CHALLENGE" else ""}", style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
                if (vm.exportText.value.isNotBlank()) {
                    item {
                        SectionTitle("Export preview")
                        Card(modifier = Modifier.fillMaxWidth()) {
                            Text(vm.exportText.value.take(4000), modifier = Modifier.padding(10.dp), style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
            if (vm.result.value == null) {
                item { EmptyState("No crawl yet. Results export as Markdown, JSON or CSV.") }
            }
        }
    }
}
