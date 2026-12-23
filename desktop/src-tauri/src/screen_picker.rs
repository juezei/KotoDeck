use crate::screen_capture::PickRegionResult;

#[cfg(target_os = "windows")]
mod imp {
    use super::PickRegionResult;
    use crate::screen_capture::{capture_virtual_desktop, encode_bgra_rect_to_png, DpiGuard};
    use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
    use std::ffi::c_void;
    use std::mem::{size_of, zeroed};
    use std::sync::{Mutex, OnceLock};
    use std::thread;
    use std::time::Duration;
    use windows::core::{w, PCWSTR};
    use windows::Win32::Foundation::{COLORREF, HWND, LPARAM, LRESULT, POINT, RECT, WPARAM};
    use windows::Win32::Graphics::Gdi::{
        BeginPaint, BitBlt, CreateCompatibleBitmap, CreateCompatibleDC, CreateFontW, CreatePen,
        CreateSolidBrush, DeleteDC, DeleteObject, DrawTextW, EndPaint, FillRect, GetDC,
        GetMonitorInfoW, GetStockObject, InvalidateRect, MonitorFromPoint, ReleaseDC, SelectObject,
        SetBkMode, SetDIBitsToDevice, SetTextColor, BITMAPINFO, BITMAPINFOHEADER, BI_RGB,
        DIB_RGB_COLORS, DT_CENTER, DT_SINGLELINE, DT_VCENTER, FONT_CHARSET, FONT_CLIP_PRECISION,
        FONT_OUTPUT_PRECISION, FONT_QUALITY, FW_BOLD, HBITMAP, HDC, HGDIOBJ, MONITORINFO,
        MONITOR_DEFAULTTOPRIMARY, NULL_BRUSH, PAINTSTRUCT, PS_SOLID, SRCCOPY, TRANSPARENT,
    };
    use windows::Win32::System::LibraryLoader::GetModuleHandleW;
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        ReleaseCapture, SetCapture, SetFocus, VK_ESCAPE,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        CreateWindowExW, DefWindowProcW, DestroyWindow, DispatchMessageW, GetMessageW,
        GetWindowLongPtrW, LoadCursorW, PostQuitMessage, RegisterClassW,
        SetForegroundWindow, SetWindowLongPtrW, ShowWindow, TranslateMessage, GWLP_USERDATA,
        IDC_CROSS, MSG, SW_SHOW, WM_DESTROY, WM_ERASEBKGND, WM_KEYDOWN, WM_LBUTTONDOWN,
        WM_LBUTTONUP, WM_MOUSEMOVE, WM_PAINT, WM_RBUTTONDOWN, WNDCLASSW, WS_EX_TOOLWINDOW,
        WS_EX_TOPMOST, WS_POPUP, WS_VISIBLE,
    };

    static PICK_LOCK: OnceLock<Mutex<()>> = OnceLock::new();
    const CLASS_NAME: PCWSTR = w!("KotoDeckNativeScreenPicker");

    struct MemBitmap {
        dc: HDC,
        bm: HBITMAP,
        old: HGDIOBJ,
    }

    impl MemBitmap {
        unsafe fn from_top_down_bgra(
            ref_dc: HDC,
            width: i32,
            height: i32,
            bgra: &[u8],
        ) -> Option<Self> {
            let dc = CreateCompatibleDC(Some(ref_dc));
            let bm = CreateCompatibleBitmap(ref_dc, width, height);
            if dc.is_invalid() || bm.is_invalid() {
                if !bm.is_invalid() {
                    let _ = DeleteObject(HGDIOBJ(bm.0));
                }
                if !dc.is_invalid() {
                    let _ = DeleteDC(dc);
                }
                return None;
            }
            let old = SelectObject(dc, HGDIOBJ(bm.0));
            let mut bmi: BITMAPINFO = zeroed();
            bmi.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
            bmi.bmiHeader.biWidth = width;
            bmi.bmiHeader.biHeight = -height;
            bmi.bmiHeader.biPlanes = 1;
            bmi.bmiHeader.biBitCount = 32;
            bmi.bmiHeader.biCompression = BI_RGB.0;
            let _ = SetDIBitsToDevice(
                dc,
                0,
                0,
                width as u32,
                height as u32,
                0,
                0,
                0,
                height as u32,
                bgra.as_ptr() as *const c_void,
                &bmi,
                DIB_RGB_COLORS,
            );
            Some(Self { dc, bm, old })
        }
    }

    impl Drop for MemBitmap {
        fn drop(&mut self) {
            unsafe {
                SelectObject(self.dc, self.old);
                let _ = DeleteObject(HGDIOBJ(self.bm.0));
                let _ = DeleteDC(self.dc);
            }
        }
    }

    struct PickerState {
        width: i32,
        height: i32,
        orig_bmp: MemBitmap,
        dim_bmp: MemBitmap,
        bar_rect: RECT,
        cancel_rect: RECT,
        dragging: bool,
        x0: i32,
        y0: i32,
        x1: i32,
        y1: i32,
        status: String,
        selected_local: Option<[i32; 4]>,
    }

    fn rgb(r: u8, g: u8, b: u8) -> COLORREF {
        COLORREF((r as u32) | ((g as u32) << 8) | ((b as u32) << 16))
    }

    fn loword_i32(l: LPARAM) -> i32 {
        (l.0 as i16) as i32
    }

    fn hiword_i32(l: LPARAM) -> i32 {
        ((l.0 >> 16) as i16) as i32
    }

    fn point_in_rect(r: &RECT, x: i32, y: i32) -> bool {
        x >= r.left && x <= r.right && y >= r.top && y <= r.bottom
    }

    unsafe fn paint_picker(hwnd: HWND, st: &PickerState) {
        let mut ps: PAINTSTRUCT = zeroed();
        let hdc = BeginPaint(hwnd, &mut ps);
        if hdc.is_invalid() {
            return;
        }
        let mem_dc = CreateCompatibleDC(Some(hdc));
        let mem_bm = CreateCompatibleBitmap(hdc, st.width, st.height);
        let old_bm = SelectObject(mem_dc, HGDIOBJ(mem_bm.0));

        let _ = BitBlt(mem_dc, 0, 0, st.width, st.height, Some(st.dim_bmp.dc), 0, 0, SRCCOPY);

        if st.dragging {
            let sx1 = st.x0.min(st.x1).clamp(0, st.width);
            let sy1 = st.y0.min(st.y1).clamp(0, st.height);
            let sx2 = st.x0.max(st.x1).clamp(0, st.width);
            let sy2 = st.y0.max(st.y1).clamp(0, st.height);
            let sw = sx2 - sx1;
            let sh = sy2 - sy1;
            if sw > 0 && sh > 0 {
                let _ = BitBlt(mem_dc, sx1, sy1, sw, sh, Some(st.orig_bmp.dc), sx1, sy1, SRCCOPY);
                let pen = CreatePen(PS_SOLID, 2, rgb(56, 189, 248));
                let old_pen = SelectObject(mem_dc, HGDIOBJ(pen.0));
                let old_brush = SelectObject(mem_dc, GetStockObject(NULL_BRUSH));
                let _ = windows::Win32::Graphics::Gdi::Rectangle(mem_dc, sx1, sy1, sx2, sy2);
                SelectObject(mem_dc, old_brush);
                SelectObject(mem_dc, old_pen);
                let _ = DeleteObject(HGDIOBJ(pen.0));
            }
        }

        let bar_bg = CreateSolidBrush(rgb(15, 23, 42));
        let _ = FillRect(mem_dc, &st.bar_rect, bar_bg);
        let _ = DeleteObject(HGDIOBJ(bar_bg.0));
        let bar_pen = CreatePen(PS_SOLID, 2, rgb(56, 189, 248));
        let old_pen = SelectObject(mem_dc, HGDIOBJ(bar_pen.0));
        let old_br = SelectObject(mem_dc, GetStockObject(NULL_BRUSH));
        let _ = windows::Win32::Graphics::Gdi::Rectangle(
            mem_dc,
            st.bar_rect.left,
            st.bar_rect.top,
            st.bar_rect.right,
            st.bar_rect.bottom,
        );
        SelectObject(mem_dc, old_br);
        SelectObject(mem_dc, old_pen);
        let _ = DeleteObject(HGDIOBJ(bar_pen.0));

        let cancel_bg = CreateSolidBrush(rgb(225, 29, 72));
        let _ = FillRect(mem_dc, &st.cancel_rect, cancel_bg);
        let _ = DeleteObject(HGDIOBJ(cancel_bg.0));

        let font = CreateFontW(
            -18,
            0,
            0,
            0,
            FW_BOLD.0 as i32,
            0,
            0,
            0,
            FONT_CHARSET(1),
            FONT_OUTPUT_PRECISION(0),
            FONT_CLIP_PRECISION(0),
            FONT_QUALITY(0),
            0,
            w!("Microsoft YaHei UI"),
        );
        let old_font = SelectObject(mem_dc, HGDIOBJ(font.0));
        SetBkMode(mem_dc, TRANSPARENT);
        SetTextColor(mem_dc, rgb(248, 250, 252));

        let mut tip_rect = RECT {
            left: st.bar_rect.left + 14,
            top: st.bar_rect.top,
            right: st.cancel_rect.left - 10,
            bottom: st.bar_rect.bottom,
        };
        let mut tip_text: Vec<u16> = "拖拽框选要翻译的区域  ·  按 Esc 或右键取消".encode_utf16().collect();
        let _ = DrawTextW(mem_dc, &mut tip_text, &mut tip_rect, DT_CENTER | DT_VCENTER | DT_SINGLELINE);

        let mut cancel_rect_copy = st.cancel_rect;
        let mut cancel_text: Vec<u16> = "取消".encode_utf16().collect();
        SetTextColor(mem_dc, rgb(255, 255, 255));
        let _ = DrawTextW(mem_dc, &mut cancel_text, &mut cancel_rect_copy, DT_CENTER | DT_VCENTER | DT_SINGLELINE);

        SelectObject(mem_dc, old_font);
        let _ = DeleteObject(HGDIOBJ(font.0));

        let _ = BitBlt(hdc, 0, 0, st.width, st.height, Some(mem_dc), 0, 0, SRCCOPY);
        SelectObject(mem_dc, old_bm);
        let _ = DeleteObject(HGDIOBJ(mem_bm.0));
        let _ = DeleteDC(mem_dc);
        let _ = EndPaint(hwnd, &ps);
    }

    unsafe extern "system" fn picker_wnd_proc(
        hwnd: HWND,
        msg: u32,
        wparam: WPARAM,
        lparam: LPARAM,
    ) -> LRESULT {
        let ptr = GetWindowLongPtrW(hwnd, GWLP_USERDATA) as *mut PickerState;
        if ptr.is_null() {
            return DefWindowProcW(hwnd, msg, wparam, lparam);
        }
        let st = &mut *ptr;
        match msg {
            WM_ERASEBKGND => LRESULT(1),
            WM_PAINT => {
                paint_picker(hwnd, st);
                LRESULT(0)
            }
            WM_LBUTTONDOWN => {
                let x = loword_i32(lparam);
                let y = hiword_i32(lparam);
                if point_in_rect(&st.cancel_rect, x, y) {
                    st.status = "cancelled".to_string();
                    st.selected_local = None;
                    let _ = DestroyWindow(hwnd);
                    return LRESULT(0);
                }
                st.dragging = true;
                st.x0 = x;
                st.y0 = y;
                st.x1 = x;
                st.y1 = y;
                let _ = SetCapture(hwnd);
                let _ = InvalidateRect(Some(hwnd), None, false);
                LRESULT(0)
            }
            WM_MOUSEMOVE => {
                if st.dragging {
                    st.x1 = loword_i32(lparam);
                    st.y1 = hiword_i32(lparam);
                    let _ = InvalidateRect(Some(hwnd), None, false);
                }
                LRESULT(0)
            }
            WM_LBUTTONUP => {
                if st.dragging {
                    st.dragging = false;
                    let _ = ReleaseCapture();
                    st.x1 = loword_i32(lparam);
                    st.y1 = hiword_i32(lparam);
                    let sx1 = st.x0.min(st.x1).clamp(0, st.width);
                    let sy1 = st.y0.min(st.y1).clamp(0, st.height);
                    let sx2 = st.x0.max(st.x1).clamp(0, st.width);
                    let sy2 = st.y0.max(st.y1).clamp(0, st.height);
                    if sx2 - sx1 >= 10 && sy2 - sy1 >= 10 {
                        st.status = "ok".to_string();
                        st.selected_local = Some([sx1, sy1, sx2, sy2]);
                    } else {
                        st.status = "too_small".to_string();
                        st.selected_local = None;
                    }
                    let _ = DestroyWindow(hwnd);
                }
                LRESULT(0)
            }
            WM_RBUTTONDOWN => {
                if st.dragging {
                    let _ = ReleaseCapture();
                }
                st.status = "cancelled".to_string();
                st.selected_local = None;
                let _ = DestroyWindow(hwnd);
                LRESULT(0)
            }
            WM_KEYDOWN => {
                if wparam.0 == VK_ESCAPE.0 as usize {
                    if st.dragging {
                        let _ = ReleaseCapture();
                    }
                    st.status = "cancelled".to_string();
                    st.selected_local = None;
                    let _ = DestroyWindow(hwnd);
                }
                LRESULT(0)
            }
            WM_DESTROY => {
                PostQuitMessage(0);
                LRESULT(0)
            }
            _ => DefWindowProcW(hwnd, msg, wparam, lparam),
        }
    }

    pub fn pick_screen_region() -> PickRegionResult {
        let lock = PICK_LOCK.get_or_init(|| Mutex::new(()));
        let _guard = lock.lock().unwrap_or_else(|e| e.into_inner());
        let _dpi = DpiGuard::enter();

        thread::sleep(Duration::from_millis(80));

        let desktop = match capture_virtual_desktop() {
            Ok(d) => d,
            Err(e) => return PickRegionResult::error(e),
        };

        let mut dim_bgra = desktop.bgra.clone();
        for px in dim_bgra.chunks_exact_mut(4) {
            px[0] = ((px[0] as u16 * 140) >> 8) as u8;
            px[1] = ((px[1] as u16 * 140) >> 8) as u8;
            px[2] = ((px[2] as u16 * 140) >> 8) as u8;
        }

        let (pm_left, pm_top, pm_w) = unsafe {
            let hmon = MonitorFromPoint(POINT { x: 0, y: 0 }, MONITOR_DEFAULTTOPRIMARY);
            let mut mi: MONITORINFO = zeroed();
            mi.cbSize = size_of::<MONITORINFO>() as u32;
            if GetMonitorInfoW(hmon, &mut mi).as_bool() {
                (
                    mi.rcMonitor.left - desktop.origin_x,
                    mi.rcMonitor.top - desktop.origin_y,
                    mi.rcMonitor.right - mi.rcMonitor.left,
                )
            } else {
                (0, 0, desktop.width)
            }
        };
        let cx = pm_left + pm_w / 2;
        let bar_rect = RECT { left: cx - 310, top: pm_top + 14, right: cx + 310, bottom: pm_top + 56 };
        let cancel_rect = RECT { left: cx + 218, top: pm_top + 21, right: cx + 298, bottom: pm_top + 49 };

        let (orig_bmp, dim_bmp) = unsafe {
            let screen_dc = GetDC(None);
            let o = MemBitmap::from_top_down_bgra(screen_dc, desktop.width, desktop.height, &desktop.bgra);
            let d = MemBitmap::from_top_down_bgra(screen_dc, desktop.width, desktop.height, &dim_bgra);
            ReleaseDC(None, screen_dc);
            match (o, d) {
                (Some(o), Some(d)) => (o, d),
                _ => return PickRegionResult::error("无法创建框选遮罩位图"),
            }
        };
        drop(dim_bgra);

        let mut state = Box::new(PickerState {
            width: desktop.width,
            height: desktop.height,
            orig_bmp,
            dim_bmp,
            bar_rect,
            cancel_rect,
            dragging: false,
            x0: 0,
            y0: 0,
            x1: 0,
            y1: 0,
            status: "cancelled".to_string(),
            selected_local: None,
        });

        unsafe {
            let hinst = GetModuleHandleW(None).unwrap_or_default();
            let wc = WNDCLASSW {
                lpfnWndProc: Some(picker_wnd_proc),
                hInstance: hinst.into(),
                hCursor: LoadCursorW(None, IDC_CROSS).unwrap_or_default(),
                lpszClassName: CLASS_NAME,
                ..zeroed()
            };
            let _ = RegisterClassW(&wc);

            let hwnd = match CreateWindowExW(
                WS_EX_TOPMOST | WS_EX_TOOLWINDOW,
                CLASS_NAME,
                w!("KotoDeck Screen Picker"),
                WS_POPUP | WS_VISIBLE,
                desktop.origin_x,
                desktop.origin_y,
                desktop.width,
                desktop.height,
                None,
                None,
                Some(hinst.into()),
                None,
            ) {
                Ok(h) => h,
                Err(e) => return PickRegionResult::error(format!("创建框选遮罩窗口失败：{}", e)),
            };

            SetWindowLongPtrW(hwnd, GWLP_USERDATA, (&mut *state as *mut PickerState) as isize);
            let _ = ShowWindow(hwnd, SW_SHOW);
            let _ = SetForegroundWindow(hwnd);
            let _ = SetFocus(Some(hwnd));
            let _ = InvalidateRect(Some(hwnd), None, false);

            let mut msg: MSG = zeroed();
            while GetMessageW(&mut msg, None, 0, 0).as_bool() {
                let _ = TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }

        if state.status == "too_small" {
            return PickRegionResult {
                status: "too_small".to_string(),
                bbox: None,
                image_b64: None,
                reason: "框选区域过小（需至少 10×10 像素），请按住鼠标左键拖出一个矩形区域".to_string(),
            };
        }
        let Some([lx1, ly1, lx2, ly2]) = state.selected_local else {
            return PickRegionResult {
                status: "cancelled".to_string(),
                bbox: None,
                image_b64: None,
                reason: "已取消框选截屏".to_string(),
            };
        };

        let png = match encode_bgra_rect_to_png(
            &desktop.bgra,
            desktop.width as usize,
            lx1 as usize,
            ly1 as usize,
            (lx2 - lx1) as usize,
            (ly2 - ly1) as usize,
        ) {
            Ok(bytes) => bytes,
            Err(e) => return PickRegionResult::error(e),
        };

        PickRegionResult {
            status: "ok".to_string(),
            bbox: Some([lx1 + desktop.origin_x, ly1 + desktop.origin_y, lx2 + desktop.origin_x, ly2 + desktop.origin_y]),
            image_b64: Some(B64.encode(png)),
            reason: String::new(),
        }
    }
}

#[cfg(not(target_os = "windows"))]
mod imp {
    use super::PickRegionResult;

    pub fn pick_screen_region() -> PickRegionResult {
        PickRegionResult::error("当前系统不支持 Windows 原生框选截屏")
    }
}

pub use imp::pick_screen_region;
