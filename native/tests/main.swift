import Foundation
let host="https://compoza.95-163-227-180.sslip.io"
for path in ["/app","/app/","/app/index.html","/demo/app","/demo/app/","/api/photos/abc","/demo/api/photos/abc"] {
    precondition(KompozaNavigation.allows(URL(string:host+path)),"Rejected internal path: "+path)
}
for link in ["http://compoza.95-163-227-180.sslip.io/app/",host+":8443/app/","https://elsewhere.example/app/",host+"/app-other/",host+"/api/users",host+"/demo/api/tasks","javascript:alert(1)","https://user:pass@compoza.95-163-227-180.sslip.io/app/"] {
    precondition(!KompozaNavigation.allows(URL(string:link)),"Allowed unsafe path: "+link)
}
precondition(KompozaNavigation.allows(URL(string:host+":443/app/")))
precondition(KompozaNavigation.allows(KompozaNavigation.origin.appendingPathComponent("app/")))
print("Native URL policy: 17 cases passed")
