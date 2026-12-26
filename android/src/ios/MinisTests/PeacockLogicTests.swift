import XCTest
@testable import Minis

/// The pure parts of the peacockMythos iPhone layer, pinned so they cannot drift from Android:
/// the fences the model writes, the words that change the avatar, the goal and feed blocks,
/// the scheduler's arithmetic, the region rule, the model menu and the first-run gating.
/// Android: AvatarFlowTest, GoalFlowTest, FencesTest, FirstRunSetupTest, SharedConnectorsTest.
@MainActor
final class PeacockLogicTests: XCTestCase {

    // MARK: - Step visibility

    func testHiddenStepsStayOffWhenMainChatIsReset() {
        let suite = "PeacockLogicTests.steps.reset.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(false, forKey: PeacockSteps.key)
        defaults.set("old-main-session", forKey: PeacockMainChat.key)

        // PeacockMainChat.startFresh removes only its session pointer.
        defaults.removeObject(forKey: PeacockMainChat.key)

        let blocks = [
            AssistantBlock(kind: .shellTool(command: "true"), content: "done"),
            AssistantBlock(kind: .text, content: "Finished"),
        ]
        let visible = PeacockSteps.visibleBlocks(
            blocks,
            active: false,
            showSteps: PeacockSteps.storedValue(in: defaults)
        )
        XCTAssertEqual(visible.map(\.kind), [.text])
    }

    func testHiddenStepsStayOffWhenFinishedChatIsRestoredAfterRelaunch() {
        let suite = "PeacockLogicTests.steps.relaunch.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(false, forKey: PeacockSteps.key)

        // A new defaults reader models a new process restoring persisted chat blocks.
        let relaunchedDefaults = UserDefaults(suiteName: suite)!
        let blocks = [
            AssistantBlock(kind: .browserTool(action: "navigate"), content: "done"),
            AssistantBlock(kind: .text, content: "Finished"),
        ]
        XCTAssertEqual(
            PeacockSteps.visibleBlocks(
                blocks,
                active: false,
                showSteps: PeacockSteps.storedValue(in: relaunchedDefaults)
            ).map(\.kind),
            [.text]
        )
        XCTAssertEqual(
            PeacockSteps.visibleBlocks(
                blocks,
                active: true,
                showSteps: PeacockSteps.storedValue(in: relaunchedDefaults)
            ).map(\.kind),
            blocks.map(\.kind),
            "the currently running turn still shows its steps"
        )
    }

    func testBlankTextSeparatorsBetweenToolStepsAreSkipped() {
        XCTAssertFalse(PeacockSteps.hasVisibleText(""))
        XCTAssertFalse(PeacockSteps.hasVisibleText(" \n\t\r\n "))
        XCTAssertTrue(PeacockSteps.hasVisibleText(" \nHello"))

        let finishedBlocks = [
            AssistantBlock(kind: .text, content: "\n"),
            AssistantBlock(kind: .shellTool(command: "ls"), content: "ok"),
            AssistantBlock(kind: .text, content: "  \n\n  "),
            AssistantBlock(kind: .shellTool(command: "pwd"), content: "/"),
            AssistantBlock(kind: .text, content: "All done."),
            AssistantBlock(kind: .text, content: "\n"),
        ]
        XCTAssertEqual(
            PeacockSteps.visibleBlocks(finishedBlocks, active: false, showSteps: true).map(\.content),
            ["ok", "/", "All done."],
            "finished chats with steps visible drop blank whitespace-only text separators"
        )
        XCTAssertEqual(
            PeacockSteps.visibleBlocks(finishedBlocks, active: false, showSteps: false).map(\.content),
            ["All done."],
            "finished chats with steps hidden keep only visible text replies"
        )

        let activeWithStreamingTail = [
            AssistantBlock(kind: .text, content: "\n"),
            AssistantBlock(kind: .shellTool(command: "ls"), content: "ok"),
            AssistantBlock(kind: .text, content: ""),
        ]
        XCTAssertEqual(
            PeacockSteps.visibleBlocks(activeWithStreamingTail, active: true, showSteps: true).map(\.kind),
            [.shellTool(command: "ls"), .text],
            "an active turn drops finalized blank separators while keeping its trailing streaming text slot"
        )
    }

    // MARK: - Fences

    func testFencesFindTheLastBlockAndStripIt() {
        let text = """
        Here you go.
        ```peacockmythos-goal
        {"title": "Run twice a week", "check_every_hours": 72}
        ```
        And an update later:
        ```peacockmythos-goal
        {"title": "Run three times a week"}
        ```
        Done.
        """
        XCTAssertTrue(PeacockFences.contains(text))
        XCTAssertTrue(PeacockFences.contains(text, kind: "goal"))
        XCTAssertFalse(PeacockFences.contains(text, kind: "feed"))
        XCTAssertEqual(PeacockFences.blocks("goal", in: text).count, 2)
        XCTAssertEqual(PeacockFences.lastObject("goal", in: text)?["title"] as? String, "Run three times a week")
        let stripped = PeacockFences.strip(text)
        XCTAssertFalse(stripped.contains("peacockmythos-goal"))
        XCTAssertTrue(stripped.contains("Here you go."))
        XCTAssertTrue(stripped.contains("Done."))
    }

    func testFencesSplitIntoPieces() {
        let text = "Before\n```peacockmythos-feed\n{\"title\":\"A\",\"body\":\"B\"}\n```\nAfter"
        let pieces = PeacockFences.pieces(text)
        XCTAssertEqual(pieces.count, 3)
        XCTAssertEqual(pieces.first, .prose("Before"))
        if case .block(let kind, let json) = pieces[1] {
            XCTAssertEqual(kind, "feed")
            XCTAssertTrue(json.contains("\"title\""))
        } else {
            XCTFail("second piece should be the block")
        }
        XCTAssertEqual(pieces.last, .prose("After"))
    }

    func testFenceRoundTrip() {
        let fence = PeacockFences.fence("goal-update", ["goal_id": "g1", "progress": 40])
        XCTAssertTrue(fence.hasPrefix("```peacockmythos-goal-update\n"))
        XCTAssertEqual(PeacockFences.lastObject("goal-update", in: fence)?["goal_id"] as? String, "g1")
    }

    // MARK: - Day

    func testParseClock() {
        XCTAssertEqual(PeacockDay.parseClock("09:30")?.hour, 9)
        XCTAssertEqual(PeacockDay.parseClock("09:30")?.minute, 30)
        XCTAssertEqual(PeacockDay.parseClock("7:05")?.hour, 7)
        XCTAssertNil(PeacockDay.parseClock("25:00"))
        XCTAssertNil(PeacockDay.parseClock("noon"))
        XCTAssertNil(PeacockDay.parseClock(nil))
    }

    // MARK: - Avatar words

    func testAvatarRequestsEnglish() {
        XCTAssertEqual(PeacockAvatarIntent.parseRequest("Change your avatar to a red panda"), "red panda")
        XCTAssertEqual(PeacockAvatarIntent.parseRequest("please switch your look into a small robot."), "small robot")
        XCTAssertEqual(PeacockAvatarIntent.parseRequest("new avatar: cyberpunk fox"), "cyberpunk fox")
        XCTAssertEqual(PeacockAvatarIntent.parseRequest("become a dragon"), "dragon")
        // "become better" is not a face.
        XCTAssertNil(PeacockAvatarIntent.parseRequest("become better at math"))
        XCTAssertNil(PeacockAvatarIntent.parseRequest("be quiet"))
        XCTAssertNil(PeacockAvatarIntent.parseRequest("What is the weather like?"))
    }

    func testAvatarRequestsChinese() {
        XCTAssertEqual(PeacockAvatarIntent.parseRequest("把你的形象换成一只橘猫"), "一只橘猫")
        XCTAssertEqual(PeacockAvatarIntent.parseRequest("换个头像：赛博朋克狐狸"), "赛博朋克狐狸")
        XCTAssertEqual(PeacockAvatarIntent.parseRequest("变成一条小龙吧"), "一条小龙")
        XCTAssertNil(PeacockAvatarIntent.parseRequest("今天天气怎么样"))
    }

    func testAvatarChoices() {
        XCTAssertEqual(PeacockAvatarIntent.parseChoice("2"), .index(1))
        XCTAssertEqual(PeacockAvatarIntent.parseChoice("the third one"), .index(2))
        XCTAssertEqual(PeacockAvatarIntent.parseChoice("I'll take the first"), .index(0))
        XCTAssertEqual(PeacockAvatarIntent.parseChoice("第二个"), .index(1))
        XCTAssertEqual(PeacockAvatarIntent.parseChoice("就第四个吧"), .index(3))
        XCTAssertEqual(PeacockAvatarIntent.parseChoice("右下"), .index(3))
        XCTAssertEqual(PeacockAvatarIntent.parseChoice("regenerate"), .regenerate)
        XCTAssertEqual(PeacockAvatarIntent.parseChoice("都不喜欢"), .regenerate)
        XCTAssertNil(PeacockAvatarIntent.parseChoice("tell me more about option two"))
    }

    // MARK: - Goals

    func testGoalFromBlock() throws {
        let block: [String: Any] = [
            "title": " Learn 20 Spanish words a week ",
            "why": "trip in June",
            "category": "interests",
            "check_every_hours": 48,
            "check_time": "at 18:30",
            "steps": ["Pick a list", "", "Review on Sunday"],
            "first_check": "How did the first list go?",
        ]
        let parsed = try XCTUnwrap(PeacockGoal.from(block: block))
        XCTAssertEqual(parsed.goal.title, "Learn 20 Spanish words a week")
        XCTAssertEqual(parsed.goal.category, .interests)
        XCTAssertEqual(parsed.goal.checkEveryHours, 48)
        XCTAssertEqual(parsed.goal.checkHour, 18)
        XCTAssertEqual(parsed.goal.checkMinute, 30)
        XCTAssertEqual(parsed.goal.steps.map(\.text), ["Pick a list", "Review on Sunday"])
        XCTAssertEqual(parsed.firstCheck, "How did the first list go?")
        XCTAssertNil(PeacockGoal.from(block: ["title": "  "]))
    }

    func testGoalUpdateBlock() {
        let update = PeacockGoal.Update(block: ["goal_id": "g1", "progress": 140, "status": "attention", "note": "slipping"])
        XCTAssertEqual(update?.goalId, "g1")
        XCTAssertEqual(update?.progress, 100)
        XCTAssertEqual(update?.status, .active)
        XCTAssertEqual(update?.note, "slipping")
        XCTAssertEqual(PeacockGoal.Update(block: ["status": "done"])?.status, .done)
        XCTAssertNil(PeacockGoal.Update(block: ["note": "   "]))
    }

    func testGoalCategoryFallsBackToOther() {
        XCTAssertEqual(PeacockGoalCategory.from("HEALTH"), .health)
        XCTAssertEqual(PeacockGoalCategory.from("whatever"), .other)
        XCTAssertEqual(PeacockGoalCategory.from(nil), .other)
    }

    // MARK: - Feed

    func testFeedDraftFromBlock() {
        let draft = PeacockPost.Draft(block: ["title": "Rain later", "body": "Take the umbrella.", "type": "REMINDER", "emoji": "☔️", "source": "weather; calendar"])
        XCTAssertEqual(draft?.type, "reminder")
        XCTAssertEqual(draft?.source, ["weather", "calendar"])
        XCTAssertEqual(PeacockPost.Draft(block: ["title": "x", "body": "y", "type": "nonsense"])?.type, "note")
        XCTAssertNil(PeacockPost.Draft(block: ["title": "x"]))
    }

    func testFrontMatterSplit() {
        let (meta, body) = PeacockPost.splitFrontMatter("---\ntitle: Hello\ntype: brief\n---\nThe body\nmore")
        XCTAssertEqual(meta["title"], "Hello")
        XCTAssertEqual(meta["type"], "brief")
        XCTAssertEqual(body, "The body\nmore")
        let (none, plain) = PeacockPost.splitFrontMatter("just text")
        XCTAssertTrue(none.isEmpty)
        XCTAssertEqual(plain, "just text")
    }

    // MARK: - Scheduler arithmetic

    private func date(_ y: Int, _ mo: Int, _ d: Int, _ h: Int, _ mi: Int, _ cal: Calendar) -> Date {
        cal.date(from: DateComponents(year: y, month: mo, day: d, hour: h, minute: mi))!
    }

    func testDailyRoutineNextDue() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        var routine = PeacockRoutine(label: "Brief", prompt: "x", hour: 8, minute: 0)
        routine.createdAt = date(2026, 10, 1, 7, 0, cal)
        // created before 08:00 → due the same day
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 1, 7, 30, cal), calendar: cal), date(2026, 10, 1, 8, 0, cal))
        // already fired this slot → tomorrow
        routine.lastFiredAt = date(2026, 10, 1, 8, 1, cal)
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 1, 9, 0, cal), calendar: cal), date(2026, 10, 2, 8, 0, cal))
    }

    func testRoutineCreatedAfterSlotWaitsForTomorrow() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        var routine = PeacockRoutine(label: "Brief", prompt: "x", hour: 8, minute: 0)
        routine.createdAt = date(2026, 10, 1, 9, 0, cal)
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 1, 9, 5, cal), calendar: cal), date(2026, 10, 2, 8, 0, cal))
    }

    func testWeekdaysRoutineSkipsTheWeekend() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        var routine = PeacockRoutine(label: "Standup", prompt: "x", hour: 9, minute: 0, repeatMode: .weekdays)
        routine.createdAt = date(2026, 10, 1, 0, 0, cal)
        // 2026-10-03 is a Saturday
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 3, 10, 0, cal), calendar: cal), date(2026, 10, 5, 9, 0, cal))
    }

    func testOnceRoutineCreatedAfterItsTimeRunsTomorrow() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        var routine = PeacockRoutine(label: "Call", prompt: "x", hour: 18, minute: 0, repeatMode: .once)
        routine.createdAt = date(2026, 10, 1, 19, 0, cal)
        // made at 19:00 for 18:00 → tomorrow at 18:00, not never
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 1, 19, 5, cal), calendar: cal), date(2026, 10, 2, 18, 0, cal))
        // made before its time → today; once run → spent
        routine.createdAt = date(2026, 10, 1, 15, 0, cal)
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 1, 15, 5, cal), calendar: cal), date(2026, 10, 1, 18, 0, cal))
        routine.lastFiredAt = date(2026, 10, 1, 18, 0, cal)
        XCTAssertNil(routine.nextDue(after: date(2026, 10, 1, 18, 5, cal), calendar: cal))
    }

    func testIntervalRoutineCountsFromTheLastRun() {
        let cal = Calendar(identifier: .gregorian)
        var routine = PeacockRoutine(label: "Check-in", prompt: "x", hour: 9, minute: 0)
        routine.intervalHours = 6
        let fired = Date(timeIntervalSince1970: 1_800_000_000)
        routine.lastFiredAt = fired
        XCTAssertEqual(routine.nextDue(after: fired.addingTimeInterval(60), calendar: cal), fired.addingTimeInterval(6 * 3600))
    }

    // MARK: - Region (contract C5)

    func testMainlandRule() {
        XCTAssertTrue(PeacockRegion.isMainland(languageCode: "zh", scriptCode: "Hans", regionCode: nil, signedInWithPhone: false, relayRegion: nil))
        XCTAssertTrue(PeacockRegion.isMainland(languageCode: "zh", scriptCode: nil, regionCode: "CN", signedInWithPhone: false, relayRegion: nil))
        XCTAssertTrue(PeacockRegion.isMainland(languageCode: "zh", scriptCode: nil, regionCode: nil, signedInWithPhone: false, relayRegion: nil))
        XCTAssertFalse(PeacockRegion.isMainland(languageCode: "zh", scriptCode: "Hant", regionCode: "TW", signedInWithPhone: false, relayRegion: nil))
        XCTAssertFalse(PeacockRegion.isMainland(languageCode: "en", scriptCode: nil, regionCode: "US", signedInWithPhone: false, relayRegion: nil))
        XCTAssertTrue(PeacockRegion.isMainland(languageCode: "en", scriptCode: nil, regionCode: "US", signedInWithPhone: true, relayRegion: nil))
        XCTAssertTrue(PeacockRegion.isMainland(languageCode: "en", scriptCode: nil, regionCode: "US", signedInWithPhone: false, relayRegion: "CN"))
    }

    // MARK: - Models (contract C4)

    func testRecommendedChatPrefersTheRelaysLaneThenFallsBackForOldMenus() {
        let current: [[String: Any]] = [
            [
                "id": "Qwen/Qwen3.6-27B-FP8",
                "peacockmythos": [
                    "for": ["chat", "gui"],
                    "recommended": true,
                    "recommended_for": ["chat", "gui"],
                ],
            ],
        ]
        XCTAssertEqual(PeacockModelMenu.recommendedChat(current)?["id"] as? String, PeacockModelMenu.defaultChatModel)
        XCTAssertEqual(PeacockModelMenu.guiModel(current), PeacockModelMenu.defaultGuiModel)
        let marked: [[String: Any]] = [
            ["id": "qwen3.8-flash", "for": ["chat"]],
            ["id": "qwen3.8-27b", "for": ["chat", "gui"], "peacockmythos": ["recommended": true]],
        ]
        XCTAssertEqual(PeacockModelMenu.recommendedChat(marked)?["id"] as? String, "qwen3.8-27b")
        let plain: [[String: Any]] = [
            ["id": "qwen3.8-27b", "for": ["gui"]],
            ["id": "deepseek-v4.1-flash", "for": ["chat"]],
        ]
        XCTAssertEqual(PeacockModelMenu.recommendedChat(plain)?["id"] as? String, "deepseek-v4.1-flash")
        let drawsOnly: [[String: Any]] = [["id": "qwen3.8-27b", "for": ["gui"]]]
        XCTAssertNil(PeacockModelMenu.recommendedChat(drawsOnly))
        XCTAssertEqual(PeacockModelMenu.guiModel(plain), "qwen3.8-27b")
        // the relay 0.17 shape: the lanes live under `peacockmythos`, next to its other flags
        let relay: [[String: Any]] = [
            ["id": "qwen3.8-27b", "peacockmythos": ["for": ["gui", "chat"], "recommended": true, "recommended_for": ["gui"]]],
            ["id": "deepseek-v4.1-flash", "peacockmythos": ["for": ["chat"], "recommended": true, "recommended_for": ["chat"]]],
            ["id": "qwen3.8-flash", "peacockmythos": ["for": ["chat"], "recommended": false]],
        ]
        XCTAssertEqual(PeacockModelMenu.recommendedChat(relay)?["id"] as? String, "deepseek-v4.1-flash")
        XCTAssertEqual(PeacockModelMenu.guiModel(relay), "qwen3.8-27b")
        XCTAssertEqual(PeacockModelMenu.lanes(relay[0]), ["gui", "chat"])
    }

    func testHostedMediaRequiresTheCurrentModelAndSelfHostedRelaysMayAdvertiseOtherModels() {
        XCTAssertEqual(PeacockModelMenu.defaultChatModel, "deepseek-v4.1-flash-1017")
        XCTAssertEqual(PeacockModelMenu.defaultGuiModel, "qwen3.5-397b-a17b")
        XCTAssertTrue(PeacockRelayMenu.allows(.image, at: PeacockCloud.defaultBase, model: "musesteamer-air-image"))
        XCTAssertTrue(PeacockRelayMenu.allows(.video, at: PeacockCloud.defaultBase, model: "ernie-wizshot-me"))
        XCTAssertFalse(PeacockRelayMenu.allows(.video, at: PeacockCloud.defaultBase, model: "wan2.2-i2v-flash"))
        XCTAssertFalse(PeacockRelayMenu.allows(.image, at: PeacockCloud.defaultBase, model: "ernie-wizshot-me"))
        XCTAssertFalse(PeacockRelayMenu.allows(.image, at: "https://cloud.nanomuse.cn/"))
        XCTAssertFalse(PeacockRelayMenu.allows(.video, at: PeacockCloud.defaultBase))
        XCTAssertTrue(PeacockRelayMenu.allows(.image, at: "https://relay.example/v1"))
        XCTAssertTrue(PeacockRelayMenu.allows(.video, at: "https://relay.example"))
        XCTAssertTrue(PeacockRelayMenu.allows(.chat, at: PeacockCloud.defaultBase))
        XCTAssertTrue(PeacockRelayMenu.allows(.hands, at: PeacockCloud.defaultBase))
    }

    func testDeepSeekVisionRule() {
        XCTAssertEqual(PeacockVision.deepSeekSees("deepseek-v4.1-flash"), true)
        XCTAssertEqual(PeacockVision.deepSeekSees("deepseek/deepseek-v4.1-flash"), true)
        XCTAssertEqual(PeacockVision.deepSeekSees("deepseek-v4-pro"), false)
        XCTAssertEqual(PeacockVision.deepSeekSees("deepseek-chat"), false)
        XCTAssertEqual(PeacockVision.deepSeekSees("deepseek-r1"), false)
        XCTAssertEqual(PeacockVision.deepSeekSees("deepseek-ocr"), true)
        XCTAssertEqual(PeacockVision.deepSeekSees("deepseek-vl2"), false)
        XCTAssertNil(PeacockVision.deepSeekSees("qwen3.8-27b"))
        XCTAssertEqual(PeacockVision.guess(id: "deepseek-chat"), .textOnly)
        XCTAssertEqual(PeacockVision.guess(id: "deepseek-v4.1-flash"), .vision)
        XCTAssertEqual(PeacockVision.guess(id: "qwen3.8-27b"), .vision)
        XCTAssertNil(PeacockVision.guess(id: "some-unknown-model"))
    }

    func testOwnKeyPresets() {
        XCTAssertEqual(PeacockOwnKeyPreset.bailian.chatModel, "deepseek-v4.1-flash")
        XCTAssertEqual(PeacockOwnKeyPreset.bailian.guiModel, "qwen3.8-27b")
        XCTAssertEqual(PeacockOwnKeyPreset.openrouter.chatModel, "deepseek/deepseek-v4.1-flash")
        XCTAssertEqual(PeacockOwnKeyPreset.openrouter.guiModel, "qwen/qwen3.8-27b")
    }

    // MARK: - First run

    func testFirstRunNeeded() {
        // Neither a sign-in nor a key of one's own: nothing could answer, the setup comes back.
        XCTAssertTrue(PeacockFirstRun.needed(signedIn: false, hasProviders: false, hasSessions: true, done: true))
        // Signed out with a key of one's own, the chat stays; so does a signed-in phone whose Cloud models are off.
        XCTAssertFalse(PeacockFirstRun.needed(signedIn: false, hasProviders: true, hasSessions: true, done: true))
        XCTAssertFalse(PeacockFirstRun.needed(signedIn: true, hasProviders: false, hasSessions: true, done: true))
        XCTAssertTrue(PeacockFirstRun.needed(signedIn: true, hasProviders: true, hasSessions: false, done: false))
        XCTAssertFalse(PeacockFirstRun.needed(signedIn: true, hasProviders: true, hasSessions: false, done: true))
        XCTAssertFalse(PeacockFirstRun.needed(signedIn: true, hasProviders: true, hasSessions: true, done: false))
    }

    func testFirstRunStages() {
        XCTAssertEqual(PeacockFirstRun.stage(signedIn: false, hasGroups: false, sourceChosen: false, modelsSkipped: false, fresh: false, passwordAnswered: false), .welcome)
        // Signed out with a key of one's own: past the welcome, and the account's pages (password, source) are skipped.
        XCTAssertEqual(PeacockFirstRun.stage(signedIn: false, hasProviders: true, hasGroups: false, sourceChosen: false, modelsSkipped: false, fresh: false, passwordAnswered: false), .models)
        XCTAssertEqual(PeacockFirstRun.stage(signedIn: false, hasProviders: true, hasGroups: true, sourceChosen: false, modelsSkipped: false, fresh: false, passwordAnswered: false), .meet)
        XCTAssertEqual(PeacockFirstRun.stage(signedIn: true, hasGroups: false, sourceChosen: false, modelsSkipped: false, fresh: true, passwordAnswered: false), .password)
        XCTAssertEqual(PeacockFirstRun.stage(signedIn: true, hasGroups: false, sourceChosen: false, modelsSkipped: false, fresh: true, passwordAnswered: true), .source)
        XCTAssertEqual(PeacockFirstRun.stage(signedIn: true, hasGroups: false, sourceChosen: true, modelsSkipped: false, fresh: false, passwordAnswered: false), .models)
        XCTAssertEqual(PeacockFirstRun.stage(signedIn: true, hasGroups: true, sourceChosen: true, modelsSkipped: false, fresh: false, passwordAnswered: false), .meet)
        XCTAssertEqual(PeacockFirstRun.stage(signedIn: true, hasGroups: false, sourceChosen: true, modelsSkipped: true, fresh: false, passwordAnswered: false), .meet)
        // The phone page (notifications) sits between the model pages and Meet, as Android's Hands page does.
        XCTAssertEqual(PeacockFirstRun.stage(signedIn: true, hasGroups: true, sourceChosen: true, modelsSkipped: false, fresh: false, passwordAnswered: false, notificationsSeen: false), .notifications)
        XCTAssertEqual(PeacockFirstRun.stage(signedIn: true, hasGroups: false, sourceChosen: true, modelsSkipped: false, fresh: false, passwordAnswered: false, notificationsSeen: false), .models)
        // Three dots: account · phone · meet.
        XCTAssertEqual(PeacockFirstRun.dot(.welcome), 0)
        XCTAssertEqual(PeacockFirstRun.dot(.password), 0)
        XCTAssertEqual(PeacockFirstRun.dot(.source), 0)
        XCTAssertEqual(PeacockFirstRun.dot(.models), 0)
        XCTAssertEqual(PeacockFirstRun.dot(.notifications), 1)
        XCTAssertEqual(PeacockFirstRun.dot(.meet), 2)
    }

    // MARK: - Header status line (Android §2.2 order)

    func testStatusLinePriority() {
        XCTAssertEqual(PeacockStatus.line(waiting: true, needsApproval: true, processing: true, toolName: "shell", toolTitle: "Running ls", request: "hi", studio: "Drawing", motion: "Animating 1/4…"), AppLocalized("Needs approval"))
        XCTAssertEqual(PeacockStatus.line(waiting: true, processing: true, toolName: "shell", toolTitle: "Running ls", request: "hi", studio: "Drawing"), AppLocalized("Waiting for you"))
        XCTAssertEqual(PeacockStatus.line(waiting: false, processing: true, toolName: "shell", toolTitle: "Running ls", request: "hi", studio: "Drawing"), "Drawing")
        XCTAssertEqual(PeacockStatus.line(waiting: false, processing: true, toolName: "shell", toolTitle: "Running ls", request: "hi", studio: nil), "Running ls")
        XCTAssertEqual(PeacockStatus.line(waiting: false, processing: true, toolName: "text", toolTitle: "", request: "hi", studio: nil), AppLocalized("Writing the reply"))
        XCTAssertEqual(PeacockStatus.line(waiting: false, processing: true, toolName: "", toolTitle: "", request: "Plan my week", studio: nil), String(format: AppLocalized("On it: %@"), "Plan my week"))
        XCTAssertEqual(PeacockStatus.line(waiting: false, processing: true, toolName: "", toolTitle: "", request: nil, studio: nil), AppLocalized("On it"))
        XCTAssertEqual(PeacockStatus.line(waiting: false, processing: false, toolName: "", toolTitle: "", request: "hi", studio: nil, motion: "Animating 2/4…"), "Animating 2/4…")
        XCTAssertNil(PeacockStatus.line(waiting: false, processing: false, toolName: "", toolTitle: "", request: "hi", studio: nil))
    }

    // MARK: - Appearance

    func testAvatarSizes() {
        XCTAssertEqual(PeacockAvatarSize.small.points, 44)
        XCTAssertEqual(PeacockAvatarSize.medium.points, 56)
        XCTAssertEqual(PeacockAvatarSize.large.points, 66)
        XCTAssertEqual(PeacockAvatarSize.extraLarge.points, 76)
        XCTAssertNil(PeacockAvatarSize.hidden.points)
        XCTAssertEqual(PeacockAvatarSize.stored(nil), .extraLarge)
        XCTAssertEqual(PeacockAvatarSize.stored("junk"), .extraLarge)
        XCTAssertEqual(PeacockAvatarSize.stored("small"), .small)
    }

    // MARK: - Transcript

    func testAssistantBubbleStaysBareForCodeAndTables() {
        XCTAssertFalse(PeacockAssistantBubble.isBare("Here is the plan."))
        XCTAssertTrue(PeacockAssistantBubble.isBare("```swift\nlet a = 1\n```"))
        XCTAssertTrue(PeacockAssistantBubble.isBare("| a | b |\n|---|---|\n| 1 | 2 |"))
        XCTAssertTrue(PeacockAssistantBubble.isBare("<table><tr><td>1</td></tr></table>"))
    }

    // MARK: - First conversation (naming)

    func testNamingBlockParsing() {
        let text = "What should I call you?\n```peacockmythos-naming\n{\"user_address\": \"“Li”\", \"suggest\": [\"Pip\", \"Pip\", \"'Wren'\", \"Sol\", \"Fig\"]}\n```"
        let block = PeacockFirstConversation.parseBlock(text)
        XCTAssertEqual(block?.userAddress, "Li")
        XCTAssertTrue(block?.addressGiven ?? false)
        XCTAssertEqual(block?.suggestions, ["Pip", "Wren", "Sol"])
        XCTAssertNil(block?.agentName)
        XCTAssertNil(PeacockFirstConversation.parseBlock("no block here"))
        XCTAssertNil(PeacockFirstConversation.parseBlock(nil))
    }

    func testCleanName() {
        XCTAssertEqual(PeacockFirstConversation.cleanName("「小满」。"), "小满")
        XCTAssertEqual(PeacockFirstConversation.cleanName("  Juno!  "), "Juno")
        XCTAssertNil(PeacockFirstConversation.cleanName("a name that is far too long to use"))
        XCTAssertNil(PeacockFirstConversation.cleanName("two\nlines"))
        XCTAssertNil(PeacockFirstConversation.cleanName(""))
        XCTAssertNil(PeacockFirstConversation.cleanName(nil))
    }

    func testWithAddressWritesAndReplacesTheLine() {
        let fresh = PeacockFirstConversation.withAddress("Li", in: "")
        XCTAssertEqual(fresh, "## About the user\n- Call them: Li\n")
        let appended = PeacockFirstConversation.withAddress("Li", in: "# GLOBAL\nSome notes.\n\n")
        XCTAssertTrue(appended.hasSuffix("## About the user\n- Call them: Li\n"))
        XCTAssertTrue(appended.hasPrefix("# GLOBAL\nSome notes."))
        let replaced = PeacockFirstConversation.withAddress("Wei", in: appended)
        XCTAssertTrue(replaced.contains("- Call them: Wei"))
        XCTAssertFalse(replaced.contains("- Call them: Li"))
        XCTAssertEqual(replaced.components(separatedBy: "- Call them:").count, 2)
    }

    func testPoolPickIsStableAndDistinct() {
        let a = PeacockFirstConversation.poolPick(seed: "session-1", chinese: false)
        let b = PeacockFirstConversation.poolPick(seed: "session-1", chinese: false)
        XCTAssertEqual(a, b)
        XCTAssertEqual(a.count, 2)
        XCTAssertNotEqual(a[0], a[1])
        let zh = PeacockFirstConversation.poolPick(seed: "x", chinese: true)
        XCTAssertTrue(PeacockFirstConversation.namePoolZH.contains(zh[0]))
    }

    func testRealSessionKeys() {
        XCTAssertTrue(PeacockFirstConversation.isRealSession("3F2504E0-4F89-11D3-9A0C-0305E82C3301"))
        XCTAssertFalse(PeacockFirstConversation.isRealSession("__new__3F2504E0-4F89-11D3-9A0C-0305E82C3301"))
        XCTAssertFalse(PeacockFirstConversation.isRealSession("draft"))
    }

    // MARK: - Coding bridge

    func testCodingRunFoldsEvents() {
        var run = PeacockCodingBridge.LiveRun(text: "fix the test")
        run = PeacockCodingBridge.step(run, event: ["kind": "started", "run": "r1", "session_id": "s1"])
        XCTAssertEqual(run.id, "r1")
        XCTAssertEqual(run.sessionId, "s1")
        run = PeacockCodingBridge.step(run, event: ["kind": "text", "text": "Looking", "partial": true])
        run = PeacockCodingBridge.step(run, event: ["kind": "text", "text": " at it", "partial": true])
        XCTAssertEqual(run.current, "Looking at it")
        run = PeacockCodingBridge.step(run, event: ["kind": "text", "text": "Looking at it."])
        XCTAssertEqual(run.output, "Looking at it.")
        XCTAssertEqual(run.current, "")
        run = PeacockCodingBridge.step(run, event: ["kind": "tool", "text": "read_file"])
        XCTAssertEqual(run.tools, 1)
        XCTAssertEqual(run.lastTool, "read_file")
        let done = PeacockCodingBridge.finish(run, reply: ["id": "r1", "status": "done", "output": "", "tools": 3])
        XCTAssertEqual(done.output, "Looking at it.")
        XCTAssertEqual(done.status, "done")
        XCTAssertEqual(done.tools, 3)
        let withOutput = PeacockCodingBridge.finish(run, reply: ["output": "Final answer", "error": "boom"])
        XCTAssertEqual(withOutput.output, "Final answer")
        XCTAssertEqual(withOutput.error, "boom")
    }

    // MARK: - Shared connectors (contract C3)

    func testSharedConnectorEntriesCarryNoSecrets() {
        let now = Date().timeIntervalSince1970
        let servers = [
            MCPServerConfig(id: "github", note: nil, enabled: true, createdAt: now, updatedAt: now,
                            url: "https://api.githubcopilot.com/mcp/", headers: ["Authorization": "Bearer SECRET"], oauth: nil,
                            command: nil, args: nil, env: nil, startupTimeoutSeconds: nil),
            MCPServerConfig(id: "maps", note: "Maps", enabled: false, createdAt: now - 10, updatedAt: now,
                            url: "https://example.invalid/mcp?key=SECRET", headers: nil, oauth: nil,
                            command: nil, args: nil, env: nil, startupTimeoutSeconds: nil),
            MCPServerConfig(id: "local", note: nil, enabled: true, createdAt: now - 20, updatedAt: now,
                            url: nil, headers: nil, oauth: nil,
                            command: "npx", args: ["thing"], env: nil, startupTimeoutSeconds: nil),
        ]
        let mine = PeacockSharedConnectors.mine(servers: servers, catalogue: [], device: "Li's iPhone", deviceId: "phone-abc")
        XCTAssertEqual(mine.count, 2, "a stdio command is not a service anyone else can sign in to")
        XCTAssertEqual(mine[0]["id"] as? String, "github")
        XCTAssertEqual(mine[0]["auth"] as? String, "key")
        XCTAssertEqual(mine[1]["url"] as? String, "https://example.invalid/mcp")
        XCTAssertEqual(mine[1]["auth"] as? String, "key")
        XCTAssertEqual(mine[1]["label"] as? String, "Maps")
        XCTAssertEqual(mine[1]["enabled"] as? Bool, false)
        for entry in mine {
            let keys = Set(entry.keys)
            XCTAssertEqual(keys, ["id", "label", "url", "auth", "device", "device_id", "enabled", "at"])
            for (_, value) in entry {
                XCTAssertFalse("\(value)".contains("SECRET"))
            }
        }
    }

    func testSharedConnectorParseAndStamp() {
        let raw: [[String: Any]] = [
            ["id": "slack", "label": "", "device": "Mac", "device_id": "mac-1", "enabled": true, "at": "2026-10-01T08:00:00Z"],
            ["id": "  ", "device_id": "mac-1"],
            ["id": "notion", "label": "Notion", "auth": "oauth", "device_id": "mac-2"],
        ]
        let parsed = PeacockSharedConnectors.parse(raw)
        XCTAssertEqual(parsed.map(\.id), ["slack", "notion"])
        XCTAssertEqual(parsed[0].label, "slack")
        XCTAssertEqual(parsed[0].auth, "open")
        XCTAssertEqual(parsed[1].auth, "oauth")
        XCTAssertTrue(parsed[1].enabled)
        let again = PeacockSharedConnectors.parse(PeacockSharedConnectors.serialize(parsed))
        XCTAssertEqual(again, parsed)
        let a = PeacockSharedConnectors.stamp([["id": "a", "enabled": true, "at": "1"], ["id": "b", "enabled": true, "at": "2"]])
        let b = PeacockSharedConnectors.stamp([["id": "b", "enabled": true, "at": "9"], ["id": "a", "enabled": true, "at": "8"]])
        XCTAssertEqual(a, b, "order and timestamps do not count as a change")
        let c = PeacockSharedConnectors.stamp([["id": "a", "enabled": false], ["id": "b", "enabled": true]])
        XCTAssertNotEqual(a, c)
    }

    // MARK: - Video generation (pure parts)

    func testVideoGenModelSiblingsAndParameters() {
        XCTAssertEqual(PeacockVideoGen.model(for: "wan2.2-i2v-flash", fromImage: true), "wan2.2-i2v-flash")
        XCTAssertEqual(PeacockVideoGen.model(for: "wan2.2-i2v-flash", fromImage: false), "wan2.2-t2v-plus", "Wan 2.2 has no text-to-video Flash")
        XCTAssertEqual(PeacockVideoGen.model(for: "wan2.6-t2v", fromImage: true), "wan2.6-i2v")
        XCTAssertEqual(PeacockVideoGen.model(for: "wan2.6-i2v", fromImage: false), "wan2.6-t2v")
        XCTAssertEqual(PeacockVideoGen.model(for: "MiniMax/MiniMax-H3", fromImage: false), "MiniMax/MiniMax-H3")
        XCTAssertEqual(PeacockVideoGen.model(for: "wan2.7-t2v-2026-06-12", fromImage: true), "wan2.7-i2v", "the dated snapshots differ between the two jobs")
        XCTAssertEqual(PeacockVideoGen.model(for: "wan2.7-i2v-2026-04-25", fromImage: true), "wan2.7-i2v-2026-04-25")
        XCTAssertEqual(PeacockVideoGen.model(for: "wan2.7-i2v", fromImage: false), "wan2.7-t2v")
        XCTAssertTrue(PeacockVideoGen.knownDashScopeModels.contains("wan2.7-i2v") && PeacockVideoGen.knownDashScopeModels.contains("wan2.7-t2v"))

        let wan27 = PeacockVideoGen.imageToVideoBody(model: "wan2.7-i2v", ossURL: "oss://x/y.png", prompt: "p", seconds: 4)
        let media = ((wan27["input"] as? [String: Any])?["media"] as? [[String: Any]])?.first
        XCTAssertEqual(media?["type"] as? String, "first_frame")
        XCTAssertEqual(media?["url"] as? String, "oss://x/y.png")
        XCTAssertNil((wan27["input"] as? [String: Any])?["img_url"])
        XCTAssertEqual((wan27["parameters"] as? [String: Any])?["resolution"] as? String, "720P")
        XCTAssertEqual((wan27["parameters"] as? [String: Any])?["duration"] as? Int, 4)
        let wan22 = PeacockVideoGen.imageToVideoBody(model: "wan2.2-i2v-flash", ossURL: "oss://x/y.png", prompt: "p", seconds: 4)
        XCTAssertEqual((wan22["input"] as? [String: Any])?["img_url"] as? String, "oss://x/y.png")
        XCTAssertEqual((wan22["parameters"] as? [String: Any])?["resolution"] as? String, "480P")
        XCTAssertNil((wan22["parameters"] as? [String: Any])?["duration"])
        let t2v27 = PeacockVideoGen.textToVideoBody(model: "wan2.7-t2v", prompt: "p", seconds: 4, ratio: "21:9")
        XCTAssertEqual((t2v27["parameters"] as? [String: Any])?["ratio"] as? String, "16:9")
        XCTAssertEqual((t2v27["parameters"] as? [String: Any])?["resolution"] as? String, "720P")
        XCTAssertNil((t2v27["parameters"] as? [String: Any])?["size"])
        let t2v22 = PeacockVideoGen.textToVideoBody(model: "wan2.2-t2v-plus", prompt: "p", seconds: 4, ratio: "16:9")
        XCTAssertEqual((t2v22["parameters"] as? [String: Any])?["size"] as? String, "1280*720")

        XCTAssertEqual(PeacockVideoGen.wanResolution("wan2.2-i2v-flash"), "480P")
        XCTAssertEqual(PeacockVideoGen.wanResolution("wan2.6-i2v"), "720P")

        XCTAssertNil(PeacockVideoGen.duration(for: "wan2.2-i2v-flash", seconds: 4), "Wan 2.2 has a fixed length")
        XCTAssertEqual(PeacockVideoGen.duration(for: "wan2.5-i2v-preview", seconds: 4), 5)
        XCTAssertEqual(PeacockVideoGen.duration(for: "wan2.5-i2v-preview", seconds: 8), 10)
        XCTAssertEqual(PeacockVideoGen.duration(for: "wan2.6-i2v", seconds: 1), 2)
        XCTAssertEqual(PeacockVideoGen.duration(for: "wan2.6-i2v", seconds: 40), 15)
        XCTAssertEqual(PeacockVideoGen.duration(for: "MiniMax/MiniMax-H3", seconds: 2), 4)

        XCTAssertEqual(PeacockVideoGen.wanSize("16:9"), "1280*720")
        XCTAssertEqual(PeacockVideoGen.wanSize("9:16"), "720*1280")
        XCTAssertEqual(PeacockVideoGen.wanSize("1:1"), "960*960")
    }

    func testVideoGenHostsAndMessages() {
        XCTAssertEqual(PeacockVideoGen.host(of: "https://dashscope.aliyuncs.com/compatible-mode/v1"), "https://dashscope.aliyuncs.com")
        XCTAssertEqual(PeacockVideoGen.host(of: "https://dashscope.aliyuncs.com/api/v1/"), "https://dashscope.aliyuncs.com")
        XCTAssertEqual(PeacockVideoGen.host(of: "https://relay.example/v1"), "https://relay.example")
        XCTAssertEqual(PeacockVideoGen.host(of: "https://relay.example/"), "https://relay.example")
        XCTAssertTrue(PeacockVideoGen.speaksDashScope("https://dashscope-intl.aliyuncs.com/compatible-mode/v1"))
        XCTAssertFalse(PeacockVideoGen.speaksDashScope("https://api.openai.com/v1"))
        XCTAssertTrue(PeacockVideoGen.looksLikeVideoModel("wan2.6-t2v"))
        XCTAssertTrue(PeacockVideoGen.looksLikeVideoModel("MiniMax/MiniMax-H3"))
        XCTAssertFalse(PeacockVideoGen.looksLikeVideoModel("qwen-image-3.0"))
        XCTAssertEqual(PeacockVideoGen.knownDashScopeModels.first, "wan2.2-i2v-flash")

        XCTAssertTrue(PeacockVideoGen.failureMessage(["code": "Arrearage", "message": "Model not activated for this account"]).contains("activate"))
        XCTAssertEqual(PeacockVideoGen.failureMessage(["code": "InvalidParameter", "message": "bad size"]), "InvalidParameter: bad size")
        XCTAssertTrue(PeacockVideoGen.failureMessage(["task_status": "CANCELED"]).contains("CANCELED"))
        XCTAssertTrue(PeacockVideoGen.failureMessage([:]).contains("FAILED"))
        XCTAssertEqual(PeacockVideoGen.apiMessage(Data("{\"message\":\"nope\"}".utf8)), "nope")
        XCTAssertEqual(PeacockVideoGen.apiMessage(Data("{\"error\":{\"message\":\"clips used up\"}}".utf8)), "clips used up")
        XCTAssertEqual(PeacockVideoGen.apiMessage(Data("not json".utf8)), "")
        let refused = PeacockMediaWords.refused(status: 401, vendorMessage: "Invalid API-key provided.")
        XCTAssertTrue(refused.contains("401") && refused.contains("Invalid API-key provided."))
        XCTAssertFalse(PeacockMediaWords.refused(status: 503, vendorMessage: "").contains(":"))

        XCTAssertNil(PeacockVideoGen.frameScale(width: 768, height: 768))
        XCTAssertEqual(PeacockVideoGen.frameScale(width: 2048, height: 2048), 0.5)
        XCTAssertEqual(PeacockVideoGen.frameScale(width: 128, height: 128), 2)
    }

    // MARK: - Nudges policy and the star gate (contract C1)

    func testNudgePolicyParsesAndKeepsDefaults() {
        let d = PeacockNudgePolicy.defaults
        XCTAssertTrue(d.enabled)
        XCTAssertEqual(d.tasks, [3, 10, 30])
        XCTAssertEqual(d.daysUsed, [7, 30])
        XCTAssertEqual(d.cooldownDays, 7)
        XCTAssertEqual(d.maxAsks, 4)
        XCTAssertEqual(PeacockNudgePolicy.parse([:]), d, "an empty reply is the defaults")
        XCTAssertEqual(PeacockNudgePolicy.parse(d.json), d, "round trip")

        let p = PeacockNudgePolicy.parse([
            "version": 1,
            "star": [
                "enabled": false,
                "url": "javascript:alert(1)",
                "moments": ["tasks": [10, 3, 3, "x"], "days_used": [], "goal_done": false],
                "cooldown_days": -2,
                "max_asks": "2",
            ] as [String: Any],
        ])
        XCTAssertFalse(p.enabled)
        XCTAssertEqual(p.url, d.url, "only https links are taken")
        XCTAssertEqual(p.tasks, [3, 10])
        XCTAssertEqual(p.daysUsed, [])
        XCTAssertFalse(p.goalDone)
        XCTAssertTrue(p.signedIn, "a missing moment keeps its default")
        XCTAssertEqual(p.cooldownDays, 0)
        XCTAssertEqual(p.maxAsks, 2)
    }

    func testNudgePolicyReadsTheOperatorsSentence() {
        let d = PeacockNudgePolicy.defaults
        XCTAssertEqual(d.text, "")
        XCTAssertEqual(d.textZh, "")
        XCTAssertNil(d.sentence(chinese: false), "without a sentence the app's own line stays")
        XCTAssertNil(d.sentence(chinese: true))

        // A cached copy from before the fields: neither key, both empty, the same policy.
        var old: [String: Any] = d.json
        var star: [String: Any] = old["star"] as? [String: Any] ?? [:]
        star.removeValue(forKey: "text")
        star.removeValue(forKey: "text_zh")
        old["star"] = star
        XCTAssertEqual(PeacockNudgePolicy.parse(old), d)

        let p = PeacockNudgePolicy.parse([
            "star": ["text": "  Stars help.  ", "text_zh": "\n点个 star。\t"] as [String: Any],
        ])
        XCTAssertEqual(p.text, "Stars help.", "trimmed")
        XCTAssertEqual(p.textZh, "点个 star。")
        XCTAssertEqual(PeacockNudgePolicy.parse(p.json), p, "round trip through the cache")

        let odd = PeacockNudgePolicy.parse(["star": ["text": 42, "text_zh": ["x"]] as [String: Any]])
        XCTAssertEqual(odd.text, "", "not a string: empty, never a crash")
        XCTAssertEqual(odd.textZh, "")
    }

    func testNudgePolicyDropsASentenceOver200Characters() {
        let ok = String(repeating: "a", count: 200)
        let tooLong = String(repeating: "a", count: 201)
        let p = PeacockNudgePolicy.parse(["star": ["text": ok, "text_zh": tooLong] as [String: Any]])
        XCTAssertEqual(p.text, ok)
        XCTAssertEqual(p.textZh, "")
        let padded = String(repeating: " ", count: 10) + ok + String(repeating: " ", count: 10)
        XCTAssertEqual(PeacockNudgePolicy.parse(["star": ["text": padded] as [String: Any]]).text, ok, "the limit applies after trimming")
    }

    func testNudgePolicySentenceFallsBackInOrder() {
        var both = PeacockNudgePolicy.defaults
        both.text = "English line"
        both.textZh = "中文句子"
        XCTAssertEqual(both.sentence(chinese: true), "中文句子")
        XCTAssertEqual(both.sentence(chinese: false), "English line")

        var englishOnly = PeacockNudgePolicy.defaults
        englishOnly.text = "English line"
        XCTAssertEqual(englishOnly.sentence(chinese: true), "English line", "Chinese without text_zh takes text")
        XCTAssertEqual(englishOnly.sentence(chinese: false), "English line")

        var chineseOnly = PeacockNudgePolicy.defaults
        chineseOnly.textZh = "中文句子"
        XCTAssertEqual(chineseOnly.sentence(chinese: true), "中文句子")
        XCTAssertNil(chineseOnly.sentence(chinese: false), "another language never takes text_zh")
    }

    func testStarGate() {
        let policy = PeacockNudgePolicy.defaults
        var ledger = PeacockStarLedger()
        let now = Date(timeIntervalSince1970: 1_800_000_000)

        XCTAssertTrue(PeacockStarGate.due(.signedIn, ledger: ledger, policy: policy, now: now))
        XCTAssertFalse(PeacockStarGate.due(.tasks(2), ledger: ledger, policy: policy, now: now), "2 is not a threshold")
        XCTAssertTrue(PeacockStarGate.due(.tasks(3), ledger: ledger, policy: policy, now: now))

        ledger = PeacockStarGate.marked(.tasks(3), in: ledger, now: now)
        XCTAssertEqual(ledger.asks, 1)
        XCTAssertFalse(PeacockStarGate.due(.tasks(3), ledger: ledger, policy: policy, now: now), "once per threshold")
        XCTAssertFalse(PeacockStarGate.due(.newLook, ledger: ledger, policy: policy, now: now.addingTimeInterval(86_400)), "cooldown")
        XCTAssertTrue(PeacockStarGate.due(.newLook, ledger: ledger, policy: policy, now: now.addingTimeInterval(8 * 86_400)))
        XCTAssertTrue(PeacockStarGate.due(.tasks(10), ledger: ledger, policy: policy, now: now.addingTimeInterval(8 * 86_400)), "the next threshold is its own moment")

        var capped = ledger
        capped.asks = policy.maxAsks
        XCTAssertFalse(PeacockStarGate.due(.goalDone, ledger: capped, policy: policy, now: now.addingTimeInterval(30 * 86_400)), "lifetime cap")

        var starred = ledger
        starred.starred = true
        XCTAssertFalse(PeacockStarGate.due(.exhausted, ledger: starred, policy: policy, now: now.addingTimeInterval(30 * 86_400)))

        // "I already starred" on the first card: nothing shown, no cooldown, every ask left, still nothing
        var done = PeacockStarLedger()
        done.starred = true
        var generous = policy
        generous.cooldownDays = 0
        generous.maxAsks = 99
        let later = now.addingTimeInterval(365 * 86_400)
        for moment: PeacockStarMoment in [.signedIn, .tasks(3), .newLook, .exhausted, .daysUsed(7), .goalDone] {
            XCTAssertFalse(PeacockStarGate.due(moment, ledger: done, policy: generous, now: later), "\(moment.key) after I already starred")
        }

        var off = policy
        off.enabled = false
        XCTAssertFalse(PeacockStarGate.due(.signedIn, ledger: PeacockStarLedger(), policy: off, now: now))

        let day1 = PeacockStarGate.dayOpened(PeacockStarLedger(), dayKey: "2026-10-05")
        XCTAssertEqual(day1.days, 1)
        XCTAssertEqual(PeacockStarGate.dayOpened(day1, dayKey: "2026-10-05").days, 1, "the same day counts once")
        XCTAssertEqual(PeacockStarGate.dayOpened(day1, dayKey: "2026-10-06").days, 2)
        XCTAssertEqual(PeacockStarMoment.daysUsed(7).key, "days_used.7")
        XCTAssertEqual(PeacockStarMoment.tasks(30).key, "tasks.30")
    }

    // MARK: - Update check (contract C2)

    func testVersionCompare() {
        XCTAssertEqual(PeacockUpdateCheck.compareVersions("1.4.0", "1.4.0"), 0)
        XCTAssertEqual(PeacockUpdateCheck.compareVersions("v1.4.0", "1.4"), 0, "a missing part is 0; a leading v is ignored")
        XCTAssertEqual(PeacockUpdateCheck.compareVersions("1.10.0", "1.9.9"), 1, "numbers, not strings")
        XCTAssertEqual(PeacockUpdateCheck.compareVersions("1.4.0", "1.4.1"), -1)
        XCTAssertEqual(PeacockUpdateCheck.compareVersions("1.4.0", "1.4.0-beta.1"), 1, "a release beats its pre-release")
        XCTAssertEqual(PeacockUpdateCheck.compareVersions("1.4.0-beta.1", "1.4.0-beta.2"), -1)
        XCTAssertEqual(PeacockUpdateCheck.compareVersions("1.4.0+7", "1.4.0+9"), 0, "build metadata does not count")
        XCTAssertEqual(PeacockUpdateCheck.normalize(" v2.0.1\n"), "2.0.1")
    }

    func testUpdateIndexReadsTheReleasesList() {
        // The index as nanomuse.cn/dl/index.json is written: releases newest first, each with a tag.
        let index: [String: Any] = [
            "repo": "peacock-mythos/peacockMythos",
            "releases": [["tag": "v1.0.0", "name": "peacockMythos 1.0.0", "assets": [String]()], ["tag": "v0.1.41"]],
        ]
        let found = PeacockUpdateCheck.parseIndex(index)
        XCTAssertEqual(found?.version, "v1.0.0", "the newest release's tag, as Android reads it")
        XCTAssertEqual(found?.page, PeacockUpdateCheck.downloadPage, "a tap leads to the download page")
        XCTAssertEqual(PeacockUpdateCheck.parseIndex(["releases": [["tag": ""], ["tag": "v0.9.0"]]])?.version, "v0.9.0", "an empty tag is skipped")
        XCTAssertNil(PeacockUpdateCheck.parseIndex(["repo": "peacock-mythos/peacockMythos"]), "no releases, no answer")
        XCTAssertNil(PeacockUpdateCheck.parseIndex(["releases": [[String: Any]]()]))
        // The older shapes still read.
        XCTAssertEqual(PeacockUpdateCheck.parseIndex(["ios": ["version": "1.2.0", "page": "https://example.invalid/r"]]), PeacockUpdateCheck.Found(version: "1.2.0", page: "https://example.invalid/r"))
        XCTAssertEqual(PeacockUpdateCheck.parseIndex(["latest": "1.1.0"])?.page, PeacockUpdateCheck.downloadPage)
        // GitHub's release object.
        XCTAssertEqual(PeacockUpdateCheck.parseGitHubLatest(["tag_name": "v1.0.0", "html_url": "https://example.invalid/tag"]), PeacockUpdateCheck.Found(version: "v1.0.0", page: "https://example.invalid/tag"))
        XCTAssertNil(PeacockUpdateCheck.parseGitHubLatest(["message": "Not Found"]))
    }

    // MARK: - Voice preferences

    func testVoiceInputButtonDefaultsOffAndStaysVisibleWhileActive() {
        let suite = "PeacockLogicTests.voice.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }

        XCTAssertFalse(PeacockVoicePrefs.defaultShowVoiceInput)
        XCTAssertFalse(PeacockVoicePrefs.storedShowVoiceInput(in: defaults))
        XCTAssertFalse(PeacockVoicePrefs.shouldShowComposerMic(showButton: false, isVoiceActive: false))
        XCTAssertTrue(PeacockVoicePrefs.shouldShowComposerMic(showButton: false, isVoiceActive: true))
        XCTAssertTrue(PeacockVoicePrefs.shouldShowComposerMic(showButton: true, isVoiceActive: false))

        defaults.set(true, forKey: PeacockVoicePrefs.showVoiceInputKey)
        XCTAssertTrue(PeacockVoicePrefs.storedShowVoiceInput(in: defaults))
    }

    // MARK: - Custom API provider sync

    func testProviderSyncLoopbackAndCanonicalIdsMatchAcrossPlatforms() {
        XCTAssertTrue(PeacockProviderSync.isLoopbackURL("http://localhost:11434/v1"))
        XCTAssertTrue(PeacockProviderSync.isLoopbackURL("http://127.0.0.1:8080/v1"))
        XCTAssertTrue(PeacockProviderSync.isLoopbackURL("http://127.0.1.1:8000/v1"))
        XCTAssertTrue(PeacockProviderSync.isLoopbackURL("http://[::1]:11434/v1"))
        XCTAssertTrue(PeacockProviderSync.isLoopbackURL("http://0.0.0.0:11434/v1"))
        XCTAssertTrue(PeacockProviderSync.isLoopbackURL("http://ollama.localhost:11434/v1"))
        XCTAssertTrue(PeacockProviderSync.isLoopbackURL(""))
        XCTAssertFalse(PeacockProviderSync.isLoopbackURL("https://api.openai.com/v1"))
        XCTAssertFalse(PeacockProviderSync.isLoopbackURL("https://relay.example.com/v1"))
        XCTAssertFalse(PeacockProviderSync.isLoopbackURL("http://192.168.1.20:11434/v1"))

        XCTAssertEqual(
            PeacockProviderSync.canonicalSyncId(
                provider: "bailian",
                protocolName: "openai",
                baseURL: "https://dashscope.aliyuncs.com/compatible-mode/v1",
                officialURLs: ["https://dashscope.aliyuncs.com/compatible-mode/v1"]
            ),
            "bailian"
        )
        XCTAssertEqual(
            PeacockProviderSync.canonicalSyncId(
                provider: "gemini",
                protocolName: "gemini",
                baseURL: "https://generativelanguage.googleapis.com/v1beta/openai",
                officialURLs: ["https://generativelanguage.googleapis.com/v1beta"]
            ),
            "gemini"
        )
        let a = PeacockProviderSync.canonicalSyncId(provider: "custom", protocolName: "openai", baseURL: "https://relay.example.com/v1")
        let b = PeacockProviderSync.canonicalSyncId(provider: "custom", protocolName: "openai", baseURL: "https://RELAY.EXAMPLE.COM")
        XCTAssertEqual(a, b)
        XCTAssertTrue(a.hasPrefix("custom-"))
        XCTAssertEqual(a.count, 19)

        let mapped = PeacockProviderSync.resolveTargetMapping(
            providerSlug: "openrouter",
            protocolName: "openai",
            baseURL: "https://openrouter.ai/api/v1",
            appendV1: true
        )
        XCTAssertEqual(mapped.providerType, .openRouter)
        XCTAssertNil(mapped.customBaseURL)

        let responses = PeacockProviderSync.resolveTargetMapping(
            providerSlug: "custom",
            protocolName: "openai-responses",
            baseURL: "https://relay.example.com/v1",
            appendV1: true
        )
        XCTAssertEqual(responses.providerType, .openAIResponses)
        XCTAssertEqual(responses.customBaseURL, "https://relay.example.com/v1")
    }
}
