use crate::detection::VisionDetection;
use crate::detector::Detector;
use crate::frame::Frame;
use crate::postprocess::{postprocess_yolo11, COCO_80_CLASSES};
use crate::preprocess::preprocess_frame;
use ort::{environment::Environment, session::Session, value::Tensor};
use std::path::Path;

#[derive(Debug, Clone)]
pub struct OnnxModelConfig {
    pub model_path: String,
    pub input_width: u32,
    pub input_height: u32,
    pub conf_threshold_pct: f64,
    pub iou_threshold: f64,
    pub is_bgr: bool,
}

impl OnnxModelConfig {
    pub fn default_yolo11n(model_path: impl Into<String>) -> Self {
        Self {
            model_path: model_path.into(),
            input_width: 640,
            input_height: 640,
            conf_threshold_pct: 50.0,
            iou_threshold: 0.45,
            is_bgr: false,
        }
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.model_path.trim().is_empty() {
            return Err("Model path kosong".into());
        }
        if self.input_width == 0 || self.input_height == 0 {
            return Err("Dimensi input tidak valid".into());
        }
        Ok(())
    }
}

pub struct LoadedOnnxModel {
    session: Session,
    config: OnnxModelConfig,
}

impl LoadedOnnxModel {
    pub fn load(environment: &Environment, config: &OnnxModelConfig) -> Result<Self, String> {
        config.validate()?;

        if !Path::new(&config.model_path).is_file() {
            return Err(format!("File model tidak ditemukan: {}", config.model_path));
        }

        let session = Session::builder(environment)
            .map_err(|e| e.to_string())?
            .commit_from_file(&config.model_path)
            .map_err(|e| e.to_string())?;

        Ok(Self {
            session,
            config: config.clone(),
        })
    }

    pub fn input_count(&self) -> usize {
        self.session.inputs().len()
    }

    pub fn output_count(&self) -> usize {
        self.session.outputs().len()
    }
}

impl Detector for LoadedOnnxModel {
    fn detect(&mut self, frame: &Frame) -> Result<Vec<VisionDetection>, String> {
        let prep = preprocess_frame(
            frame,
            self.config.input_width,
            self.config.input_height,
            self.config.is_bgr,
        )?;

        let shape = [
            1usize,
            3,
            self.config.input_height as usize,
            self.config.input_width as usize,
        ];
        let input_tensor = Tensor::from_array((shape, prep.tensor_nchw))
            .map_err(|e| format!("Gagal membuat input tensor ONNX: {e}"))?;

        let outputs = self
            .session
            .run(ort::inputs![input_tensor])
            .map_err(|e| format!("Gagal menjalankan inferensi ONNX: {e}"))?;

        let (out_shape, out_data) = outputs[0]
            .try_extract_tensor::<f32>()
            .map_err(|e| format!("Gagal mengekstrak output tensor ONNX: {e}"))?;

        if out_shape.len() != 3 {
            return Err(format!("Bentuk output tensor tidak terduga: {:?}", out_shape));
        }

        let channels = out_shape[1] as usize;
        let num_anchors = out_shape[2] as usize;
        if channels <= 4 {
            return Err(format!("Jumlah channel output tidak valid: {}", channels));
        }
        let num_classes = channels - 4;

        postprocess_yolo11(
            out_data,
            num_classes,
            num_anchors,
            COCO_80_CLASSES,
            self.config.conf_threshold_pct,
            self.config.iou_threshold,
            &prep.transform,
        )
    }
}
