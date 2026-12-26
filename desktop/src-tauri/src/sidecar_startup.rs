#[cfg(windows)]
use super::sidecar_lifecycle::Sidecar;
use super::NativeBridgeState;
use std::io;
use std::net::{Ipv4Addr, TcpListener};
use std::sync::Mutex;
use std::time::Duration;
use tauri::{AppHandle, Manager};
use tauri_plugin_dialog::{DialogExt, MessageDialogKind};
#[cfg(not(windows))]
use tauri_plugin_shell::process::CommandChild as Sidecar;
use tauri_plugin_shell::ShellExt;

const PORT: u16 = 8765;

#[derive(Default)]
pub(super) struct ServerChild(Mutex<Option<Sidecar>>);

impl ServerChild {
    pub(super) fn take(&self) -> Option<Sidecar> {
        self.0.lock().unwrap().take()
    }
}

#[cfg(all(windows, test))]
mod tests;

fn conflict(port: u16) -> String {
    format!(
        "本地端口 127.0.0.1:{port} 已被占用，KotoDeck 已停止启动。\n\n\
         请先从系统托盘退出已有的 KotoDeck。若刚升级或异常退出，请稍后重试。\n\
         如仍有冲突，请在资源监视器的「网络 → 侦听端口」中查找 {port}，确认占用程序后正常退出它。\
         若只剩旧版 kotodeck-server.exe 或无法确认，请保存工作并重启电脑。"
    )
}

fn check_available(port: u16) -> Result<(), String> {
    // 快速重启时，旧 Job 的进程数可能先归零，系统稍后才释放监听端口。
    for attempt in 0..=8 {
        if attempt > 0 {
            std::thread::sleep(Duration::from_millis(50));
        }
        // Windows 允许地址复用，先查实际监听者，避免试绑成功却连到旧服务。
        #[cfg(windows)]
        if !listeners(port)?.is_empty() {
            continue;
        }
        match TcpListener::bind((Ipv4Addr::LOCALHOST, port)) {
            Ok(_) => return Ok(()),
            Err(err) if err.kind() == io::ErrorKind::AddrInUse => continue,
            Err(err) => {
                return Err(format!(
                "无法绑定本地端口 127.0.0.1:{port}。请检查系统端口保留和网络权限后重试。\n{err}"
            ))
            }
        }
    }
    Err(conflict(port))
}

#[cfg(windows)]
fn listeners(port: u16) -> Result<Vec<u32>, String> {
    use windows::Win32::Foundation::ERROR_INSUFFICIENT_BUFFER;
    use windows::Win32::NetworkManagement::IpHelper::{
        GetExtendedTcpTable, MIB_TCPROW_OWNER_PID, TCP_TABLE_OWNER_PID_LISTENER,
    };
    use windows::Win32::Networking::WinSock::AF_INET;

    let mut buffer = vec![0u32; 1024];
    // 系统监听列表可能在查询期间扩容。
    for _ in 0..4 {
        let mut bytes = std::mem::size_of_val(buffer.as_slice()) as u32;
        let status = unsafe {
            GetExtendedTcpTable(
                Some(buffer.as_mut_ptr().cast()),
                &mut bytes,
                false,
                AF_INET.0.into(),
                TCP_TABLE_OWNER_PID_LISTENER,
                0,
            )
        };
        if status == ERROR_INSUFFICIENT_BUFFER.0 {
            buffer.resize((bytes as usize).div_ceil(size_of::<u32>()), 0);
            continue;
        }
        if status != 0 {
            return Err(format!(
                "无法查询本地端口 {port} 的占用情况。请检查系统权限后重试（错误 {status}）。"
            ));
        }
        // MIB_TCPTABLE_OWNER_PID 是一个 DWORD 计数及连续的六 DWORD 记录。
        // 两者均按 u32 对齐，所有位模式有效。仅访问系统返回的记录数。
        let (_, rows, _) = unsafe { buffer[1..].align_to::<MIB_TCPROW_OWNER_PID>() };
        if let Some(rows) = rows.get(..buffer[0] as usize) {
            return Ok(rows
                .iter()
                .filter(|row| {
                    let ip = Ipv4Addr::from(row.dwLocalAddr.to_ne_bytes());
                    u16::from_be(row.dwLocalPort as u16) == port
                        && (ip == Ipv4Addr::LOCALHOST || ip.is_unspecified())
                })
                .map(|row| row.dwOwningPid)
                .collect());
        }
    }
    Err(format!("无法确认本地端口 {port} 的占用情况，请稍后重试。"))
}

#[cfg(windows)]
fn wait_for_listener(child: &Sidecar, port: u16, timeout: Duration) -> Result<(), String> {
    use std::time::Instant;
    let deadline = Instant::now() + timeout;
    loop {
        let owners = listeners(port)?;
        for &pid in &owners {
            let owned = child
                .owns_process(pid)
                .map_err(|err| format!("无法核实端口 {port} 的进程归属，请稍后重试。\n{err}"))?;
            if !owned {
                return Err(conflict(port));
            }
        }
        let active = child
            .active_processes()
            .map_err(|err| format!("无法检查 KotoDeck 后端状态，请重新启动。\n{err}"))?;
        if active == 0 {
            return Err(format!("KotoDeck 后端在启动期间退出。请检查安装目录的 logs/kotodeck.log 和端口 {port} 后重试。"));
        }
        if !owners.is_empty() {
            return Ok(());
        }
        if Instant::now() >= deadline {
            return Err(format!("等待 KotoDeck 后端监听端口 {port} 超时。请检查安装目录的 logs/kotodeck.log 后重试。"));
        }
        std::thread::sleep(Duration::from_millis(50));
    }
}

fn launch(app: &AppHandle) -> Result<Sidecar, String> {
    check_available(PORT)?;
    let failed = |err| {
        format!("无法启动 KotoDeck 后端，请检查安装目录中的 kotodeck-server.exe 和 _internal 文件夹。\n{err}")
    };
    let mut command = app
        .shell()
        .sidecar("kotodeck-server")
        .map_err(|err| failed(err.to_string()))?
        .args(["--host", "127.0.0.1", "--port", &PORT.to_string()]);
    if let Some(info) = &app.state::<NativeBridgeState>().0 {
        command = command
            .env("KOTODECK_NATIVE_PORT", info.port.to_string())
            .env("KOTODECK_NATIVE_TOKEN", info.token.clone());
    }
    #[cfg(windows)]
    {
        let child = Sidecar::spawn(command.into()).map_err(|err| failed(err.to_string()))?;
        // 预检与子进程实际绑定之间可能被抢占。失败时仅关闭自己的私有 Job。
        wait_for_listener(&child, PORT, Duration::from_secs(25))?;
        Ok(child)
    }
    #[cfg(not(windows))]
    command
        .spawn()
        .map(|(_, child)| child)
        .map_err(|err| failed(err.to_string()))
}

pub(super) fn start(app: &AppHandle) -> bool {
    match launch(app) {
        Ok(child) => {
            *app.state::<ServerChild>().0.lock().unwrap() = Some(child);
            true
        }
        Err(message) => {
            eprintln!("[KotoDeck] {message}");
            if std::env::var_os("KOTODECK_RELEASE_PROBE").is_some() {
                app.exit(1);
            } else {
                let handle = app.clone();
                app.dialog()
                    .message(message)
                    .title("KotoDeck 启动失败")
                    .kind(MessageDialogKind::Error)
                    .show(move |_| handle.exit(1));
            }
            false
        }
    }
}
