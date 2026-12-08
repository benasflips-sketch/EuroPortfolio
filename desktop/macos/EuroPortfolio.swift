import AppKit
import Foundation
import WebKit

private final class EuroPortfolioApp: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private var window: NSWindow?
    private var backend: Process?
    private var parentInput: Pipe?
    private var backendOutput: Pipe?
    private var startupBytes = Data()
    private var origin: URL?
    private var terminating = false
    private let portKey = "LocalServerPort"

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        installMenus()
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1160, height: 760),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "EuroPortfolio"
        window.minSize = NSSize(width: 670, height: 470)
        window.isReleasedWhenClosed = false
        let loading = NSTextField(labelWithString: "Starting EuroPortfolio…")
        loading.translatesAutoresizingMaskIntoConstraints = false
        let initialView = NSView()
        initialView.addSubview(loading)
        NSLayoutConstraint.activate([
            loading.centerXAnchor.constraint(equalTo: initialView.centerXAnchor),
            loading.centerYAnchor.constraint(equalTo: initialView.centerYAnchor)
        ])
        window.contentView = initialView
        window.center()
        window.makeKeyAndOrderFront(nil)
        self.window = window
        NSApp.activate(ignoringOtherApps: true)
        do {
            try launchBackend()
        } catch {
            showFailure("The application could not start its local server. Move the app aside in Finder and reinstall it using the developer kit.")
        }
    }

    private func launchBackend() throws {
        guard let resources = Bundle.main.resourceURL else { throw CocoaError(.fileNoSuchFile) }
        let appSupport = try FileManager.default.url(
            for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true
        ).appendingPathComponent("EuroPortfolio", isDirectory: true)
        try FileManager.default.createDirectory(
            at: appSupport, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]
        )

        let appResources = resources.appendingPathComponent("app", isDirectory: true)
        let process = Process()
        process.executableURL = resources.appendingPathComponent("runtime/bin/python")
        process.currentDirectoryURL = appResources
        let previousPort = UserDefaults.standard.integer(forKey: portKey)
        process.arguments = ["-E", "-s", "-B", appResources.appendingPathComponent("server.py").path,
                             "--port", String(max(0, min(65535, previousPort)))]
        var environment = ProcessInfo.processInfo.environment
        environment["EUROPORTFOLIO_DB"] = appSupport.appendingPathComponent("europortfolio.sqlite3").path
        environment.removeValue(forKey: "EUROPORTFOLIO_ALLOWED_HOSTS")
        process.environment = environment

        let parent = Pipe()
        let output = Pipe()
        parentInput = parent
        backendOutput = output
        process.standardInput = parent
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let bytes = handle.availableData
            if bytes.isEmpty {
                handle.readabilityHandler = nil
            } else {
                DispatchQueue.main.async { self?.receiveStartup(bytes) }
            }
        }
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.backend = nil
                self.backendOutput?.fileHandleForReading.readabilityHandler = nil
                self.backendOutput = nil
                if self.terminating {
                    NSApp.reply(toApplicationShouldTerminate: true)
                } else {
                    self.showFailure("The local server stopped. Close the app and open it again.")
                }
            }
        }
        try process.run()
        backend = process
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { [weak self] in
            guard let self = self, self.origin == nil, !self.terminating, self.backend?.isRunning == true else { return }
            self.showFailure("The local server did not start in time. Close the app and open it again.")
        }
    }

    private func receiveStartup(_ bytes: Data) {
        guard origin == nil, !terminating else { return }
        startupBytes.append(bytes)
        guard let newline = startupBytes.firstIndex(of: 10),
              let rawPort = String(data: Data(startupBytes[..<newline]), encoding: .utf8),
              let port = Int(rawPort), (1...65535).contains(port),
              let url = URL(string: "http://localhost:\(port)/") else { return }
        origin = url
        UserDefaults.standard.set(port, forKey: portKey)
        let webView = WKWebView(frame: .zero)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        window?.contentView = webView
        webView.load(URLRequest(url: url))
    }

    private func isLocal(_ url: URL) -> Bool {
        url.scheme == origin?.scheme && url.host == origin?.host && url.port == origin?.port
    }

    private func isChartFrame(_ url: URL) -> Bool {
        guard url.scheme == "https", let host = url.host?.lowercased() else { return false }
        return host == "tradingview.com" || host.hasSuffix(".tradingview.com") || host == "www.tradingview-widget.com"
    }

    private func isBlankFrame(_ url: URL) -> Bool {
        url.absoluteString == "about:blank" || url.absoluteString == "about:srcdoc"
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else {
            decisionHandler(.cancel)
            return
        }
        let isChildFrame = action.targetFrame?.isMainFrame == false
        if isLocal(url) {
            decisionHandler(action.shouldPerformDownload ? .download : .allow)
        } else if url.scheme == "blob", action.sourceFrame.isMainFrame,
                  origin.map({ url.absoluteString.hasPrefix("blob:\($0.absoluteString)") }) == true {
            decisionHandler(action.shouldPerformDownload ? .download : .cancel)
        } else if isChildFrame && (isBlankFrame(url) || isChartFrame(url)) {
            decisionHandler(.allow)
        } else {
            openExternalLink(action, url: url)
            decisionHandler(.cancel)
        }
    }

    private func openExternalLink(_ action: WKNavigationAction, url: URL) {
        if action.sourceFrame.isMainFrame && action.navigationType == .linkActivated && url.scheme == "https" {
            NSWorkspace.shared.open(url)
        }
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url {
            openExternalLink(action, url: url)
        }
        return nil
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        guard let url = response.response.url else {
            decisionHandler(.cancel)
            return
        }
        if isLocal(url) {
            let disposition = (response.response as? HTTPURLResponse)?
                .value(forHTTPHeaderField: "Content-Disposition")?.lowercased()
            if response.isForMainFrame && (!response.canShowMIMEType || disposition?.hasPrefix("attachment") == true) {
                decisionHandler(.download)
            } else {
                decisionHandler(.allow)
            }
        } else if !response.isForMainFrame && (isBlankFrame(url) || isChartFrame(url)) {
            decisionHandler(.allow)
        } else {
            decisionHandler(.cancel)
        }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        guard let window = window else {
            completionHandler(nil)
            return
        }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = URL(fileURLWithPath: suggestedFilename).lastPathComponent
        panel.beginSheetModal(for: window) { answer in
            completionHandler(answer == .OK ? panel.url : nil)
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if (error as NSError).code != NSURLErrorCancelled {
            showFailure("The export could not be saved. Try another location.", canClose: false)
        }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard let window = window, frame.isMainFrame else {
            completionHandler(nil)
            return
        }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { answer in
            completionHandler(answer == .OK ? panel.urls : nil)
        }
    }

    private func showFailure(_ message: String, canClose: Bool = true) {
        guard let window = window, !terminating, window.attachedSheet == nil else { return }
        let alert = NSAlert()
        alert.messageText = "EuroPortfolio"
        alert.informativeText = message
        alert.addButton(withTitle: canClose ? "Close app" : "OK")
        alert.beginSheetModal(for: window) { _ in
            if canClose { NSApp.terminate(nil) }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let process = backend, process.isRunning else { return .terminateNow }
        terminating = true
        try? parentInput?.fileHandleForWriting.close()
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) {
            if process.isRunning { process.terminate() }
        }
        return .terminateLater
    }

    private func installMenus() {
        let menu = NSMenu()
        let applicationItem = NSMenuItem()
        let applicationMenu = NSMenu(title: "EuroPortfolio")
        applicationMenu.addItem(withTitle: "Quit EuroPortfolio", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        applicationItem.submenu = applicationMenu
        menu.addItem(applicationItem)

        let fileItem = NSMenuItem()
        let fileMenu = NSMenu(title: "File")
        fileMenu.addItem(withTitle: "Close Window", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        fileItem.submenu = fileMenu
        menu.addItem(fileItem)

        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo", action: Selector("undo:"), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu
        menu.addItem(editItem)
        NSApp.mainMenu = menu
    }
}

let app = NSApplication.shared
private let delegate = EuroPortfolioApp()
app.delegate = delegate
app.run()
