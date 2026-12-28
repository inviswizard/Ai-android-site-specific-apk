package com.brilliantpala.agent.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val LightScheme = lightColorScheme(
    primary = Color(0xFF0B5FFF),
    onPrimary = Color.White,
    secondary = Color(0xFF006A6A),
    background = Color(0xFFF7F9FC),
    surface = Color.White
)

private val DarkScheme = darkColorScheme(
    primary = Color(0xFF8FB4FF),
    secondary = Color(0xFF7AD1C3),
    background = Color(0xFF0C1017),
    surface = Color(0xFF151B26)
)

@Composable
fun BrilliantPalaTheme(dark: Boolean = isSystemInDarkTheme(), content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (dark) DarkScheme else LightScheme, content = content)
}
