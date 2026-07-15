import ApplicationServices
import CoreGraphics
import Foundation

func number(_ index: Int) -> CGFloat {
    guard CommandLine.arguments.count > index,
          let value = Double(CommandLine.arguments[index]) else {
        fputs("missing numeric argument\n", stderr)
        exit(64)
    }
    return CGFloat(value)
}

func post(_ type: CGEventType, _ button: CGMouseButton, _ point: CGPoint) {
    guard let event = CGEvent(
        mouseEventSource: nil,
        mouseType: type,
        mouseCursorPosition: point,
        mouseButton: button
    ) else {
        fputs("could not create CoreGraphics event\n", stderr)
        exit(70)
    }
    event.post(tap: .cghidEventTap)
}

guard CommandLine.arguments.count >= 2 else {
    fputs("usage: mousectl trusted|request-trusted|recording|screen|position|move|drag|down|up|click|right [x y]\n", stderr)
    exit(64)
}

let command = CommandLine.arguments[1]
switch command {
case "trusted":
    print(AXIsProcessTrusted() ? "yes" : "no")
case "request-trusted":
    let promptKey = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
    let options = [promptKey: true] as CFDictionary
    print(AXIsProcessTrustedWithOptions(options) ? "yes" : "no")
case "recording":
    print(CGPreflightScreenCaptureAccess() ? "yes" : "no")
case "screen":
    let display = CGMainDisplayID()
    let bounds = CGDisplayBounds(display)
    print("\(bounds.origin.x) \(bounds.origin.y) \(bounds.width) \(bounds.height) \(CGDisplayPixelsWide(display)) \(CGDisplayPixelsHigh(display))")
case "position":
    guard let event = CGEvent(source: nil) else { exit(70) }
    print("\(event.location.x) \(event.location.y)")
case "move", "drag":
    let point = CGPoint(x: number(2), y: number(3))
    post(command == "drag" ? .leftMouseDragged : .mouseMoved, .left, point)
case "down":
    post(.leftMouseDown, .left, CGPoint(x: number(2), y: number(3)))
case "up":
    post(.leftMouseUp, .left, CGPoint(x: number(2), y: number(3)))
case "click":
    let point = CGPoint(x: number(2), y: number(3))
    post(.leftMouseDown, .left, point)
    Thread.sleep(forTimeInterval: 0.025)
    post(.leftMouseUp, .left, point)
case "right":
    let point = CGPoint(x: number(2), y: number(3))
    post(.rightMouseDown, .right, point)
    Thread.sleep(forTimeInterval: 0.025)
    post(.rightMouseUp, .right, point)
default:
    fputs("unknown command: \(command)\n", stderr)
    exit(64)
}
