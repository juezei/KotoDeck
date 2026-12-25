use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, RunEvent, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};
use tauri_plugin_shell::process::CommandChild;
#[cfg(not(debug_assertions))]
use tauri_plugin_shell::ShellExt;

mod native_bridge;
mod screen_capture;
mod screen_picker;
mod win_ocr;

struct ServerChild(Mutex<Option<CommandChild>>);
struct NativeBridgeState(Option<native_bridge::NativeBridgeInfo>);
struct WindowPrefs {
    minimize_to_tray: AtomicBool,
    overlay_ready: AtomicBool,
    pending_overlay_ocr: AtomicBool,
    overlay_lock: Mutex<()>,
}

fn show_main_window(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
}

fn clamp_overlay_to_monitor(win: &WebviewWindow) {
    let monitor = win
        .current_monitor()
        .ok()
        .flatten()
        .or_else(|| win.primary_monitor().ok().flatten());
    let Some(monitor) = monitor else {
        return;
    };
    let area = monitor.work_area();
    let Ok(win_pos) = win.outer_position() else {
        return;
    };
    let Ok(win_size) = win.outer_size() else {
        return;
    };
    let min_x = area.position.x;
    let min_y = area.position.y;
    let max_x = area.position.x + (area.size.width as i32 - win_size.width as i32).max(0);
    let max_y = area.position.y + (area.size.height as i32 - win_size.height as i32).max(0);
    let clamped_x = win_pos.x.clamp(min_x, max_x);
    let clamped_y = win_pos.y.clamp(min_y, max_y);
    if clamped_x != win_pos.x || clamped_y != win_pos.y {
        let _ = win.set_position(tauri::PhysicalPosition::new(clamped_x, clamped_y));
    }
}

fn ensure_overlay_window(app: &AppHandle) -> Result<WebviewWindow, String> {
    if let Some(win) = app.get_webview_window("overlay") {
        return Ok(win);
    }
    WebviewWindowBuilder::new(app, "overlay", WebviewUrl::App("index.html?mode=overlay".into()))
        .title("KotoDeck 局内悬浮窗")
        .inner_size(440.0, 560.0)
        .min_inner_size(340.0, 360.0)
        .center()
        .decorations(false)
        .transparent(true)
        .always_on_top(true)
        .visible(false)
        .skip_taskbar(true)
        .shadow(false)
        .build()
        .map_err(|e| format!("创建局内悬浮窗失败：{}", e))
}

fn open_overlay_window_unlocked(
    app: &AppHandle,
    prefs: &WindowPrefs,
    trigger_ocr: bool,
) -> Result<(), String> {
    let existed = app.get_webview_window("overlay").is_some();
    let win = ensure_overlay_window(app)?;
    let _ = win.unminimize();
    clamp_overlay_to_monitor(&win);
    win.show().map_err(|e| format!("显示局内悬浮窗失败：{}", e))?;
    clamp_overlay_to_monitor(&win);
    let _ = win.set_always_on_top(true);
    let _ = win.set_focus();
    if trigger_ocr {
        if existed && prefs.overlay_ready.load(Ordering::Acquire) {
            let _ = app.emit("kotodeck://trigger-ocr", ());
        } else {
            prefs.pending_overlay_ocr.store(true, Ordering::Release);
        }
    }
    Ok(())
}

fn open_overlay_window_blocking(app: &AppHandle, trigger_ocr: bool) -> Result<(), String> {
    let prefs = app.state::<WindowPrefs>();
    let _guard = prefs.overlay_lock.lock().unwrap_or_else(|e| e.into_inner());
    open_overlay_window_unlocked(app, &prefs, trigger_ocr)
}

fn toggle_overlay_blocking(app: &AppHandle) -> Result<bool, String> {
    let prefs = app.state::<WindowPrefs>();
    let _guard = prefs.overlay_lock.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(win) = app.get_webview_window("overlay") {
        if win.is_visible().unwrap_or(false) {
            win.hide().map_err(|e| format!("隐藏局内悬浮窗失败：{}", e))?;
            return Ok(false);
        }
    }
    open_overlay_window_unlocked(app, &prefs, false)?;
    Ok(true)
}

fn bind_ocr_shortcut(app: &AppHandle, shortcut: &str) -> Result<(), String> {
    let trimmed = shortcut.trim();
    let _ = app.global_shortcut().unregister_all();
    if trimmed.is_empty() {
        return Ok(());
    }
    app.global_shortcut()
        .on_shortcut(trimmed, |app_handle, _shortcut, event| {
            if event.state() == ShortcutState::Pressed {
                let handle = app_handle.clone();
                tauri::async_runtime::spawn_blocking(move || {
                    if let Err(err) = open_overlay_window_blocking(&handle, true) {
                        eprintln!("[KotoDeck] hotkey open_overlay failed: {}", err);
                    }
                });
            }
        })
        .map_err(|e| format!("注册全局快捷键「{}」失败：{}", trimmed, e))
}

#[tauri::command]
async fn toggle_overlay(app: AppHandle) -> Result<bool, String> {
    tauri::async_runtime::spawn_blocking(move || toggle_overlay_blocking(&app))
        .await
        .map_err(|e| format!("调度局内悬浮窗线程失败：{}", e))?
}

#[tauri::command]
async fn show_overlay(app: AppHandle, trigger_ocr: bool) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || open_overlay_window_blocking(&app, trigger_ocr))
        .await
        .map_err(|e| format!("调度局内悬浮窗线程失败：{}", e))?
}

#[tauri::command]
fn hide_overlay(app: AppHandle) {
    if let Some(win) = app.get_webview_window("overlay") {
        let _ = win.hide();
    }
}

#[tauri::command]
fn register_ocr_hotkey(app: AppHandle, shortcut: String) -> Result<(), String> {
    bind_ocr_shortcut(&app, &shortcut)
}

#[tauri::command]
fn show_main_window_ready(app: AppHandle) {
    show_main_window(&app);
}

#[tauri::command]
fn notify_overlay_ready(app: AppHandle) -> bool {
    let prefs = app.state::<WindowPrefs>();
    prefs.overlay_ready.store(true, Ordering::Release);
    prefs.pending_overlay_ocr.swap(false, Ordering::AcqRel)
}

#[tauri::command]
fn window_minimize(window: WebviewWindow) -> Result<(), String> {
    window.minimize().map_err(|e| e.to_string())
}

#[tauri::command]
fn window_toggle_maximize(window: WebviewWindow) -> Result<(), String> {
    if window.is_maximized().unwrap_or(false) {
        window.unmaximize().map_err(|e| e.to_string())
    } else {
        window.maximize().map_err(|e| e.to_string())
    }
}

#[tauri::command]
fn get_native_bridge_info(app: AppHandle) -> Option<native_bridge::NativeBridgeInfo> {
    app.state::<NativeBridgeState>().0.clone()
}

#[tauri::command]
fn set_minimize_to_tray(app: AppHandle, enabled: bool) {
    app.state::<WindowPrefs>()
        .minimize_to_tray
        .store(enabled, Ordering::Relaxed);
}

#[tauri::command]
fn quit_app(app: AppHandle) {
    for win in app.webview_windows().values() {
        let _ = win.hide();
    }
    app.exit(0);
}

#[tauri::command]
fn set_overlay_active_project(app: AppHandle, project_id: String) {
    let _ = app.emit("kotodeck://active-project-changed", project_id);
}

#[tauri::command]
fn window_close(app: AppHandle, window: WebviewWindow) -> Result<(), String> {
    if window.label() == "main" && !app.state::<WindowPrefs>().minimize_to_tray.load(Ordering::Relaxed) {
        for win in app.webview_windows().values() {
            let _ = win.hide();
        }
        app.exit(0);
        return Ok(());
    }
    window.hide().map_err(|e| e.to_string())
}
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let mut builder = tauri::Builder::default();
    if std::env::var_os("KOTODECK_RELEASE_PROBE").is_none() {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_main_window(app);
        }));
    }
    let bridge_info = match native_bridge::start_native_bridge() {
        Ok(info) => Some(info),
        Err(err) => {
            eprintln!("[KotoDeck] native bridge disabled: {}", err);
            None
        }
    };
    let app = builder
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .manage(ServerChild(Mutex::new(None)))
        .manage(NativeBridgeState(bridge_info.clone()))
        .manage(WindowPrefs {
            minimize_to_tray: AtomicBool::new(true),
            overlay_ready: AtomicBool::new(false),
            pending_overlay_ocr: AtomicBool::new(false),
            overlay_lock: Mutex::new(()),
        })
        .invoke_handler(tauri::generate_handler![
            toggle_overlay,
            show_overlay,
            hide_overlay,
            register_ocr_hotkey,
            show_main_window_ready,
            notify_overlay_ready,
            get_native_bridge_info,
            set_minimize_to_tray,
            quit_app,
            set_overlay_active_project,
            window_minimize,
            window_toggle_maximize,
            window_close,
        ])
        .setup(move |app| {
            // 1. Release 模式自动拉起打包好的 Python Sidecar，并注入原生回环桥接端口与随机令牌；
            //    Debug 开发期直连手动运行的 `python run_server.py`，由前端经鉴权接口同步桥接参数。
            #[cfg(not(debug_assertions))]
            {
                let mut sidecar = app
                    .shell()
                    .sidecar("kotodeck-server")
                    .expect("failed to create kotodeck-server sidecar")
                    .args(["--host", "127.0.0.1", "--port", "8765"]);
                if let Some(ref info) = bridge_info {
                    sidecar = sidecar
                        .env("KOTODECK_NATIVE_PORT", info.port.to_string())
                        .env("KOTODECK_NATIVE_TOKEN", info.token.clone());
                }
                let (_rx, child) = sidecar
                    .spawn()
                    .expect("failed to spawn kotodeck-server sidecar");
                *app.state::<ServerChild>().0.lock().unwrap() = Some(child);
            }

            // 2. 启动时默认绑定 Alt+Q 全局截屏 OCR 热键（失败静默降级，不阻断启动）
            let _ = bind_ocr_shortcut(app.handle(), "Alt+Q");

            // 3. 系统托盘（左键唤起，右键菜单控制显示/隐藏/局内悬浮窗/退出）
            let show_i = MenuItem::with_id(app, "show", "显示主窗口", true, None::<&str>)?;
            let overlay_i =
                MenuItem::with_id(app, "overlay", "局内悬浮窗 / 截屏 OCR", true, None::<&str>)?;
            let hide_i = MenuItem::with_id(app, "hide", "隐藏到托盘", true, None::<&str>)?;
            let quit_i = MenuItem::with_id(app, "quit", "退出 KotoDeck", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show_i, &overlay_i, &hide_i, &quit_i])?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("KotoDeck")
                .show_menu_on_left_click(false)
                .on_menu_event(|app_handle, event| match event.id.as_ref() {
                    "show" => show_main_window(app_handle),
                    "overlay" => {
                        let handle = app_handle.clone();
                        tauri::async_runtime::spawn_blocking(move || {
                            if let Err(err) = open_overlay_window_blocking(&handle, false) {
                                eprintln!("[KotoDeck] tray open_overlay failed: {}", err);
                            }
                        });
                    }
                    "hide" => {
                        if let Some(win) = app_handle.get_webview_window("main") {
                            let _ = win.hide();
                        }
                    }
                    "quit" => {
                        for win in app_handle.webview_windows().values() {
                            let _ = win.hide();
                        }
                        app_handle.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_main_window(tray.app_handle());
                    }
                });

            if let Some(icon) = app.default_window_icon() {
                tray_builder = tray_builder.icon(icon.clone());
            }
            let _tray = tray_builder.build(app)?;

            // The disposable release runner requests the same graceful exit as the tray.
            if let Some(path) = std::env::var_os("KOTODECK_RELEASE_PROBE") {
                let signal = std::path::PathBuf::from(path);
                let handle = app.handle().clone();
                std::thread::spawn(move || {
                    for _ in 0..600 {
                        if signal.is_file() {
                            handle.exit(0);
                            return;
                        }
                        std::thread::sleep(std::time::Duration::from_millis(100));
                    }
                });
            }

            // 兜底：若前端首帧异常未能主动唤醒窗口，2.5 秒后仍确保主窗口可见
            let fallback_handle = app.handle().clone();
            std::thread::spawn(move || {
                std::thread::sleep(std::time::Duration::from_millis(2500));
                if let Some(win) = fallback_handle.get_webview_window("main") {
                    if !win.is_visible().unwrap_or(true) {
                        let _ = win.show();
                    }
                }
            });

            Ok(())
        })
        .on_window_event(|window, event| {
            match event {
                // 主窗口按 minimize_to_tray 设置决定隐藏到托盘或彻底退出；伴随悬浮窗关闭始终仅隐藏
                WindowEvent::CloseRequested { api, .. } => {
                    let app = window.app_handle();
                    if window.label() == "main" && !app.state::<WindowPrefs>().minimize_to_tray.load(Ordering::Relaxed) {
                        api.prevent_close();
                        for win in app.webview_windows().values() {
                            let _ = win.hide();
                        }
                        app.exit(0);
                    } else {
                        let _ = window.hide();
                        api.prevent_close();
                    }
                }
                WindowEvent::Destroyed => {
                    if window.label() == "overlay" {
                        window.app_handle().state::<WindowPrefs>().overlay_ready.store(false, Ordering::Release);
                    }
                }
                _ => {}
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building KotoDeck Tauri application");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            // 退出桌面端时立即终止 Python Sidecar，避免同步阻塞 taskkill 造成卡顿
            if let Some(child) = app_handle.state::<ServerChild>().0.lock().unwrap().take() {
                let pid = child.pid();
                let _ = child.kill();
                #[cfg(target_os = "windows")]
                {
                    use std::os::windows::process::CommandExt;
                    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
                    let _ = std::process::Command::new("taskkill")
                        .args(["/F", "/T", "/PID", &pid.to_string()])
                        .creation_flags(CREATE_NO_WINDOW)
                        .spawn();
                }
            }
        }
    });
}
