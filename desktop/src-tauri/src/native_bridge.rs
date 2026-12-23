use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{Ipv4Addr, SocketAddrV4, TcpListener, TcpStream};
use std::sync::Arc;
use std::thread;
use std::time::Duration;

use crate::{screen_capture, screen_picker, win_ocr};

const MAX_BODY_BYTES: usize = 32 * 1024 * 1024;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NativeBridgeInfo {
    pub port: u16,
    pub token: String,
}

#[derive(Deserialize)]
struct OcrBytesReq {
    image_b64: String,
    #[serde(default)]
    preferred_lang: String,
}

#[derive(Deserialize)]
struct OcrFilesReq {
    paths: Vec<String>,
    #[serde(default)]
    preferred_lang: String,
}

#[derive(Deserialize)]
struct CaptureBoxReq {
    x1: i32,
    y1: i32,
    x2: i32,
    y2: i32,
}

fn generate_token() -> String {
    let mut raw = [0u8; 24];
    if getrandom::fill(&mut raw).is_err() {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        for (i, b) in raw.iter_mut().enumerate() {
            *b = ((nanos >> ((i % 16) * 4)) as u8)
                .wrapping_mul(31)
                .wrapping_add(i as u8);
        }
    }
    raw.iter().map(|b| format!("{:02x}", b)).collect()
}

fn write_json_response(stream: &mut TcpStream, status: u16, reason: &str, body: &[u8]) {
    let header = format!(
        "HTTP/1.1 {} {}\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        status,
        reason,
        body.len()
    );
    let _ = stream.write_all(header.as_bytes());
    let _ = stream.write_all(body);
    let _ = stream.flush();
}

fn handle_connection(mut stream: TcpStream, expected_token: &str) {
    let _ = stream.set_read_timeout(Some(Duration::from_secs(15)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(60)));

    let mut reader = match stream.try_clone() {
        Ok(s) => BufReader::new(s),
        Err(_) => return,
    };

    let mut req_line = String::new();
    if reader.read_line(&mut req_line).unwrap_or(0) == 0 {
        return;
    }
    let parts: Vec<&str> = req_line.trim().split_whitespace().collect();
    if parts.len() < 2 {
        write_json_response(&mut stream, 400, "Bad Request", br#"{"error":"invalid request"}"#);
        return;
    }
    let method = parts[0];
    let path = parts[1].split('?').next().unwrap_or("");

    let mut content_len: usize = 0;
    let mut token = String::new();
    loop {
        let mut line = String::new();
        if reader.read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        let trimmed = line.trim();
        if trimmed.is_empty() {
            break;
        }
        if let Some((k, v)) = trimmed.split_once(':') {
            let kl = k.trim().to_ascii_lowercase();
            let val = v.trim();
            if kl == "content-length" {
                content_len = val.parse().unwrap_or(0);
            } else if kl == "x-koto-native-token" {
                token = val.to_string();
            }
        }
    }

    if token != expected_token {
        write_json_response(&mut stream, 403, "Forbidden", br#"{"error":"forbidden"}"#);
        return;
    }
    if content_len > MAX_BODY_BYTES {
        write_json_response(
            &mut stream,
            413,
            "Payload Too Large",
            br#"{"error":"payload too large"}"#,
        );
        return;
    }

    let mut body = vec![0u8; content_len];
    if content_len > 0 && reader.read_exact(&mut body).is_err() {
        write_json_response(&mut stream, 400, "Bad Request", br#"{"error":"incomplete body"}"#);
        return;
    }

    let (status, reason, payload) = match (method, path) {
        ("GET", "/native/ping") => (
            200,
            "OK",
            json!({
                "ok": true,
                "platform": std::env::consts::OS,
                "capabilities": ["win_ocr", "screen_capture", "screen_pick"]
            }),
        ),
        ("POST", "/native/ocr/bytes") => match serde_json::from_slice::<OcrBytesReq>(&body) {
            Ok(req) => {
                let raw_b64 = req
                    .image_b64
                    .split_once(',')
                    .map(|(_, b)| b)
                    .unwrap_or(&req.image_b64)
                    .trim();
                match B64.decode(raw_b64) {
                    Ok(bytes) => {
                        let res = win_ocr::ocr_image_bytes(&bytes, &req.preferred_lang);
                        (200, "OK", json!(res))
                    }
                    Err(e) => (
                        400,
                        "Bad Request",
                        json!({"error": format!("base64 解码失败：{}", e)}),
                    ),
                }
            }
            Err(e) => (400, "Bad Request", json!({"error": format!("参数解析失败：{}", e)})),
        },
        ("POST", "/native/ocr/files") => match serde_json::from_slice::<OcrFilesReq>(&body) {
            Ok(req) => {
                let results = win_ocr::ocr_image_files(&req.paths, &req.preferred_lang);
                (200, "OK", json!({"ok": true, "results": results}))
            }
            Err(e) => (400, "Bad Request", json!({"error": format!("参数解析失败：{}", e)})),
        },
        ("POST", "/native/screen/capture-box") => {
            match serde_json::from_slice::<CaptureBoxReq>(&body) {
                Ok(req) => match screen_capture::capture_box_png(req.x1, req.y1, req.x2, req.y2) {
                    Ok(png) => (200, "OK", json!({"ok": true, "image_b64": B64.encode(png)})),
                    Err(e) => (400, "Bad Request", json!({"ok": false, "error": e})),
                },
                Err(e) => (
                    400,
                    "Bad Request",
                    json!({"ok": false, "error": format!("参数解析失败：{}", e)}),
                ),
            }
        }
        ("POST", "/native/screen/pick") => {
            let res = screen_picker::pick_screen_region();
            (200, "OK", json!(res))
        }
        _ => (404, "Not Found", json!({"error": "not found"})),
    };

    let out = serde_json::to_vec(&payload).unwrap_or_else(|_| b"{}".to_vec());
    write_json_response(&mut stream, status, reason, &out);
}

pub fn start_native_bridge() -> Result<NativeBridgeInfo, String> {
    let bind_addr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, 0);
    let listener = TcpListener::bind(bind_addr)
        .map_err(|e| format!("无法绑定原生桥接回环端口：{}", e))?;
    let port = listener
        .local_addr()
        .map_err(|e| format!("无法获取原生桥接地址：{}", e))?
        .port();
    let token = generate_token();
    let info = NativeBridgeInfo {
        port,
        token: token.clone(),
    };
    let shared_token = Arc::new(token);

    thread::Builder::new()
        .name("kotodeck-native-bridge".to_string())
        .spawn(move || {
            for incoming in listener.incoming() {
                let Ok(stream) = incoming else { continue };
                let tok = Arc::clone(&shared_token);
                let _ = thread::Builder::new()
                    .name("kotodeck-native-req".to_string())
                    .spawn(move || handle_connection(stream, &tok));
            }
        })
        .map_err(|e| format!("启动原生桥接监听线程失败：{}", e))?;

    Ok(info)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn raw_http(port: u16, req: &str) -> String {
        let mut s = TcpStream::connect(SocketAddrV4::new(Ipv4Addr::LOCALHOST, port)).unwrap();
        s.write_all(req.as_bytes()).unwrap();
        let mut out = String::new();
        s.read_to_string(&mut out).unwrap();
        out
    }

    #[test]
    fn bridge_enforces_token_and_serves_ping() {
        let info = start_native_bridge().unwrap();

        let resp_403 = raw_http(
            info.port,
            "GET /native/ping HTTP/1.1\r\nHost: localhost\r\nX-Koto-Native-Token: wrong\r\n\r\n",
        );
        assert!(resp_403.starts_with("HTTP/1.1 403"));

        let req_ok = format!(
            "GET /native/ping HTTP/1.1\r\nHost: localhost\r\nX-Koto-Native-Token: {}\r\n\r\n",
            info.token
        );
        let resp_200 = raw_http(info.port, &req_ok);
        assert!(resp_200.starts_with("HTTP/1.1 200"));
        assert!(resp_200.contains("\"win_ocr\""));
    }
}
