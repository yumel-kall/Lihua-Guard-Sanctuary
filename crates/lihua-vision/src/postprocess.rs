use crate::detection::VisionDetection;
use crate::preprocess::LetterboxTransform;

pub const COCO_80_CLASSES: &[&str] = &[
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog",
    "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella",
    "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
    "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket", "bottle",
    "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich",
    "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote",
    "keyboard", "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator", "book",
    "clock", "vase", "scissors", "teddy bear", "hair drier", "toothbrush",
];

#[derive(Debug, Clone)]
struct RawCandidate {
    class_id: usize,
    confidence_pct: f64,
    x1: f64,
    y1: f64,
    x2: f64,
    y2: f64,
}

pub fn postprocess_yolo11(
    output_tensor: &[f32],
    num_classes: usize,
    num_anchors: usize,
    class_names: &[&str],
    conf_threshold_pct: f64,
    iou_threshold: f64,
    transform: &LetterboxTransform,
) -> Result<Vec<VisionDetection>, String> {
    let channels = 4 + num_classes;
    if output_tensor.len() != channels * num_anchors {
        return Err(format!(
            "Ukuran output tensor ({}) tidak sesuai dengan (4 + {}) * {}",
            output_tensor.len(),
            num_classes,
            num_anchors
        ));
    }

    let mut candidates: Vec<RawCandidate> = Vec::new();

    for anchor_idx in 0..num_anchors {
        let mut best_class_id = 0;
        let mut best_score = 0.0_f32;

        for class_id in 0..num_classes {
            let score = output_tensor[(4 + class_id) * num_anchors + anchor_idx];
            if score > best_score {
                best_score = score;
                best_class_id = class_id;
            }
        }

        let confidence_pct = (best_score as f64) * 100.0;
        if confidence_pct < conf_threshold_pct {
            continue;
        }

        let cx = output_tensor[anchor_idx];
        let cy = output_tensor[num_anchors + anchor_idx];
        let w = output_tensor[2 * num_anchors + anchor_idx];
        let h = output_tensor[3 * num_anchors + anchor_idx];

        let half_w = w / 2.0;
        let half_h = h / 2.0;

        let x1 = (((cx - half_w - transform.pad_x) / transform.scale) as f64)
            .clamp(0.0, transform.orig_width as f64);
        let y1 = (((cy - half_h - transform.pad_y) / transform.scale) as f64)
            .clamp(0.0, transform.orig_height as f64);
        let x2 = (((cx + half_w - transform.pad_x) / transform.scale) as f64)
            .clamp(0.0, transform.orig_width as f64);
        let y2 = (((cy + half_h - transform.pad_y) / transform.scale) as f64)
            .clamp(0.0, transform.orig_height as f64);

        if x2 <= x1 || y2 <= y1 || !x1.is_finite() || !y1.is_finite() || !x2.is_finite() || !y2.is_finite() {
            continue;
        }

        candidates.push(RawCandidate {
            class_id: best_class_id,
            confidence_pct,
            x1,
            y1,
            x2,
            y2,
        });
    }

    candidates.sort_by(|a, b| {
        b.confidence_pct
            .partial_cmp(&a.confidence_pct)
            .unwrap_or(std::cmp::Ordering::Equal)
    });

    let mut kept: Vec<RawCandidate> = Vec::new();
    for cand in candidates {
        let suppressed = kept.iter().any(|existing| {
            existing.class_id == cand.class_id && compute_iou(existing, &cand) > iou_threshold
        });
        if !suppressed {
            kept.push(cand);
        }
    }

    let detections = kept
        .into_iter()
        .enumerate()
        .map(|(idx, c)| {
            let name = class_names
                .get(c.class_id)
                .copied()
                .unwrap_or("unknown")
                .to_string();

            VisionDetection {
                track_id: (idx + 1) as u64,
                class_name: name,
                confidence: c.confidence_pct,
                bbox: [c.x1, c.y1, c.x2, c.y2],
            }
        })
        .collect();

    Ok(detections)
}

fn compute_iou(a: &RawCandidate, b: &RawCandidate) -> f64 {
    let inter_x1 = a.x1.max(b.x1);
    let inter_y1 = a.y1.max(b.y1);
    let inter_x2 = a.x2.min(b.x2);
    let inter_y2 = a.y2.min(b.y2);

    let inter_w = (inter_x2 - inter_x1).max(0.0);
    let inter_h = (inter_y2 - inter_y1).max(0.0);
    let inter_area = inter_w * inter_h;

    let area_a = (a.x2 - a.x1) * (a.y2 - a.y1);
    let area_b = (b.x2 - b.x1) * (b.y2 - b.y1);
    let union_area = area_a + area_b - inter_area;

    if union_area <= 0.0 {
        0.0
    } else {
        inter_area / union_area
    }
}
