use serde::{Deserialize, Serialize};
use std::collections::HashMap;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OcrLine {
    pub text: String,
    #[serde(rename = "box")]
    pub bbox: [i32; 4],
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OcrResultItem {
    pub text: String,
    pub lines: Vec<OcrLine>,
    pub error: String,
    pub lang: String,
    pub available_langs: Vec<String>,
}

impl OcrResultItem {
    fn error_item(err: impl Into<String>, lang: String, available_langs: Vec<String>) -> Self {
        Self {
            text: String::new(),
            lines: Vec::new(),
            error: err.into(),
            lang,
            available_langs,
        }
    }
}

fn lang_candidates(preferred_lang: &str) -> &'static [&'static str] {
    match preferred_lang.trim().to_ascii_lowercase().as_str() {
        "ja" | "jp" | "ja-jp" => &["ja-JP", "en-US", "en-GB", "ko-KR"],
        "ko" | "kr" | "ko-kr" => &["ko-KR", "en-US", "en-GB", "ja-JP"],
        "zh" | "zh-cn" | "zh-hans" | "zh-hans-cn" => &["zh-Hans-CN", "zh-Hant-TW", "en-US", "en-GB"],
        _ => &["en-US", "en-GB", "ja-JP", "ko-KR"],
    }
}

#[cfg(target_os = "windows")]
mod imp {
    use super::*;
    use std::path::Path;
    use windows::Graphics::Imaging::BitmapDecoder;
    use windows::Media::Ocr::OcrEngine;
    use windows::Storage::Streams::{DataWriter, InMemoryRandomAccessStream};
    use windows::Win32::System::Com::{CoInitializeEx, CoUninitialize, COINIT_MULTITHREADED};

    struct ComGuard(bool);

    impl ComGuard {
        fn init() -> Self {
            let hr = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED) };
            Self(hr.is_ok())
        }
    }

    impl Drop for ComGuard {
        fn drop(&mut self) {
            if self.0 {
                unsafe { CoUninitialize() };
            }
        }
    }

    fn create_engine(preferred_lang: &str) -> (Option<OcrEngine>, String, Vec<String>) {
        let mut avail_tags = Vec::new();
        let mut engine: Option<OcrEngine> = None;
        let mut used_tag = String::new();

        if let Ok(langs) = OcrEngine::AvailableRecognizerLanguages() {
            let count = langs.Size().unwrap_or(0);
            let mut lang_objs = Vec::with_capacity(count as usize);
            for i in 0..count {
                if let Ok(lang) = langs.GetAt(i) {
                    if let Ok(tag) = lang.LanguageTag() {
                        let tag_str = tag.to_string();
                        avail_tags.push(tag_str.clone());
                        lang_objs.push((tag_str, lang));
                    }
                }
            }
            for pref in lang_candidates(preferred_lang) {
                if let Some((tag_str, lang)) = lang_objs
                    .iter()
                    .find(|(t, _)| t.eq_ignore_ascii_case(pref))
                {
                    if let Ok(eng) = OcrEngine::TryCreateFromLanguage(lang) {
                        used_tag = tag_str.clone();
                        engine = Some(eng);
                        break;
                    }
                }
            }
        }

        if engine.is_none() {
            if let Ok(eng) = OcrEngine::TryCreateFromUserProfileLanguages() {
                if let Ok(lang) = eng.RecognizerLanguage() {
                    if let Ok(tag) = lang.LanguageTag() {
                        used_tag = tag.to_string();
                    }
                }
                engine = Some(eng);
            }
        }

        (engine, used_tag, avail_tags)
    }

    fn recognize_bytes_with_engine(
        engine: &OcrEngine,
        bytes: &[u8],
        used_tag: &str,
        avail_tags: &[String],
    ) -> OcrResultItem {
        let run = || -> windows::core::Result<(String, Vec<OcrLine>)> {
            let stream = InMemoryRandomAccessStream::new()?;
            let writer = DataWriter::CreateDataWriter(&stream)?;
            writer.WriteBytes(bytes)?;
            writer.StoreAsync()?.join()?;
            let _ = writer.DetachStream()?;
            stream.Seek(0)?;

            let decoder = BitmapDecoder::CreateAsync(&stream)?.join()?;
            let bitmap = decoder.GetSoftwareBitmapAsync()?.join()?;
            let res = engine.RecognizeAsync(&bitmap)?.join()?;
            let full_text = res.Text()?.to_string();

            let mut out_lines = Vec::new();
            let lines = res.Lines()?;
            let line_count = lines.Size()?;
            for li in 0..line_count {
                let ln = lines.GetAt(li)?;
                let line_text = ln.Text()?.to_string();
                let words = ln.Words()?;
                let word_count = words.Size()?;
                let mut min_x = f32::INFINITY;
                let mut min_y = f32::INFINITY;
                let mut max_x = 0.0_f32;
                let mut max_y = 0.0_f32;
                for wi in 0..word_count {
                    let w = words.GetAt(wi)?;
                    let r = w.BoundingRect()?;
                    if r.X < min_x {
                        min_x = r.X;
                    }
                    if r.Y < min_y {
                        min_y = r.Y;
                    }
                    if r.X + r.Width > max_x {
                        max_x = r.X + r.Width;
                    }
                    if r.Y + r.Height > max_y {
                        max_y = r.Y + r.Height;
                    }
                }
                if max_x > min_x && max_y > min_y {
                    out_lines.push(OcrLine {
                        text: line_text,
                        bbox: [
                            min_x.floor() as i32,
                            min_y.floor() as i32,
                            (max_x - min_x).ceil() as i32,
                            (max_y - min_y).ceil() as i32,
                        ],
                    });
                }
            }
            Ok((full_text, out_lines))
        };

        match run() {
            Ok((text, lines)) => OcrResultItem {
                text,
                lines,
                error: String::new(),
                lang: used_tag.to_string(),
                available_langs: avail_tags.to_vec(),
            },
            Err(e) => OcrResultItem::error_item(
                e.message().to_string(),
                used_tag.to_string(),
                avail_tags.to_vec(),
            ),
        }
    }

    pub fn ocr_image_bytes(bytes: &[u8], preferred_lang: &str) -> OcrResultItem {
        let _com = ComGuard::init();
        let (engine_opt, used_tag, avail_tags) = create_engine(preferred_lang);
        let Some(engine) = engine_opt else {
            return OcrResultItem::error_item(
                "系统未安装可用的 Windows OCR 语言包，请在 Windows 设置中安装语言包或改用大模型识图",
                used_tag,
                avail_tags,
            );
        };
        recognize_bytes_with_engine(&engine, bytes, &used_tag, &avail_tags)
    }

    pub fn ocr_image_files(
        paths: &[String],
        preferred_lang: &str,
    ) -> HashMap<String, OcrResultItem> {
        let mut out = HashMap::with_capacity(paths.len());
        if paths.is_empty() {
            return out;
        }
        let _com = ComGuard::init();
        let (engine_opt, used_tag, avail_tags) = create_engine(preferred_lang);
        let Some(engine) = engine_opt else {
            for p in paths {
                out.insert(
                    p.clone(),
                    OcrResultItem::error_item(
                        "系统未安装可用的 Windows OCR 语言包，请在 Windows 设置中安装语言包或改用大模型识图",
                        used_tag.clone(),
                        avail_tags.clone(),
                    ),
                );
            }
            return out;
        };

        for p in paths {
            let item = match std::fs::read(Path::new(p)) {
                Ok(bytes) => recognize_bytes_with_engine(&engine, &bytes, &used_tag, &avail_tags),
                Err(e) => OcrResultItem::error_item(
                    format!("读取图片失败：{}", e),
                    used_tag.clone(),
                    avail_tags.clone(),
                ),
            };
            out.insert(p.clone(), item);
        }
        out
    }
}

#[cfg(not(target_os = "windows"))]
mod imp {
    use super::*;

    pub fn ocr_image_bytes(_bytes: &[u8], _preferred_lang: &str) -> OcrResultItem {
        OcrResultItem::error_item(
            "当前系统不支持 Windows WinRT 离线 OCR",
            String::new(),
            Vec::new(),
        )
    }

    pub fn ocr_image_files(
        paths: &[String],
        _preferred_lang: &str,
    ) -> HashMap<String, OcrResultItem> {
        paths
            .iter()
            .map(|p| {
                (
                    p.clone(),
                    OcrResultItem::error_item(
                        "当前系统不支持 Windows WinRT 离线 OCR",
                        String::new(),
                        Vec::new(),
                    ),
                )
            })
            .collect()
    }
}

pub use imp::{ocr_image_bytes, ocr_image_files};

#[cfg(all(test, target_os = "windows"))]
mod tests {
    use super::*;

    #[test]
    fn winrt_ocr_initializes_and_handles_blank_png() {
        let mut png_bytes = Vec::new();
        {
            let mut encoder = png::Encoder::new(&mut png_bytes, 64, 32);
            encoder.set_color(png::ColorType::Rgb);
            encoder.set_depth(png::BitDepth::Eight);
            let mut writer = encoder.write_header().unwrap();
            writer.write_image_data(&vec![255u8; 64 * 32 * 3]).unwrap();
        }
        let res = ocr_image_bytes(&png_bytes, "auto");
        assert!(res.error.is_empty(), "unexpected WinRT OCR error: {}", res.error);
        assert!(!res.available_langs.is_empty());
    }
}
