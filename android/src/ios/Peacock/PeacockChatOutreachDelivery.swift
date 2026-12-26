import Combine
import Foundation
import UIKit
import UserNotifications

@MainActor
final class PeacockChatOutreach: ObservableObject {
    static let shared = PeacockChatOutreach()
    nonisolated static let preference = "peacockmythos.feed.chatOutreach"
    nonisolated static func chatEnabled(in defaults: UserDefaults = .standard) -> Bool {
        defaults.object(forKey: preference) as? Bool ?? true
    }
    nonisolated static let notificationID = "peacockmythos.chat.outreach"
    private let permit = PeacockOutreachPermit()
    private var subscriptions = Set<AnyCancellable>()
    private var switching = false
    private var checking = false
    private var nextCalendarRead = Date.distantPast
    private var spent: (owner: String, day: String)?
    private var pendingTap: [String: String]?
    private var visibleMain: String?
    private var unreadMain: String?
    @Published private(set) var tapRevision = 0

    private var enabled: Bool {
        (Self.chatEnabled() || !PeacockCalendarWatch.selected.isEmpty) &&
        (UserDefaults.standard.object(forKey: "peacockmythos.shell.enabled") as? Bool ?? true)
    }

    func changeAccount(_ leaving: Bool) {
        permit.revoke()
        PeacockPublicWatches.shared.accountChanged(leaving)
        nextCalendarRead = .distantPast
        switching = leaving
        spent = nil
        pendingTap = nil
        unreadMain = nil
        visibleMain = nil
        clearNotification()
    }

    func setEnabled(_ value: Bool) {
        permit.revoke()
        UserDefaults.standard.set(value, forKey: Self.preference)
        if !value { PeacockFeedChatIndex.clearMainOnlyReferences() }
        if value {
            PeacockScheduler.shared.requestNotificationPermission()
            Task { await check() }
        } else if !enabled { clearNotification() }
    }

    func setCalendars(_ selected: Set<String>, owner: String) {
        guard !switching, owner == PeacockAccountData.shared.current,
              selected.isEmpty || PeacockCalendarReader.readable else { return }
        permit.revoke()
        let defaults = UserDefaults.standard
        defaults.set(Array(selected).sorted(), forKey: PeacockCalendarWatch.selection)
        defaults.removeObject(forKey: PeacockCalendarWatch.baseline)
        nextCalendarRead = .distantPast
        if !selected.isEmpty {
            PeacockScheduler.shared.requestNotificationPermission()
            PeacockScheduler.shared.scheduleBackgroundRefresh()
            Task { await check() }
        } else if !enabled { clearNotification() }
    }

    func revokePublicWork() { permit.revoke() }

    func publicTicket(owner: String, session: String) -> UInt? {
        guard !switching, UserDefaults.standard.object(forKey: "peacockmythos.shell.enabled") as? Bool ?? true, !Task.isCancelled,
              UIApplication.shared.isProtectedDataAvailable, !SessionLockStore.shared.appIsLocked,
              !SessionLockStore.shared.isLocked(session), !SessionActivityTracker.shared.activeSessions.contains(session),
              PeacockAccountData.shared.current == owner, PeacockAccountData.shared.owner(of: session) == owner,
              UserDefaults.standard.string(forKey: PeacockMainChat.key) == session else { return nil }
        observe()
        return permit.snapshot()
    }

    func canReviewPublic(owner: String, now: Date) -> Bool {
        Self.chatEnabled() && PeacockOutreachJournal.withinHours(now) &&
            !(spent?.owner == owner && (spent?.day ?? "") >= PeacockGoalDeadline.key(now))
    }

    func deliverPublic(_ item: PeacockOutreachJournal.Candidate, owner: String, session: String, ticket: UInt) async -> Bool {
        let now = Date()
        guard publicTicket(owner: owner, session: session) == ticket,
              canReviewPublic(owner: owner, now: now) else { return false }
        let day = PeacockGoalDeadline.key(now)
        let result = await ChatStore.shared.nmDeliverOutreach(owner: PeacockAccountData.dirName(owner), session: session,
            day: day, now: now, references: [], goal: nil, permit: permit, version: ticket, publicItem: item)
        guard !switching, PeacockAccountData.shared.current == owner else { return false }
        if case .seenPublicChange = result { return true }
        await show(result, session: session, owner: owner, day: day)
        if case .delivered = result { return true }
        return false
    }

    private func clearNotification() {
        let center = UNUserNotificationCenter.current()
        center.removePendingNotificationRequests(withIdentifiers: [Self.notificationID])
        center.removeDeliveredNotifications(withIdentifiers: [Self.notificationID])
    }

    // The Muse shell keeps the chat mounted behind its other tabs. A cached view model
    // cannot tell whether the person can actually see this conversation.
    func showingMain(_ session: String?) {
        visibleMain = session
        guard let session, unreadMain == session, UIApplication.shared.applicationState == .active,
              !switching, !SessionLockStore.shared.appIsLocked, !SessionLockStore.shared.isLocked(session),
              PeacockAccountData.shared.owner(of: session) == PeacockAccountData.shared.current else { return }
        unreadMain = nil
        clearNotification()
        NotificationCenter.default.post(name: .nmChatOutreachDelivered, object: session)
    }

    private func observe() {
        guard subscriptions.isEmpty else { return }
        let lock = SessionLockStore.shared
        lock.$lockedSessionIds.dropFirst().sink { [permit] _ in permit.revoke() }.store(in: &subscriptions)
        lock.$appIsLocked.dropFirst().sink { [permit] _ in permit.revoke() }.store(in: &subscriptions)
        SessionActivityTracker.shared.$activeSessions.dropFirst().sink { [permit] _ in permit.revoke() }.store(in: &subscriptions)
        PeacockGoalStore.shared.$goals.dropFirst().sink { [permit] _ in permit.revoke() }.store(in: &subscriptions)
        PeacockScheduler.shared.$routines.dropFirst().sink { [permit] _ in permit.revoke() }.store(in: &subscriptions)
        NotificationCenter.default.publisher(for: .nmFeedChatChanged).sink { [permit] _ in permit.revoke() }.store(in: &subscriptions)
    }

    func nextRefresh(after now: Date) -> Date? {
        guard enabled, !switching else { return nil }
        let calendar = Calendar.current
        if PeacockOutreachJournal.withinHours(now), spent?.day != PeacockGoalDeadline.key(now) {
            return now.addingTimeInterval(60 * 60)
        }
        return calendar.nextDate(after: now, matching: DateComponents(hour: 9, minute: 0), matchingPolicy: .nextTime)
    }

    private func dueGoal(on day: String, owner: String) -> PeacockGoal? {
        guard UserDefaults.standard.object(forKey: PeacockGoalDeadline.preference) as? Bool ?? true else { return nil }
        let excluded = SessionLockStore.shared.lockedSessionIds
        let checked = PeacockScheduler.shared.checkedGoalIDs
        let accounts = PeacockAccountData.shared
        return PeacockGoalStore.shared.goals.filter {
            $0.due == day && $0.canShowDeadline(excluding: excluded) && !$0.hasActiveChecks(in: checked)
                && ($0.deadlineSnoozedUntil ?? day) <= day
                && [$0.sourceSessionId, $0.sessionId].compactMap { $0 }.allSatisfy { accounts.owner(of: $0) == owner }
        }.min { $0.createdAt < $1.createdAt }
    }

    func check(now: Date = Date()) async {
        guard !checking, !Task.isCancelled, enabled, !switching, UIApplication.shared.isProtectedDataAvailable,
              !SessionLockStore.shared.appIsLocked else { return }
        let accounts = PeacockAccountData.shared
        let owner = accounts.current
        let sessionID = UserDefaults.standard.string(forKey: PeacockMainChat.key)
        if let session = sessionID, accounts.owner(of: session) != owner || SessionLockStore.shared.isLocked(session)
            || SessionActivityTracker.shared.activeSessions.contains(session) { return }
        observe()
        checking = true
        defer { checking = false }
        let version = permit.snapshot()
        let day = PeacockGoalDeadline.key(now)
        let canSend = PeacockOutreachJournal.withinHours(now) && !(spent?.owner == owner && (spent?.day ?? "") >= day)
        let selection = PeacockCalendarWatch.selected
        let defaults = UserDefaults.standard
        var sample: PeacockCalendarChanges.Snapshot?
        var calendarItem: PeacockOutreachJournal.Candidate?
        if !selection.isEmpty {
            if !PeacockCalendarReader.readable {
                defaults.removeObject(forKey: PeacockCalendarWatch.baseline)
            } else if now >= nextCalendarRead && (canSend || defaults.data(forKey: PeacockCalendarWatch.baseline) == nil) {
                nextCalendarRead = now.addingTimeInterval(10 * 60)
                sample = await PeacockCalendarReader.shared.snapshot(selection, at: now)
                guard !Task.isCancelled, permit.snapshot() == version, !switching, accounts.current == owner,
                      selection == PeacockCalendarWatch.selected, PeacockCalendarReader.readable else { return }
                if let sample {
                    calendarItem = PeacockCalendarWatch.compare(sample)
                    if calendarItem == nil { PeacockCalendarWatch.save(sample) }
                }
            }
        }
        guard canSend, let session = sessionID, defaults.string(forKey: PeacockMainChat.key) == session else { return }
        let chatEnabled = Self.chatEnabled(in: defaults)
        let goal = chatEnabled ? dueGoal(on: day, owner: owner) : nil
        let refs = chatEnabled ? PeacockFeedChatIndex.references(now: now, forMainChat: session) : []
        guard calendarItem != nil || goal != nil || !refs.isEmpty else { return }
        let result = await ChatStore.shared.nmDeliverOutreach(owner: PeacockAccountData.dirName(owner), session: session,
            day: day, now: now, references: refs, goal: goal, permit: permit, version: version, calendarItem: calendarItem)
        guard !switching, enabled, accounts.current == owner else { return }
        if let sample, permit.snapshot() == version, selection == PeacockCalendarWatch.selected, PeacockCalendarReader.readable {
            switch result {
            case .seenCalendarChange: PeacockCalendarWatch.save(sample)
            case .delivered(_, let item) where item.calendarReceipt != nil: PeacockCalendarWatch.save(sample)
            default: break
            }
        }
        await show(result, session: session, owner: owner, day: day)
    }

    private func show(_ result: PeacockOutreachJournal.Result, session: String, owner: String, day: String) async {
        switch result {
        case .later, .seenCalendarChange, .seenPublicChange: return
        case .spent: spent = (owner, day)
        case .delivered(_, let item):
            spent = (owner, day)
            guard !SessionLockStore.shared.appIsLocked, !SessionLockStore.shared.isLocked(session),
                  UserDefaults.standard.string(forKey: PeacockMainChat.key) == session else { return }
            if item.publicReceipt == nil { PeacockSync.shared.conversationChanged(session) }
            unreadMain = session
            showingMain(visibleMain)
            if unreadMain == session {
                SessionBadgeStore.shared.pushFront(.unread, for: session)
                // A separate 09:00 goal alert may already have been delivered for this goal.
                if item.goalID == nil || !PeacockGoalDeadline.notificationsEnabled() {
                    let content = UNMutableNotificationContent()
                    content.title = "peacockMythos"
                    content.body = AppLocalized("I left you a message in our chat.")
                    content.sound = .default
                    content.userInfo = ["owner": PeacockAccountData.dirName(owner), "chat": session]
                    try? await UNUserNotificationCenter.current().add(.init(identifier: Self.notificationID, content: content, trigger: nil))
                    if !enabled || switching || PeacockAccountData.shared.current != owner || unreadMain != session {
                        clearNotification()
                    }
                }
            }
        }
    }

    func tapped(_ info: [String: String]) { pendingTap = info; tapRevision &+= 1 }
    func takeTap() -> Bool {
        guard !SessionLockStore.shared.appIsLocked, let info = pendingTap else { return false }
        pendingTap = nil
        guard enabled, !switching, let session = info["chat"],
              UserDefaults.standard.string(forKey: PeacockMainChat.key) == session,
              !SessionLockStore.shared.isLocked(session) else { return false }
        let accounts = PeacockAccountData.shared
        return accounts.owner(of: session) == accounts.current && info["owner"] == PeacockAccountData.dirName(accounts.current)
    }
}

extension Notification.Name {
    static let nmChatOutreachDelivered = Notification.Name("PeacockChatOutreachDelivered")
}
