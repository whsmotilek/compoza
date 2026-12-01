import Foundation

enum KompozaNavigation {
    static let origin=URL(string:"https://compoza.95-163-227-180.sslip.io")!
    static func trusted(_ url:URL?)->Bool {
        guard let url else{return false}
        return url.scheme=="https" && url.host==origin.host && (url.port ?? 443)==443 && url.user==nil && url.password==nil
    }
    static func allows(_ url:URL?)->Bool {
        guard trusted(url),let path=url?.path else{return false}
        return ["/app","/demo/app"].contains(path) || ["/app/","/demo/app/","/api/photos/","/demo/api/photos/"].contains(where:path.hasPrefix)
    }
}
