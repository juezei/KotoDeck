use std::sync::Mutex;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, RunEvent, WindowEvent};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};
use tauri_plugin_shell::process::CommandChild;
#[cfg(not(debug_assertions))]
use tauri_plugin_shell::ShellExt;

struct ServerChild(Mutex<Option<CommandChild>>);

fn show_main_window(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
}

fn toggle_main_window(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        if win.is_visible().unwrap_or(false) {
            let _ = win.hide();
        } else {
            let _ = win.show();
            let _ = win.unminimize();
            let _ = win.set_focus();
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .manage(ServerChild(Mutex::new(None)))
        .setup(|app| {
            // 1. Release 模式自动拉起打包好的 Python Sidecar；
            //    Debug 开发期直连手动运行的 `python run_server.py`，便于热重载调试。
            #[cfg(not(debug_assertions))]
            {
                let sidecar = app
                    .shell()
                    .sidecar("kotodeck-server")
                    .expect("failed to create kotodeck-server sidecar")
                    .args(["--host", "127.0.0.1", "--port", "8765"]);
                let (_rx, child) = sidecar
                    .spawn()
                    .expect("failed to spawn kotodeck-server sidecar");
                *app.state::<ServerChild>().0.lock().unwrap() = Some(child);
            }

            // 2. 系统托盘（左键唤起，右键菜单控制显示/隐藏/退出）
            let show_i = MenuItem::with_id(app, "show", "显示主窗口", true, None::<&str>)?;
            let hide_i = MenuItem::with_id(app, "hide", "隐藏到托盘", true, None::<&str>)?;
            let quit_i = MenuItem::with_id(app, "quit", "退出 KotoDeck", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show_i, &hide_i, &quit_i])?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("KotoDeck")
                .show_menu_on_left_click(false)
                .on_menu_event(|app_handle, event| match event.id.as_ref() {
                    "show" => show_main_window(app_handle),
                    "hide" => {
                        if let Some(win) = app_handle.get_webview_window("main") {
                            let _ = win.hide();
                        }
                    }
                    "quit" => {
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

            // 3. 全局老板键：Alt+B 一键隐藏/恢复主窗口（注册失败不阻塞启动）
            let boss_key = Shortcut::new(Some(Modifiers::ALT), Code::KeyB);
            let _ = app
                .global_shortcut()
                .on_shortcut(boss_key, |app_handle, _shortcut, event| {
                    if event.state() == ShortcutState::Pressed {
                        toggle_main_window(app_handle);
                    }
                });

            Ok(())
        })
        .on_window_event(|window, event| {
            // 点击关闭按钮默认隐藏至托盘，保持后台翻译与计时不断线
            if let WindowEvent::CloseRequested { api, .. } = event {
                let _ = window.hide();
                api.prevent_close();
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building KotoDeck Tauri application");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            // 退出桌面端时强制终止 Python Sidecar，防止残留僵尸进程占用 8765 端口
            if let Some(child) = app_handle.state::<ServerChild>().0.lock().unwrap().take() {
                let _ = child.kill();
            }
        }
    });
}
