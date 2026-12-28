package com.brilliantpala.agent.ui

import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.Extension
import androidx.compose.material.icons.filled.GitHub
import androidx.compose.material.icons.filled.Memory
import androidx.compose.material.icons.filled.ModelTraining
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.SmartToy
import androidx.compose.material.icons.filled.Web
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import com.brilliantpala.agent.ui.agent.AgentScreen
import com.brilliantpala.agent.ui.browser.BrowserScreen
import com.brilliantpala.agent.ui.chat.ChatScreen
import com.brilliantpala.agent.ui.github.GitHubScreen
import com.brilliantpala.agent.ui.memory.MemoryScreen
import com.brilliantpala.agent.ui.models.ModelsScreen
import com.brilliantpala.agent.ui.plugins.PluginsScreen
import com.brilliantpala.agent.ui.settings.SettingsScreen

private data class Tab(val id: String, val label: String, val icon: ImageVector)

private val TABS = listOf(
    Tab("chat", "Chat", Icons.Default.Chat),
    Tab("agent", "Agent", Icons.Default.SmartToy),
    Tab("browser", "Browser", Icons.Default.Web),
    Tab("github", "GitHub", Icons.Default.GitHub),
    Tab("plugins", "Plugins", Icons.Default.Extension),
    Tab("memory", "Memory", Icons.Default.Memory),
    Tab("models", "Models", Icons.Default.ModelTraining),
    Tab("settings", "Settings", Icons.Default.Settings)
)

/**
 * App shell: the Android app is the control plane / UI. All agent execution, tools,
 * memory and credentials live on the backend, so tasks survive the app being closed
 * and can be re-opened from Agent → history.
 */
@Composable
fun BrilliantPalaApp() {
    var selected by rememberSaveable { mutableStateOf("chat") }
    BrilliantPalaTheme {
        Surface(color = MaterialTheme.colorScheme.background) {
            Scaffold(
                bottomBar = {
                    NavigationBar {
                        TABS.forEach { tab ->
                            NavigationBarItem(
                                selected = selected == tab.id,
                                onClick = { selected = tab.id },
                                icon = { Icon(tab.icon, contentDescription = tab.label) },
                                label = { Text(tab.label) }
                            )
                        }
                    }
                }
            ) { padding ->
                androidx.compose.foundation.layout.Box(modifier = Modifier.padding(padding)) {
                    when (selected) {
                        "chat" -> ChatScreen()
                        "agent" -> AgentScreen()
                        "browser" -> BrowserScreen()
                        "github" -> GitHubScreen()
                        "plugins" -> PluginsScreen()
                        "memory" -> MemoryScreen()
                        "models" -> ModelsScreen()
                        "settings" -> SettingsScreen()
                        else -> ChatScreen()
                    }
                }
            }
        }
    }
}
