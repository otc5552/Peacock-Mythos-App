package io.github.peacockmythos.sync

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class RemoteTaskReplyStatusTest {
    @Test fun `a status line while a tool runs becomes that card's title`() {
        val reply = RemoteTaskReply("desk")
        reply.event(JSONObject("""{"stage":"tool","id":"one","name":"files","summary":"Read notes.md"}"""))
        reply.event(JSONObject("""{"stage":"status","tool":"files","text":"writing the arguments for files"}"""))
        assertEquals(1, reply.blocks.size)
        assertEquals("writing the arguments for files", reply.blocks[0].toolTitle)
    }

    @Test fun `a status without a tool is one line that updates in place`() {
        val reply = RemoteTaskReply("desk")
        reply.event(JSONObject("""{"stage":"status","text":"choosing a tool"}"""))
        reply.event(JSONObject("""{"stage":"status","text":"answering without a tool"}"""))
        assertEquals(1, reply.blocks.size)
        assertEquals("info", reply.blocks[0].kind)
        assertEquals("answering without a tool", reply.blocks[0].content)
    }

    @Test fun `a finished tool keeps its own title`() {
        val reply = RemoteTaskReply("desk")
        reply.event(JSONObject("""{"stage":"tool","id":"one","name":"files","summary":"Read notes.md"}"""))
        reply.event(JSONObject("""{"stage":"tool_result","id":"one","ok":true,"summary":"done"}"""))
        reply.event(JSONObject("""{"stage":"status","tool":"files","text":"late status"}"""))
        assertEquals("Read notes.md", reply.blocks[0].toolTitle)
        assertEquals(2, reply.blocks.size)
        assertEquals("info", reply.blocks[1].kind)
    }
}
