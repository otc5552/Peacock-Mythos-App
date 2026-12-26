import XCTest
@testable import Minis

final class PeacockCodingTimelineTests: XCTestCase {
    func testToolsGroupAboveAllRepliesWithoutMovingUserMessages() {
        let items = [
            PeacockCodingItem(["id": "u1", "turn_id": "t1", "kind": "message", "role": "user"]),
            PeacockCodingItem(["id": "a1", "turn_id": "t1", "kind": "message", "role": "assistant"]),
            PeacockCodingItem(["id": "c1", "turn_id": "t1", "kind": "command"]),
            PeacockCodingItem(["id": "p1", "turn_id": "t1", "kind": "file_change"]),
            PeacockCodingItem(["id": "a2", "turn_id": "t1", "kind": "message", "role": "assistant"]),
            PeacockCodingItem(["id": "u2", "turn_id": "t2", "kind": "message", "role": "user"]),
            PeacockCodingItem(["id": "c2", "turn_id": "t2", "kind": "tool"]),
            PeacockCodingItem(["id": "a3", "turn_id": "t2", "kind": "message", "role": "assistant"]),
        ]
        let groups = PeacockCodingTurn.group(items)
        XCTAssertEqual(groups.count, 4)
        XCTAssertEqual(groups[0].messages.map(\.id), ["u1"])
        XCTAssertTrue(groups[0].tools.isEmpty)
        XCTAssertEqual(groups[1].messages.map(\.id), ["a1", "a2"])
        XCTAssertEqual(groups[1].tools.map(\.id), ["c1", "p1"])
        XCTAssertEqual(groups[2].messages.map(\.id), ["u2"])
        XCTAssertEqual(groups[3].tools.map(\.id), ["c2"])
    }

    func testToolGroupKeepsIdentityDuringStreamingAndHandlesMissingTurnIds() {
        let command = PeacockCodingItem(["id": "c1", "kind": "command", "status": "running"])
        let reply = PeacockCodingItem(["id": "a1", "kind": "message", "role": "assistant"])
        let user = PeacockCodingItem(["id": "u2", "kind": "message", "role": "user"])
        let second = PeacockCodingItem(["id": "c2", "turn_id": "t2", "kind": "tool"])
        let third = PeacockCodingItem(["id": "c3", "turn_id": "t3", "kind": "tool"])
        XCTAssertEqual(PeacockCodingTurn.group([command])[0].id,
                       PeacockCodingTurn.group([command, reply])[0].id)
        let groups = PeacockCodingTurn.group([command, reply, user, second, third])
        XCTAssertEqual(groups.map(\.id), ["c1", "u2", "c2", "c3"])
        XCTAssertTrue(PeacockCodingTurn.group([]).isEmpty)
    }

    func testFileDetailTargetKeepsItsOwnReferenceAndRun() {
        let file = PeacockCodingFile(path: "a.swift", reference: "p1:0", additions: 2, deletions: 1)
        let target = PeacockCodingDetailTarget.file(file, runId: "r1")
        guard case let .file(selected, runId) = target else {
            return XCTFail("A file opens a diff, not execution details")
        }
        XCTAssertEqual(selected.reference, "p1:0")
        XCTAssertEqual(runId, "r1")
        XCTAssertEqual(target.id, "file|r1|p1:0")
    }

    func testContinuationTextMatchesHistoryWithoutAnExtraUserMessage() {
        let text = "Continuing an earlier chat titled 'test'.\n\nLast exchange:\nassistant: context\n\nNow: how many?"
        let run = PeacockCodingBridge.LiveRun(text: text, status: "done")
        let items = [
            PeacockCodingItem(["id": "u", "sequence": 1, "role": "user", "text": text]),
            PeacockCodingItem(["id": "a", "sequence": 2, "role": "assistant", "text": "19"]),
        ]
        XCTAssertTrue(PeacockCodingBridge.hasRecordedReply(run, in: items, before: []))
        XCTAssertFalse(PeacockCodingBridge.hasRecordedReply(run, in: items, before: ["u"]))
        XCTAssertFalse(PeacockCodingBridge.hasRecordedReply(
            PeacockCodingBridge.LiveRun(text: "how many?", status: "done"), in: items, before: []))
        XCTAssertFalse(PeacockCodingBridge.hasRecordedReply(
            PeacockCodingBridge.LiveRun(text: text), in: items, before: []))
    }

    func testResumeConflictArrivesThroughOwnedRunSnapshot() {
        let run = PeacockCodingBridge.LiveRun(text: "how many?", id: "r1")
        let failed = PeacockCodingBridge.snapshot(run, reply: ["runs": [
            ["id": "r1", "status": "failed", "resume_conflict": [
                "process": "codex (PID 123)", "continuation": "context\nNow: how many?",
            ]],
        ]])
        XCTAssertEqual(failed.resumeConflict?.process, "codex (PID 123)")
        XCTAssertEqual(failed.resumeConflict?.continuation, "context\nNow: how many?")
        XCTAssertFalse(failed.isActive)
    }
    func testStableItemRevisionsReplace() {
        let started = PeacockCodingItem(["id": "c1", "revision": 1, "status": "running"])
        let ended = PeacockCodingItem(["id": "c1", "revision": 2, "status": "completed"])
        let merged = PeacockCodingItem.merge([started], [ended, started])
        XCTAssertEqual(merged.count, 1)
        XCTAssertEqual(merged[0].status, "completed")
    }

    func testLiveEventUsesSameIdentity() {
        let event: [String: Any] = ["kind": "item", "item": ["id": "c1", "revision": 1, "kind": "command"]]
        var run = PeacockCodingBridge.LiveRun(text: "test")
        run = PeacockCodingBridge.step(run, event: event)
        run = PeacockCodingBridge.step(run, event: event)
        XCTAssertEqual(run.items.count, 1)
    }

    func testAuthorizationAndSnapshotFollowOnlyTheSentRun() {
        var run = PeacockCodingBridge.LiveRun(text: "test", status: "starting")
        XCTAssertTrue(run.isActive)
        run = PeacockCodingBridge.step(run, event: ["kind": "authorization"])
        XCTAssertEqual(run.status, "authorizing")
        run = PeacockCodingBridge.finish(run, reply: ["id": "r1", "status": "running"])
        let other: [String: Any] = ["runs": [["id": "r2", "status": "done", "output": "other"]]]
        XCTAssertEqual(PeacockCodingBridge.snapshot(run, reply: other), run)
        run = PeacockCodingBridge.snapshot(run, reply: ["runs": [
            ["id": "r1", "session_id": "new-session", "status": "done", "output": "finished"],
        ]])
        XCTAssertFalse(run.isActive)
        XCTAssertEqual(run.sessionId, "new-session")
        XCTAssertEqual(run.output, "finished")
    }

    func testSnapshotReportsFailureAndStopWithoutWaitingForSend() {
        let run = PeacockCodingBridge.LiveRun(text: "test", id: "r1")
        let failed = PeacockCodingBridge.snapshot(run, reply: ["runs": [
            ["id": "r1", "status": "failed", "error": "quota"],
        ]])
        XCTAssertFalse(failed.isActive)
        XCTAssertEqual(failed.error, "quota")
        let stopped = PeacockCodingBridge.snapshot(run, reply: ["runs": [["id": "r1", "status": "stopped"]]])
        XCTAssertFalse(stopped.isActive)
        XCTAssertEqual(stopped.status, "stopped")
    }

    func testFileChangesAppearUnderOnlyTheLastReplyOfTheirTurn() {
        let earlier = PeacockCodingItem(["id": "a1", "turn_id": "t1", "role": "assistant", "kind": "message"])
        let final = PeacockCodingItem(["id": "a2", "turn_id": "t1", "role": "assistant", "kind": "message"])
        let patch = PeacockCodingItem(["id": "p1", "turn_id": "t1", "kind": "file_change",
                                       "files": [["path": "a.swift", "diff_reference": "p1:0"]]])
        let other = PeacockCodingItem(["id": "p2", "turn_id": "t2", "kind": "file_change",
                                       "files": [["path": "b.swift"]]])
        let failed = PeacockCodingItem(["id": "p3", "turn_id": "t1", "kind": "file_change",
                                        "status": "failed", "files": [["path": "c.swift"]]])
        let items = [earlier, patch, final, other, failed]
        XCTAssertTrue(PeacockCodingItem.changes(after: earlier, in: items).isEmpty)
        XCTAssertEqual(PeacockCodingItem.changes(after: final, in: items).map(\.id), ["p1"])
    }

    func testDiffHasOnlyRecordedLineNumbers() {
        let raw = PeacockCodingDiffLine.parse("@@\n-old\n+new")
        XCTAssertNil(raw[1].old)
        XCTAssertNil(raw[2].new)
        let unified = PeacockCodingDiffLine.parse("@@ -3,2 +7,2 @@\n-old\n+new\n context")
        XCTAssertEqual(unified[1].old, 3)
        XCTAssertEqual(unified[2].new, 7)
        XCTAssertEqual(unified[3].old, 4)
        XCTAssertEqual(unified[3].new, 8)
    }

    func testDiffGutterOnlyReservesSpaceForRecordedNumbers() {
        let raw = PeacockCodingDiffLine.parse("@@\n-old\n+new")
        XCTAssertEqual(PeacockCodingDiffLine.numberWidth(in: raw), 0)
        let numbered = PeacockCodingDiffLine.parse("@@ -3,2 +7,2 @@\n-old\n+new")
        XCTAssertEqual(PeacockCodingDiffLine.numberWidth(in: numbered), 20)
        let large = PeacockCodingDiffLine.parse("@@ -12345,1 +12345,1 @@\n context")
        XCTAssertEqual(PeacockCodingDiffLine.numberWidth(in: large), 44)
        XCTAssertFalse(PeacockCodingDiffLine.parse("--- a.swift")[0].isDeletion)
        XCTAssertFalse(PeacockCodingDiffLine.parse("+++ a.swift")[0].isAddition)
        XCTAssertTrue(raw[1].isDeletion)
        XCTAssertTrue(raw[2].isAddition)
    }
}
