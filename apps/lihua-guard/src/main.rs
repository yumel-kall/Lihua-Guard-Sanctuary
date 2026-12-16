use lihua_core::LihuaCore;
use lihua_vision::detector::Detector;
use lihua_vision::frame::Frame;
use lihua_vision::onnx::{LoadedOnnxModel, OnnxModelConfig};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::time::Instant;

struct RfSensorState {
    ssid: String,
    signal_pct: u32,
    variance: f64,
    motion_detected: bool,
    target_count: u32,
    targets_json: String,
    last_update: Option<Instant>,
}

impl RfSensorState {
    fn new() -> Self {
        Self {
            ssid: "Disconnected".to_string(),
            signal_pct: 0,
            variance: 0.0,
            motion_detected: false,
            target_count: 0,
            targets_json: "[]".to_string(),
            last_update: None,
        }
    }

    fn is_active(&self) -> bool {
        self.last_update
            .is_some_and(|t| t.elapsed().as_secs_f64() <= 3.5)
    }

    fn to_json(&self) -> String {
        let active = self.is_active();
        let motion = active && self.motion_detected;
        let count = if active { self.target_count } else { 0 };
        let targets = if active { &self.targets_json } else { "[]" };
        let escaped_ssid = self.ssid.replace('"', "'");
        format!(
            "{{\"active\":{},\"ssid\":\"{}\",\"signal_pct\":{},\"variance\":{:.2},\"motion\":{},\"target_count\":{},\"targets\":{}}}",
            active, escaped_ssid, self.signal_pct, self.variance, motion, count, targets
        )
    }
}

fn extract_json_str(body: &str, key: &str) -> Option<String> {
    let pattern = format!("\"{}\":", key);
    let idx = body.find(&pattern)? + pattern.len();
    let rest = body[idx..].trim_start();
    if let Some(stripped) = rest.strip_prefix('"') {
        let end = stripped.find('"')?;
        Some(stripped[..end].to_string())
    } else {
        let end = rest.find([',', '}']).unwrap_or(rest.len());
        Some(rest[..end].trim().to_string())
    }
}

fn extract_json_array(body: &str, key: &str) -> Option<String> {
    let pattern = format!("\"{}\":", key);
    let idx = body.find(&pattern)? + pattern.len();
    let rest = body[idx..].trim_start();
    if !rest.starts_with('[') {
        return None;
    }
    let mut depth = 0i32;
    for (i, ch) in rest.char_indices() {
        if ch == '[' {
            depth += 1;
        } else if ch == ']' {
            depth -= 1;
            if depth == 0 {
                return Some(rest[..=i].to_string());
            }
        }
    }
    None
}

fn main() {
    println!("🌸 LIHUA GUARD AI");
    println!("Status: Initializing Multi-Target RF + Vision Core");

    let model_path = std::env::var("MODEL_PATH")
        .unwrap_or_else(|_| "/app/models/detection/yolo11n.onnx".to_string());
    let dylib_path = std::env::var("ORT_DYLIB_PATH")
        .unwrap_or_else(|_| "/app/lib/onnxruntime/lib/libonnxruntime.so".to_string());
    let port = std::env::var("PORT").unwrap_or_else(|_| "8080".to_string());
    let addr = format!("0.0.0.0:{}", port);

    let env = ort::init_from(&dylib_path)
        .expect("Gagal inisialisasi ONNX Runtime")
        .with_name("lihua-guard")
        .build()
        .expect("Gagal build environment ONNX Runtime");

    let cfg = OnnxModelConfig::default_yolo11n(&model_path);
    let mut model = LoadedOnnxModel::load(&env, &cfg)
        .expect("Gagal memuat model yolo11n.onnx");

    let mut core = LihuaCore::new();
    core.start();
    let mut rf_state = RfSensorState::new();

    println!("Core, YOLO11n & Multi-Target RF initialized.");
    println!("Status: Listening on http://{}", addr);

    let listener = TcpListener::bind(&addr).expect("Gagal membuka port server");

    for stream in listener.incoming() {
        if let Ok(stream) = stream {
            handle_connection(stream, &mut model, &mut core, &mut rf_state);
        }
    }
}

fn handle_connection(
    mut stream: TcpStream,
    model: &mut LoadedOnnxModel,
    core: &mut LihuaCore,
    rf_state: &mut RfSensorState,
) {
    let mut reader = BufReader::new(&mut stream);
    let mut request_line = String::new();
    if reader.read_line(&mut request_line).is_err() || request_line.is_empty() {
        return;
    }

    let mut content_length: usize = 0;
    let mut width: u32 = 640;
    let mut height: u32 = 640;

    loop {
        let mut header = String::new();
        if reader.read_line(&mut header).is_err() || header == "\r\n" || header.is_empty() {
            break;
        }
        let lower = header.to_ascii_lowercase();
        if let Some(val) = lower.strip_prefix("content-length:") {
            content_length = val.trim().parse().unwrap_or(0);
        } else if let Some(val) = lower.strip_prefix("x-width:") {
            width = val.trim().parse().unwrap_or(640);
        } else if let Some(val) = lower.strip_prefix("x-height:") {
            height = val.trim().parse().unwrap_or(640);
        }
    }

    if request_line.starts_with("OPTIONS ") {
        let preflight = "HTTP/1.1 204 No Content\r\nAccess-Control-Allow-Origin: *\r\nAccess-Control-Allow-Methods: GET, POST, OPTIONS\r\nAccess-Control-Allow-Headers: Content-Type, X-Width, X-Height\r\nConnection: close\r\n\r\n";
        let _ = stream.write_all(preflight.as_bytes());
        return;
    }

    let mut body_bytes = vec![0u8; content_length];
    if content_length > 0 {
        let _ = reader.read_exact(&mut body_bytes);
    }

    let (status_line, json_body) = if request_line.starts_with("POST /rf-sense") {
        let body_str = String::from_utf8_lossy(&body_bytes);
        if let Some(ssid) = extract_json_str(&body_str, "ssid") {
            rf_state.ssid = ssid;
        }
        if let Some(sig) = extract_json_str(&body_str, "signal_pct").and_then(|v| v.parse().ok()) {
            rf_state.signal_pct = sig;
        }
        if let Some(var) = extract_json_str(&body_str, "variance").and_then(|v| v.parse().ok()) {
            rf_state.variance = var;
        }
        if let Some(mot) = extract_json_str(&body_str, "motion") {
            rf_state.motion_detected = mot == "true";
        }
        if let Some(cnt) = extract_json_str(&body_str, "target_count").and_then(|v| v.parse().ok()) {
            rf_state.target_count = cnt;
        }
        if let Some(arr) = extract_json_array(&body_str, "targets") {
            rf_state.targets_json = arr;
        }
        rf_state.last_update = Some(Instant::now());

        (
            "HTTP/1.1 200 OK",
            format!("{{\"status\":\"ok\",\"rf\":{}}}", rf_state.to_json()),
        )
    } else if request_line.starts_with("GET /rf-status") {
        (
            "HTTP/1.1 200 OK",
            format!("{{\"status\":\"ok\",\"rf\":{}}}", rf_state.to_json()),
        )
    } else if request_line.starts_with("POST /detect") {
        let expected_len = (width * height * 3) as usize;
        let frame_data = if body_bytes.len() == expected_len {
            body_bytes
        } else {
            width = 640;
            height = 640;
            vec![114u8; 640 * 640 * 3]
        };

        let frame = Frame {
            width,
            height,
            channels: 3,
            data: frame_data,
        };

        match model.detect(&frame) {
            Ok(detections) => {
                let result = core.process_vision_detections(&detections);
                let items: Vec<String> = detections
                    .iter()
                    .map(|d| {
                        format!(
                            "{{\"class\":\"{}\",\"confidence\":{:.2},\"bbox\":[{:.1},{:.1},{:.1},{:.1}]}}",
                            d.class_name, d.confidence, d.bbox[0], d.bbox[1], d.bbox[2], d.bbox[3]
                        )
                    })
                    .collect();

                let payload = format!(
                    "{{\"status\":\"ok\",\"detections_count\":{},\"threat_score\":{},\"threat_level\":\"{:?}\",\"confirmed_threats\":{},\"rf\":{},\"detections\":[{}]}}",
                    detections.len(),
                    result.threat_score,
                    result.threat_level,
                    result.confirmed_threats,
                    rf_state.to_json(),
                    items.join(",")
                );
                ("HTTP/1.1 200 OK", payload)
            }
            Err(e) => (
                "HTTP/1.1 500 Internal Server Error",
                format!("{{\"status\":\"error\",\"message\":\"{}\"}}", e),
            ),
        }
    } else {
        (
            "HTTP/1.1 200 OK",
            format!(
                "{{\"status\":\"ok\",\"service\":\"lihua-guard\",\"rf\":{}}}",
                rf_state.to_json()
            ),
        )
    };

    let response = format!(
        "{}\r\nContent-Type: application/json\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        status_line,
        json_body.len(),
        json_body
    );
    let _ = stream.write_all(response.as_bytes());
}
