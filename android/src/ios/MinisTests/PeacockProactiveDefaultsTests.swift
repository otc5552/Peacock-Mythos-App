import Foundation
import UserNotifications
import XCTest
@testable import Minis

final class PeacockProactiveDefaultsTests: XCTestCase {
    private func withDefaults<T>(_ body: (UserDefaults) throws -> T) rethrows -> T {
        let suite = "peacockmythos-proactive-defaults-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        return try body(defaults)
    }

    func testUnsetPreparationAndDeadlineRemindersAreEnabledWithoutWritingAChoice() {
        withDefaults { defaults in
            XCTAssertTrue(PeacockFeedChatIndex.preparationEnabled(in: defaults))
            XCTAssertTrue(PeacockFeedChatIndex.allowsChatCheckIn(in: defaults))
            XCTAssertTrue(PeacockGoalDeadline.notificationsEnabled(in: defaults))
            XCTAssertNil(defaults.object(forKey: PeacockFeedChatIndex.setting))
            XCTAssertNil(defaults.object(forKey: PeacockGoalDeadline.notifyPreference))
            XCTAssertNil(defaults.object(forKey: PeacockCalendarWatch.selection))
        }
    }

    func testExplicitFalseAndTrueSurviveReloadAndAccountPreferenceRestore() throws {
        try withDefaults { defaults in
            let keys = [PeacockFeedChatIndex.setting, PeacockGoalDeadline.notifyPreference]
            for value in [false, true] {
                for key in keys {
                    XCTAssertTrue(PeacockAccountData.isAccountPref(key))
                    defaults.set(value, forKey: key)
                }
                let saved = defaults.dictionaryRepresentation().filter { PeacockAccountData.isAccountPref($0.key) }
                let data = try PropertyListSerialization.data(fromPropertyList: saved, format: .binary, options: 0)
                // A different account has no choice. Reading its defaults must not change the saved account.
                for key in keys { defaults.removeObject(forKey: key) }
                XCTAssertTrue(PeacockFeedChatIndex.preparationEnabled(in: defaults))
                XCTAssertTrue(PeacockGoalDeadline.notificationsEnabled(in: defaults))
                let restored = try XCTUnwrap(PropertyListSerialization.propertyList(from: data, options: [], format: nil) as? [String: Any])
                for (key, choice) in restored where PeacockAccountData.isAccountPref(key) {
                    defaults.set(choice, forKey: key)
                }
                XCTAssertEqual(PeacockFeedChatIndex.preparationEnabled(in: defaults), value)
                XCTAssertEqual(PeacockFeedChatIndex.allowsChatCheckIn(in: defaults), value)
                XCTAssertEqual(PeacockGoalDeadline.notificationsEnabled(in: defaults), value)
            }
            defaults.set(false, forKey: PeacockChatOutreach.preference)
            XCTAssertTrue(PeacockFeedChatIndex.preparationEnabled(in: defaults))
            XCTAssertFalse(PeacockFeedChatIndex.allowsChatCheckIn(in: defaults))
        }
    }

    func testNotificationDefaultDoesNotGrantSystemPermissionOrOverrideOptOuts() {
        withDefaults { defaults in
            for status in [UNAuthorizationStatus.notDetermined, .denied] {
                XCTAssertFalse(PeacockDeadlineNotifications.permitsNotification(authorization: status, in: defaults))
            }
            for status in [UNAuthorizationStatus.authorized, .provisional, .ephemeral] {
                XCTAssertTrue(PeacockDeadlineNotifications.permitsNotification(authorization: status, in: defaults))
                for key in [PeacockGoalDeadline.notifyPreference, PeacockGoalDeadline.preference, "peacockmythos.shell.enabled"] {
                    defaults.set(false, forKey: key)
                    XCTAssertFalse(PeacockDeadlineNotifications.permitsNotification(authorization: status, in: defaults), key)
                    defaults.removeObject(forKey: key)
                }
            }
        }
    }

    func testDefaultPreparationDoesNotPromoteOldCheckInEvidence() throws {
        let now = Date()
        let oldCheckIn = PeacockFeedChatContext.Reference(session: "main", message: "check-in-only", at: now, mainOnly: true)
        let selectedPreparation = PeacockFeedChatContext.Reference(session: "side", message: "already-selected", at: now)
        let newComposer = PeacockFeedChatContext.Reference(session: "side", message: "new-send", at: now)
        // The same JSON is used by the account index before and after an upgrade or restore.
        let data = try JSONEncoder().encode([oldCheckIn, selectedPreparation])
        var restored = try JSONDecoder().decode([PeacockFeedChatContext.Reference].self, from: data)
        XCTAssertEqual(PeacockFeedChatContext.forPreparation(restored), [selectedPreparation])
        restored.append(newComposer)
        XCTAssertEqual(PeacockFeedChatContext.forPreparation(restored), [selectedPreparation, newComposer])
        XCTAssertEqual(restored.filter { $0.session == "main" }, [oldCheckIn], "Existing chat check-ins keep their own evidence.")
    }

    @MainActor
    func testTurningOffDefaultPreparationClearsEvidenceAndRejectsAnInFlightSend() throws {
        let defaults = UserDefaults.standard
        let index = "peacockmythos.feed.chat.references"
        let keys = [PeacockFeedChatIndex.setting, PeacockChatOutreach.preference, index]
        let saved = defaults.dictionaryRepresentation().filter { keys.contains($0.key) }
        defer {
            for key in keys { defaults.removeObject(forKey: key) }
            for (key, value) in saved { defaults.set(value, forKey: key) }
            PeacockFeedChatIndex.invalidate()
        }
        for key in keys { defaults.removeObject(forKey: key) }
        XCTAssertTrue(PeacockFeedChatIndex.enabled)
        XCTAssertNil(PeacockFeedChatIndex.ticket(session: nil, memory: false))
        let pendingSend = try XCTUnwrap(PeacockFeedChatIndex.ticket(session: nil, memory: true))
        let reference = PeacockFeedChatContext.Reference(session: "main", message: "earlier-send", at: Date())
        defaults.set(try JSONEncoder().encode([reference]), forKey: index)

        PeacockFeedChatIndex.setEnabled(false)
        XCTAssertFalse(PeacockFeedChatIndex.enabled)
        XCTAssertFalse(PeacockFeedChatIndex.allowsChatCheckIn())
        XCTAssertNil(defaults.object(forKey: index))
        XCTAssertNil(PeacockFeedChatIndex.ticket(session: nil, memory: true))

        PeacockFeedChatIndex.setEnabled(true)
        let newSend = try XCTUnwrap(PeacockFeedChatIndex.ticket(session: nil, memory: true))
        XCTAssertNotEqual(pendingSend.generation, newSend.generation)
        PeacockFeedChatIndex.record(pendingSend, session: "main", message: "late-send")
        XCTAssertNil(defaults.object(forKey: index))

        // Account changes invalidate the same ticket before any new account can record it.
        PeacockFeedChatIndex.invalidate()
        PeacockFeedChatIndex.record(newSend, session: "main", message: "previous-account-send")
        XCTAssertNil(defaults.object(forKey: index))
    }
}
