import Foundation
import XCTest
@testable import Minis

final class PeacockUnattendedApprovalTests: XCTestCase {
    func testUpgradeKeepsPreviousChoiceUntilThePersonEnablesNewActions() throws {
        let suite = "peacockMythos-unattended-tests-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }

        XCTAssertEqual(PeacockSafetyLevel.choice(in: defaults), .balanced)
        defaults.set("cautious", forKey: PeacockSafetyLevel.legacyKey)
        XCTAssertEqual(PeacockSafetyLevel.choice(in: defaults), .cautious)
        defaults.set("unattended", forKey: PeacockSafetyLevel.legacyKey)
        XCTAssertEqual(PeacockSafetyLevel.choice(in: defaults), .unattended)
        XCTAssertFalse(PeacockSafetyLevel.allowsNewLocalActions(in: defaults))

        defaults.set("unattended", forKey: PeacockSafetyLevel.key)
        XCTAssertTrue(PeacockSafetyLevel.allowsNewLocalActions(in: defaults))
        defaults.set("balanced", forKey: PeacockSafetyLevel.key)
        XCTAssertEqual(PeacockSafetyLevel.choice(in: defaults), .balanced)
        XCTAssertFalse(PeacockSafetyLevel.allowsNewLocalActions(in: defaults))
    }

    func testNewLocalBrowserActionsContinueWithoutAStoredGrant() {
        let level = PeacockSafetyLevel.unattended
        XCTAssertFalse(level.stopsBrowserAction(.navigate, allowsNewLocalActions: false))
        for action in [BrowserAction.click, .type] {
            XCTAssertTrue(level.stopsBrowserAction(action, allowsNewLocalActions: false))
            XCTAssertFalse(level.stopsBrowserAction(action, allowsNewLocalActions: true))
        }
        for action in [BrowserAction.executeJS, .getCookies, .setCookies] {
            XCTAssertTrue(level.stopsBrowserAction(action, allowsNewLocalActions: true))
            XCTAssertFalse(PeacockSafetyLevel.balanced.stopsBrowserAction(action, allowsNewLocalActions: false))
        }
        XCTAssertFalse(level.stopsBrowserAction(.handOver, allowsNewLocalActions: false))
        XCTAssertFalse(level.stopsBrowserAction(.handOver, allowsNewLocalActions: true))
    }

    func testUnattendedPromptAllowsEssentialHandOverAndUserProvidedCredentials() throws {
        let localPrompt = try XCTUnwrap(
            PeacockSafetyLevel.promptParagraph(level: .unattended, allowsNewLocalActions: true, isDirectLocalTurn: true)
        )
        XCTAssertTrue(localPrompt.contains("hand_over"))
        XCTAssertTrue(localPrompt.contains("non-payment account login credentials"))
        XCTAssertNil(PeacockSafetyLevel.promptParagraph(level: .balanced))
    }

    func testUnattendedSettingsAreLimitedToNormalInterfacePreferences() {
        func item(_ path: String, risk: ConfigRisk = .normal) -> PendingConfigChangeItem {
            PendingConfigChangeItem(id: UUID().uuidString, displayName: "", path: path,
                                    oldDisplay: "", newDisplay: "", verb: "set", risk: risk)
        }
        XCTAssertTrue(PeacockSafetyLevel.canApplyUnattendedConfig(item("appearance.theme")))
        XCTAssertTrue(PeacockSafetyLevel.canApplyUnattendedConfig(item("chat.inputFontSize")))
        XCTAssertFalse(PeacockSafetyLevel.canApplyUnattendedConfig(item("chat.sensitive", risk: .sensitive)))
        XCTAssertFalse(PeacockSafetyLevel.canApplyUnattendedConfig(item("providers.add")))
        XCTAssertFalse(PeacockSafetyLevel.canApplyUnattendedConfig(item("sync.memory")))
        XCTAssertFalse(PeacockSafetyLevel.canApplyUnattendedConfig(item("logs.enabled")))
        XCTAssertFalse(PeacockSafetyLevel.canApplyUnattendedConfig(item("permissions.minisConfig", risk: .destructive)))
    }
}
