package com.brilliantpala.agent.ui.components

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Terminal
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

data class PendingApproval(val approvalId: String, val tool: String, val argumentsJson: String)

/**
 * Very small, dependency-free Markdown-ish renderer: fenced code blocks render monospace on a
 * tinted surface, headings/bullets/bold are normalised, and source URLs become tappable chips.
 * Deliberately avoids claiming full CommonMark support.
 */
@Composable
fun MarkdownText(text: String, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val urls = Regex("""https?://[^\s)\]]+""").findAll(text).map { it.value }.distinct().toList()
    Column(modifier = modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        var inFence = false
        val fence = StringBuilder()
        for (line in text.lineSequence()) {
            if (line.trim().startsWith("```")) {
                if (inFence) {
                    CodeBlock(fence.toString().trimEnd())
                    fence.clear()
                    inFence = false
                } else {
                    inFence = true
                }
                continue
            }
            if (inFence) {
                fence.appendLine(line)
                continue
            }
            val clean = line.replace("**", "").replace("__", "").replace("`", "")
            when {
                clean.startsWith("# ") -> Text(clean.removePrefix("# "), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                clean.startsWith("## ") -> Text(clean.removePrefix("## "), style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                clean.startsWith("- ") || clean.startsWith("* ") -> Text("• " + clean.drop(2), style = MaterialTheme.typography.bodyMedium)
                clean.isNotBlank() -> Text(clean, style = MaterialTheme.typography.bodyMedium)
            }
        }
        if (inFence && fence.isNotEmpty()) CodeBlock(fence.toString().trimEnd())
        if (urls.isNotEmpty()) {
            Row(modifier = Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                urls.take(6).forEach { url ->
                    AssistChip(
                        onClick = {
                            runCatching {
                                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                            }
                        },
                        label = { Text(url.substringAfter("://").take(28), fontSize = 11.sp) }
                    )
                }
            }
        }
    }
}

@Composable
private fun CodeBlock(code: String) {
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .background(MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(8.dp))
            .padding(10.dp)
    ) {
        Text(code, fontFamily = FontFamily.Monospace, fontSize = 12.sp, style = MaterialTheme.typography.bodySmall)
    }
}

/** Human-in-the-loop gate: shown for destructive/external tool calls (push, PR, delete, exec). */
@Composable
fun ApprovalDialog(approval: PendingApproval, onApprove: () -> Unit, onDeny: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDeny,
        icon = { Icon(Icons.Default.Warning, contentDescription = "Approval required") },
        title = { Text("Approval required") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("The agent wants to run:")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Default.Terminal, contentDescription = null)
                    Text(" ${approval.tool}", fontWeight = FontWeight.Bold)
                }
                CodeBlock(approval.argumentsJson.take(1200))
                Text("Nothing has been executed yet. Approve only if this looks correct.")
            }
        },
        confirmButton = {
            TextButton(onClick = onApprove) {
                Icon(Icons.Default.Check, contentDescription = null)
                Text("Approve")
            }
        },
        dismissButton = {
            TextButton(onClick = onDeny) {
                Icon(Icons.Default.Close, contentDescription = null)
                Text("Deny")
            }
        }
    )
}

@Composable
fun ToolCallRow(name: String, output: String?, ok: Boolean = true) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(
            containerColor = if (ok) MaterialTheme.colorScheme.surfaceVariant else MaterialTheme.colorScheme.errorContainer
        )
    ) {
        Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    if (ok) Icons.Default.Check else Icons.Default.Close,
                    contentDescription = if (ok) "succeeded" else "failed"
                )
                Text(" $name", fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodyMedium)
            }
            if (!output.isNullOrBlank()) {
                Text(
                    output.take(600),
                    fontFamily = FontFamily.Monospace,
                    fontSize = 12.sp,
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.clickable { }
                )
            }
        }
    }
}

@Composable
fun SectionTitle(title: String) {
    Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 4.dp))
}

@Composable
fun EmptyState(message: String) {
    Box(modifier = Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) {
        Text(message, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
