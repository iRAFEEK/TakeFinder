import AVFoundation
import Vision
import Foundation
import CoreImage

struct Window: Encodable {
    let start: Double
    let end: Double
    let visual: String
    let speech: String
}

let asset = AVURLAsset(url: URL(fileURLWithPath: CommandLine.arguments[1]))
let duration = CMTimeGetSeconds(asset.duration)
guard duration.isFinite, duration > 0 else { exit(2) }
let generator = AVAssetImageGenerator(asset: asset)
generator.appliesPreferredTrackTransform = true
generator.maximumSize = CGSize(width: 800, height: 800)
generator.requestedTimeToleranceBefore = .zero
generator.requestedTimeToleranceAfter = CMTime(seconds: 0.2, preferredTimescale: 600)
var windows = [Window]()
for second in 0..<Int(ceil(duration)) {
    autoreleasepool {
        let time = CMTime(seconds: Double(second), preferredTimescale: 600)
        var actual = CMTime.zero
        guard let frame = try? generator.copyCGImage(at: time, actualTime: &actual) else { return }
        let handler = VNImageRequestHandler(cgImage: frame)
        let classify = VNClassifyImageRequest()
        let read = VNRecognizeTextRequest()
        read.recognitionLevel = .fast
        var labels = [String]()
        if (try? handler.perform([classify])) != nil {
            labels += (classify.results ?? []).filter { $0.confidence >= 0.08 }.prefix(12).map {
                $0.identifier.replacingOccurrences(of: "_", with: " ")
            }
        }
        if (try? handler.perform([read])) != nil {
            labels += (read.results ?? []).compactMap { $0.topCandidates(1).first?.string }
        }
        let start = CMTimeGetSeconds(actual)
        windows.append(Window(start: start, end: min(duration, start+1), visual: labels.joined(separator:" "), speech:""))
    }
}
guard !windows.isEmpty else { exit(3) }
FileHandle.standardOutput.write(try JSONEncoder().encode(windows))
