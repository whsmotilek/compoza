import SwiftUI
import WebKit
import UserNotifications
#if os(macOS)
import AppKit
#else
import UIKit
#endif

private let origin = URL(string: "https://compoza.95-163-227-180.sslip.io")!
private let paper = Color(red: 252/255, green: 248/255, blue: 243/255)
private let peach = Color(red: 242/255, green: 181/255, blue: 150/255)

@main struct KompozaApp: App {
    #if os(macOS)
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    #else
    @UIApplicationDelegateAdaptor(AppDelegate.self) var delegate
    #endif
    var body: some Scene {
        #if os(macOS)
        Window("Kompoza", id:"workspace") { WorkspaceScreen() }
            .windowStyle(.hiddenTitleBar)
            .defaultSize(width:1280,height:860)
        #else
        WindowGroup { WorkspaceScreen() }
        #endif
    }
}

@MainActor final class Workspace: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    static weak var current: Workspace?
    static var launchNotification: [AnyHashable:Any]?
    let web: WKWebView
    @Published var loading = true
    @Published var error: String?
    @Published var popup: WKWebView?
    @Published var showPopup = false
    private var ready = false
    private var user: Int?
    private var realm = "work"
    private var loadedVersion: String?
    private var checking = false
    private var started = Date()
    private var watchdog: DispatchWorkItem?
    private var timer: Timer?
    private var pendingTask: [AnyHashable:Any]?
    private var token: String?
    private var lastPushSync = Date.distantPast
    private var syncing = false
    private var installation: String {
        if let id=UserDefaults.standard.string(forKey:"kompoza.installation"){return id}
        let id=UUID().uuidString;UserDefaults.standard.set(id,forKey:"kompoza.installation");return id
    }
    override init() {
        let config=WKWebViewConfiguration();config.websiteDataStore = .default()
        config.applicationNameForUserAgent="KompozaNative/1.0"
        web=WKWebView(frame:.zero,configuration:config)
        super.init();Self.current=self;pendingTask=Self.launchNotification;Self.launchNotification=nil
        web.navigationDelegate=self;web.uiDelegate=self
        web.configuration.userContentController.add(WeakBridge(self),name:"kompoza")
        #if os(iOS)
        web.isOpaque=false;web.backgroundColor=UIColor(red:252/255,green:248/255,blue:243/255,alpha:1)
        web.scrollView.backgroundColor=web.backgroundColor
        web.scrollView.contentInsetAdjustmentBehavior = .never
        web.allowsBackForwardNavigationGestures=true
        #endif
        timer=Timer.scheduledTimer(withTimeInterval:45,repeats:true){[weak self] _ in Task{@MainActor in self?.checkVersion();self?.syncPush()}}
    }
    deinit {timer?.invalidate();watchdog?.cancel()}
    func load() {
        error=nil;loading=true;ready=false;started=Date();watchdog?.cancel()
        let work=DispatchWorkItem{[weak self] in guard let self,!self.ready else{return};self.web.stopLoading();self.loading=false;self.error="Не удалось загрузить систему. Проверьте подключение и повторите попытку."}
        watchdog=work;DispatchQueue.main.asyncAfter(deadline:.now()+18,execute:work)
        web.load(URLRequest(url:origin.appendingPathComponent(realm=="demo" ? "demo/app/":"app/"),cachePolicy:.reloadIgnoringLocalCacheData,timeoutInterval:15))
    }
    private func trusted(_ url: URL?) -> Bool { guard let url else{return false};return url.scheme=="https" && url.host==origin.host && url.port==origin.port }
    func userContentController(_ controller:WKUserContentController,didReceive message:WKScriptMessage){
        guard message.frameInfo.isMainFrame,trusted(message.frameInfo.request.url),let body=message.body as? [String:Any],let action=body["action"] as? String else{return}
        if action=="ready" {
            let newUser=body["user"] as? Int
            if newUser != user {lastPushSync = .distantPast;if newUser==nil{pendingTask=nil}}
            user=newUser;realm=body["realm"] as? String ?? "work";ready=true;error=nil;watchdog?.cancel()
            DispatchQueue.main.asyncAfter(deadline:.now()+max(0,0.35-Date().timeIntervalSince(started))){[weak self] in self?.loading=false}
            syncPush();openPendingTask()
        } else if action=="enablePush" {enablePush()}
        else if action=="disablePush" {disablePush()}
    }
    func webView(_ webView:WKWebView,decidePolicyFor response:WKNavigationResponse,decisionHandler:@escaping(WKNavigationResponsePolicy)->Void){
        if webView===web,let r=response.response as? HTTPURLResponse,trusted(r.url){loadedVersion=r.value(forHTTPHeaderField:"X-Kompoza-Version")}
        decisionHandler(.allow)
    }
    func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,decisionHandler:@escaping(WKNavigationActionPolicy)->Void){
        guard let url=action.request.url else{decisionHandler(.cancel);return}
        if url.absoluteString=="about:blank" {decisionHandler(.allow);return}
        if trusted(url) && ["/app/","/demo/app/","/api/photos/","/demo/api/photos/"].contains(where:url.path.hasPrefix){decisionHandler(.allow);return}
        if ["https","mailto","tel"].contains(url.scheme ?? "") {
            #if os(macOS)
            NSWorkspace.shared.open(url)
            #else
            UIApplication.shared.open(url)
            #endif
        }
        decisionHandler(.cancel)
    }
    func webView(_ webView:WKWebView,createWebViewWith configuration:WKWebViewConfiguration,for action:WKNavigationAction,windowFeatures:WKWindowFeatures)->WKWebView? {
        guard trusted(action.request.url) else{return nil}
        let preview=WKWebView(frame:.zero,configuration:configuration);preview.navigationDelegate=self
        popup=preview;showPopup=true;return preview
    }
    func webViewWebContentProcessDidTerminate(_ webView:WKWebView){guard webView===web else{return};loading=false;error="Система была приостановлена. Откройте ее снова. Несохраненную форму нужно проверить."}
    func webView(_ webView:WKWebView,didFailProvisionalNavigation navigation:WKNavigation!,withError error:Error){failed(webView,error)}
    func webView(_ webView:WKWebView,didFail navigation:WKNavigation!,withError error:Error){failed(webView,error)}
    private func failed(_ view:WKWebView,_ failure:Error){guard view===web,(failure as NSError).code != NSURLErrorCancelled else{return};watchdog?.cancel();loading=false;error="Нет соединения с системой. Проверьте интернет и повторите попытку."}
    func checkVersion(){
        guard ready,!loading,!checking,trusted(web.url) else{return};checking=true
        let prefix=realm=="demo" ? "demo/api/client-version":"api/client-version"
        URLSession.shared.dataTask(with:URLRequest(url:origin.appendingPathComponent(prefix),cachePolicy:.reloadIgnoringLocalCacheData,timeoutInterval:10)){[weak self] data,response,_ in
            Task{@MainActor in
                guard let self else{return};self.checking=false
                guard (response as? HTTPURLResponse)?.statusCode==200,let data,let payload=try? JSONSerialization.jsonObject(with:data) as? [String:String],let v=payload["version"],v.count==64 else{return}
                guard let previous=self.loadedVersion else{self.loadedVersion=v;return}
                guard previous != v else{return}
                self.web.evaluateJavaScript("window.kompozaPrepareRefresh?.() === true"){[weak self] result,error in
                    guard let self,error==nil,result as? Bool==true else{return}
                    self.web.reloadFromOrigin()
                }
            }
        }.resume()
    }
    func enablePush(){
        guard user != nil,realm=="work" else{status("Уведомления устройства доступны после входа в рабочую систему.");return}
        UNUserNotificationCenter.current().requestAuthorization(options:[.alert,.badge,.sound]){[weak self] granted,_ in Task{@MainActor in
            guard let self else{return}
            if granted {self.registerWithApple();self.status("Разрешение получено. Подключаем устройство…")} else{self.status("Уведомления запрещены. Разрешите их в настройках устройства.")}
        }}
    }
    private func registerWithApple(){
        #if os(macOS)
        NSApplication.shared.registerForRemoteNotifications()
        #else
        UIApplication.shared.registerForRemoteNotifications()
        #endif
    }
    func foreground(){checkVersion();UNUserNotificationCenter.current().getNotificationSettings{[weak self] s in Task{@MainActor in
        if s.authorizationStatus == .authorized {self?.registerWithApple();self?.syncPush()} else{self?.disablePush()}
    }}}
    func receivedToken(_ data:Data){token=data.map{String(format:"%02x",$0)}.joined();lastPushSync = .distantPast;syncPush()}
    func registrationFailed(){status("Не удалось подключить push. События остаются доступны в разделе уведомлений.")}
    private var environment:String {
        #if os(macOS)
        let path=Bundle.main.bundleURL.appendingPathComponent("Contents/embedded.provisionprofile");let key="com.apple.developer.aps-environment"
        #else
        let path=Bundle.main.bundleURL.appendingPathComponent("embedded.mobileprovision");let key="aps-environment"
        #endif
        if let data=try? Data(contentsOf:path),let first=data.range(of:Data("<?xml".utf8)),let last=data.range(of:Data("</plist>".utf8)),let p=try? PropertyListSerialization.propertyList(from:data.subdata(in:first.lowerBound..<last.upperBound),format:nil) as? [String:Any],let ent=p["Entitlements"] as? [String:Any],let value=ent[key] as? String {return value=="production" ? "production":"sandbox"}
        return Bundle.main.object(forInfoDictionaryKey:"APNSEnvironment") as? String=="production" ? "production":"sandbox"
    }
    private func syncPush(){
        guard ready,user != nil,realm=="work",let token,!syncing,Date().timeIntervalSince(lastPushSync)>30 else{return};syncing=true;lastPushSync=Date()
        #if os(macOS)
        let platform="macos"
        #else
        let platform="ios"
        #endif
        let payload:[String:Any]=["installation_id":installation,"token":token,"environment":environment,"platform":platform,"enabled":true]
        web.callAsyncJavaScript("return await window.kompozaRegisterPush?.(payload);",arguments:["payload":payload],in:nil,in:.page){[weak self] result in
            guard let self else{return};self.syncing=false
            if case .success(let value)=result,let data=value as? [String:Any],data["configured"] as? Bool==true{self.status("Push-уведомления подключены.")}else{self.status("Устройство сохранено. Доставка push ожидает настройки сервера.")}
        }
    }
    private func disablePush(){guard ready,user != nil,realm=="work" else{return};web.callAsyncJavaScript("return await window.kompozaDisablePush?.(installation);",arguments:["installation":installation],in:nil,in:.page){[weak self] _ in self?.status("Уведомления на этом устройстве отключены.")}}
    private func status(_ text:String){web.callAsyncJavaScript("window.kompozaPushStatus?.(text)",arguments:["text":text],in:nil,in:.page){_ in}}
    func openNotification(_ info:[AnyHashable:Any]){pendingTask=info;openPendingTask()}
    private func openPendingTask(){
        guard ready,let info=pendingTask,let task=info["task_id"] as? Int,let owner=info["user_id"] as? Int,user != nil else{return}
        guard user==owner,realm=="work" else{pendingTask=nil;return}
        web.callAsyncJavaScript("return await window.kompozaOpenTask?.(task,user);",arguments:["task":task,"user":owner],in:nil,in:.page){[weak self] result in if case .success(let opened)=result,opened as? Bool==true{self?.pendingTask=nil}}
    }
    #if os(macOS)
    func webView(_ webView:WKWebView,runOpenPanelWith parameters:WKOpenPanelParameters,initiatedByFrame frame:WKFrameInfo,completionHandler:@escaping([URL]?)->Void){let panel=NSOpenPanel();panel.allowsMultipleSelection=parameters.allowsMultipleSelection;panel.canChooseDirectories=false;panel.begin{answer in completionHandler(answer == .OK ? panel.urls:nil)}}
    #endif
}

@MainActor private final class WeakBridge:NSObject,WKScriptMessageHandler {
    weak var owner:Workspace?
    init(_ owner:Workspace){self.owner=owner}
    func userContentController(_ controller:WKUserContentController,didReceive message:WKScriptMessage){owner?.userContentController(controller,didReceive:message)}
}

struct WorkspaceScreen:View {
    @StateObject private var model=Workspace()
    @Environment(\.scenePhase) private var phase
    var body:some View {
        ZStack {
            paper.ignoresSafeArea()
            WebSurface(web:model.web).ignoresSafeArea(.container,edges:.bottom)
            if model.loading && model.error==nil {
                ZStack{LinearGradient(colors:[paper,peach.opacity(0.35)],startPoint:.topLeading,endPoint:.bottomTrailing).ignoresSafeArea();VStack(spacing:24){Image("AppMark").resizable().frame(width:84,height:84).clipShape(RoundedRectangle(cornerRadius:20));Text("kompoza").font(.system(size:36,weight:.medium,design:.serif));ProgressView().tint(Color(red:75/255,green:53/255,blue:42/255));Text("Открываем рабочее пространство").font(.footnote).foregroundStyle(.secondary)}}.transition(.opacity)
            }
            if let error=model.error {VStack(spacing:20){Image(systemName:"wifi.exclamationmark").font(.largeTitle);Text("Не удалось открыть систему").font(.headline);Text(error).font(.subheadline).multilineTextAlignment(.center).foregroundStyle(.secondary);Button("Повторить"){model.load()}.buttonStyle(.borderedProminent).tint(peach)}.padding(32).frame(maxWidth:.infinity,maxHeight:.infinity).background(paper)}
        }.preferredColorScheme(.light).onAppear{if model.web.url==nil{model.load()}}.onChange(of:phase){value in if value == .active {model.foreground()}}
        .sheet(isPresented:$model.showPopup){VStack{HStack{Spacer();Button("Закрыть"){model.showPopup=false}}.padding();if let popup=model.popup{WebSurface(web:popup)}}.background(paper)}
    }
}
#if os(macOS)
struct WebSurface:NSViewRepresentable {let web:WKWebView;func makeNSView(context:Context)->WKWebView{web};func updateNSView(_ view:WKWebView,context:Context){}}
#else
struct WebSurface:UIViewRepresentable {let web:WKWebView;func makeUIView(context:Context)->WKWebView{web};func updateUIView(_ view:WKWebView,context:Context){}}
#endif

@MainActor final class AppDelegate:NSObject,UNUserNotificationCenterDelegate {
    #if os(macOS)
    func applicationDidFinishLaunching(_ notification:Notification){UNUserNotificationCenter.current().delegate=self}
    func application(_ application:NSApplication,didRegisterForRemoteNotificationsWithDeviceToken deviceToken:Data){Workspace.current?.receivedToken(deviceToken)}
    func application(_ application:NSApplication,didFailToRegisterForRemoteNotificationsWithError error:Error){Workspace.current?.registrationFailed()}
    #else
    func application(_ application:UIApplication,didFinishLaunchingWithOptions options:[UIApplication.LaunchOptionsKey:Any]?=nil)->Bool{UNUserNotificationCenter.current().delegate=self;return true}
    func application(_ application:UIApplication,didRegisterForRemoteNotificationsWithDeviceToken deviceToken:Data){Workspace.current?.receivedToken(deviceToken)}
    func application(_ application:UIApplication,didFailToRegisterForRemoteNotificationsWithError error:Error){Workspace.current?.registrationFailed()}
    #endif
    nonisolated func userNotificationCenter(_ center:UNUserNotificationCenter,didReceive response:UNNotificationResponse,withCompletionHandler completionHandler:@escaping()->Void){let info=response.notification.request.content.userInfo;Task{@MainActor in if let model=Workspace.current{model.openNotification(info)}else{Workspace.launchNotification=info};completionHandler()}}
    nonisolated func userNotificationCenter(_ center:UNUserNotificationCenter,willPresent notification:UNNotification,withCompletionHandler completionHandler:@escaping(UNNotificationPresentationOptions)->Void){completionHandler([.banner,.sound,.list])}
}
#if os(macOS)
extension AppDelegate:NSApplicationDelegate {}
#else
extension AppDelegate:UIApplicationDelegate {}
#endif
