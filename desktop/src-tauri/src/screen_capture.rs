use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PickRegionResult {
    pub status: String,
    #[serde(rename = "box")]
    pub bbox: Option<[i32; 4]>,
    pub image_b64: Option<String>,
    pub reason: String,
}

impl PickRegionResult {
    pub(crate) fn error(reason: impl Into<String>) -> Self {
        Self {
            status: "error".to_string(),
            bbox: None,
            image_b64: None,
            reason: reason.into(),
        }
    }
}

pub fn encode_bgra_rect_to_png(
    bgra: &[u8],
    stride_w: usize,
    x: usize,
    y: usize,
    w: usize,
    h: usize,
) -> Result<Vec<u8>, String> {
    if w == 0 || h == 0 {
        return Err("无效的截屏区域坐标".to_string());
    }
    let mut rgb = Vec::with_capacity(w * h * 3);
    for row in y..(y + h) {
        let row_start = row * stride_w * 4;
        for col in x..(x + w) {
            let idx = row_start + col * 4;
            if idx + 2 < bgra.len() {
                rgb.push(bgra[idx + 2]); // R
                rgb.push(bgra[idx + 1]); // G
                rgb.push(bgra[idx]); // B
            } else {
                rgb.extend_from_slice(&[0, 0, 0]);
            }
        }
    }
    let mut out = Vec::with_capacity(w * h);
    let mut encoder = png::Encoder::new(&mut out, w as u32, h as u32);
    encoder.set_color(png::ColorType::Rgb);
    encoder.set_depth(png::BitDepth::Eight);
    encoder.set_compression(png::Compression::Fast);
    let mut writer = encoder
        .write_header()
        .map_err(|e| format!("PNG 编码头写入失败：{}", e))?;
    writer
        .write_image_data(&rgb)
        .map_err(|e| format!("PNG 像素写入失败：{}", e))?;
    drop(writer);
    Ok(out)
}

#[cfg(target_os = "windows")]
pub(crate) struct CapturedDesktop {
    pub origin_x: i32,
    pub origin_y: i32,
    pub width: i32,
    pub height: i32,
    pub bgra: Vec<u8>,
}

#[cfg(target_os = "windows")]
mod imp {
    use super::*;
    use std::ffi::c_void;
    use std::mem::{size_of, zeroed};
    use windows::Win32::Graphics::Gdi::{
        BitBlt, CreateCompatibleBitmap, CreateCompatibleDC, DeleteDC, DeleteObject, GetDC,
        GetDIBits, ReleaseDC, SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, CAPTUREBLT,
        DIB_RGB_COLORS, HGDIOBJ, SRCCOPY,
    };
    use windows::Win32::UI::HiDpi::{
        SetThreadDpiAwarenessContext, DPI_AWARENESS_CONTEXT,
        DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        GetSystemMetrics, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN,
        SM_YVIRTUALSCREEN,
    };

    pub(crate) struct DpiGuard(DPI_AWARENESS_CONTEXT);

    impl DpiGuard {
        pub(crate) fn enter() -> Self {
            let prev =
                unsafe { SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) };
            Self(prev)
        }
    }

    impl Drop for DpiGuard {
        fn drop(&mut self) {
            if !self.0.is_invalid() {
                unsafe {
                    let _ = SetThreadDpiAwarenessContext(self.0);
                }
            }
        }
    }

    pub(crate) fn capture_rect_bgra(x: i32, y: i32, w: i32, h: i32) -> Result<Vec<u8>, String> {
        if w <= 0 || h <= 0 {
            return Err("无效的截屏区域坐标".to_string());
        }
        unsafe {
            let hdc_screen = GetDC(None);
            if hdc_screen.is_invalid() {
                return Err("无法获取屏幕绘制上下文".to_string());
            }
            let hdc_mem = CreateCompatibleDC(Some(hdc_screen));
            let hbm = CreateCompatibleBitmap(hdc_screen, w, h);
            if hdc_mem.is_invalid() || hbm.is_invalid() {
                if !hbm.is_invalid() {
                    let _ = DeleteObject(HGDIOBJ(hbm.0));
                }
                if !hdc_mem.is_invalid() {
                    let _ = DeleteDC(hdc_mem);
                }
                ReleaseDC(None, hdc_screen);
                return Err("无法创建截屏内存位图".to_string());
            }
            let old = SelectObject(hdc_mem, HGDIOBJ(hbm.0));
            let blit_ok = BitBlt(hdc_mem, 0, 0, w, h, Some(hdc_screen), x, y, SRCCOPY | CAPTUREBLT);
            let mut buf = vec![0u8; (w as usize) * (h as usize) * 4];
            let mut bmi: BITMAPINFO = zeroed();
            bmi.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
            bmi.bmiHeader.biWidth = w;
            bmi.bmiHeader.biHeight = -h; // top-down
            bmi.bmiHeader.biPlanes = 1;
            bmi.bmiHeader.biBitCount = 32;
            bmi.bmiHeader.biCompression = BI_RGB.0;

            let lines = if blit_ok.is_ok() {
                GetDIBits(
                    hdc_mem,
                    hbm,
                    0,
                    h as u32,
                    Some(buf.as_mut_ptr() as *mut c_void),
                    &mut bmi,
                    DIB_RGB_COLORS,
                )
            } else {
                0
            };

            SelectObject(hdc_mem, old);
            let _ = DeleteObject(HGDIOBJ(hbm.0));
            let _ = DeleteDC(hdc_mem);
            ReleaseDC(None, hdc_screen);

            if lines == 0 {
                return Err(
                    "无法截取当前屏幕（游戏可能处于独占全屏或受系统权限保护，请切换为无边框/窗口化后重试）"
                        .to_string(),
                );
            }
            Ok(buf)
        }
    }

    pub(crate) fn capture_virtual_desktop() -> Result<CapturedDesktop, String> {
        let origin_x = unsafe { GetSystemMetrics(SM_XVIRTUALSCREEN) };
        let origin_y = unsafe { GetSystemMetrics(SM_YVIRTUALSCREEN) };
        let width = unsafe { GetSystemMetrics(SM_CXVIRTUALSCREEN) };
        let height = unsafe { GetSystemMetrics(SM_CYVIRTUALSCREEN) };
        let bgra = capture_rect_bgra(origin_x, origin_y, width, height)?;
        Ok(CapturedDesktop {
            origin_x,
            origin_y,
            width,
            height,
            bgra,
        })
    }

    pub fn capture_box_png(x1: i32, y1: i32, x2: i32, y2: i32) -> Result<Vec<u8>, String> {
        if x2 <= x1 || y2 <= y1 {
            return Err("无效的截屏区域坐标".to_string());
        }
        let _dpi = DpiGuard::enter();
        let w = x2 - x1;
        let h = y2 - y1;
        let bgra = capture_rect_bgra(x1, y1, w, h)?;
        encode_bgra_rect_to_png(&bgra, w as usize, 0, 0, w as usize, h as usize)
    }
}

#[cfg(not(target_os = "windows"))]
mod imp {
    pub fn capture_box_png(_x1: i32, _y1: i32, _x2: i32, _y2: i32) -> Result<Vec<u8>, String> {
        Err("当前系统不支持 Windows 原生截屏".to_string())
    }
}

pub use imp::capture_box_png;
#[cfg(target_os = "windows")]
pub(crate) use imp::{capture_virtual_desktop, DpiGuard};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn encodes_bgra_crop_to_valid_png() {
        let mut bgra = vec![0u8; 4 * 4 * 4];
        let idx = (1 * 4 + 1) * 4;
        bgra[idx] = 10;
        bgra[idx + 1] = 20;
        bgra[idx + 2] = 30;
        bgra[idx + 3] = 255;

        let encoded = encode_bgra_rect_to_png(&bgra, 4, 1, 1, 2, 2).unwrap();
        assert_eq!(&encoded[0..8], b"\x89PNG\r\n\x1a\n");

        let decoder = png::Decoder::new(std::io::Cursor::new(encoded));
        let mut reader = decoder.read_info().unwrap();
        let mut buf = vec![0; reader.output_buffer_size().unwrap()];
        let info = reader.next_frame(&mut buf).unwrap();
        assert_eq!((info.width, info.height), (2, 2));
        assert_eq!(&buf[0..3], &[30, 20, 10]);
    }
}
