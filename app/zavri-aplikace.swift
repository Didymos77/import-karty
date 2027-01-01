// zavri-aplikace.swift: politely quits the apps listed in the config while Lightroom runs
// (buttons "Lr" / "Lr deep", Import karty 2.0). Used by lr-spust.py.
//
// Same approach as lr-zavri: NSRunningApplication.terminate() = a normal Quit (the app may
// ask to save, nothing is lost). No Apple Event (no "Automation" permission), no kill,
// no forceTerminate. An app that refuses or does not quit within 10 s stays running.
//
// The list of apps comes ONLY from the user's config ("lightroom.pozastavit",
// "lightroom.pozastavit_deep"); nothing is hard-coded here. Never quits: Lightroom itself,
// Import karty, Finder, Dock and other core macOS processes (list `nikdy`).
//
// Usage: zavri-aplikace <bundle-id> [<bundle-id> ...]
// Output, one line per id: "zavreno <id>", "nebezi <id>", "odmitnuto <id>", "chraneno <id>".
// Exit: 0 done (see lines), 2 bad usage.
// Model: none. Deletes nothing, sends nothing. Build: build.sh (into Contents/MacOS/zavri-aplikace).
import AppKit

let nikdy: Set<String> = [
    "com.adobe.LightroomClassicCC7", "org.importkarty.app",
    "com.apple.finder", "com.apple.dock", "com.apple.systemuiserver", "com.apple.loginwindow",
    "com.apple.WindowManager", "com.apple.controlcenter", "com.apple.notificationcenterui",
    "com.apple.Terminal",
]
let ids = Array(CommandLine.arguments.dropFirst())
guard !ids.isEmpty else {
    print("Použití: zavri-aplikace <bundle-id> [<bundle-id> ...]")
    exit(2)
}
for id in ids {
    if nikdy.contains(id) || id == Bundle.main.bundleIdentifier {
        print("chraneno \(id)")
        continue
    }
    let bezici = NSRunningApplication.runningApplications(withBundleIdentifier: id)
    if bezici.isEmpty {
        print("nebezi \(id)")
        continue
    }
    for app in bezici { _ = app.terminate() }
    let konec = Date().addingTimeInterval(10)
    while Date() < konec && bezici.contains(where: { !$0.isTerminated }) {
        RunLoop.current.run(until: Date().addingTimeInterval(0.25))
    }
    print(bezici.allSatisfy { $0.isTerminated } ? "zavreno \(id)" : "odmitnuto \(id)")
}
exit(0)
