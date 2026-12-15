// macOS Vision 中文 OCR：swiftc -O tools/ocr.swift -o /tmp/swhy/ocr
// 用法：/tmp/swhy/ocr page1.jpg page2.jpg ...（输出 ===FILE 与 y x h text 四列）
import Foundation
import Vision
import AppKit

let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.recognitionLanguages = ["zh-Hans", "en-US"]
req.usesLanguageCorrection = true

for path in CommandLine.arguments.dropFirst() {
    guard let img = NSImage(contentsOfFile: path),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { continue }
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    try? handler.perform([req])
    var rows: [(Double, Double, Double, String)] = []
    for obs in req.results ?? [] {
        guard let c = obs.topCandidates(1).first else { continue }
        let b = obs.boundingBox
        rows.append((1.0 - Double(b.origin.y + b.height), Double(b.origin.x), Double(b.height), c.string))
    }
    rows.sort { abs($0.0 - $1.0) > 0.004 ? $0.0 < $1.0 : $0.1 < $1.1 }
    print("===FILE \(path)")
    for r in rows { print(String(format: "%.4f\t%.4f\t%.4f\t%@", r.0, r.1, r.2, r.3)) }
}
