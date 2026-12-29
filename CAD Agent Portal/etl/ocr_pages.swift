// OCR selected pages of a PDF with Apple's Vision framework (built into macOS).
// Usage: ocr_pages <file.pdf> <scale> <page> [<page> ...]      (pages are 1-based)
// Prints JSON: {"<page>": [[x, y, "word"], ...]} with x, y in 0..1, origin top-left.
// Compiled and called by evidence_pdf_to_json.py.

import CoreGraphics
import Foundation
import Vision

/// x, y, width: where the word sits on the page. column: the x reported to Python.
struct Word { let x: Double, y: Double, width: Double; var text: String; var column: Double }

func read(_ image: CGImage, _ region: CGRect) -> [Word] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    request.recognitionLanguages = ["en-US"]
    request.regionOfInterest = region
    do { try VNImageRequestHandler(cgImage: image, options: [:]).perform([request]) } catch {
        FileHandle.standardError.write("\(error)\n".data(using: .utf8)!)
        exit(1)
    }
    var words: [Word] = []
    for observation in request.results ?? [] {
        guard let candidate = observation.topCandidates(1).first else { continue }
        let line = candidate.string
        var start = line.startIndex
        for piece in line.split(separator: " ") {
            guard let range = line.range(of: piece, range: start..<line.endIndex) else { continue }
            start = range.upperBound
            let box = (try? candidate.boundingBox(for: range))?.boundingBox ?? observation.boundingBox
            // Boxes are relative to the region; convert to page coordinates, origin top-left.
            let x = Double(region.minX + box.minX * region.width)
            words.append(Word(x: x,
                              y: Double(1 - (region.minY + observation.boundingBox.midY * region.height)),
                              width: Double(box.width * region.width),
                              text: plain(String(piece)), column: x))
        }
    }
    return words
}

/// Column left edges of a "Subject | Comp 1 | ..." table, and its vertical extent.
func columnCuts(_ words: [Word]) -> (xs: [Double], top: Double, bottom: Double)? {
    for subject in words where subject.text == "Subject" {
        let comps = words.filter { $0.text == "Comp" && abs($0.y - subject.y) < 0.005 }
        if comps.isEmpty { continue }
        let xs = ([subject] + comps).map { $0.x - 0.008 }.sorted()
        let summary = words.filter { $0.text == "Summary" && $0.y > subject.y }.map { $0.y - 0.012 }.min()
        return (xs, max(0, subject.y - 0.012), summary ?? 1.0)
    }
    return nil
}

func render(_ page: CGPDFPage, _ scale: CGFloat) -> CGImage? {
    let box = page.getBoxRect(.cropBox)
    let turned = page.rotationAngle % 180 != 0
    let width = Int((turned ? box.height : box.width) * scale)
    let height = Int((turned ? box.width : box.height) * scale)
    guard let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                              bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                              bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
    ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
    ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
    ctx.scaleBy(x: scale, y: scale)
    ctx.concatenate(page.getDrawingTransform(.cropBox, rect: CGRect(x: 0, y: 0,
        width: CGFloat(width) / scale, height: CGFloat(height) / scale),
        rotate: 0, preserveAspectRatio: true))
    ctx.drawPDFPage(page)
    return ctx.makeImage()
}

func readPage(_ image: CGImage) -> [Word] {
    // Full page first. On comp tables, Vision runs neighbouring cells together and
    // misplaces the words, so read each table column again on its own.
    var words = read(image, CGRect(x: 0, y: 0, width: 1, height: 1))
    if let cuts = columnCuts(words) {
        let header = cuts.top, end = cuts.bottom
        var table: [Word] = []
        for (left, right) in zip(cuts.xs, cuts.xs.dropFirst() + [1.0]) {
            let strip = CGRect(x: left, y: 1 - end, width: right - left, height: end - header)
            // Keep the column's left edge as x, so words cannot drift into a neighbour.
            table += read(image, strip).map { word in
                var word = word
                word.column = left + 0.009 + (word.x - left) * 0.01
                return word
            }
        }
        words = words.filter { $0.y < header || $0.y >= end || $0.x < cuts.xs[0] } + table
    }
    return words
}

// Vision sometimes returns Cyrillic or Polish letters in place of digits in these packets.
func plain(_ text: String) -> String { text.replacingOccurrences(of: "\u{0417}", with: "3") }

let args = CommandLine.arguments
guard args.count >= 4, let scale = Double(args[2]), let doc = CGPDFDocument(URL(fileURLWithPath: args[1]) as CFURL) else {
    FileHandle.standardError.write("usage: ocr_pages <file.pdf> <scale> <page>...\n".data(using: .utf8)!)
    exit(2)
}

var result: [String: [[Any]]] = [:]
for arg in args.dropFirst(3) {
    guard let number = Int(arg), let page = doc.page(at: number), let image = render(page, CGFloat(scale)) else { continue }
    var words = readPage(image)
    // A word with a non-ASCII letter is misread. Read it again on its own.
    func misread(_ word: Word) -> Bool { !word.text.allSatisfy(\.isASCII) }
    for i in words.indices where misread(words[i]) {
        let word = words[i]
        let crop = CGRect(x: word.x - 0.006, y: 1 - word.y - 0.008, width: word.width + 0.012, height: 0.016)
        let again = read(image, crop.intersection(CGRect(x: 0, y: 0, width: 1, height: 1)))
        if again.count == 1, !misread(again[0]) { words[i].text = again[0].text }
    }
    result[String(number)] = words.map { [$0.column, $0.y, $0.text] as [Any] }
}

FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: result))
