use super::*;
use crate::sidecar_lifecycle::start_sleeping_command;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::Path;
use std::process::Command;

fn temporary_listener() -> (TcpListener, u16) {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    assert_ne!(port, PORT);
    (listener, port)
}

#[test]
fn second_instance_forwards_before_setup() {
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::Arc;

    // 只启用单实例插件，独立标识隔离已安装的应用，不启动托盘、热键和后端。
    const PARENT: &str = "KOTODECK_TEST_INSTANCE_PARENT";
    let parent = std::env::var(PARENT).ok();
    let id = parent
        .clone()
        .unwrap_or_else(|| std::process::id().to_string());
    let mut context = tauri::generate_context!();
    context.config_mut().identifier = format!("com.juezei.kotodeck.test.{id}");
    assert!(context
        .config()
        .app
        .windows
        .iter()
        .all(|window| !window.create));
    let forwarded = Arc::new(AtomicBool::new(false));
    let received = forwarded.clone();
    let app = tauri::Builder::default()
        .any_thread()
        .plugin(tauri_plugin_single_instance::init(move |_, _, _| {
            received.store(true, Ordering::Release);
        }))
        .setup(move |app| {
            assert!(parent.is_none(), "第二实例不应进入端口检查");
            assert!(app.webview_windows().is_empty());
            let handle = app.handle().clone();
            let executable = std::env::current_exe()?;
            std::thread::spawn(move || {
                let result = Command::new(executable)
                    .args([
                        "--exact",
                        "sidecar_startup::tests::second_instance_forwards_before_setup",
                    ])
                    .env(PARENT, id)
                    .status();
                handle.exit(if result.is_ok_and(|s| s.success()) {
                    0
                } else {
                    1
                });
            });
            Ok(())
        })
        .build(context)
        .unwrap();
    assert_eq!(app.run_return(|_, _| {}), 0);
    assert!(forwarded.load(Ordering::Acquire));
}

#[test]
fn occupied_port_is_rejected_without_connecting_and_can_be_retried() {
    let (listener, port) = temporary_listener();
    let message = check_available(port).unwrap_err();
    assert!(message.contains(&format!("127.0.0.1:{port}")));
    assert!(message.contains("已被占用"));
    assert!(message.contains("系统托盘"));
    assert!(message.contains("资源监视器"));
    listener.set_nonblocking(true).unwrap();
    assert_eq!(
        listener.accept().unwrap_err().kind(),
        io::ErrorKind::WouldBlock
    );
    drop(listener);
    check_available(port).unwrap();
}

#[test]
fn foreign_listener_after_preflight_does_not_pass_as_ready() {
    let (reservation, port) = temporary_listener();
    drop(reservation);
    check_available(port).unwrap();
    let child = start_sleeping_command();
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port)).unwrap();
    assert_eq!(
        wait_for_listener(&child, port, Duration::from_secs(2)),
        Err(conflict(port))
    );
    child.kill().unwrap();
    assert_eq!(listeners(port).unwrap(), vec![std::process::id()]);
    listener.set_nonblocking(true).unwrap();
    assert_eq!(
        listener.accept().unwrap_err().kind(),
        io::ErrorKind::WouldBlock
    );
}

#[test]
fn early_exit_and_timeout_block_the_webview() {
    let (reservation, port) = temporary_listener();
    drop(reservation);
    let mut command = Command::new("cmd.exe");
    command.args(["/D", "/C", "exit 1"]);
    let exited = Sidecar::spawn(command).unwrap();
    let error = wait_for_listener(&exited, port, Duration::from_secs(5)).unwrap_err();
    assert!(error.contains("退出"));
    let idle = start_sleeping_command();
    let error = wait_for_listener(&idle, port, Duration::ZERO).unwrap_err();
    assert!(error.contains("超时"));
    idle.kill().unwrap();
}

fn assert_ping(port: u16) {
    let mut socket = TcpStream::connect((Ipv4Addr::LOCALHOST, port)).unwrap();
    socket
        .set_read_timeout(Some(Duration::from_secs(5)))
        .unwrap();
    socket
        .write_all(b"GET /api/ping HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
        .unwrap();
    let mut response = String::new();
    socket.read_to_string(&mut response).unwrap();
    let (headers, body) = response.split_once("\r\n\r\n").unwrap();
    assert!(headers.contains(" 200 "));
    assert_eq!(
        serde_json::from_str::<serde_json::Value>(body).unwrap()["ok"],
        true
    );
}

#[test]
fn isolated_kotodeck_server_only_passes_for_its_own_job() {
    let (reservation, port) = temporary_listener();
    let root = Path::new(env!("CARGO_MANIFEST_DIR"));
    let data_dir = std::env::current_exe()
        .unwrap()
        .parent()
        .unwrap()
        .join(format!("port-test-{}-{port}", std::process::id()));
    std::fs::create_dir(&data_dir).unwrap();
    let start_server = || {
        check_available(port).unwrap();
        let mut command = Command::new("python");
        command
            .current_dir(root.join("../.."))
            .args([
                "-B",
                "run_server.py",
                "--host",
                "127.0.0.1",
                "--port",
                &port.to_string(),
                "--data-dir",
            ])
            .arg(&data_dir);
        let server = Sidecar::spawn(command).unwrap();
        wait_for_listener(&server, port, Duration::from_secs(10)).unwrap();
        server
    };
    drop(reservation);
    let server = start_server();
    assert_ping(port);

    // 模拟旧版仍在运行。即使 /api/ping 正常，另一个 Job 也不能接管。
    assert_eq!(check_available(port), Err(conflict(port)));
    let other = start_sleeping_command();
    assert_eq!(
        wait_for_listener(&other, port, Duration::from_secs(2)),
        Err(conflict(port))
    );
    other.kill().unwrap();
    assert_ping(port);
    server.kill().unwrap();
    let restarted = start_server();
    assert_ping(port);
    restarted.kill().unwrap();
    check_available(port).unwrap();
    std::fs::remove_dir_all(data_dir).unwrap();
}
