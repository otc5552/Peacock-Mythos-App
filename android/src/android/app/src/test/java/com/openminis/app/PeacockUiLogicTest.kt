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
}
