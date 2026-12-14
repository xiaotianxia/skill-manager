// Lynx 桌面壳：拉起 Python 引擎 → 握手拿到端口和 token → 注入 webview → 菜单栏托盘。
// 引擎起不来时弹窗说明原因、可以重试；运行中意外退出会自动重启；退出时先发 SIGTERM，让引擎做完手头的写盘再走。
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::collections::VecDeque;
use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::time::{Duration, Instant};

use tauri::image::Image;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::webview::PageLoadEvent;
use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};

/// 引擎子进程和当前握手信息：启动线程、监控线程、页面加载回调、退出流程共用
#[derive(Default)]
struct Engine {
    child: Mutex<Option<Child>>,
    hs: Mutex<Option<Handshake>>,
    /// 正在退出：监控线程不再把引擎退出当成崩溃去重启
    stopping: AtomicBool,
}

#[derive(Clone)]
struct Handshake {
    port: u16,
    token: String,
}

/// 引擎启动命令。发布时用 LYNX_ENGINE 指向冻结好的单文件引擎（用户机器不需要装 Python）；
/// 开发时回落到项目 .venv 或系统 python3。端口传 0 = 让系统分配，避免和别的程序抢 8765。
/// 仅 debug（tauri dev）构建：窗口来自 Vite devUrl，来源是 127.0.0.1:5173，需要加进引擎的 Origin 白名单。
/// release 构建不追加，正式包的白名单保持不变。
fn engine_command() -> Command {
    let mut c = engine_command_base();
    // 壳退出或崩溃时引擎自己跟着退出（单文件引擎是两层进程，壳只能杀到外层）
    c.env("LYNX_EXIT_WITH_PARENT", "1");
    c.env("LYNX_PARENT_PID", std::process::id().to_string());
    if cfg!(debug_assertions) {
        c.env("SKILLMANAGER_ALLOWED_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173");
    }
    c
}

fn engine_command_base() -> Command {
    if let Ok(bin) = std::env::var("LYNX_ENGINE") {
        let mut c = Command::new(bin);
        c.arg("0");
        return c;
    }
    // 发布包：npm run release 把冻结好的引擎作为 externalBin 打进去，tauri 放在可执行文件旁边（macOS 是 Contents/MacOS/lynx-engine）
    let name = if cfg!(windows) { "lynx-engine.exe" } else { "lynx-engine" };
    if let Some(bin) = std::env::current_exe().ok().and_then(|p| p.parent().map(|d| d.join(name))) {
        if bin.is_file() {
            let mut c = Command::new(bin);
            c.arg("0");
            return c;
        }
    }
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..");
    let venv = root.join(".venv/bin/python");
    let py = if venv.exists() { venv } else { PathBuf::from("python3") };
    let mut c = Command::new(py);
    c.args(["-m", "skillmanager.api", "0"]).current_dir(root);
    c
}

/// 冻结版引擎第一次启动要解包，可能要十几秒：握手和健康检查共用这个总时限
const ENGINE_DEADLINE: Duration = Duration::from_secs(60);
/// 启动失败的提示里附上引擎最后几行 stderr，方便定位
const STDERR_TAIL: usize = 12;
/// 退出时发 SIGTERM 后最多等这么久再强杀。引擎那边最多等 6 秒写盘（skillmanager/api.py 的 _EXIT_GRACE），这里要比它长
const STOP_GRACE: Duration = Duration::from_secs(8);
/// 这段时间里意外退出超过 MAX_RESTARTS 次就不再自动重启，弹窗交给用户决定
const RESTART_WINDOW: Duration = Duration::from_secs(120);
const MAX_RESTARTS: usize = 3;

type Tail = Arc<Mutex<VecDeque<String>>>;

fn start_engine() -> Result<(Child, Handshake), String> {
    let mut child = engine_command()
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("无法启动引擎：{e}"))?;
    let stdout = child.stdout.take().ok_or("引擎没有 stdout")?;
    let stderr = child.stderr.take().ok_or("引擎没有 stderr")?;

    // stderr 照旧转到壳自己的 stderr，同时留住最后几行
    let tail: Tail = Arc::default();
    let sink = tail.clone();
    std::thread::spawn(move || {
        for line in BufReader::new(stderr).lines().map_while(Result::ok) {
            eprintln!("{line}");
            let mut t = sink.lock().unwrap();
            if t.len() == STDERR_TAIL {
                t.pop_front();
            }
            t.push_back(line.chars().take(300).collect());
        }
    });

    let (tx, rx) = mpsc::channel::<Handshake>();
    std::thread::spawn(move || {
        let (mut port, mut token, mut sent) = (None, None, false);
        // 握手完成后继续读，避免管道写满把引擎堵死
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            if let Some(rest) = line.split("http://127.0.0.1:").nth(1) {
                port = rest.trim().parse::<u16>().ok();
            }
            if let Some(t) = line.strip_prefix("SKILLMANAGER_TOKEN=") {
                token = Some(t.trim().to_string());
            }
            if !sent {
                if let (Some(p), Some(t)) = (port, token.clone()) {
                    let _ = tx.send(Handshake { port: p, token: t });
                    sent = true;
                }
            }
        }
    });

    match wait_ready(&mut child, &rx) {
        Ok(hs) => Ok((child, hs)),
        Err(e) => {
            let _ = child.kill();
            let _ = child.wait();
            // 给 stderr 线程一点时间读完引擎退出前的输出
            std::thread::sleep(Duration::from_millis(300));
            Err(with_tail(e, &tail))
        }
    }
}

/// 先等握手，再等 /api/health 真能响应。引擎中途退出就立刻报错，不再傻等到超时
fn wait_ready(child: &mut Child, rx: &mpsc::Receiver<Handshake>) -> Result<Handshake, String> {
    let deadline = Instant::now() + ENGINE_DEADLINE;
    let hs = loop {
        if let Ok(Some(status)) = child.try_wait() {
            return Err(format!("引擎启动后退出了（{status}）"));
        }
        match rx.recv_timeout(Duration::from_millis(200)) {
            Ok(h) => break h,
            Err(mpsc::RecvTimeoutError::Timeout) if Instant::now() < deadline => continue,
            Err(mpsc::RecvTimeoutError::Timeout) => return Err("引擎 60 秒内没有完成握手".into()),
            // stdout 关了还没握手：多半是引擎正在退出，等一下拿退出码
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                std::thread::sleep(Duration::from_millis(300));
                return Err(match child.try_wait() {
                    Ok(Some(status)) => format!("引擎启动后退出了（{status}）"),
                    _ => "引擎关闭了输出，没有完成握手".into(),
                });
            }
        }
    };
    // 握手只说明端口开了：再轮询 /api/health，确认真能响应请求才放行界面
    while Instant::now() < deadline {
        if health_ok(hs.port) {
            return Ok(hs);
        }
        if let Ok(Some(status)) = child.try_wait() {
            return Err(format!("引擎握手后退出了（{status}）"));
        }
        std::thread::sleep(Duration::from_millis(150));
    }
    Err("引擎握手后 /api/health 一直没有响应".into())
}

fn with_tail(msg: String, tail: &Tail) -> String {
    let t = tail.lock().unwrap();
    if t.is_empty() {
        return msg;
    }
    let lines: Vec<&str> = t.iter().map(String::as_str).collect();
    format!("{msg}\n\n引擎最后的输出：\n{}", lines.join("\n"))
}

/// 结束引擎。macOS / Linux 先发 SIGTERM：引擎停止接新请求、等手头的写盘做完再退出（单文件引擎的引导进程会把信号转给里层）；
/// 超过 STOP_GRACE 还没退才强杀。Windows 没有 SIGTERM，直接结束
fn stop_engine(mut child: Child) {
    #[cfg(unix)]
    {
        unsafe { libc::kill(child.id() as libc::pid_t, libc::SIGTERM) };
        let deadline = Instant::now() + STOP_GRACE;
        while Instant::now() < deadline {
            if !matches!(child.try_wait(), Ok(None)) {
                return;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        eprintln!("引擎 {} 秒内没有退出，强制结束", STOP_GRACE.as_secs());
    }
    let _ = child.kill();
    let _ = child.wait();
}

/// 不引入 HTTP 依赖：用 TcpStream 发一个最简单的 GET，看状态行是不是 200
fn health_ok(port: u16) -> bool {
    use std::io::{Read, Write};
    use std::net::{SocketAddr, TcpStream};
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut s) = TcpStream::connect_timeout(&addr, Duration::from_millis(500)) else {
        return false;
    };
    let _ = s.set_read_timeout(Some(Duration::from_millis(1500)));
    let req = format!("GET /api/health HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n");
    if s.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 64];
    match s.read(&mut buf) {
        Ok(n) => std::str::from_utf8(&buf[..n]).map(|t| t.contains(" 200 ")).unwrap_or(false),
        Err(_) => false,
    }
}

/// 前端从 window.__LYNX__ 读引擎地址和 token，每次请求都现读，所以引擎重启后改这里就能接上。
/// overlay=true 表示 macOS 去掉了原生标题栏，前端据此把顶栏顶到窗口上沿、给红绿灯留位置
fn runtime_js(hs: &Handshake) -> String {
    format!(
        "window.__LYNX__={{api:\"http://127.0.0.1:{}\",token:\"{}\",overlay:{}}};",
        hs.port,
        hs.token,
        cfg!(target_os = "macos")
    )
}

/// 系统错误对话框，按钮是「重试」和「退出 Lynx」，选重试返回 true。会一直阻塞到用户点按钮，不能在主线程上调
fn ask_retry(app: &AppHandle, title: &str, text: String) -> bool {
    app.dialog()
        .message(text)
        .title(title)
        .kind(MessageDialogKind::Error)
        .buttons(MessageDialogButtons::OkCancelCustom("重试".into(), "退出 Lynx".into()))
        .blocking_show()
}

/// 拉起引擎直到成功，失败就弹窗问重试还是退出。成功后登记进 Engine。
/// 返回 None：用户选了退出，或者应用正在退出
fn launch(app: &AppHandle, title: &str) -> Option<Handshake> {
    loop {
        match start_engine() {
            Ok((child, hs)) => {
                let engine = app.state::<Engine>();
                // 先拿锁再看 stopping：退出流程是先置 stopping 再拿锁取走子进程，这样不会漏掉刚起来的引擎
                let mut slot = engine.child.lock().unwrap();
                if engine.stopping.load(Ordering::SeqCst) {
                    drop(slot);
                    stop_engine(child);
                    return None;
                }
                *slot = Some(child);
                *engine.hs.lock().unwrap() = Some(hs.clone());
                return Some(hs);
            }
            Err(e) => {
                eprintln!("{title}：{e}");
                if app.state::<Engine>().stopping.load(Ordering::SeqCst) {
                    return None;
                }
                let text = format!("{e}\n\n点「重试」再启动一次。如果一直失败，请把上面的信息发给开发者。");
                if !ask_retry(app, title, text) {
                    app.exit(1);
                    return None;
                }
            }
        }
    }
}

/// 每秒看一眼引擎还在不在。意外退出就自动重新拉起，把新的端口和 token 交给页面，
/// 页面收到 lynx:engine-restarted 后重新扫描。短时间里反复崩溃就不再闷头重启，弹窗交给用户
fn watch_engine(app: AppHandle) {
    let mut crashes: VecDeque<Instant> = VecDeque::new();
    loop {
        std::thread::sleep(Duration::from_secs(1));
        let engine = app.state::<Engine>();
        let status = {
            let mut slot = engine.child.lock().unwrap();
            if engine.stopping.load(Ordering::SeqCst) {
                return;
            }
            let polled = slot.as_mut().map(|c| c.try_wait());
            match polled {
                Some(Ok(Some(status))) => {
                    *slot = None;
                    status
                }
                _ => continue,
            }
        };
        eprintln!("引擎意外退出（{status}），正在重新启动");
        let now = Instant::now();
        while crashes.front().is_some_and(|t| now.duration_since(*t) > RESTART_WINDOW) {
            crashes.pop_front();
        }
        crashes.push_back(now);
        if crashes.len() > MAX_RESTARTS {
            let text = format!(
                "引擎在 2 分钟内意外退出了 {} 次（最近一次：{status}），已经停止自动重启。\n\n点「重试」再启动一次，或者退出 Lynx。",
                crashes.len()
            );
            if !ask_retry(&app, "Lynx 引擎反复崩溃", text) {
                app.exit(1);
                return;
            }
            crashes.clear();
        }
        let Some(hs) = launch(&app, "Lynx 引擎重新启动失败") else { return };
        if let Some(w) = app.get_webview_window("main") {
            let _ = w.eval(&format!("{}window.dispatchEvent(new Event('lynx:engine-restarted'));", runtime_js(&hs)));
        }
    }
}

fn build_main_window(app: &AppHandle, hs: &Handshake) -> tauri::Result<()> {
    let win = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
        .title("Lynx")
        .inner_size(1200.0, 780.0)
        .min_inner_size(960.0, 640.0)
        .initialization_script(&runtime_js(hs));
    // macOS：标题栏透明叠在页面上、不显示标题，红绿灯挪到 52px 顶栏的中线（和 src/styles/app.css 末尾的 overlay 段对应）
    #[cfg(target_os = "macos")]
    let win = win
        .title_bar_style(tauri::TitleBarStyle::Overlay)
        .hidden_title(true)
        .traffic_light_position(tauri::LogicalPosition::new(18.0, 26.0));
    // 发布版关掉 WebView2（Edge）自带的快捷键、缩放热键和开发者工具；调试版保留
    #[cfg(not(debug_assertions))]
    let win = win.browser_accelerator_keys(false).zoom_hotkeys_enabled(false).devtools(false);
    win.build()?;
    Ok(())
}

fn build_tray(app: &tauri::App) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "打开 Lynx", true, None::<&str>)?;
    let rescan = MenuItem::with_id(app, "rescan", "重新扫描", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open, &rescan, &quit])?;
    let icon = Image::from_bytes(include_bytes!("../icons/tray/tray-default@2x.png"))?;

    TrayIconBuilder::new()
        .icon_templated(icon)
        .tooltip("Lynx")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                show_main(tray.app_handle());
            }
        })
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open" => show_main(app),
            "rescan" => {
                show_main(app);
                if let Some(w) = app.get_webview_window("main") {
                    // 发事件给前端由 App 统一触发扫描：不依赖「概览」页的按钮是否渲染
                    let _ = w.eval("window.dispatchEvent(new Event('lynx:rescan'))");
                }
            }
            "quit" => app.exit(0),
            _ => {}
        })
        .build(app)?;
    Ok(())
}

fn show_main(app: &tauri::AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.show();
        let _ = w.set_focus();
    }
}

/// macOS 全屏时红绿灯会隐藏，前端要收回顶栏左侧给红绿灯留的位置。全屏与否由这里查 is_fullscreen 判断，
/// 变了才通知前端：前端自己拿窗口和屏幕尺寸比会误判（自动隐藏菜单栏时最大化的窗口和屏幕一样大）。
#[cfg(target_os = "macos")]
fn sync_fullscreen(window: &tauri::Window) {
    use std::sync::atomic::AtomicBool;
    static LAST: AtomicBool = AtomicBool::new(false);
    let Ok(fs) = window.is_fullscreen() else { return };
    if LAST.swap(fs, Ordering::Relaxed) == fs {
        return;
    }
    if let Some(w) = window.app_handle().get_webview_window(window.label()) {
        let _ = w.eval(&format!("window.dispatchEvent(new CustomEvent('lynx:fullscreen',{{detail:{fs}}}))"));
    }
}

fn main() {
    let app = tauri::Builder::default()
        // 系统原生对话框：收拢向导里「自定义目录」的选择文件夹，以及引擎起不来时的错误提示
        .plugin(tauri_plugin_dialog::init())
        .manage(Engine::default())
        .setup(|app| {
            build_tray(app)?;
            // 引擎冷启动可能要十几秒，放到后台线程。失败时用系统对话框提示并可重试（对话框要阻塞等用户点按钮，不能在主线程上等）
            let handle = app.handle().clone();
            std::thread::spawn(move || {
                let Some(hs) = launch(&handle, "Lynx 引擎没有启动起来") else { return };
                if let Err(e) = build_main_window(&handle, &hs) {
                    eprintln!("无法创建主窗口：{e}");
                    let _ = handle
                        .dialog()
                        .message(format!("无法创建主窗口：{e}"))
                        .title("Lynx 无法启动")
                        .kind(MessageDialogKind::Error)
                        .blocking_show();
                    handle.exit(1);
                    return;
                }
                watch_engine(handle);
            });
            Ok(())
        })
        // 引擎重启后端口和 token 都变了，而 initialization_script 还是建窗口时那份：页面重新加载完再写一次当前值
        .on_page_load(|webview, payload| {
            if matches!(payload.event(), PageLoadEvent::Finished) {
                let hs = webview.state::<Engine>().hs.lock().unwrap().clone();
                if let Some(hs) = hs {
                    let _ = webview.eval(&runtime_js(&hs));
                }
            }
        })
        .on_window_event(|window, event| match event {
            // 菜单栏应用：点左上角红点关闭 = 收起窗口（复用不销毁），进程继续跑，
            // 托盘图标还在。真正退出只能走状态栏菜单里的「退出」。
            // 不拦的话窗口会被直接销毁，托盘「打开 Lynx」再点就失效了。
            WindowEvent::CloseRequested { api, .. } => {
                api.prevent_close();
                let _ = window.hide();
            }
            // 进出全屏都会触发 Resized
            #[cfg(target_os = "macos")]
            WindowEvent::Resized(_) => sync_fullscreen(window),
            _ => {}
        })
        .build(tauri::generate_context!())
        .expect("Lynx 启动失败");

    app.run(|handle, event| {
        // 退出时带走引擎子进程，不留孤儿：先 SIGTERM 让它做完手头的写盘，超时再强杀
        if let RunEvent::Exit = event {
            let engine = handle.state::<Engine>();
            engine.stopping.store(true, Ordering::SeqCst);
            let child = engine.child.lock().unwrap().take();
            if let Some(child) = child {
                stop_engine(child);
            }
        }
    });
}
