import XCTest
@testable import Minis

/// The bookkeeping behind `stop {call | conversation}` on the iPhone (docs/hub.md): the run a
/// `stop` ends is the one the task frame opened, or the sender's run in the named conversation,
/// and never another device's. The Android twin is HubTasksTest.
@MainActor
final class PeacockHubTasksTests: XCTestCase {

    override func setUp() {
        super.setUp()
        PeacockHubTasks.running = [:]
    }

    override func tearDown() {
        PeacockHubTasks.running = [:]
        super.tearDown()
    }

    func testPromptCarriesTheAskingDevicesLanguage() {
        // A device's Muse gets the context and, with `language`, the language to answer in.
        let fromPhone = PeacockHubTasks.prompt(text: "weather tomorrow", senderName: "Pixel", senderKind: "phone", language: "zh-Hans")
        XCTAssertTrue(fromPhone.contains("Pixel"))
        XCTAssertTrue(fromPhone.contains("tagged zh-Hans"))
        XCTAssertTrue(fromPhone.hasSuffix("\n\nweather tomorrow"))
        // Without the tag the model goes by the text; nothing is said about a language tag.
        let untagged = PeacockHubTasks.prompt(text: "weather tomorrow", senderName: "Pixel", senderKind: "computer", language: nil)
        XCTAssertFalse(untagged.contains("tagged"))
        XCTAssertEqual(PeacockHubTasks.prompt(text: "weather tomorrow", senderName: "Pixel", senderKind: "computer", language: "  "), untagged, "blank counts as absent")
        // A web console speaks for the person: no context line, the tag still counts.
        let fromWeb = PeacockHubTasks.prompt(text: "weather tomorrow", senderName: "web", senderKind: "web", language: "fr")
        XCTAssertEqual(fromWeb, "Answer in the language tagged fr; the device that asked shows its screens in it.\n\nweather tomorrow")
        XCTAssertEqual(PeacockHubTasks.prompt(text: "weather tomorrow", senderName: "web", senderKind: "web", language: nil), "weather tomorrow")
        // An overlong tag is cut, so a stray value cannot pad the prompt.
        XCTAssertTrue(PeacockHubTasks.prompt(text: "x", senderName: "web", senderKind: "web", language: String(repeating: "a", count: 80)).contains("tagged " + String(repeating: "a", count: 20) + ";"))
    }

    func testConversationKeyIsTheNamedOneOrOnePerDevice() {
        XCTAssertEqual(PeacockHubTasks.conversationKey(senderId: "mac", conversation: nil), "from-mac")
        XCTAssertEqual(PeacockHubTasks.conversationKey(senderId: "mac", conversation: "  "), "from-mac")
        XCTAssertEqual(PeacockHubTasks.conversationKey(senderId: "", conversation: nil), "from-unknown")
        XCTAssertEqual(PeacockHubTasks.conversationKey(senderId: "mac", conversation: "t-1"), "t-1")
    }

    func testStopByCallFindsTheRunTheFrameOpened() {
        PeacockHubTasks.running["c1"] = .init(senderId: "mac", conversation: "from-mac")
        XCTAssertEqual(PeacockHubTasks.find(senderId: "mac", callId: "c1", conversation: nil), "c1")
        XCTAssertNil(PeacockHubTasks.find(senderId: "mac", callId: "c9", conversation: "elsewhere"))
        XCTAssertNil(PeacockHubTasks.find(senderId: "mac", callId: "c9", conversation: nil))
        XCTAssertNil(PeacockHubTasks.find(senderId: "mac", callId: "c9", conversation: "from-mac"))
        XCTAssertFalse(PeacockHubTasks.stop(args: ["call": "c9"], from: ["id": "mac"]))
        XCTAssertEqual(PeacockHubTasks.running["c1"]?.stopped, false)
    }

    func testStopByConversationDefaultsToTheSendersOwn() {
        PeacockHubTasks.running["c1"] = .init(senderId: "mac", conversation: "from-mac")
        PeacockHubTasks.running["c2"] = .init(senderId: "mac", conversation: "t-1")
        XCTAssertEqual(PeacockHubTasks.find(senderId: "mac", callId: nil, conversation: nil), "c1")
        XCTAssertEqual(PeacockHubTasks.find(senderId: "mac", callId: "", conversation: "t-1"), "c2")
        XCTAssertNil(PeacockHubTasks.find(senderId: "mac", callId: nil, conversation: "t-2"))
    }

    func testAnotherDeviceCannotStopIt() {
        PeacockHubTasks.running["c1"] = .init(senderId: "mac", conversation: "t-1")
        XCTAssertNil(PeacockHubTasks.find(senderId: "pc", callId: "c1", conversation: nil))
        XCTAssertNil(PeacockHubTasks.find(senderId: "pc", callId: nil, conversation: "t-1"))
        XCTAssertFalse(PeacockHubTasks.stop(args: ["call": "c1"], from: ["id": "pc"]))
        XCTAssertEqual(PeacockHubTasks.running["c1"]?.stopped, false)
    }

    func testStopMarksTheRunSoTheTaskAnswersCancelled() {
        PeacockHubTasks.running["c1"] = .init(senderId: "mac", conversation: "from-mac")
        XCTAssertTrue(PeacockHubTasks.stop(args: [:], from: ["id": "mac"]))
        XCTAssertEqual(PeacockHubTasks.running["c1"]?.stopped, true)
        XCTAssertFalse(PeacockHubTasks.stop(args: ["conversation": "none"], from: ["id": "mac"]))
    }
}
