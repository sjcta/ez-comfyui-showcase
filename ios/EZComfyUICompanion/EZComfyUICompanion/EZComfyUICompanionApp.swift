import SwiftUI
import UIKit
import UserNotifications

extension Notification.Name {
    static let ezPushTokenDidChange = Notification.Name("ezPushTokenDidChange")
    static let ezPushNotificationOpened = Notification.Name("ezPushNotificationOpened")
}

enum NativePushState {
    static let deviceTokenKey = "ezPushDeviceToken"
    static let installationIDKey = "ezPushInstallationID"
    static let environmentKey = "ezPushEnvironment"
    static let pendingDeepLinkKey = "ezPushPendingDeepLink"

    static var installationID: String {
        let defaults = UserDefaults.standard
        if let existing = defaults.string(forKey: installationIDKey), !existing.isEmpty {
            return existing
        }
        let created = UUID().uuidString.replacingOccurrences(of: "-", with: "")
        defaults.set(created, forKey: installationIDKey)
        return created
    }

    static var environment: String {
        #if DEBUG
        return "sandbox"
        #else
        return "production"
        #endif
    }
}

final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.requestAuthorization(options: [.alert, .sound, .badge]) { granted, _ in
            guard granted else { return }
            DispatchQueue.main.async {
                application.registerForRemoteNotifications()
            }
        }
        return true
    }

    func application(
        _ application: UIApplication,
        didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data
    ) {
        let token = deviceToken.map { String(format: "%02x", $0) }.joined()
        let defaults = UserDefaults.standard
        defaults.set(token, forKey: NativePushState.deviceTokenKey)
        defaults.set(NativePushState.environment, forKey: NativePushState.environmentKey)
        _ = NativePushState.installationID
        NotificationCenter.default.post(name: .ezPushTokenDidChange, object: nil)
    }

    func application(
        _ application: UIApplication,
        didFailToRegisterForRemoteNotificationsWithError error: Error
    ) {
        UserDefaults.standard.removeObject(forKey: NativePushState.deviceTokenKey)
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .sound, .badge])
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let userInfo = response.notification.request.content.userInfo
        let ez = userInfo["ez"] as? [String: Any]
        let deepLink = (ez?["deep_link"] as? String) ?? (userInfo["deep_link"] as? String) ?? ""
        if !deepLink.isEmpty {
            UserDefaults.standard.set(deepLink, forKey: NativePushState.pendingDeepLinkKey)
        }
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: .ezPushNotificationOpened, object: nil)
        }
        completionHandler()
    }
}

@main
struct EZComfyUICompanionApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}
