use std::env;
use std::fmt;
use std::fs::File;
use std::io::{self, BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::Instant;

const HEADER: &[u8] = b"id,type,name,category,price,manufacturer\r\n";
const DEFAULT_RECORD_PATH: &str = "/catalog/products/product";

#[cfg(windows)]
mod peak_memory {
    use std::ffi::c_void;

    #[repr(C)]
    #[derive(Default)]
    struct ProcessMemoryCounters {
        cb: u32,
        page_fault_count: u32,
        peak_working_set_size: usize,
        working_set_size: usize,
        quota_peak_paged_pool_usage: usize,
        quota_paged_pool_usage: usize,
        quota_peak_non_paged_pool_usage: usize,
        quota_non_paged_pool_usage: usize,
        pagefile_usage: usize,
        peak_pagefile_usage: usize,
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn GetCurrentProcess() -> *mut c_void;
    }

    #[link(name = "psapi")]
    extern "system" {
        fn GetProcessMemoryInfo(
            process: *mut c_void,
            counters: *mut ProcessMemoryCounters,
            cb: u32,
        ) -> i32;
    }

    pub fn peak_bytes() -> Option<u64> {
        let mut counters = ProcessMemoryCounters::default();
        counters.cb = std::mem::size_of::<ProcessMemoryCounters>() as u32;
        let ok = unsafe { GetProcessMemoryInfo(GetCurrentProcess(), &mut counters, counters.cb) };
        if ok == 0 {
            None
        } else {
            Some(counters.peak_working_set_size as u64)
        }
    }

    pub fn source() -> &'static str {
        "PeakWorkingSetSize"
    }
}

#[cfg(target_os = "linux")]
mod peak_memory {
    pub fn peak_bytes() -> Option<u64> {
        let status = std::fs::read_to_string("/proc/self/status").ok()?;
        for line in status.lines() {
            if let Some(rest) = line.strip_prefix("VmHWM:") {
                let kib: u64 = rest.split_whitespace().next()?.parse().ok()?;
                return Some(kib * 1024);
            }
        }
        None
    }

    pub fn source() -> &'static str {
        "VmHWM"
    }
}

#[cfg(not(any(windows, target_os = "linux")))]
mod peak_memory {
    pub fn peak_bytes() -> Option<u64> {
        None
    }

    pub fn source() -> &'static str {
        "unavailable"
    }
}

#[derive(Debug)]
struct ExtractError {
    message: String,
}

impl ExtractError {
    fn new(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
        }
    }

    fn xml(offset: u64, message: impl AsRef<str>) -> Self {
        Self::new(format!(
            "malformed XML at byte {}: {}",
            offset,
            message.as_ref()
        ))
    }
}

impl fmt::Display for ExtractError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

struct Args {
    source: PathBuf,
    output: PathBuf,
    record_path: String,
    stats: bool,
}

struct Stats {
    records: u64,
    bytes_read: u64,
    output_bytes: u64,
    elapsed_seconds: f64,
    records_per_second: f64,
    peak_memory_bytes: Option<u64>,
    peak_memory_source: &'static str,
}

impl Stats {
    fn to_json(&self) -> String {
        let peak = match self.peak_memory_bytes {
            Some(value) => value.to_string(),
            None => "null".to_string(),
        };
        format!(
            concat!(
                "{{\"records\":{},\"bytes_read\":{},\"output_bytes\":{},",
                "\"elapsed_seconds\":{:.6},\"records_per_second\":{:.1},",
                "\"peak_memory_bytes\":{},\"peak_memory_source\":\"{}\"}}"
            ),
            self.records,
            self.bytes_read,
            self.output_bytes,
            self.elapsed_seconds,
            self.records_per_second,
            peak,
            self.peak_memory_source
        )
    }
}

struct Scanner {
    reader: BufReader<File>,
    offset: u64,
}

impl Scanner {
    fn new(file: File) -> Self {
        Self {
            reader: BufReader::with_capacity(1 << 20, file),
            offset: 0,
        }
    }

    fn read_byte(&mut self) -> Result<Option<u8>, ExtractError> {
        let byte = {
            let buf = self.reader.fill_buf().map_err(|err| {
                ExtractError::new(format!("read error at byte {}: {}", self.offset, err))
            })?;
            buf.first().copied()
        };
        if byte.is_some() {
            self.reader.consume(1);
            self.offset += 1;
        }
        Ok(byte)
    }

    fn read_text_until_lt(&mut self, out: &mut Vec<u8>) -> Result<bool, ExtractError> {
        out.clear();
        let read = self
            .reader
            .read_until(b'<', out)
            .map_err(|err| ExtractError::new(format!("read error at byte {}: {}", self.offset, err)))?;
        self.offset += read as u64;
        if read == 0 {
            return Ok(false);
        }
        if out.last() == Some(&b'<') {
            out.pop();
            Ok(true)
        } else {
            Ok(false)
        }
    }

    fn read_tag_into(&mut self, out: &mut Vec<u8>, quote_aware: bool) -> Result<(), ExtractError> {
        let mut quote = 0u8;
        loop {
            let (consumed, done) = {
                let buf = self.reader.fill_buf().map_err(|err| {
                    ExtractError::new(format!("read error at byte {}: {}", self.offset, err))
                })?;
                if buf.is_empty() {
                    return Err(ExtractError::xml(
                        self.offset,
                        "unexpected end of file inside a tag",
                    ));
                }
                let mut index = 0usize;
                let mut found = false;
                while index < buf.len() {
                    let byte = buf[index];
                    if quote_aware {
                        if quote != 0 {
                            if byte == quote {
                                quote = 0;
                            }
                        } else if byte == b'"' || byte == b'\'' {
                            quote = byte;
                        } else if byte == b'>' {
                            found = true;
                            break;
                        }
                    } else if byte == b'>' {
                        found = true;
                        break;
                    }
                    index += 1;
                }
                out.extend_from_slice(&buf[..index]);
                (if found { index + 1 } else { index }, found)
            };
            self.reader.consume(consumed);
            self.offset += consumed as u64;
            if done {
                return Ok(());
            }
        }
    }

    fn skip_until(&mut self, pattern: &[u8]) -> Result<(), ExtractError> {
        let mut window: Vec<u8> = Vec::with_capacity(pattern.len());
        loop {
            let byte = match self.read_byte()? {
                Some(byte) => byte,
                None => {
                    return Err(ExtractError::xml(
                        self.offset,
                        format!(
                            "unexpected end of file while looking for {:?}",
                            String::from_utf8_lossy(pattern)
                        ),
                    ))
                }
            };
            window.push(byte);
            if window.len() > pattern.len() {
                window.remove(0);
            }
            if window.as_slice() == pattern {
                return Ok(());
            }
        }
    }

    fn read_until_pattern(&mut self, pattern: &[u8], out: &mut Vec<u8>) -> Result<(), ExtractError> {
        loop {
            let byte = match self.read_byte()? {
                Some(byte) => byte,
                None => {
                    return Err(ExtractError::xml(
                        self.offset,
                        format!(
                            "unexpected end of file while looking for {:?}",
                            String::from_utf8_lossy(pattern)
                        ),
                    ))
                }
            };
            out.push(byte);
            if out.len() >= pattern.len() && out.ends_with(pattern) {
                out.truncate(out.len() - pattern.len());
                return Ok(());
            }
        }
    }
}

struct CountingWriter<W: Write> {
    inner: W,
    bytes: u64,
}

impl<W: Write> CountingWriter<W> {
    fn new(inner: W) -> Self {
        Self { inner, bytes: 0 }
    }
}

impl<W: Write> Write for CountingWriter<W> {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        let written = self.inner.write(buf)?;
        self.bytes += written as u64;
        Ok(written)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.inner.flush()
    }
}

fn push_utf8(bytes: &[u8], out: &mut String) -> Result<(), String> {
    let text = std::str::from_utf8(bytes).map_err(|_| "invalid UTF-8 in XML text".to_string())?;
    out.push_str(text);
    Ok(())
}

fn decode_entities_into(bytes: &[u8], out: &mut String) -> Result<(), String> {
    let mut position = 0usize;
    while let Some(relative) = bytes[position..].iter().position(|&byte| byte == b'&') {
        let amp = position + relative;
        if amp > position {
            push_utf8(&bytes[position..amp], out)?;
        }
        let rest = &bytes[amp + 1..];
        let semi_relative = rest
            .iter()
            .take(16)
            .position(|&byte| byte == b';')
            .ok_or_else(|| "malformed XML entity reference".to_string())?;
        let semi = amp + 1 + semi_relative;
        let entity = &bytes[amp + 1..semi];
        match entity {
            b"amp" => out.push('&'),
            b"lt" => out.push('<'),
            b"gt" => out.push('>'),
            b"quot" => out.push('"'),
            b"apos" => out.push('\''),
            _ if entity.starts_with(b"#x") || entity.starts_with(b"#X") => {
                let value = u32::from_str_radix(
                    std::str::from_utf8(&entity[2..]).map_err(|_| "malformed character reference")?,
                    16,
                )
                .map_err(|_| "malformed character reference".to_string())?;
                let ch = char::from_u32(value)
                    .filter(|&ch| ch != '\0')
                    .ok_or_else(|| "invalid character reference".to_string())?;
                out.push(ch);
            }
            _ if entity.starts_with(b"#") => {
                let value = std::str::from_utf8(&entity[1..])
                    .map_err(|_| "malformed character reference")?
                    .parse::<u32>()
                    .map_err(|_| "malformed character reference".to_string())?;
                let ch = char::from_u32(value)
                    .filter(|&ch| ch != '\0')
                    .ok_or_else(|| "invalid character reference".to_string())?;
                out.push(ch);
            }
            _ => {
                return Err(format!(
                    "unknown entity reference '&{};'",
                    String::from_utf8_lossy(entity)
                ))
            }
        }
        position = semi + 1;
    }
    if position < bytes.len() {
        push_utf8(&bytes[position..], out)?;
    }
    Ok(())
}

fn normalize_into(raw: &str, out: &mut String) {
    out.clear();
    let mut first = true;
    for part in raw.split_whitespace() {
        if !first {
            out.push(' ');
        }
        out.push_str(part);
        first = false;
    }
}

fn is_numeric_literal(text: &str) -> bool {
    let bytes = text.as_bytes();
    let mut index = 0usize;
    if index < bytes.len() && (bytes[index] == b'+' || bytes[index] == b'-') {
        index += 1;
    }
    let mut digits = 0usize;
    while index < bytes.len() && bytes[index].is_ascii_digit() {
        index += 1;
        digits += 1;
    }
    if index < bytes.len() && bytes[index] == b'.' {
        index += 1;
        while index < bytes.len() && bytes[index].is_ascii_digit() {
            index += 1;
            digits += 1;
        }
    }
    if digits == 0 {
        return false;
    }
    if index < bytes.len() && (bytes[index] == b'e' || bytes[index] == b'E') {
        index += 1;
        if index < bytes.len() && (bytes[index] == b'+' || bytes[index] == b'-') {
            index += 1;
        }
        let exponent_start = index;
        while index < bytes.len() && bytes[index].is_ascii_digit() {
            index += 1;
        }
        if index == exponent_start {
            return false;
        }
    }
    index == bytes.len()
}

fn format_python_float(value: f64, out: &mut String) {
    use std::fmt::Write as _;
    out.clear();
    let _ = write!(out, "{}", value);
    if !out
        .bytes()
        .any(|byte| matches!(byte, b'.' | b'e' | b'E' | b'n' | b'i' | b'N' | b'I'))
    {
        out.push_str(".0");
    }
}

fn write_csv_field(out: &mut Vec<u8>, field: &str) {
    let needs_quotes = field
        .bytes()
        .any(|byte| matches!(byte, b',' | b'"' | b'\r' | b'\n'));
    if !needs_quotes {
        out.extend_from_slice(field.as_bytes());
        return;
    }
    out.push(b'"');
    for byte in field.bytes() {
        if byte == b'"' {
            out.push(b'"');
        }
        out.push(byte);
    }
    out.push(b'"');
}

fn process_captured_text(
    bytes: &[u8],
    raw: bool,
    capture: Option<(usize, usize)>,
    in_record: bool,
    raw_buf: &mut String,
    offset: u64,
) -> Result<(), ExtractError> {
    if bytes.is_empty() || capture.is_none() || !in_record {
        return Ok(());
    }
    if raw {
        let text = std::str::from_utf8(bytes)
            .map_err(|_| ExtractError::xml(offset, "invalid UTF-8 in CDATA"))?;
        raw_buf.push_str(text);
    } else {
        decode_entities_into(bytes, raw_buf)
            .map_err(|message| ExtractError::xml(offset, message))?;
    }
    Ok(())
}

fn parse_record_path(path: &str) -> Result<Vec<String>, ExtractError> {
    if !path.starts_with('/') || path.starts_with("//") {
        return Err(ExtractError::new(format!(
            "record path {:?} must be a root-anchored simple path",
            path
        )));
    }
    let segments: Vec<&str> = path[1..].split('/').collect();
    if segments.is_empty()
        || segments
            .iter()
            .any(|segment| segment.is_empty() || segment.contains(['*', '[', ']', '(', ')']))
    {
        return Err(ExtractError::new(format!(
            "record path {:?} must be a root-anchored simple path",
            path
        )));
    }
    Ok(segments.into_iter().map(str::to_string).collect())
}

fn temp_output_path(output: &Path) -> PathBuf {
    let mut name = output.as_os_str().to_os_string();
    name.push(format!(".native-spike.tmp-{}", std::process::id()));
    PathBuf::from(name)
}

fn extract<W: Write>(
    args: &Args,
    file: File,
    writer: &mut W,
) -> Result<(u64, u64), ExtractError> {
    let record_segments = parse_record_path(&args.record_path)?;
    let record_last = record_segments
        .last()
        .ok_or_else(|| ExtractError::new("record path must not be empty"))?;

    writer
        .write_all(HEADER)
        .map_err(|err| ExtractError::new(format!("write error: {}", err)))?;

    let mut scanner = Scanner::new(file);
    let mut tag_buf: Vec<u8> = Vec::with_capacity(256);
    let mut text_buf: Vec<u8> = Vec::with_capacity(4096);
    let mut cdata_buf: Vec<u8> = Vec::new();
    let mut raw_buf = String::new();
    let mut decoded_buf = String::new();
    let mut row_buf: Vec<u8> = Vec::with_capacity(256);

    let mut stack: Vec<String> = Vec::with_capacity(16);
    let mut pool: Vec<String> = Vec::new();
    let mut fields: [String; 6] = std::array::from_fn(|_| String::new());
    let mut capture: Option<(usize, usize)> = None;
    let mut in_record = false;
    let mut record_depth = 0usize;
    let mut records = 0u64;

    loop {
        let has_tag = scanner.read_text_until_lt(&mut text_buf)?;
        if !text_buf.is_empty() {
            process_captured_text(
                &text_buf,
                false,
                capture,
                in_record,
                &mut raw_buf,
                scanner.offset,
            )?;
        }
        if !has_tag {
            break;
        }

        let first = scanner
            .read_byte()?
            .ok_or_else(|| ExtractError::xml(scanner.offset, "unexpected end of file after '<'"))?;

        match first {
            b'?' => {
                scanner.skip_until(b"?>")?;
                continue;
            }
            b'!' => {
                let next = scanner.read_byte()?.ok_or_else(|| {
                    ExtractError::xml(scanner.offset, "unexpected end of file after '<!'")
                })?;
                match next {
                    b'-' => {
                        let second = scanner.read_byte()?.ok_or_else(|| {
                            ExtractError::xml(scanner.offset, "unexpected end of file in comment")
                        })?;
                        if second != b'-' {
                            return Err(ExtractError::xml(
                                scanner.offset,
                                "malformed comment opener",
                            ));
                        }
                        scanner.skip_until(b"-->")?;
                    }
                    b'[' => {
                        let mut prefix = [0u8; 6];
                        for slot in &mut prefix {
                            *slot = scanner.read_byte()?.ok_or_else(|| {
                                ExtractError::xml(
                                    scanner.offset,
                                    "unexpected end of file in CDATA opener",
                                )
                            })?;
                        }
                        if &prefix != b"CDATA[" {
                            return Err(ExtractError::xml(
                                scanner.offset,
                                "unsupported declaration after '<!'",
                            ));
                        }
                        cdata_buf.clear();
                        scanner.read_until_pattern(b"]]>", &mut cdata_buf)?;
                        process_captured_text(
                            &cdata_buf,
                            true,
                            capture,
                            in_record,
                            &mut raw_buf,
                            scanner.offset,
                        )?;
                    }
                    _ => {
                        return Err(ExtractError::new(
                            "DTD/entity declarations are not supported by this spike",
                        ));
                    }
                }
                continue;
            }
            b'/' => {
                tag_buf.clear();
                scanner.read_tag_into(&mut tag_buf, false)?;
                let mut end = tag_buf.len();
                while end > 0 && tag_buf[end - 1].is_ascii_whitespace() {
                    end -= 1;
                }
                let name_bytes = &tag_buf[..end];
                if name_bytes.is_empty()
                    || name_bytes
                        .iter()
                        .any(|byte| byte.is_ascii_whitespace() || matches!(byte, b'<' | b'>' | b'/' | b'='))
                {
                    return Err(ExtractError::xml(
                        scanner.offset,
                        "malformed closing tag",
                    ));
                }
                let name = std::str::from_utf8(name_bytes)
                    .map_err(|_| ExtractError::xml(scanner.offset, "invalid UTF-8 in closing tag"))?;
                match stack.last() {
                    Some(top) if top.as_str() == name => {
                        if let Some((field_index, target_depth)) = capture {
                            if stack.len() == target_depth {
                                normalize_into(&raw_buf, &mut fields[field_index]);
                                if field_index == 4 {
                                    if !is_numeric_literal(&fields[4]) {
                                        return Err(ExtractError::new(format!(
                                            "field \"price\" value {:?} is not a decimal number",
                                            fields[4]
                                        )));
                                    }
                                    let value: f64 = fields[4].parse().map_err(|_| {
                                        ExtractError::new(format!(
                                            "field \"price\" value {:?} is not a decimal number",
                                            fields[4]
                                        ))
                                    })?;
                                    format_python_float(value, &mut fields[4]);
                                }
                                capture = None;
                            }
                        }
                        let popped = stack.pop().expect("stack checked non-empty");
                        pool.push(popped);
                        if in_record && stack.len() < record_depth {
                            row_buf.clear();
                            for (index, field) in fields.iter().enumerate() {
                                if index > 0 {
                                    row_buf.push(b',');
                                }
                                write_csv_field(&mut row_buf, field);
                            }
                            row_buf.extend_from_slice(b"\r\n");
                            writer.write_all(&row_buf).map_err(|err| {
                                ExtractError::new(format!("write error: {}", err))
                            })?;
                            records += 1;
                            in_record = false;
                            capture = None;
                        }
                    }
                    Some(top) => {
                        return Err(ExtractError::xml(
                            scanner.offset,
                            format!(
                                "mismatched closing tag: expected </{}>, found </{}>",
                                top, name
                            ),
                        ));
                    }
                    None => {
                        return Err(ExtractError::xml(
                            scanner.offset,
                            format!("unexpected closing tag </{}>", name),
                        ));
                    }
                }
                continue;
            }
            _ => {}
        }

        tag_buf.clear();
        tag_buf.push(first);
        scanner.read_tag_into(&mut tag_buf, true)?;

        let mut end = tag_buf.len();
        while end > 0 && tag_buf[end - 1].is_ascii_whitespace() {
            end -= 1;
        }
        let self_closing = end > 0 && tag_buf[end - 1] == b'/';
        if self_closing {
            end -= 1;
            while end > 0 && tag_buf[end - 1].is_ascii_whitespace() {
                end -= 1;
            }
        }
        let tag = &tag_buf[..end];
        if tag.is_empty() {
            return Err(ExtractError::xml(scanner.offset, "empty start tag"));
        }
        let mut name_end = 0usize;
        while name_end < tag.len() && !tag[name_end].is_ascii_whitespace() {
            name_end += 1;
        }
        let name_bytes = &tag[..name_end];
        if name_bytes.is_empty()
            || name_bytes
                .iter()
                .any(|byte| matches!(byte, b'<' | b'>' | b'/' | b'=' | b'"' | b'\''))
        {
            return Err(ExtractError::xml(
                scanner.offset,
                "malformed element name in start tag",
            ));
        }
        let name = std::str::from_utf8(name_bytes)
            .map_err(|_| ExtractError::xml(scanner.offset, "invalid UTF-8 in element name"))?;

        let next_depth = stack.len() + 1;
        let is_record = next_depth == record_segments.len()
            && stack
                .iter()
                .zip(record_segments.iter())
                .all(|(stack_name, segment)| stack_name == segment)
            && name == record_last.as_str();

        if is_record {
            for field in &mut fields {
                field.clear();
            }
            capture = None;
        }

        let mut position = name_end;
        while position < tag.len() {
            while position < tag.len() && tag[position].is_ascii_whitespace() {
                position += 1;
            }
            if position >= tag.len() {
                break;
            }
            let attr_name_start = position;
            while position < tag.len()
                && !tag[position].is_ascii_whitespace()
                && tag[position] != b'='
            {
                position += 1;
            }
            let attr_name = &tag[attr_name_start..position];
            if attr_name.is_empty() {
                return Err(ExtractError::xml(scanner.offset, "malformed attribute name"));
            }
            while position < tag.len() && tag[position].is_ascii_whitespace() {
                position += 1;
            }
            if position >= tag.len() || tag[position] != b'=' {
                return Err(ExtractError::xml(
                    scanner.offset,
                    "expected '=' after attribute name",
                ));
            }
            position += 1;
            while position < tag.len() && tag[position].is_ascii_whitespace() {
                position += 1;
            }
            if position >= tag.len() {
                return Err(ExtractError::xml(
                    scanner.offset,
                    "missing attribute value",
                ));
            }
            let quote = tag[position];
            if quote != b'"' && quote != b'\'' {
                return Err(ExtractError::xml(
                    scanner.offset,
                    "attribute value must be quoted",
                ));
            }
            position += 1;
            let value_start = position;
            while position < tag.len() && tag[position] != quote {
                position += 1;
            }
            if position >= tag.len() {
                return Err(ExtractError::xml(
                    scanner.offset,
                    "unterminated attribute value",
                ));
            }
            let value = &tag[value_start..position];
            position += 1;
            if is_record && (attr_name == b"id" || attr_name == b"type") {
                let field_index = if attr_name == b"id" { 0 } else { 1 };
                decoded_buf.clear();
                decode_entities_into(value, &mut decoded_buf)
                    .map_err(|message| ExtractError::xml(scanner.offset, message))?;
                normalize_into(&decoded_buf, &mut fields[field_index]);
            }
        }

        let mut stack_name = pool.pop().unwrap_or_default();
        stack_name.clear();
        stack_name.push_str(name);
        stack.push(stack_name);

        if is_record {
            record_depth = stack.len();
            in_record = true;
        } else if in_record && capture.is_none() && stack.len() > record_depth {
            let relative_depth = stack.len() - record_depth;
            let top = stack.last().expect("just pushed").as_str();
            let target = if relative_depth == 1 && top == "name" {
                Some(2usize)
            } else if relative_depth == 1 && top == "category" {
                Some(3usize)
            } else if relative_depth == 1 && top == "price" {
                Some(4usize)
            } else if relative_depth == 2
                && top == "name"
                && stack[record_depth].as_str() == "manufacturer"
            {
                Some(5usize)
            } else {
                None
            };
            if let Some(field_index) = target {
                raw_buf.clear();
                capture = Some((field_index, stack.len()));
            }
        }

        if self_closing {
            let popped = stack.pop().expect("just pushed");
            pool.push(popped);
            if let Some((field_index, target_depth)) = capture {
                if stack.len() + 1 == target_depth {
                    normalize_into(&raw_buf, &mut fields[field_index]);
                    if field_index == 4 {
                        if !is_numeric_literal(&fields[4]) {
                            return Err(ExtractError::new(format!(
                                "field \"price\" value {:?} is not a decimal number",
                                fields[4]
                            )));
                        }
                        let value: f64 = fields[4].parse().map_err(|_| {
                            ExtractError::new(format!(
                                "field \"price\" value {:?} is not a decimal number",
                                fields[4]
                            ))
                        })?;
                        format_python_float(value, &mut fields[4]);
                    }
                    capture = None;
                }
            }
            if in_record && stack.len() < record_depth {
                row_buf.clear();
                for (index, field) in fields.iter().enumerate() {
                    if index > 0 {
                        row_buf.push(b',');
                    }
                    write_csv_field(&mut row_buf, field);
                }
                row_buf.extend_from_slice(b"\r\n");
                writer
                    .write_all(&row_buf)
                    .map_err(|err| ExtractError::new(format!("write error: {}", err)))?;
                records += 1;
                in_record = false;
                capture = None;
            }
        }
    }

    if !stack.is_empty() {
        return Err(ExtractError::xml(
            scanner.offset,
            format!("unexpected end of file: unclosed element <{}>", stack.last().unwrap()),
        ));
    }
    if records == 0 {
        return Err(ExtractError::new(format!(
            "record path {:?} matched no records",
            args.record_path
        )));
    }
    Ok((records, scanner.offset))
}

fn run(args: &Args) -> Result<Stats, ExtractError> {
    let started = Instant::now();
    let source = File::open(&args.source).map_err(|err| {
        ExtractError::new(format!("cannot open source {:?}: {}", args.source, err))
    })?;
    let temp_path = temp_output_path(&args.output);
    let output_file = File::create(&temp_path).map_err(|err| {
        ExtractError::new(format!(
            "cannot create output {:?}: {}",
            args.output, err
        ))
    })?;
    let mut writer = CountingWriter::new(BufWriter::with_capacity(1 << 20, output_file));
    let extracted = extract(args, source, &mut writer);
    let meta = match extracted {
        Ok(meta) => meta,
        Err(err) => {
            drop(writer);
            let _ = std::fs::remove_file(&temp_path);
            return Err(err);
        }
    };
    if let Err(err) = writer.flush() {
        drop(writer);
        let _ = std::fs::remove_file(&temp_path);
        return Err(ExtractError::new(format!("write error: {}", err)));
    }
    let output_bytes = writer.bytes;
    drop(writer);
    if args.output.exists() {
        std::fs::remove_file(&args.output).map_err(|err| {
            let _ = std::fs::remove_file(&temp_path);
            ExtractError::new(format!(
                "cannot replace existing output {:?}: {}",
                args.output, err
            ))
        })?;
    }
    if let Err(err) = std::fs::rename(&temp_path, &args.output) {
        let _ = std::fs::remove_file(&temp_path);
        return Err(ExtractError::new(format!(
            "cannot publish output {:?}: {}",
            args.output, err
        )));
    }
    let elapsed_seconds = started.elapsed().as_secs_f64();
    let peak_memory_bytes = peak_memory::peak_bytes();
    Ok(Stats {
        records: meta.0,
        bytes_read: meta.1,
        output_bytes,
        elapsed_seconds,
        records_per_second: meta.0 as f64 / elapsed_seconds,
        peak_memory_bytes,
        peak_memory_source: peak_memory::source(),
    })
}

fn print_usage() {
    eprintln!(
        "gigaxml-native-spike {}\n\nD7 spike: std-only native XML-to-CSV extractor for the six-field\naudit config (id, type, name, category, price, manufacturer).\n\nUSAGE:\n    gigaxml-native-spike --source <XML> --output <CSV> [--record-path <PATH>] [--stats]\n\nOPTIONS:\n    --source <XML>         Input UTF-8 XML document\n    --output <CSV>         Output CSV path (written via temp file + rename)\n    --record-path <PATH>   Simple root-anchored record path [default: {}]\n    --stats                Print a JSON stats line to stderr on success\n    -h, --help             Print this help\n    --version              Print version",
        env!("CARGO_PKG_VERSION"),
        DEFAULT_RECORD_PATH
    );
}

fn parse_args() -> Result<Option<Args>, String> {
    let mut source: Option<PathBuf> = None;
    let mut output: Option<PathBuf> = None;
    let mut record_path = DEFAULT_RECORD_PATH.to_string();
    let mut stats = false;
    let mut arguments = env::args().skip(1);
    while let Some(argument) = arguments.next() {
        match argument.as_str() {
            "-h" | "--help" => {
                print_usage();
                return Ok(None);
            }
            "--version" => {
                println!("gigaxml-native-spike {}", env!("CARGO_PKG_VERSION"));
                return Ok(None);
            }
            "--stats" => stats = true,
            "--source" => {
                let value = arguments
                    .next()
                    .ok_or_else(|| "--source requires a path".to_string())?;
                source = Some(PathBuf::from(value));
            }
            "--output" => {
                let value = arguments
                    .next()
                    .ok_or_else(|| "--output requires a path".to_string())?;
                output = Some(PathBuf::from(value));
            }
            "--record-path" => {
                record_path = arguments
                    .next()
                    .ok_or_else(|| "--record-path requires a value".to_string())?;
            }
            other => return Err(format!("unknown argument {:?}", other)),
        }
    }
    let source = source.ok_or_else(|| "--source is required".to_string())?;
    let output = output.ok_or_else(|| "--output is required".to_string())?;
    Ok(Some(Args {
        source,
        output,
        record_path,
        stats,
    }))
}

fn main() -> ExitCode {
    let args = match parse_args() {
        Ok(Some(args)) => args,
        Ok(None) => return ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("error: {}", message);
            return ExitCode::from(2);
        }
    };
    match run(&args) {
        Ok(stats) => {
            if args.stats {
                eprintln!("{}", stats.to_json());
            }
            ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("error: {}", error);
            ExitCode::from(1)
        }
    }
}
