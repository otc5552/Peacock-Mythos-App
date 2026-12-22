package io.github.peacockmythos.chat

import com.openminis.app.laptop.LaptopTurn
import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the phone renders from the laptop runtime's event timeline. */
class LaptopTurnTest {

    private fun events(vararg items: String) = JSONArray(items.toList())

    @Test
    fun `the reply and its tool activity both survive the trip`() {
        val timeline = events(
            """{"type":"user","text":"اعمل على الريبو"}""",
            """{"type":"tool","tool":"github","step":"بقرأ الملفات"}""",
            """{"type":"assistant","text":"خلصت: فيه 3 ملفات","final":true}""",
        )
        val items = LaptopTurn.render(timeline)
        assertEquals(2, items.size)
        val tool = items[0] as LaptopTurn.Item.Tool
        assertEquals("github", tool.name)
        assertEquals("بقرأ الملفات", tool.step)
        assertEquals("خلصت: فيه 3 ملفات", (items[1] as LaptopTurn.Item.Reply).text)
        assertEquals("خلصت: فيه 3 ملفات", LaptopTurn.reply(timeline))
    }

    @Test
    fun `the user's own line is not rendered twice`() {
        val timeline = events(
            """{"type":"user","text":"مرحبا"}""",
            """{"type":"assistant","text":"أهلاً"}""",
        )
        assertEquals(1, LaptopTurn.render(timeline).size)
    }

    @Test
    fun `an event shape this build does not know stays visible instead of vanishing`() {
        val timeline = events("""{"type":"future_thing","text":"something happened"}""")
        val items = LaptopTurn.render(timeline)
        assertEquals(1, items.size)
        assertTrue(items[0] is LaptopTurn.Item.Notice)
        assertEquals("something happened", (items[0] as LaptopTurn.Item.Notice).text)
    }

    @Test
    fun `an empty or missing timeline renders nothing rather than failing`() {
        assertEquals(0, LaptopTurn.render(null).size)
        assertEquals(0, LaptopTurn.render(JSONArray()).size)
        assertEquals("", LaptopTurn.reply(null))
    }

    @Test
    fun `a notice reaches the person`() {
        val timeline = events("""{"type":"notice","level":"info","text":"الجلسة اتقفلت"}""")
        val items = LaptopTurn.render(timeline)
        assertEquals("الجلسة اتقفلت", (items.single() as LaptopTurn.Item.Notice).text)
    }
}
