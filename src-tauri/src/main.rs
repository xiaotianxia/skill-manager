// Lynx 桌面壳：拉起 Python 引擎 → 握手拿到端口和 token → 注入 webview → 菜单栏托盘。
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::{mpsc, Mutex};
use std::time::Duration;

use tauri::image::Image;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{Manager, RunEvent, WebviewUrl, WebviewWindowBuilder, WindowEvent};

struct Engine(Mutex<Option<Child>>);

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
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..");
    let venv = root.join(".venv/bin/python");
    let py = if venv.exists() { venv } else { PathBuf::from("python3") };
    let mut c = Command::new(py);
    c.args(["-m", "skillmanager.api", "0"]).current_dir(root);
    c
}

fn start_engine() -> Result<(Child, Handshake), String> {
    let mut child = engine_command()
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()
        .map_err(|e| format!("无法启动引擎: {e}"))?;
    let stdout = child.stdout.take().ok_or("引擎没有 stdout")?;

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

    match rx.recv_timeout(Duration::from_secs(15)) {
        Ok(h) => Ok((child, h)),
        Err(_) => {
            let _ = child.kill();
            Err("引擎 15 秒内没有就绪".into())
        }
    }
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
    use std::sync::atomic::{AtomicBool, Ordering};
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
        .setup(|app| {
            let (child, hs) = start_engine()?;
            app.manage(Engine(Mutex::new(Some(child))));

            // 前端从 window.__LYNX__ 读取引擎地址和 token
            // overlay=true 表示 macOS 去掉了原生标题栏，前端据此把顶栏顶到窗口上沿、给红绿灯留位置
            let init = format!(
                "window.__LYNX__={{api:\"http://127.0.0.1:{}\",token:\"{}\",overlay:{}}};",
                hs.port,
                hs.token,
                cfg!(target_os = "macos")
            );
            let win = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("Lynx")
                .inner_size(1200.0, 780.0)
                .min_inner_size(960.0, 640.0)
                .initialization_script(&init);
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
        // 退出时带走引擎子进程，避免留下孤儿
        if let RunEvent::Exit = event {
            if let Some(state) = handle.try_state::<Engine>() {
                if let Some(mut child) = state.0.lock().unwrap().take() {
                    let _ = child.kill();
                }
            }
        }
    });
}
