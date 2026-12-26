//
//  PeacockBackgroundSettings.swift
//  peacockMythos
//
//  Two settings pages Android has and the shell was missing:
//  "Background & notifications" (what the phone lets the agent do while the
//  app is away, with the way to the system switches) and "Hands" (what Hands
//  are, and why the switch is not on iPhone). Android: ui/settings/
//  BackgroundScreen.kt and HandsScreen.kt.
//

import SwiftUI
import UIKit
import UserNotifications

// MARK: - Background & notifications

struct PeacockBackgroundView: View {
    @State private var notifications: UNAuthorizationStatus = .notDetermined
    @State private var refresh: UIBackgroundRefreshStatus = .available
    @Environment(\.openURL) private var openURL
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        PeacockPage(title: AppLocalized("Background & notifications")) {
            notificationsCard
            // What the phone really posts (PeacockScheduler, PeacockHub.notify): a routine's
            // reminder, and a note another device sent; a routine never runs in the background.
            PeacockCaption(text: AppLocalized("A notification is how the agent gets your attention: a routine came due and waits for you to open the app, or another of your devices sent a note through the hub."))
            backgroundCard
            PeacockCaption(text: AppLocalized("iOS pauses apps that are not on screen. With Background App Refresh on, iOS can wake the app for a moment around a routine's due time to post the reminder; the routine itself still waits for you to open the app."))
            devicesCard
            PeacockCaption(text: AppLocalized("Long tasks are better placed on a computer that stays on. Your computers run them in full and send the result here."))
        }
        .task { await read() }
        .nmOnChange(of: scenePhase) { phase in
            // Back from the system Settings: the switches may have moved.
            if phase == .active { Task { @MainActor in await read() } }
        }
    }

    // MARK: Notifications

    private var notificationsCard: some View {
        PeacockCard {
            switch notifications {
            case .authorized, .provisional, .ephemeral:
                PeacockRowLabel(title: AppLocalized("Notifications"), value: AppLocalized("Allowed"), chevron: false)
            case .notDetermined:
                PeacockActionRow(title: AppLocalized("Notifications"), value: AppLocalized("Not asked yet")) {
                    requestNotifications()
                }
            case .denied:
                PeacockActionRow(title: AppLocalized("Notifications"), value: AppLocalized("Off")) {
                    openSystemSettings()
                }
            @unknown default:
                PeacockRowLabel(title: AppLocalized("Notifications"), value: "…", chevron: false)
            }
            if notifications == .denied {
                PeacockRowDivider()
                PeacockActionRow(title: AppLocalized("Open Settings"), titleColor: PeacockTones.action, chevron: false) {
                    openSystemSettings()
                }
            }
        }
    }

    // MARK: Background refresh

    private var backgroundCard: some View {
        PeacockCard {
            switch refresh {
            case .available:
                PeacockRowLabel(title: AppLocalized("Background App Refresh"), value: AppLocalized("On"), chevron: false)
            case .denied:
                PeacockActionRow(title: AppLocalized("Background App Refresh"), value: AppLocalized("Off")) {
                    openSystemSettings()
                }
            case .restricted:
                PeacockRowLabel(title: AppLocalized("Background App Refresh"), value: AppLocalized("Restricted"), chevron: false)
            @unknown default:
                PeacockRowLabel(title: AppLocalized("Background App Refresh"), value: "…", chevron: false)
            }
            if refresh == .denied {
                PeacockRowDivider()
                PeacockActionRow(title: AppLocalized("Open Settings"), titleColor: PeacockTones.action, chevron: false) {
                    openSystemSettings()
                }
            }
        }
    }

    private var devicesCard: some View {
        PeacockCard {
            PeacockLinkRow(title: AppLocalized("Computers")) { PeacockComputersView() }
        }
    }

    // MARK: State

    @MainActor
    private func read() async {
        refresh = UIApplication.shared.backgroundRefreshStatus
        notifications = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
    }

    private func requestNotifications() {
        Task { @MainActor in
            _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
            await read()
        }
    }

    private func openSystemSettings() {
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
        openURL(url)
    }
}

// MARK: - Hands

struct PeacockHandsView: View {
    var body: some View {
        PeacockPage(title: AppLocalized("Hands")) {
            PeacockCard {
                paragraph(AppLocalized("Hands are the agent's way of operating a device itself: tapping through apps, filling forms, reading what is on screen. On Android and on your computers the agent can take the controls when you let it."))
            }
            PeacockCard {
                PeacockRowLabel(title: AppLocalized("On this iPhone"), value: AppLocalized("Not on iPhone"), chevron: false)
                PeacockRowDivider()
                paragraph(AppLocalized("iOS does not let one app operate another, so there is no switch here: the agent can only act inside peacockMythos. It can open pages in the in-app browser, keep its files and run its routines; other apps on this phone are out of its reach by design."))
                PeacockRowDivider()
                paragraph(AppLocalized("Your other devices can hand this iPhone a task while peacockMythos is open here: start a message there with @ and this iPhone's name."))
            }
            PeacockCard {
                PeacockLinkRow(title: AppLocalized("Hands on your computers")) { PeacockComputersView() }
            }
            PeacockCaption(text: AppLocalized("A computer with peacockMythos Desktop can operate its own apps, terminal and browser. Ask from here and the result comes back to this chat."))
        }
    }

    private func paragraph(_ text: String) -> some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(.primary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 16)
            .padding(.vertical, 14)
    }
}
