use std::sync::Mutex;
use tauri::{Manager, RunEvent};
use tauri_plugin_shell::process::CommandChild;
#[cfg(not(debug_assertions))]
use tauri_plugin_shell::ShellExt;

struct ServerChild(Mutex<Option<CommandChild>>);

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .manage(ServerChild(Mutex::new(None)))
        .setup(|_app| {
            // Release 模式自动拉起打包好的 Python Sidecar；
            // Debug 开发期直连手动运行的 `python run_server.py`，便于热重载调试。
            #[cfg(not(debug_assertions))]
            {
                let sidecar = _app
                    .shell()
                    .sidecar("kotodeck-server")
                    .expect("failed to create kotodeck-server sidecar")
                    .args(["--host", "127.0.0.1", "--port", "8765"]);
                let (_rx, child) = sidecar
                    .spawn()
                    .expect("failed to spawn kotodeck-server sidecar");
                *_app.state::<ServerChild>().0.lock().unwrap() = Some(child);
            }
            Ok(())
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
