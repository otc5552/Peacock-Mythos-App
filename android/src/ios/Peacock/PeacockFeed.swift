//
//  PeacockFeed.swift
//  peacockMythos
//
//  The daily Feed pairs a goal with a relevant journal or memory excerpt. A tool-free
//  model call can prepare a card, or stay quiet. Requests in the Feed's work chat
//  still accept peacockmythos-feed blocks. Posts live in peacockmythos/feed/YYYY-MM-DD/NN.md.
//
//  Android: feed/FeedPost.kt, feed/FeedStore.kt, feed/FeedFlow.kt, ui/feed/FeedTab.kt.
//

import Foundation
import SwiftUI
import UIKit

// MARK: - Post (pure parse/serialize, tested)

struct PeacockPost: Identifiable, Equatable {
    var day: String
    var index: Int
    var title: String
    var type: String
    var emoji: String
    var body: String
    var source: [String]
    var createdAt: Date
    var liked: Bool
    var file: URL
    var preparationGoal: String? = nil
    var preparationChat: String? = nil
    var preparationKey: String? = nil
    var citations: [PeacockFeedPreparation.Citation]? = nil

    var id: String { "\(day)/" + String(format: "%02d", index) }

    static let types: Set<String> = ["brief", "reminder", "idea", "goal", "memory", "note"]

    static func typeLabel(_ type: String) -> String {
        switch type {
        case "brief": return AppLocalized("Briefing")
        case "reminder": return AppLocalized("Reminder")
        case "idea": return AppLocalized("Idea")
        case "goal": return AppLocalized("Goal")
        case "memory": return AppLocalized("Memory")
        default: return AppLocalized("Note")
        }
    }

    static func defaultEmoji(_ type: String) -> String {
        switch type {
        case "brief": return "📰"
        case "reminder": return "⏰"
        case "idea": return "💡"
        case "goal": return "🎯"
        case "memory": return "🧠"
        default: return "📝"
        }
    }

    private static let iso: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ssZ"
        return f
    }()

    private static func escape(_ s: String) -> String {
        s.replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: ";", with: "，").trimmingCharacters(in: .whitespaces)
    }

    private static func unescape(_ s: String) -> String {
        var t = s.trimmingCharacters(in: .whitespaces)
        if t.count >= 2, t.hasPrefix("\""), t.hasSuffix("\"") { t = String(t.dropFirst().dropLast()) }
        return t
    }

    func serialize() -> String {
        var s = "---\n"
        s += "title: \(Self.escape(title))\n"
        s += "type: \(type)\n"
        if !emoji.trimmingCharacters(in: .whitespaces).isEmpty { s += "emoji: \(emoji)\n" }
        if let citations, let encoded = try? JSONEncoder().encode(citations) {
            s += "citations: " + String(decoding: encoded, as: UTF8.self) + "\n"
        } else if !source.isEmpty { s += "source: \(source.map(Self.escape).joined(separator: "; "))\n" }
        s += "created: \(Self.iso.string(from: createdAt))\n"
        if let preparationGoal { s += "preparation-goal: \(Self.escape(preparationGoal))\n" }
        if let preparationChat { s += "preparation-chat: \(Self.escape(preparationChat))\n" }
        if let preparationKey { s += "preparation-key: \(Self.escape(preparationKey))\n" }
        if liked { s += "liked: true\n" }
        s += "---\n\n"
        s += body.trimmingCharacters(in: .whitespacesAndNewlines) + "\n"
        return s
    }

    /// Front matter + body → a post; nil when the name or the text are not a post.
    static func parse(text: String, day: String, index: Int, file: URL, modified: Date) -> PeacockPost? {
        let (meta, body) = splitFrontMatter(text)
        let created = meta["created"].flatMap { iso.date(from: $0) } ?? modified
        var title = meta["title"].map(unescape) ?? ""
        if title.isEmpty {
            title = body.split(separator: "\n", omittingEmptySubsequences: true).first.map { String($0).trimmingCharacters(in: CharacterSet(charactersIn: "# ")) } ?? ""
        }
        let citations = meta["citations"].flatMap { try? JSONDecoder().decode([PeacockFeedPreparation.Citation].self, from: Data($0.utf8)) }
        let source = citations?.map(\.display) ?? (meta["source"] ?? "").split(separator: ";").map { unescape(String($0)) }.filter { !$0.isEmpty }
        let type = (meta["type"] ?? "").isEmpty ? "note" : meta["type"]!
        return PeacockPost(day: day, index: index, title: title, type: type, emoji: meta["emoji"] ?? "", body: body.trimmingCharacters(in: .whitespacesAndNewlines), source: source, createdAt: created, liked: meta["liked"] == "true", file: file, preparationGoal: meta["preparation-goal"], preparationChat: meta["preparation-chat"], preparationKey: meta["preparation-key"], citations: citations)
    }

    static func splitFrontMatter(_ text: String) -> ([String: String], String) {
        let lines = text.components(separatedBy: "\n")
        guard lines.first?.trimmingCharacters(in: .whitespaces) == "---" else { return ([:], text) }
        guard let end = lines.dropFirst().firstIndex(where: { $0.trimmingCharacters(in: .whitespaces) == "---" }) else { return ([:], text) }
        var meta: [String: String] = [:]
        for line in lines[1..<end] {
            guard let i = line.firstIndex(of: ":"), i > line.startIndex else { continue }
            meta[String(line[..<i]).trimmingCharacters(in: .whitespaces)] = String(line[line.index(after: i)...]).trimmingCharacters(in: .whitespaces)
        }
        let body = lines.dropFirst(end + 1).joined(separator: "\n")
        return (meta, body)
    }

    /// What the model's `peacockmythos-feed` block becomes before it is written.
    struct Draft: Equatable {
        var title: String
        var type: String
        var emoji: String
        var body: String
        var source: [String]
        var preparationGoal: String? = nil
        var preparationChat: String? = nil
        var preparationKey: String? = nil
        var citations: [PeacockFeedPreparation.Citation]? = nil

        init?(block o: [String: Any]) {
            let title = (o["title"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let body = (o["body"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !title.isEmpty, !body.isEmpty else { return nil }
            let rawType = (o["type"] as? String ?? "").trimmingCharacters(in: .whitespaces).lowercased()
            var source: [String] = []
            if let arr = o["source"] as? [Any] {
                source = arr.compactMap { ($0 as? String)?.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            } else if let s = o["source"] as? String {
                source = s.split(whereSeparator: { $0 == ";" || $0 == "," }).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            }
            self.title = title
            self.body = body
            self.type = PeacockPost.types.contains(rawType) ? rawType : "note"
            self.emoji = String((o["emoji"] as? String ?? "").trimmingCharacters(in: .whitespaces).prefix(4))
            self.source = Array(source.prefix(4))
        }
    }
}

// MARK: - Store

@MainActor
final class PeacockFeedStore: ObservableObject {
    static let shared = PeacockFeedStore()
    static let maxPostsPerDay = 12
    static let keepDays = 30
    private let seenKey = "peacockmythos.feed.preparations.seen"

    var seenPreparations: Set<String> {
        Set(UserDefaults.standard.stringArray(forKey: seenKey) ?? []).union(posts.compactMap(\.preparationKey))
    }

    /// A deleted card must stay dismissed even after a restore from its Markdown file.
    /// Only fingerprints live in the account's defaults. Sign-out stashes or erases them.
    func remember(_ key: String?) {
        guard let key else { return }
        var seen = UserDefaults.standard.stringArray(forKey: seenKey) ?? []
        guard !seen.contains(key) else { return }
        seen.append(key)
        UserDefaults.standard.set(seen, forKey: seenKey)
    }


    /// Newest day first, then by index.
    @Published private(set) var posts: [PeacockPost] = []
    @Published private(set) var preferences: String = ""

    var root: URL { PeacockDirs.root.appendingPathComponent("feed", isDirectory: true) }
    var preferencesFile: URL { PeacockDirs.root.appendingPathComponent("feed-preferences.md") }

    private init() {
        try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        reload()
    }

    static var defaultPreferences: String {
        AppLocalized("Build me a feed about what I care about. Keep it short and direct, easy to skim, no clickbait.")
    }

    private static let dayName = try! NSRegularExpression(pattern: "^\\d{4}-\\d{2}-\\d{2}$")
    private static let fileName = try! NSRegularExpression(pattern: "^(\\d{2})\\.md$")

    private static func isDay(_ name: String) -> Bool {
        dayName.firstMatch(in: name, range: NSRange(location: 0, length: (name as NSString).length)) != nil
    }

    private static func index(of name: String) -> Int? {
        let ns = name as NSString
        guard let m = fileName.firstMatch(in: name, range: NSRange(location: 0, length: ns.length)) else { return nil }
        return Int(ns.substring(with: m.range(at: 1)))
    }

    private var chatRoot: URL { PeacockDirs.root.appendingPathComponent("feed-chat", isDirectory: true) }
    @Published private var liveChatKeys = Set<String>()
    private var validationGeneration = UUID()

    func invalidateChatCards() {
        validationGeneration = UUID()
        if !liveChatKeys.isEmpty { liveChatKeys.removeAll() }
    }

    func discardChatCards() {
        try? FileManager.default.removeItem(at: chatRoot)
        posts.removeAll { $0.preparationChat != nil }
    }

    func validateChatCards() async {
        let generation = UUID()
        validationGeneration = generation
        guard PeacockFeedChatIndex.enabled, posts.contains(where: { $0.preparationChat != nil }) else { return }
        let keys = await PeacockFeedWriter.liveChatKeys()
        guard validationGeneration == generation, !Task.isCancelled else { return }
        if liveChatKeys != keys { liveChatKeys = keys }
    }

    func reload() {
        let fm = FileManager.default
        let roots = PeacockFeedChatIndex.enabled ? [root, chatRoot] : [root]
        let days = Set(roots.flatMap { (try? fm.contentsOfDirectory(atPath: $0.path)) ?? [] }).filter(Self.isDay).sorted(by: >)
        var all: [PeacockPost] = []
        for day in days {
            var ofDay: [PeacockPost] = []
            for folder in roots {
                let dir = folder.appendingPathComponent(day, isDirectory: true)
                let files = (try? fm.contentsOfDirectory(atPath: dir.path)) ?? []
                for name in files {
                    guard let index = Self.index(of: name) else { continue }
                    let url = dir.appendingPathComponent(name)
                    guard let text = try? String(contentsOf: url, encoding: .utf8) else { continue }
                    let modified = (try? fm.attributesOfItem(atPath: url.path)[.modificationDate] as? Date) ?? Date()
                    guard let post = PeacockPost.parse(text: text, day: day, index: index, file: url, modified: modified),
                          (folder == chatRoot) == (post.preparationChat != nil) else { continue }
                    ofDay.append(post)
                }
            }
            // A batch is written in one go and shares a `created` time: the newest batch first,
            // and inside a batch the model's order, most important first (#555).
            all.append(contentsOf: ofDay.sorted { a, b in
                a.createdAt != b.createdAt ? a.createdAt > b.createdAt : a.index < b.index
            })
        }
        posts = all
        let saved = ((try? String(contentsOf: preferencesFile, encoding: .utf8)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        preferences = saved.isEmpty ? Self.defaultPreferences : saved
    }

    func recentVisibleTitles(limit: Int) -> [String] {
        var titles: [String] = []
        for post in posts where post.preparationChat == nil && canShow(post) {
            titles.append(post.title)
            if titles.count == limit { break }
        }
        return titles
    }

    func canShow(_ post: PeacockPost) -> Bool {
        if let chat = post.preparationChat {
            guard PeacockFeedChatIndex.allows(chat), let key = post.preparationKey, liveChatKeys.contains(key) else { return false }
        }
        guard post.preparationKey != nil else { return true }
        let locks = SessionLockStore.shared
        guard !locks.appIsLocked, PeacockFeedFlow.sessionId.map(locks.isLocked) != true else { return false }
        guard let id = post.preparationGoal else { return true }
        guard let goal = PeacockGoalStore.shared.goal(id: id) else { return false }
        return !goal.usesProtectedSession(in: locks.lockedSessionIds)
    }

    func savePreferences(_ text: String) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        try? (t + "\n").write(to: preferencesFile, atomically: true, encoding: .utf8)
        preferences = t.isEmpty ? Self.defaultPreferences : t
    }

    func setLiked(_ post: PeacockPost, _ liked: Bool) {
        var p = post
        p.liked = liked
        try? p.serialize().write(to: p.file, atomically: true, encoding: .utf8)
        posts = posts.map { $0.file == post.file ? p : $0 }
    }

    func delete(_ post: PeacockPost) {
        remember(post.preparationKey)
        try? FileManager.default.removeItem(at: post.file)
        posts.removeAll { $0.file == post.file }
    }

    /// Writes a batch for today, continuing today's numbering. Returns what was written.
    @discardableResult
    func append(_ drafts: [PeacockPost.Draft], now: Date = Date()) -> [PeacockPost] {
        guard !drafts.isEmpty else { return [] }
        let day = PeacockDay.key(now)
        var next = (posts.filter { $0.day == day }.map(\.index).max() ?? 0) + 1
        var written: [PeacockPost] = []
        for d in drafts {
            if next > Self.maxPostsPerDay { break }
            let dir = (d.preparationChat == nil ? root : chatRoot).appendingPathComponent(day, isDirectory: true)
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let file = dir.appendingPathComponent(String(format: "%02d.md", next))
            let post = PeacockPost(day: day, index: next, title: String(d.title.prefix(80)), type: d.type, emoji: d.emoji, body: d.body, source: d.source, createdAt: now, liked: false, file: file, preparationGoal: d.preparationGoal, preparationChat: d.preparationChat, preparationKey: d.preparationKey, citations: d.citations)
            do {
                try post.serialize().write(to: file, atomically: true, encoding: .utf8)
                remember(post.preparationKey)
                if post.preparationChat != nil, let key = post.preparationKey { liveChatKeys.insert(key) }
                written.append(post)
                next += 1
            } catch {
                continue
            }
        }
        if !written.isEmpty {
            reload()
            prune()
        }
        return written
    }

    private func prune() {
        let fm = FileManager.default
        for folder in [root, chatRoot] {
            let days = ((try? fm.contentsOfDirectory(atPath: folder.path)) ?? []).filter(Self.isDay).sorted(by: >)
            for day in days.dropFirst(Self.keepDays) {
                try? fm.removeItem(at: folder.appendingPathComponent(day))
            }
        }
    }

    var latestDay: String? { posts.first?.day }
}

// MARK: - Flow

@MainActor
enum PeacockFeedFlow {
    static let block = "feed"
    static let defaultHour = 8
    static let defaultMinute = 0

    private enum Keys {
        static let routine = "peacockmythos.feed.routine"
        static let session = "peacockmythos.feed.session"
        static let introAck = "peacockmythos.feed.intro_ack"
    }

    static var routineId: String? { UserDefaults.standard.string(forKey: Keys.routine) }
    static var sessionId: String? { UserDefaults.standard.string(forKey: Keys.session) }
    static var routine: PeacockRoutine? { routineId.flatMap { PeacockScheduler.shared.routine(id: $0) } }
    static func isFeedSession(_ id: String) -> Bool { !id.isEmpty && id == sessionId }

    static var introAcknowledged: Bool {
        get { UserDefaults.standard.bool(forKey: Keys.introAck) }
        set { UserDefaults.standard.set(newValue, forKey: Keys.introAck) }
    }

    static var hasModel: Bool {
        ProviderConfigStore.shared.defaultPrimaryGroupId != nil || !ProviderConfigStore.shared.modelEntries.isEmpty
    }

    /// The routine and its conversation exist. Needs a configured model for the conversation;
    /// until then it quietly does nothing and is retried whenever the Feed shows.
    @discardableResult
    static func ensureRoutine() async -> PeacockRoutine? {
        guard hasModel else { return nil }
        var sid = sessionId
        if let s = sid, !(await ChatStore.shared.sessionExists(id: s)) { sid = nil }
        if sid == nil {
            let vm = ViewModelCache.shared.createDraft()
            vm.sessionSource = "peacockmythos-feed"
            let created = await vm.ensureSessionReturningId()
            await ChatStore.shared.updateSessionTitle(created, title: AppLocalized("Feed"))
            ViewModelCache.shared.cacheDraft(vm, sessionId: created)
            UserDefaults.standard.set(created, forKey: Keys.session)
            sid = created
        }
        let scheduler = PeacockScheduler.shared
        if var existing = routine {
            if existing.sessionId != sid {
                existing.sessionId = sid
                scheduler.update(existing)
            }
            return existing
        }
        var r = PeacockRoutine(label: AppLocalized("Write the feed"), prompt: AppLocalized("Write today's feed."), hour: defaultHour, minute: defaultMinute)
        r.sessionId = sid
        r.hidden = true
        scheduler.create(r)
        UserDefaults.standard.set(r.id, forKey: Keys.routine)
        return r
    }

    static var generating: Bool { PeacockScheduler.shared.running.contains(routineId ?? "") }

    /// "Write it now".
    static func generateNow() {
        Task { @MainActor in
            guard let r = await ensureRoutine() else { return }
            await PeacockScheduler.shared.run(r.id, trigger: "feed-now")
        }
    }

    /// C5: the first feed day, written on its own right after the first conversation ends
    /// (the agent has its name) when a model is there. Once per phone; a background run in
    /// the feed's own conversation, so it is never counted as a task.
    static func writeFirstDayIfNeeded() {
        let key = "peacockmythos.feed.first_day_written"
        guard hasModel, !UserDefaults.standard.bool(forKey: key), PeacockFeedStore.shared.posts.isEmpty, !generating else { return }
        UserDefaults.standard.set(true, forKey: key)
        Task { @MainActor in
            guard let r = await ensureRoutine() else { return }
            await PeacockScheduler.shared.run(r.id, trigger: "feed-first-day")
        }
    }

    static func setEnabled(_ on: Bool) {
        guard let id = routineId else { return }
        PeacockScheduler.shared.setEnabled(id, on)
    }

    static func setTime(hour: Int, minute: Int) {
        guard var r = routine else { return }
        r.hour = hour
        r.minute = minute
        PeacockScheduler.shared.update(r)
        PeacockScheduler.shared.refreshNotifications()
    }

    /// After every finished turn: `peacockmythos-feed` blocks become posts.
    static func afterTurn(session: String, assistantText: String?) {
        if PeacockFeedChatIndex.allows(session) {
            NotificationCenter.default.post(name: .nmFeedChatChanged, object: nil)
        }
        guard PeacockAccountData.shared.shows(session), !SessionLockStore.shared.appIsLocked, !SessionLockStore.shared.isLocked(session),
              let text = assistantText, PeacockFences.contains(text, kind: block) else { return }
        let store = PeacockFeedStore.shared
        let today = store.posts.filter { $0.day == PeacockDay.key() }
        let drafts = PeacockFences.objects(block, in: text)
            .compactMap(PeacockPost.Draft.init(block:))
            .filter { d in !today.contains { $0.title.lowercased() == String(d.title.prefix(80)).lowercased() } }
        guard !drafts.isEmpty else { return }
        store.append(drafts)
    }

    /// Appended to the system prompt of the feed's conversation (nil elsewhere).
    static func systemAddendum(session: String, memoryEnabled: Bool) -> String? {
        guard isFeedSession(session) else { return nil }
        let store = PeacockFeedStore.shared
        let recent = memoryEnabled ? store.recentVisibleTitles(limit: 24) : []
        var s = "## This conversation writes the user's feed (peacockMythos)\n"
        s += "The Feed tab shows short posts you write for the user, like Muse's feed. The user's standing instruction for it:\n"
        s += "> " + store.preferences.replacingOccurrences(of: "\n", with: "\n> ") + "\n\n"
        if memoryEnabled {
            s += "What you know about them right now (from GLOBAL.md, the diary of the last seven days, USER.md and their goals):\n"
            let d = digest()
            s += (d.isEmpty ? "(nothing recorded yet; write a gentle first day: what the feed is for, and three things you could start tracking or preparing if they tell you a little about themselves)" : d) + "\n\n"
        } else {
            s += "Memory is off for this conversation. Use only what the user shares here.\n\n"
        }
        s += "When a message asks you to write the feed: reply with one short line, then 3 to 6 posts, EACH as its own fenced code block tagged `peacockmythos-feed` "
        s += "containing JSON {\"emoji\": \"one emoji\", \"title\": \"<= 30 characters\", \"type\": \"brief|reminder|idea|goal|memory|note\", "
        s += "\"body\": \"2 to 6 sentences or a short bullet list, Markdown allowed\", \"source\": [\"where it came from, e.g. GLOBAL.md, diary 2026-09-24, goal: <title>\"]}. "
        s += "Write in the user's language; be concrete and useful (today's follow-ups, things they said they would do, goal progress, something they would enjoy); no clickbait, no filler, nothing you already posted. "
        s += "Use tools only if a post needs a live fact (weather, a price, a date), at most two quick lookups. Say nothing after the last block.\n"
        if !recent.isEmpty { s += "Recent titles (do not repeat): \(recent.joined(separator: " · "))\n" }
        s += "In ordinary conversation here, answer normally; add a `peacockmythos-feed` block only when the user asks to put something in the feed."
        return s
    }

    /// Bounded digest of the agent's memory and the person's goals.
    private static func digest() -> String {
        var sb = ""
        func add(_ label: String, _ url: URL, limit: Int) {
            guard let text = try? String(contentsOf: url, encoding: .utf8) else { return }
            let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !t.isEmpty else { return }
            sb += "### \(label)\n" + (t.count > limit ? String(t.prefix(limit)) + " …" : t) + "\n"
        }
        let memory = PeacockDirs.memory
        add("USER.md", memory.appendingPathComponent("USER.md"), limit: 1500)
        add("GLOBAL.md", memory.appendingPathComponent("GLOBAL.md"), limit: 2500)
        for i in 0..<7 {
            guard let date = Calendar.current.date(byAdding: .day, value: -i, to: Date()) else { continue }
            let name = PeacockDay.key(date) + ".md"
            add("Diary \(name)", memory.appendingPathComponent(name), limit: i == 0 ? 1500 : 600)
        }
        let protectedSessions = SessionLockStore.shared.lockedSessionIds
        let goals = PeacockGoalStore.shared.goals.filter { !$0.usesProtectedSession(in: protectedSessions) }
        if !goals.isEmpty {
            sb += "### Goals\n"
            for g in goals {
                sb += "- \(g.title): \(g.status.rawValue), \(g.progress)%" + (g.lastNote.map { "; last: \($0)" } ?? "") + "\n"
            }
        }
        return String(sb.prefix(7000))
    }

    /// "Can we talk about this post from my feed: …" — what Discuss sends.
    static func discussOpener(_ post: PeacockPost) -> String {
        String(format: AppLocalized("Can we talk about this post from my feed:\n\n**%@**\n\n%@"), post.title, post.body)
    }
}

// MARK: - Feed room

struct PeacockFeedRoom: View {
    var chrome: PeacockRoomChrome
    var onDiscuss: (PeacockPost) -> Void
    var onOpenSession: (String) -> Void

    @ObservedObject private var store = PeacockFeedStore.shared
    @ObservedObject private var scheduler = PeacockScheduler.shared
    @AppStorage(PeacockGoalDeadline.preference) private var showDeadlines = true
    @State private var showSettings = false
    @State private var introShown = !PeacockFeedFlow.introAcknowledged
    @State private var detail: PeacockPost?

    @ObservedObject private var locks = SessionLockStore.shared
    @ObservedObject private var goals = PeacockGoalStore.shared

    private var visiblePosts: [PeacockPost] { store.posts.filter { store.canShow($0) } }
    private var groupedDays: [String] {
        var seen: [String] = []
        for p in visiblePosts where !seen.contains(p.day) { seen.append(p.day) }
        return seen
    }

    var body: some View {
        VStack(spacing: 0) {
            // Android: the Feed's header has the sliders where the other rooms have •••.
            PeacockRoomHeader(chrome: chrome) {
                HStack(spacing: 8) {
                    if PeacockFeedFlow.generating {
                        ProgressView().controlSize(.small)
                    }
                    PeacockRoundButton(symbol: "slider.horizontal.3", label: AppLocalized("Feed settings")) { showSettings = true }
                }
            }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 14) {
                    // C5: the day's title, the intro card until it is acknowledged, then the posts or the empty state.
                    Text(dayLabel(PeacockDay.key()))
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 4)
                    if showDeadlines {
                        PeacockDeadlineCard(onOpenSession: onOpenSession)
                    }
                    if introShown {
                        introCard
                    }
                    if visiblePosts.isEmpty {
                        emptyState
                    } else {
                        ForEach(groupedDays, id: \.self) { day in
                            if day != PeacockDay.key() {
                                Text(dayLabel(day))
                                    .font(.footnote.weight(.semibold))
                                    .foregroundStyle(.secondary)
                                    .padding(.horizontal, 4)
                            }
                            ForEach(visiblePosts.filter { $0.day == day }) { post in
                                PeacockPostCard(post: post, onDiscuss: { open(post, discuss: true) }, onOpen: { open(post, discuss: false) })
                            }
                        }
                    }
                }
                .padding(16)
            }
            .refreshable { store.reload(); await store.validateChatCards() }
        }
        .background(PeacockTones.canvas.ignoresSafeArea())
        .onAppear {
            store.invalidateChatCards()
            store.reload()
            Task { @MainActor in await PeacockFeedFlow.ensureRoutine() }
        }
        .task {
            while !Task.isCancelled {
                await store.validateChatCards()
                do { try await Task.sleep(nanoseconds: 30_000_000_000) } catch { return }
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .nmFeedChatChanged).receive(on: RunLoop.main)) { _ in
            store.invalidateChatCards()
            Task { await store.validateChatCards() }
        }
        .nmOnChange(of: locks.lockedSessionIds) { _ in
            store.invalidateChatCards()
            Task { await store.validateChatCards() }
        }
        .nmOnChange(of: visiblePosts.map(\.id)) { ids in
            if let post = detail, !ids.contains(post.id) { detail = nil }
        }
        .onReceive(NotificationCenter.default.publisher(for: .peacockMythosAccountSwitched)) { _ in detail = nil }
        .sheet(isPresented: $showSettings) { PeacockFeedSettingsSheet(onOpenSession: onOpenSession) }
        .sheet(item: $detail) { post in
            if let current = visiblePosts.first(where: { $0.id == post.id && $0.createdAt == post.createdAt && $0.preparationKey == post.preparationKey }) {
                PeacockPostDetail(post: current, onDiscuss: { open(current, discuss: true) })
            }
        }
    }

    private func open(_ post: PeacockPost, discuss: Bool) {
        Task { @MainActor in
            if post.preparationChat != nil { await store.validateChatCards() }
            guard let current = store.posts.first(where: { $0.file == post.file && $0.createdAt == post.createdAt }),
                  store.canShow(current) else { return }
            if discuss {
                detail = nil
                onDiscuss(current)
            } else {
                detail = current
            }
        }
    }

    /// Android: the "About the feed" card — what drives it, the sentence itself, Edit / Got it.
    private var introCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 4) {
                Text(AppLocalized("About the feed")).font(.headline)
                Text(AppLocalized("Short posts your agent writes for you from what it remembers: your memory files, the last week of diary, your goals. The sentence below steers every post from now on; edit it any time."))
                    .font(.footnote).foregroundStyle(.secondary)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 14)
            PeacockTones.hairline.frame(height: 1)
            VStack(alignment: .leading, spacing: 14) {
                Text(store.preferences).font(.subheadline)
                HStack(spacing: 10) {
                    Spacer(minLength: 0)
                    Button(AppLocalized("Edit")) {
                        acknowledgeIntro()
                        showSettings = true
                    }
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.primary)
                    .padding(.horizontal, 22).padding(.vertical, 10)
                    .background(PeacockTones.fill, in: Capsule())
                    .buttonStyle(.plain)
                    Button(AppLocalized("Got it")) { acknowledgeIntro() }
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(.white)
                        .padding(.horizontal, 22).padding(.vertical, 10)
                        .background(PeacockTones.action, in: Capsule())
                        .buttonStyle(.plain)
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 14)
        }
        .background(PeacockTones.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func acknowledgeIntro() {
        PeacockFeedFlow.introAcknowledged = true
        withAnimation(.easeInOut(duration: 0.2)) { introShown = false }
    }

    /// Android: two plain cards, then "Write it now" (or the reason there is nothing to write with).
    @ViewBuilder
    private var emptyState: some View {
        let time = PeacockDay.clock(hour: PeacockFeedFlow.routine?.hour ?? PeacockFeedFlow.defaultHour, minute: PeacockFeedFlow.routine?.minute ?? PeacockFeedFlow.defaultMinute)
        staticCard("🖼️", AppLocalized("Nothing in the feed yet"),
                   String(format: AppLocalized("After %@, the Feed checks goals and notes while the app is active. When two records connect, it can prepare a draft, a checklist or a question. Open the card to see both sources."), time))
        staticCard("📝", AppLocalized("Steer it with one sentence"),
                   AppLocalized("Tap the sliders at the top right to tell me what you want more of, switch the daily routine off, or have me write the first day now."))
        VStack(spacing: 8) {
            if PeacockFeedFlow.hasModel {
                if PeacockFeedFlow.generating {
                    HStack(spacing: 10) {
                        ProgressView().controlSize(.small)
                        Text(AppLocalized("Writing…")).font(.subheadline)
                    }
                } else {
                    Button(AppLocalized("Write it now")) { PeacockFeedFlow.generateNow() }
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(.white)
                        .padding(.horizontal, 26).padding(.vertical, 11)
                        .background(PeacockTones.action, in: Capsule())
                        .buttonStyle(.plain)
                }
            } else {
                Text(AppLocalized("Add a model first; the feed is written by your agent."))
                    .font(.footnote).foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
            }
        }
        .frame(maxWidth: .infinity)
        .padding(16)
        .background(PeacockTones.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func staticCard(_ emoji: String, _ title: String, _ body: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(emoji).font(.title2)
            VStack(alignment: .leading, spacing: 6) {
                Text(title).font(.body.weight(.semibold))
                Text(body).font(.subheadline).foregroundStyle(.secondary)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(PeacockTones.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func dayLabel(_ day: String) -> String {
        guard let date = PeacockDay.date(day) else { return day }
        if Calendar.current.isDateInToday(date) { return AppLocalized("Today") }
        if Calendar.current.isDateInYesterday(date) { return AppLocalized("Yesterday") }
        return date.formatted(date: .abbreviated, time: .omitted)
    }
}

struct PeacockPostCard: View {
    var post: PeacockPost
    var onDiscuss: () -> Void
    var onOpen: () -> Void
    @ObservedObject private var store = PeacockFeedStore.shared

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(post.emoji.isEmpty ? PeacockPost.defaultEmoji(post.type) : post.emoji)
                Text(post.title).font(.body.weight(.semibold)).lineLimit(2)
                Spacer(minLength: 0)
                Text(PeacockPost.typeLabel(post.type))
                    .font(.caption2.weight(.medium))
                    .padding(.horizontal, 7).padding(.vertical, 3)
                    .background(PeacockTones.fill, in: Capsule())
                    .foregroundStyle(.secondary)
            }
            PeacockInlineMarkdown(text: post.body)
                .font(.subheadline)
                .lineLimit(6)
            if let citations = post.citations {
                Label(citations.map(\.label).joined(separator: " · "), systemImage: "link")
                    .lineLimit(2).font(.caption).foregroundStyle(.secondary)
            }
            HStack(spacing: 14) {
                Text(post.createdAt.formatted(date: .omitted, time: .shortened)).font(.caption).foregroundStyle(.tertiary)
                Spacer()
                Button { store.setLiked(post, !post.liked) } label: {
                    Image(systemName: post.liked ? "heart.fill" : "heart")
                        .foregroundStyle(post.liked ? Color.red : Color.secondary)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(post.liked ? AppLocalized("Unlike") : AppLocalized("Like")))
                Button(action: onDiscuss) {
                    Label(AppLocalized("Discuss"), systemImage: "bubble.left").labelStyle(.titleAndIcon)
                }
                .font(.footnote.weight(.medium))
                .tint(PeacockTones.action)
                Menu {
                    Button(action: onOpen) { Label(AppLocalized("Details"), systemImage: "info.circle") }
                    Button(role: .destructive) { store.delete(post) } label: { Label(AppLocalized("Remove this post"), systemImage: "trash") }
                } label: {
                    Image(systemName: "ellipsis").foregroundStyle(.secondary).frame(width: 24, height: 24).contentShape(Rectangle())
                }
                .accessibilityLabel(Text(AppLocalized("More")))
            }
        }
        .padding(14)
        .background(PeacockTones.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .contentShape(Rectangle())
        .onTapGesture(perform: onOpen)
    }
}

/// Bold, italics and links in a short body; the Markdown of a post is small on purpose.
struct PeacockInlineMarkdown: View {
    var text: String
    var body: some View {
        if let attributed = try? AttributedString(markdown: text, options: AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)) {
            Text(attributed)
        } else {
            Text(text)
        }
    }
}

struct PeacockPostDetail: View {
    var post: PeacockPost
    var onDiscuss: () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    HStack(spacing: 8) {
                        Text(post.emoji.isEmpty ? PeacockPost.defaultEmoji(post.type) : post.emoji).font(.title2)
                        Text(post.title).font(.title3.weight(.bold))
                    }
                    PeacockInlineMarkdown(text: post.body).font(.body)
                    Divider()
                    // A grid sizes the label column to the longest label ("Geschrieben", "Написано") instead of a fixed 72 pt.
                    Grid(alignment: .topLeading, horizontalSpacing: 12, verticalSpacing: 8) {
                        row(AppLocalized("Type"), PeacockPost.typeLabel(post.type))
                        row(AppLocalized("Written"), post.createdAt.formatted(date: .abbreviated, time: .shortened))
                        if !post.source.isEmpty { row(AppLocalized("From"), post.source.joined(separator: "\n")) }
                        if post.preparationChat == nil { row(AppLocalized("File"), "peacockmythos/feed/\(post.id).md") }
                    }
                    .font(.footnote)
                    Button(action: onDiscuss) {
                        Label(AppLocalized("Discuss"), systemImage: "bubble.left").frame(maxWidth: .infinity).padding(.vertical, 8)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(PeacockTones.action)
                }
                .padding(20)
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button(AppLocalized("Done")) { dismiss() } } }
        }
    }

    private func row(_ label: String, _ value: String) -> some View {
        GridRow {
            Text(label).foregroundStyle(.secondary)
            Text(value).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// Preferences, the daily routine and its time, "Write it now".
struct PeacockFeedSettingsSheet: View {
    var onOpenSession: (String) -> Void
    @ObservedObject private var store = PeacockFeedStore.shared
    @ObservedObject private var scheduler = PeacockScheduler.shared
    @Environment(\.dismiss) private var dismiss
    @AppStorage(PeacockChatOutreach.preference) private var chatOutreach = true
    @State private var useChat = PeacockFeedChatIndex.enabled
    @State private var text = ""
    @State private var time = Date()
    @ObservedObject private var deadlineAlerts = PeacockDeadlineNotifications.shared
    @Environment(\.openURL) private var openURL
    @AppStorage(PeacockGoalDeadline.notifyPreference) private var notifyDeadlines = true
    @AppStorage(PeacockGoalDeadline.preference) private var showDeadlines = true

    private var routine: PeacockRoutine? { PeacockFeedFlow.routine }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Toggle(AppLocalized("Show goal deadlines"), isOn: Binding(
                        get: { showDeadlines }, set: { showDeadlines = $0; deadlineAlerts.refresh() }
                    )).tint(PeacockTones.action)
                    if showDeadlines {
                        Toggle(AppLocalized("Notify me on goal deadlines"), isOn: Binding(
                            get: { notifyDeadlines },
                            set: { enabled in
                                notifyDeadlines = enabled
                                if enabled { PeacockScheduler.shared.requestNotificationPermission() }
                                deadlineAlerts.refresh()
                            }
                        )).tint(PeacockTones.action)
                        if notifyDeadlines && deadlineAlerts.denied {
                            Button(AppLocalized("Open Settings")) {
                                if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                            }
                        }
                    }
                } footer: {
                    if showDeadlines {
                        Text(AppLocalized("At 09:00 on the due date for goals without scheduled check-ins."))
                    }
                }
                Section {
                    Toggle(AppLocalized("Message me in my main chat"), isOn: Binding(
                        get: { chatOutreach }, set: { PeacockChatOutreach.shared.setEnabled($0) }
                    )).tint(PeacockTones.action)
                } footer: {
                    Text(AppLocalized("Between 09:00 and 20:00, peacockMythos can ask about a goal due today or a new commitment you mentioned in your main chat. You can turn these check-ins off here."))
                }
                Section {
                    NavigationLink(AppLocalized("Public sources")) { PeacockPublicWatchSettings() }
                    NavigationLink(AppLocalized("Calendar changes in chat")) { PeacockCalendarWatchSettings() }
                }
                Section {
                    Toggle(AppLocalized("Prepare from my chats"), isOn: Binding(get: { useChat }, set: { PeacockFeedChatIndex.setEnabled($0); useChat = $0 }))
                        .tint(PeacockTones.action)
                        .onReceive(NotificationCenter.default.publisher(for: .nmFeedChatChanged)) { _ in useChat = PeacockFeedChatIndex.enabled }
                } footer: {
                    Text(AppLocalized("Use new messages you send in unlocked chats with memory on to prepare for upcoming commitments. Turning this off removes their cards."))
                }
                Section {
                    TextEditor(text: $text).frame(minHeight: 90)
                } header: {
                    Text(AppLocalized("What the feed is about"))
                } footer: {
                    Text(AppLocalized("One or two sentences. Every post from now on follows it."))
                }
                Section {
                    if let r = routine {
                        Toggle(AppLocalized("Write it every day"), isOn: Binding(get: { r.enabled }, set: { PeacockFeedFlow.setEnabled($0) }))
                            .tint(PeacockTones.action)
                        DatePicker(AppLocalized("Time"), selection: $time, displayedComponents: .hourAndMinute)
                            .nmOnChange(of: time) { t in
                                let c = Calendar.current.dateComponents([.hour, .minute], from: t)
                                PeacockFeedFlow.setTime(hour: c.hour ?? PeacockFeedFlow.defaultHour, minute: c.minute ?? 0)
                            }
                        if let last = r.runs.first {
                            Text(String(format: last.ok ? AppLocalized("last run %@") : AppLocalized("last run %@, failed"), PeacockDay.relative(last.at)))
                                .font(.footnote).foregroundStyle(.secondary)
                        }
                    } else {
                        Text(AppLocalized("Add a model first; the feed is written by your agent."))
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                    Button {
                        PeacockFeedFlow.generateNow()
                    } label: {
                        if PeacockFeedFlow.generating {
                            HStack(spacing: 8) { ProgressView().controlSize(.small); Text(AppLocalized("Writing…")) }
                        } else {
                            Text(AppLocalized("Write it now"))
                        }
                    }
                    .disabled(!PeacockFeedFlow.hasModel || PeacockFeedFlow.generating)
                    if let sid = PeacockFeedFlow.sessionId {
                        Button(AppLocalized("Open the feed's conversation")) {
                            dismiss()
                            onOpenSession(sid)
                        }
                    }
                } header: {
                    Text(AppLocalized("Routine"))
                } footer: {
                    Text(AppLocalized("On the iPhone the feed is written when the app is open; at the set time the phone reminds you to open it. Nothing runs while the app is asleep."))
                }
            }
            .navigationTitle(AppLocalized("Feed"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button(AppLocalized("Cancel")) { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(AppLocalized("Save")) {
                        store.savePreferences(text)
                        dismiss()
                    }
                }
            }
            .onAppear {
                text = store.preferences
                var c = DateComponents()
                c.hour = routine?.hour ?? PeacockFeedFlow.defaultHour
                c.minute = routine?.minute ?? PeacockFeedFlow.defaultMinute
                time = Calendar.current.date(from: c) ?? Date()
            }
        }
    }
}

/// A persisted `peacockmythos-feed` fence in the chat: "Added to your feed".
struct PeacockFeedFenceCard: View {
    var object: [String: Any]
    var body: some View {
        let title = object["title"] as? String ?? ""
        let emoji = (object["emoji"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? PeacockPost.defaultEmoji(object["type"] as? String ?? "note")
        HStack(spacing: 10) {
            Text(emoji)
            VStack(alignment: .leading, spacing: 2) {
                Text(AppLocalized("Added to your feed")).font(.caption).foregroundStyle(.secondary)
                Text(title).font(.subheadline.weight(.semibold)).lineLimit(2)
            }
            Spacer(minLength: 0)
            Button(AppLocalized("Open")) { NotificationCenter.default.post(name: .peacockMythosOpenRoom, object: "feed") }
                .font(.footnote.weight(.medium))
                .tint(PeacockTones.action)
        }
        .padding(12)
        .background(PeacockTones.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

extension Notification.Name {
    /// Switch the Muse shell to a room: object is "feed" | "goals" | "ideas" | "library".
    static let peacockMythosOpenRoom = Notification.Name("peacockMythos.openRoom")
}
