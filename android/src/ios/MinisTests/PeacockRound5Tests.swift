import XCTest
@testable import Minis

/// 0.1.38: the pure parts of the composer's native field and its fail-safe, Contract C9 on the
/// phone (scope, tail, the side-chat switch, presence and its expiry, the working line), the
/// own-relay rule and the phone-region check. Android: SyncEngineTest, PresenceTest,
/// CloudSignInTest; relay: tests/test_sync.py.
@MainActor
final class PeacockRound5Tests: XCTestCase {

    // MARK: - Composer field

    func testReturnIsOneAppendedNewline() {
        XCTAssertTrue(PeacockComposerField.isReturn(from: "hello", to: "hello\n"))
        XCTAssertTrue(PeacockComposerField.isReturn(from: "", to: "\n"))
        XCTAssertFalse(PeacockComposerField.isReturn(from: "hello", to: "hello"), "nothing typed")
        XCTAssertFalse(PeacockComposerField.isReturn(from: "hello", to: "hello\n\n"), "two at once is a paste")
        XCTAssertFalse(PeacockComposerField.isReturn(from: "hello", to: "hell\n"), "a character went too")
        XCTAssertFalse(PeacockComposerField.isReturn(from: "a\nb", to: "a\nb c"), "a newline in the middle is not Return")
    }

    func testReturnSendsWithAHardwareKeyboardOrThePreference() {
        XCTAssertTrue(PeacockComposerField.returnSends(hardwareKeyboard: true, preference: 0))
        XCTAssertTrue(PeacockComposerField.returnSends(hardwareKeyboard: false, preference: 1))
        XCTAssertFalse(PeacockComposerField.returnSends(hardwareKeyboard: false, preference: 0), "on-screen Return is a newline by default")
    }

    func testOverflowCountsLinesAndRoughWraps() {
        XCTAssertFalse(PeacockComposerField.overflows("one line", lines: 6))
        XCTAssertFalse(PeacockComposerField.overflows("1\n2\n3\n4\n5\n6", lines: 6), "six lines fit six")
        XCTAssertTrue(PeacockComposerField.overflows("1\n2\n3\n4\n5\n6\n7", lines: 6))
        XCTAssertTrue(PeacockComposerField.overflows(String(repeating: "word ", count: 80), lines: 6), "a long paragraph wraps past the cap")
    }

    // MARK: - Composer watch

    func testComposerIsMissingWhenNothingIsAttachedOrNothingHasHeight() {
        XCTAssertTrue(PeacockComposerWatch.isMissing(attached: 0, hostHeight: 80, frameHeight: 80), "no probe in a window")
        XCTAssertTrue(PeacockComposerWatch.isMissing(attached: 1, hostHeight: 0, frameHeight: 80), "the column collapsed")
        XCTAssertTrue(PeacockComposerWatch.isMissing(attached: 1, hostHeight: 80, frameHeight: 0), "the bar reports no height")
        XCTAssertFalse(PeacockComposerWatch.isMissing(attached: 1, hostHeight: 80, frameHeight: 64))
    }

    // MARK: - C9: scope, tail, the switch

    func testPullPathCarriesScopeAndTail() {
        XCTAssertEqual(PeacockSync.pullPath(since: 0, sideChats: false, tail: 300), "/v1/sync/changes?since=0&limit=500&scope=main&tail=300")
        XCTAssertEqual(PeacockSync.pullPath(since: 0, sideChats: true, tail: 300), "/v1/sync/changes?since=0&limit=500&scope=all&tail=300")
        XCTAssertEqual(PeacockSync.pullPath(since: 4711, sideChats: false), "/v1/sync/changes?since=4711&limit=500&scope=main", "a normal pull: no tail")
        XCTAssertEqual(PeacockSync.tail, 300)
    }

    func testSideChatsAreOnlyTakenWithTheSwitchOn() {
        XCTAssertTrue(PeacockSync.takes(kind: "main", sideChats: false))
        XCTAssertFalse(PeacockSync.takes(kind: "side", sideChats: false), "a side row is ignored while the switch is off")
        XCTAssertTrue(PeacockSync.takes(kind: "side", sideChats: true))
        XCTAssertTrue(PeacockSync.takes(kind: "main", sideChats: true))
    }

    func testSideChatSwitchDefaultsOff() {
        UserDefaults.standard.removeObject(forKey: "peacockmythos.sync.sidechats")
        XCTAssertFalse(PeacockSync.shared.sideChats)
    }

    // MARK: - C9: presence

    func testPresenceFrameParses() {
        let frame: [String: Any] = ["cid": "c1", "from": "dev-a", "device_name": "kwai", "working": true, "at": 1_700_000_000]
        let entry = PeacockPresence.parse(frame)
        XCTAssertEqual(entry?.cid, "c1")
        XCTAssertEqual(entry?.from, "dev-a")
        XCTAssertEqual(entry?.deviceName, "kwai")
        XCTAssertEqual(entry?.at.timeIntervalSince1970, 1_700_000_000)
        XCTAssertNil(PeacockPresence.parse(["from": "dev-a"]), "no cid, no entry")
        XCTAssertNil(PeacockPresence.parse(["cid": "c1"]), "no device, no entry")
        // relay 0.31: the frame says what the run is doing; without the fields it is plain working
        XCTAssertEqual(entry?.state, "working")
        XCTAssertEqual(entry?.detail, "")
        let step = PeacockPresence.parse(["cid": "c1", "from": "dev-a", "working": true, "at": 1, "state": "waiting", "detail": " a card "])
        XCTAssertEqual(step?.state, "waiting")
        XCTAssertEqual(step?.detail, "a card")
        let odd = PeacockPresence.parse(["cid": "c1", "from": "dev-a", "working": true, "at": 1, "state": "dancing", "detail": String(repeating: "x", count: 300)])
        XCTAssertEqual(odd?.state, "working")
        XCTAssertEqual(odd?.detail.count, 160)
    }

    func testWorkingSentenceFollowsTheStep() {
        let plain = PeacockPresence.Working(cid: "c1", from: "dev-a", deviceName: "kwai", at: Date())
        XCTAssertEqual(PeacockPresence.sentence(device: "kwai", entry: plain), String(format: AppLocalized("%@ is working…"), "kwai"))
        let step = PeacockPresence.Working(cid: "c1", from: "dev-a", deviceName: "kwai", at: Date(), state: "working", detail: "打开携程网站")
        XCTAssertEqual(PeacockPresence.sentence(device: "kwai", entry: step), String(format: AppLocalized("%1$@ is working: %2$@"), "kwai", "打开携程网站"))
        let card = PeacockPresence.Working(cid: "c1", from: "dev-a", deviceName: "kwai", at: Date(), state: "waiting", detail: "")
        XCTAssertEqual(PeacockPresence.sentence(device: "kwai", entry: card), String(format: AppLocalized("%@ is waiting for you"), "kwai"))
    }

    func testPresenceExpiresAfterTenMinutes() {
        let at = Date(timeIntervalSince1970: 1_700_000_000)
        XCTAssertTrue(PeacockPresence.isLive(at: at, now: at.addingTimeInterval(599)))
        XCTAssertFalse(PeacockPresence.isLive(at: at, now: at.addingTimeInterval(600)))
        XCTAssertFalse(PeacockPresence.isLive(at: at, now: at.addingTimeInterval(3600)))
        XCTAssertEqual(PeacockPresence.ttl, 600)
    }

    func testWorkingLineOnlyUnderARemoteUserLine() {
        let entry = PeacockPresence.Working(cid: "c1", from: "dev-a", deviceName: "kwai", at: Date())
        XCTAssertEqual(PeacockPresence.line(lastIsRemoteUser: true, lastFromDevice: "kwai", entry: entry, me: "dev-b"), "kwai")
        XCTAssertNil(PeacockPresence.line(lastIsRemoteUser: false, lastFromDevice: nil, entry: entry, me: "dev-b"), "our own line, or an assistant row: nothing")
        XCTAssertNil(PeacockPresence.line(lastIsRemoteUser: true, lastFromDevice: "kwai", entry: nil, me: "dev-b"), "nobody working: nothing")
        XCTAssertNil(PeacockPresence.line(lastIsRemoteUser: true, lastFromDevice: "kwai", entry: entry, me: "dev-a"), "our own presence echo is not shown")
        let unnamed = PeacockPresence.Working(cid: "c1", from: "dev-a", deviceName: "", at: Date())
        XCTAssertEqual(PeacockPresence.line(lastIsRemoteUser: true, lastFromDevice: "Pixel 8", entry: unnamed, me: "dev-b"), "Pixel 8", "the caption's device name stands in")
    }

    // MARK: - Own relay

    func testRelayAddressesAreNormalised() {
        XCTAssertEqual(PeacockCloud.normalizedRelay("relay.example.org"), "https://relay.example.org")
        XCTAssertEqual(PeacockCloud.normalizedRelay(" https://relay.example.org/ "), "https://relay.example.org")
        XCTAssertEqual(PeacockCloud.normalizedRelay("http://192.168.1.20:8787/"), "http://192.168.1.20:8787")
        XCTAssertNil(PeacockCloud.normalizedRelay(""))
        XCTAssertNil(PeacockCloud.normalizedRelay("https://"))
    }

    func testPrivateHosts() {
        for host in ["10.0.0.5", "192.168.1.20", "172.16.0.1", "172.31.255.1", "localhost", "mac.local", "studio.tail1234.ts.net"] {
            XCTAssertTrue(PeacockCloud.isPrivateHost(host), host)
        }
        for host in ["172.15.0.1", "172.32.0.1", "relay.example.org", "11.0.0.1", "example.local.com"] {
            XCTAssertFalse(PeacockCloud.isPrivateHost(host), host)
        }
        // one rule with the proxy's bypass and Android's LanOnly: parsed addresses, not prefixes
        for host in ["10.foo.example.com", "192.168.example.org", "127.example.org", "ts.net.example.org", "100.128.0.1", "2001:db8::1", "[2001:db8::1]"] {
            XCTAssertFalse(PeacockCloud.isPrivateHost(host), host)
        }
        for host in ["100.64.0.1", "100.101.102.103", "169.254.3.4", "127.0.0.1", "[::1]", "fd00::1", "[fe80::1%en0]", "desktop", "nas.lan", "box.home.arpa", "LOCALHOST"] {
            XCTAssertTrue(PeacockCloud.isPrivateHost(host), host)
        }
    }

    func testHttpsIsRequiredUnlessPrivate() {
        XCTAssertNil(PeacockCloud.relayProblem("https://relay.example.org"))
        XCTAssertNil(PeacockCloud.relayProblem("relay.example.org"), "no scheme means https")
        XCTAssertNil(PeacockCloud.relayProblem("http://192.168.1.20:8787"))
        XCTAssertNil(PeacockCloud.relayProblem("http://mac.local:8787"))
        XCTAssertNotNil(PeacockCloud.relayProblem("http://relay.example.org"), "plain http on the internet")
        XCTAssertNotNil(PeacockCloud.relayProblem("ftp://relay.example.org"))
        XCTAssertNotNil(PeacockCloud.relayProblem(""))
    }

    // MARK: - Phone region

    func testNumbersOutsideMainlandChinaAreToldBeforeTheRequest() {
        XCTAssertTrue(PeacockCloud.needsEmailInstead(identifier: "+1 415 555 0100"))
        XCTAssertTrue(PeacockCloud.needsEmailInstead(identifier: "+44 7700 900123"))
        XCTAssertTrue(PeacockCloud.needsEmailInstead(identifier: "0081-90-1234-5678"))
        XCTAssertFalse(PeacockCloud.needsEmailInstead(identifier: "+86 138 0013 8000"))
        XCTAssertFalse(PeacockCloud.needsEmailInstead(identifier: "0086 13800138000"))
        XCTAssertFalse(PeacockCloud.needsEmailInstead(identifier: "13800138000"), "bare digits are the relay's call")
        XCTAssertFalse(PeacockCloud.needsEmailInstead(identifier: "someone@example.org"))
        XCTAssertFalse(PeacockCloud.needsEmailInstead(identifier: ""))
    }

    func testPhoneRegionErrorSaysTheSameSentence() {
        let error = PeacockCloudError(code: "phone_region", message: "sms only for +86", status: 400)
        XCTAssertEqual(PeacockCloud.describe(error), PeacockCloud.phoneRegionSentence)
        XCTAssertFalse(PeacockCloud.phoneRegionSentence.isEmpty)
    }
}
