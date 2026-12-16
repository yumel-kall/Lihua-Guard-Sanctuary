pub mod onnx;
pub mod postprocess;
pub mod preprocess;

pub mod frame {
    #[derive(Debug, Clone)]
    pub struct Frame {
        pub width: u32,
        pub height: u32,
        pub channels: u8,
        pub data: Vec<u8>,
    }

    impl Frame {
        pub fn is_valid(&self) -> bool {
            self.width > 0
                && self.height > 0
                && self.channels > 0
                && self.data.len() == (self.width * self.height * self.channels as u32) as usize
        }
    }
}

pub mod detection {
    #[derive(Debug, Clone, PartialEq)]
    pub struct VisionDetection {
        pub track_id: u64,
        pub class_name: String,
        pub confidence: f64,
        pub bbox: [f64; 4],
    }

    impl VisionDetection {
        pub fn is_valid(&self) -> bool {
            self.confidence.is_finite()
                && (0.0..=100.0).contains(&self.confidence)
                && self.bbox.iter().all(|v| v.is_finite())
                && self.bbox[2] > self.bbox[0]
                && self.bbox[3] > self.bbox[1]
        }
    }
}

pub mod detector {
    use crate::detection::VisionDetection;
    use crate::frame::Frame;

    pub trait Detector {
        fn detect(&mut self, frame: &Frame) -> Result<Vec<VisionDetection>, String>;
    }
}

#[cfg(test)]
mod tests {
    use super::detection::VisionDetection;
    use super::detector::Detector;
    use super::frame::Frame;
    use super::onnx::{LoadedOnnxModel, OnnxModelConfig};
    use super::postprocess::postprocess_yolo11;
    use super::preprocess::{preprocess_frame, LetterboxTransform};

    #[test]
    fn valid_frame_is_accepted() {
        let frame = Frame {
            width: 2,
            height: 2,
            channels: 3,
            data: vec![0; 12],
        };
        assert!(frame.is_valid());
    }

    #[test]
    fn invalid_frame_is_rejected() {
        let frame = Frame {
            width: 2,
            height: 2,
            channels: 3,
            data: vec![0; 5],
        };
        assert!(!frame.is_valid());
    }

    #[test]
    fn valid_detection_is_accepted() {
        let detection = VisionDetection {
            track_id: 1,
            class_name: "knife".into(),
            confidence: 85.0,
            bbox: [10.0, 20.0, 100.0, 120.0],
        };
        assert!(detection.is_valid());
    }

    #[test]
    fn invalid_confidence_is_rejected() {
        let detection = VisionDetection {
            track_id: 1,
            class_name: "knife".into(),
            confidence: 150.0,
            bbox: [10.0, 20.0, 100.0, 120.0],
        };
        assert!(!detection.is_valid());
    }

    #[test]
    fn preprocess_and_postprocess_work() {
        let frame = Frame {
            width: 1280,
            height: 720,
            channels: 3,
            data: vec![128; 1280 * 720 * 3],
        };
        let prep = preprocess_frame(&frame, 640, 640, false).unwrap();
        assert_eq!(prep.tensor_nchw.len(), 3 * 640 * 640);

        let transform = LetterboxTransform {
            scale: 0.5,
            pad_x: 0.0,
            pad_y: 80.0,
            orig_width: 1280,
            orig_height: 720,
            target_width: 640,
            target_height: 640,
        };
        let num_classes = 2;
        let num_anchors = 1;
        let mut tensor = vec![0.0_f32; (4 + num_classes) * num_anchors];
        tensor[0] = 320.0;
        tensor[1] = 320.0;
        tensor[2] = 100.0;
        tensor[3] = 200.0;
        tensor[5] = 0.85;

        let dets = postprocess_yolo11(&tensor, num_classes, num_anchors, &["person", "knife"], 50.0, 0.45, &transform).unwrap();
        assert_eq!(dets.len(), 1);
        assert_eq!(dets[0].class_name, "knife");
    }

    #[test]
    fn load_and_run_real_yolo11n_onnx() {
        let model_path = "../../models/detection/yolo11n.onnx";
        if !std::path::Path::new(model_path).is_file() {
            return;
        }
        let dylib = std::env::var("ORT_DYLIB_PATH")
            .unwrap_or_else(|_| "../../lib/onnxruntime/lib/libonnxruntime.so".into());
        let env = ort::init_from(dylib)
            .expect("ORT init_from gagal")
            .with_name("lihua-test")
            .build()
            .expect("ORT build gagal");
        let cfg = OnnxModelConfig::default_yolo11n(model_path);
        let mut model = LoadedOnnxModel::load(&env, &cfg).expect("Gagal memuat yolo11n.onnx");

        assert_eq!(model.input_count(), 1);
        assert_eq!(model.output_count(), 1);

        let dummy_frame = Frame {
            width: 640,
            height: 640,
            channels: 3,
            data: vec![114; 640 * 640 * 3],
        };
        let detections = model.detect(&dummy_frame).expect("Inferensi YOLO11n gagal");
        println!("Inferensi YOLO11n sukses! Deteksi pada frame polos: {}", detections.len());
    }
}
