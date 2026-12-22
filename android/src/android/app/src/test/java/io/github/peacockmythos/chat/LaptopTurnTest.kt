package io.github.peacockmythos.chat

import com.openminis.app.laptop.LaptopTurn
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the phone renders from the laptop runtime's event timeline. */
class LaptopTurnTest {

    private fun event(vararg pairs: Pair<String, String>) = mapOf(*pairs)

    @Test
    fun `the reply and its tool activity both survive the trip`() {
        val timeline = listOf(
            event("type" to "user", "text" to "اعمل على الريبو"),
            event("type" to "tool", "tool" to "github", "step" to "بقرأ الملفات"),
            event("type" to "assistant", "text" to "خلصت: فيه 3 ملفات", "final" to "true"),
        )
        val items = LaptopTurn.renderEvents(timeline)
        assertEquals(2, items.size)
        val tool = items[0] as LaptopTurn.Item.Tool
        assertEquals("github", tool.name)
        assertEquals("بقرأ الملفات", tool.step)
        assertEquals("خلصت: فيه 3 ملفات", (items[1] as LaptopTurn.Item.Reply).text)
        assertEquals(
            "خلصت: فيه 3 ملفات",
            items.filterIsInstance<LaptopTurn.Item.Reply>().joinToString("\n\n") { it.text },
        )
    }

    @Test
    fun `the user's own line is not rendered twice`() {
        val timeline = listOf(
            event("type" to "user", "text" to "مرحبا"),
            event("type" to "assistant", "text" to "أهلاً"),
        )
        assertEquals(1, LaptopTurn.renderEvents(timeline).size)
    }

    @Test
    fun `an event shape this build does not know stays visible instead of vanishing`() {
        val timeline = listOf(event("type" to "future_thing", "text" to "something happened"))
        val items = LaptopTurn.renderEvents(timeline)
        assertEquals(1, items.size)
        assertTrue(items[0] is LaptopTurn.Item.Notice)
        assertEquals("something happened", (items[0] as LaptopTurn.Item.Notice).text)
    }

    @Test
    fun `an empty or missing timeline renders nothing rather than failing`() {
        assertEquals(0, LaptopTurn.render(null).size)
        assertEquals(0, LaptopTurn.renderEvents(emptyList()).size)
        assertEquals("", LaptopTurn.reply(null))
    }

    @Test
    fun `a notice reaches the person`() {
        val timeline = listOf(
            event("type" to "notice", "level" to "info", "text" to "الجلسة اتقفلت"),
        )
        val items = LaptopTurn.renderEvents(timeline)
        assertEquals("الجلسة اتقفلت", (items.single() as LaptopTurn.Item.Notice).text)
    }
}
