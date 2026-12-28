package com.brilliantpala.agent.data

import android.content.Context
import com.brilliantpala.agent.BuildConfig
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

private val Context.dataStore by preferencesDataStore(name = "brilliantpala_settings")

/**
 * Local, non-secret preferences: backend endpoint, selected model, budgets and toggles.
 * Provider credentials (NVIDIA key, GitHub tokens) are NEVER stored on-device — they live
 * encrypted in the backend secret store; the app only talks to our own backend.
 */
class SettingsRepository(context: Context) {
    private val store = context.applicationContext.dataStore

    companion object {
        val KEY_BACKEND_URL = stringPreferencesKey("backend_url")
        val KEY_MODEL = stringPreferencesKey("selected_model")
        val KEY_SPECIALIST = stringPreferencesKey("default_specialist")
        val KEY_REQUIRE_APPROVAL = booleanPreferencesKey("require_approval")
        val KEY_MAX_ITERATIONS = intPreferencesKey("max_iterations")
        val KEY_BUDGET_TOKENS = intPreferencesKey("budget_tokens")
        val KEY_REMEMBER_MEMORY = booleanPreferencesKey("remember_memory")
    }

    val backendUrl: Flow<String> = store.data.map { it[KEY_BACKEND_URL] ?: BuildConfig.BACKEND_URL }
    val selectedModel: Flow<String> = store.data.map { it[KEY_MODEL] ?: "" }
    val defaultSpecialist: Flow<String> = store.data.map { it[KEY_SPECIALIST] ?: "general" }
    val requireApproval: Flow<Boolean> = store.data.map { it[KEY_REQUIRE_APPROVAL] ?: true }
    val maxIterations: Flow<Int> = store.data.map { it[KEY_MAX_ITERATIONS] ?: 25 }
    val budgetTokens: Flow<Int> = store.data.map { it[KEY_BUDGET_TOKENS] ?: 0 }
    val rememberMemory: Flow<Boolean> = store.data.map { it[KEY_REMEMBER_MEMORY] ?: true }

    suspend fun setBackendUrl(url: String) = store.edit { it[KEY_BACKEND_URL] = url.trim() }
    suspend fun setSelectedModel(model: String) = store.edit { it[KEY_MODEL] = model }
    suspend fun setDefaultSpecialist(s: String) = store.edit { it[KEY_SPECIALIST] = s }
    suspend fun setRequireApproval(v: Boolean) = store.edit { it[KEY_REQUIRE_APPROVAL] = v }
    suspend fun setMaxIterations(v: Int) = store.edit { it[KEY_MAX_ITERATIONS] = v }
    suspend fun setBudgetTokens(v: Int) = store.edit { it[KEY_BUDGET_TOKENS] = v }
    suspend fun setRememberMemory(v: Boolean) = store.edit { it[KEY_REMEMBER_MEMORY] = v }
}

object AppGraph {
    @Volatile private var settings: SettingsRepository? = null
    @Volatile private var api: ApiService? = null
    @Volatile private var apiBase: String? = null

    fun settings(context: Context): SettingsRepository =
        settings ?: synchronized(this) {
            settings ?: SettingsRepository(context).also { settings = it }
        }

    fun api(context: Context, baseUrl: String): ApiService {
        if (api == null || apiBase != baseUrl) {
            synchronized(this) {
                if (api == null || apiBase != baseUrl) {
                    api = HttpClients.api(baseUrl)
                    apiBase = baseUrl
                }
            }
        }
        return api!!
    }
}
