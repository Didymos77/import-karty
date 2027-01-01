// lr-zavri.swift: politely quits Lightroom Classic by PID (Import karty 2.0).
//
// Why not osascript: `tell application id … to quit` is an Apple Event and macOS asks for the
// "Automation" permission; with an ad hoc signature it would ask again after every build.
// NSRunningApplication.terminate() is the same as Quit from the Dock: Lightroom gets a normal
// quit request, shows its own catalog backup dialog and quits by itself. No kill.
//
// Guard: quits only the process with the given PID, and only if it really is Lightroom Classic
// (bundle id). Which PID is decided by auto-import.py: only the Lightroom it started itself,
// and only after the user clicked "Zavřít Lightroom".
//
// Usage: lr-zavri <pid>
// Exit: 0 quit requested, 1 Lightroom refused, 2 bad usage,
//       3 PID is not Lightroom (nothing closed), 4 no application with that PID.
// Model: none. Deletes nothing, sends nothing. Build: build.sh (into Contents/MacOS/lr-zavri).
import AppKit

// LR_ZAVRI_ID only for a sandbox test (a fake Lightroom has a different bundle id)
let lrId = ProcessInfo.processInfo.environment["LR_ZAVRI_ID"] ?? "com.adobe.LightroomClassicCC7"
let a = CommandLine.arguments
guard a.count == 2, let pid = pid_t(a[1]), pid > 0 else {
    print("Použití: lr-zavri <pid>")
    exit(2)
}
guard let app = NSRunningApplication(processIdentifier: pid) else {
    print("Proces \(pid) neběží (nebo to není aplikace).")
    exit(4)
}
guard app.bundleIdentifier == lrId else {
    print("Proces \(pid) není Lightroom (\(app.bundleIdentifier ?? "bez bundle id")), nezavírám.")
    exit(3)
}
if app.terminate() {
    print("Lightroom (\(pid)) požádán o zavření.")
    exit(0)
}
print("Lightroom (\(pid)) požadavek na zavření odmítl.")
exit(1)
