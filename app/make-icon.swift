// Vykreslí ikonu aplikace (emoji 💾 na zaobleném čtverci) do PNG 1024×1024.
import AppKit
let out = CommandLine.arguments[1]
let s: CGFloat = 1024
let img = NSImage(size: NSSize(width: s, height: s))
img.lockFocus()
NSColor(calibratedRed: 0.16, green: 0.36, blue: 0.62, alpha: 1).setFill()
NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 180, yRadius: 180).fill()
let a: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 560)]
let t = NSAttributedString(string: "💾", attributes: a)
let z = t.size()
t.draw(at: NSPoint(x: (s - z.width) / 2, y: (s - z.height) / 2))
img.unlockFocus()
let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
