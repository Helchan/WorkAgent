import AppKit
import Darwin
import UniformTypeIdentifiers
@preconcurrency import WebKit

private let scheme = "workagent"
private let startURL = URL(string: "workagent://app/")!

private struct LaunchError: LocalizedError {
    let errorDescription: String?

    init(_ message: String) {
        errorDescription = message
    }
}

private final class Assets: NSObject, WKURLSchemeHandler {
    private let root: URL

    init(root: URL) {
        self.root = root.resolvingSymlinksInPath().standardizedFileURL
    }

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url, url.host == "app" else {
            task.didFailWithError(URLError(.unsupportedURL))
            return
        }
        let path = url.path == "/" ? "index.html" : String(url.path.dropFirst())
        let file = root.appendingPathComponent(path).resolvingSymlinksInPath().standardizedFileURL
        guard file.path.hasPrefix(root.path + "/"), let data = try? Data(contentsOf: file) else {
            task.didFailWithError(URLError(.fileDoesNotExist))
            return
        }
        let mime = UTType(filenameExtension: file.pathExtension)?.preferredMIMEType ?? "application/octet-stream"
        let response = HTTPURLResponse(url: url, statusCode: 200, httpVersion: nil, headerFields: [
            "Content-Type": mime,
            "Access-Control-Allow-Origin": "*",
            "Content-Security-Policy": "default-src 'self' workagent:; connect-src 'none'; base-uri 'none'",
        ])!
        task.didReceive(response)
        task.didReceive(data)
        task.didFinish()
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {}
}

private final class Backend: NSObject, WKScriptMessageHandlerWithReply {
    private let input = Pipe()
    private let output = Pipe()
    private let process = Process()
    private var buffer = Data()
    private var nextID = 0
    private var replies: [Int: (Any?, String?) -> Void] = [:]
    private(set) var running = false
    weak var webView: WKWebView?
    var onExit: (() -> Void)?

    func start(resources: URL) throws {
        let candidates = [
            ProcessInfo.processInfo.environment["WORKAGENT_PYTHON"],
            "/opt/homebrew/bin/python3.12",
            "/usr/local/bin/python3.12",
            "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12",
        ].compactMap { $0 }
        guard let python = candidates.first(where: FileManager.default.isExecutableFile(atPath:)) else {
            throw LaunchError("找不到 Python 3.12。请安装 Python 3.12 后再打开 WorkAgent。")
        }
        process.executableURL = URL(fileURLWithPath: python)
        process.arguments = ["-B", "-s", "-m", "workagent", "desktop-backend", "--demo"]
        process.currentDirectoryURL = resources
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.standardError
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async { self?.finished() }
        }
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
            } else {
                DispatchQueue.main.async { self?.receive(data) }
            }
        }
        try process.run()
        running = true
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame,
              message.frameInfo.request.url?.scheme == scheme,
              message.frameInfo.request.url?.host == "app",
              var payload = message.body as? [String: Any],
              running else {
            replyHandler(nil, "桌面后台未连接")
            return
        }
        if payload["kind"] as? String == "saveCsv" {
            saveCsv(payload, reply: replyHandler)
            return
        }
        nextID += 1
        payload["id"] = nextID
        guard var data = try? JSONSerialization.data(withJSONObject: payload), data.count < 64 * 1024 else {
            replyHandler(nil, "桌面请求格式无效或过大")
            return
        }
        data.append(0x0A)
        do {
            try input.fileHandleForWriting.write(contentsOf: data)
            replies[nextID] = replyHandler
        } catch {
            replyHandler(nil, "无法发送桌面请求")
        }
    }

    private func saveCsv(_ payload: [String: Any], reply: @escaping (Any?, String?) -> Void) {
        guard let filename = payload["filename"] as? String,
              let csv = payload["csv"] as? String,
              let window = webView?.window else {
            reply(nil, "无法导出 CSV")
            return
        }
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.commaSeparatedText]
        panel.nameFieldStringValue = filename
        panel.beginSheetModal(for: window) { response in
            if response == .OK, let url = panel.url {
                do {
                    try csv.write(to: url, atomically: true, encoding: .utf8)
                } catch {
                    reply(nil, "无法保存 CSV：\(error.localizedDescription)")
                    return
                }
            }
            reply(["status": 200, "data": ["code": "ok"]], nil)
        }
    }

    private func receive(_ data: Data) {
        buffer.append(data)
        while let newline = buffer.firstIndex(of: 0x0A) {
            let line = buffer.prefix(upTo: newline)
            guard let message = (try? JSONSerialization.jsonObject(with: Data(line))) as? [String: Any] else {
                buffer.removeSubrange(...newline)
                continue
            }
            buffer.removeSubrange(...newline)
            if let id = message["id"] as? Int, let reply = replies.removeValue(forKey: id) {
                reply(["status": message["status"] ?? 500, "data": message["data"] ?? [:]], nil)
            } else if message["type"] as? String == "snapshot" {
                webView?.callAsyncJavaScript(
                    "window.dispatchEvent(new CustomEvent('workagent:snapshot', { detail: message }));",
                    arguments: ["message": message], in: nil, in: .page, completionHandler: nil
                )
            }
        }
    }

    func stop() {
        try? input.fileHandleForWriting.close()
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in
            guard let self, process.isRunning else { return }
            process.terminate()
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in
                guard let self, process.isRunning else { return }
                kill(process.processIdentifier, SIGKILL)
            }
        }
    }

    private func finished() {
        running = false
        output.fileHandleForReading.readabilityHandler = nil
        for reply in replies.values {
            reply(nil, "桌面后台已退出")
        }
        replies.removeAll()
        webView?.evaluateJavaScript("window.dispatchEvent(new Event('workagent:stopped'));")
        onExit?()
    }
}

private final class WorkAgentApp: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    private let backend = Backend()
    private var window: NSWindow?
    private var quitting = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard let resources = Bundle.main.resourceURL else {
            launchFailed("无法读取应用资源。")
            return
        }
        let configuration = WKWebViewConfiguration()
        configuration.setURLSchemeHandler(
            Assets(root: resources.appendingPathComponent("workagent/static")), forURLScheme: scheme
        )
        configuration.userContentController.addScriptMessageHandler(backend, contentWorld: .page, name: "workagent")

        do {
            try backend.start(resources: resources)
        } catch {
            launchFailed(error.localizedDescription)
            return
        }

        let view = WKWebView(frame: .zero, configuration: configuration)
        view.navigationDelegate = self
        backend.webView = view
        backend.onExit = { [weak self] in
            guard let self else { return }
            if quitting {
                NSApp.reply(toApplicationShouldTerminate: true)
            }
        }
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1200, height: 780),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false
        )
        window.isReleasedWhenClosed = false
        window.title = "WorkAgent"
        window.minSize = NSSize(width: 750, height: 500)
        window.contentView = view
        window.center()
        window.makeKeyAndOrderFront(nil)
        self.window = window
        view.load(URLRequest(url: startURL))
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard backend.running else { return .terminateNow }
        quitting = true
        backend.stop()
        return .terminateLater
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        window?.makeKeyAndOrderFront(nil)
        return false
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        decisionHandler(url?.scheme == scheme && url?.host == "app" ? .allow : .cancel)
    }

    private func launchFailed(_ message: String) {
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "无法启动 WorkAgent"
        alert.informativeText = message
        alert.runModal()
        NSApp.terminate(nil)
    }
}

private func installMenu() {
    let main = NSMenu()
    let app = NSMenuItem()
    app.submenu = NSMenu(title: "WorkAgent")
    app.submenu?.addItem(withTitle: "退出 WorkAgent", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    main.addItem(app)

    let edit = NSMenuItem(title: "编辑", action: nil, keyEquivalent: "")
    edit.submenu = NSMenu(title: "编辑")
    edit.submenu?.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
    edit.submenu?.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
    edit.submenu?.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
    edit.submenu?.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
    main.addItem(edit)

    let window = NSMenuItem(title: "窗口", action: nil, keyEquivalent: "")
    window.submenu = NSMenu(title: "窗口")
    window.submenu?.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
    window.submenu?.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
    main.addItem(window)
    NSApp.mainMenu = main
    NSApp.windowsMenu = window.submenu
}

let app = NSApplication.shared
private let delegate = WorkAgentApp()
app.delegate = delegate
app.setActivationPolicy(.regular)
installMenu()
app.run()
