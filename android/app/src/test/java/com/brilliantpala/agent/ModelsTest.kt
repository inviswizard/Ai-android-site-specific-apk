package com.brilliantpala.agent

import com.brilliantpala.agent.data.AgentRunResponse
import com.brilliantpala.agent.data.ModelInfo
import com.brilliantpala.agent.data.apiJson
import kotlinx.serialization.builtins.ListSerializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ModelsTest {
    @Test
    fun decodesModelCataloguePayload() {
        val payload = """[{"id":"nvidia/nemotron-3-super-120b-a12b","vendor":"nvidia","display_name":"Nemotron 3 Super","description":"","context_window":131072,"capabilities":["chat","tool_use"],"available":true,"source":"live"}]"""
        val models = apiJson.decodeFromString(ListSerializer(ModelInfo.serializer()), payload)
        assertEquals(1, models.size)
        assertEquals("nvidia/nemotron-3-super-120b-a12b", models[0].id)
        assertTrue(models[0].capabilities.contains("tool_use"))
    }

    @Test
    fun decodesAgentRunResponse() {
        val res = apiJson.decodeFromString(AgentRunResponse.serializer(), """{"task_id":"task_abc","status":"running"}""")
        assertEquals("task_abc", res.taskId)
    }
}
