//! Batch-decompress ordinary Kraken blocks for the offline reference builder.
use oozextract::Extractor;
use std::io::{self, Read, Write};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    let mut decoder = Extractor::new();
    let mut header = [0u8; 8];
    loop {
        input.read_exact(&mut header)?;
        if header == [0; 8] {
            break;
        }
        let packed = u32::from_le_bytes(header[..4].try_into()?) as usize;
        let size = u32::from_le_bytes(header[4..].try_into()?) as usize;
        if !(1..=131072).contains(&packed) || !(1..=65536).contains(&size) {
            return Err("invalid block length".into());
        }
        let mut data = vec![0; packed];
        input.read_exact(&mut data)?;
        let mut raw = vec![0; size];
        if decoder.read_from_slice(&data, &mut raw)? != size {
            return Err("incomplete block".into());
        }
        output.write_all(&raw)?;
    }
    output.flush()?;
    Ok(())
}
