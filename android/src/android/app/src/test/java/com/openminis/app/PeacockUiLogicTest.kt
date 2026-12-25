package com.openminis.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Pure UI-logic tests: level-D gate, event notifications, statuses. */
class PeacockUiLogicTest {

    @Test fun levelDNeedsExplicitCard() {
        assertTrue(MainActivity.isExplicitApproval("D", false))
        assertTrue(MainActivity.isExplicitApproval("d", false))
        assertTrue(MainActivity.isExplicitApproval("", true))
        assertFalse(MainActivity.isExplicitApproval("C", false))
        assertFalse(MainActivity.isExplicitApproval("", false))
    }

    @Test fun eventHeadingsCoverRequiredNotifications() {
        assertEquals("✍️ كتابة آمنة تمت",
            MainActivity.eventHeading("safe_write", "info"))
        assertEquals("✅ مهمة اكتملت",
            MainActivity.eventHeading("eco_done", "success"))
        assertEquals("✅ مهمة اكتملت",
            MainActivity.eventHeading("scheduled_done", "success"))
        assertEquals("❌ مهمة فشلت",
            MainActivity.eventHeading("scheduled_error", "error"))
        assertEquals("⚠️ محتاج موافقتك",
            MainActivity.eventHeading("approval_required", "approval"))
        assertNull(MainActivity.eventHeading("internal_tick", "info"))
    }

    @Test fun eventKeyDedupes() {
        assertEquals("id:abc",
            MainActivity.eventKey("abc", "eco_done", "t", "1"))
        assertEquals(
            MainActivity.eventKey("", "eco_done", "t", "1"),
            MainActivity.eventKey("", "eco_done", "t", "1"))
    }

    @Test fun integrationStatusNeverInventsConnected() {
        assertEquals("✅ مربوط", MainActivity.integrationStatusAr("connected"))
        assertEquals("⚠️ يحتاج إعداد",
            MainActivity.integrationStatusAr("setup_required"))
        assertEquals("❔ الحالة غير معروفة",
            MainActivity.integrationStatusAr("whatever"))
    }

    @Test fun sanitizeStripsInternalWordingAndPaths() {
        val out = MainActivity.sanitizeUiText(
            "حذف نهائي لمعلومة من ذاكرة اللاب: C:\\Users\\x\\f.txt")
        assertFalse(out.contains("اللاب"))
        assertFalse(out.contains("C:"))
        assertFalse(MainActivity.sanitizeUiText("على السيرفر")
            .contains("سيرفر"))
    }

    @Test fun approvalDecisionIsOnceAndPermanent() {
        assertFalse(MainActivity.isApprovalDecided("a1", ""))
        val once = MainActivity.withApprovalDecided("", "a1")
        assertTrue(MainActivity.isApprovalDecided("a1", once))
        // Recording the same decision again changes nothing.
        assertEquals(once, MainActivity.withApprovalDecided(once, "a1"))
        val twice = MainActivity.withApprovalDecided(once, "b2")
        assertTrue(MainActivity.isApprovalDecided("a1", twice))
        assertTrue(MainActivity.isApprovalDecided("b2", twice))
        assertFalse(MainActivity.isApprovalDecided("", twice))
        assertFalse(MainActivity.isApprovalDecided("a", twice))
    }

    @Test fun eventHeadingsCoverBackendSpellings() {
        assertEquals("✍️ كتابة آمنة تمت",
            MainActivity.eventHeading("approved_write_notice", "info"))
        assertEquals("⚠️ محتاج موافقتك",
            MainActivity.eventHeading("approval_pending", "approval"))
        assertEquals("❌ مهمة فشلت",
            MainActivity.eventHeading("task_failed", "error"))
        assertEquals("✅ مهمة اكتملت",
            MainActivity.eventHeading("job_finished", "success"))
    }

    @Test fun sanitizeStripsEveryInternalWordForm() {
        for (raw in listOf(
                "شغال على اللابتوب", "من اللاب", "لاب", "على السيرفرات",
                "the laptop and the Server", "backend at 100.111.86.87:8080",
                "خوادم Peacock")) {
            val out = MainActivity.sanitizeUiText(raw)
            assertFalse(raw, out.contains("لاب"))
            assertFalse(raw, out.contains("سيرفر"))
            assertFalse(raw, out.lowercase().contains("laptop"))
            assertFalse(raw, out.lowercase().contains("server"))
            assertFalse(raw, out.contains("100.111"))
        }
        // A word merely containing the letters is left alone.
        assertEquals("قلاب", MainActivity.sanitizeUiText("قلاب"))
    }
}
