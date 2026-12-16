use lihua_threat::{
    ContextAnalyzer, DecisionEngine, Detection, ThreatLevel, ThreatScore, ThreatTracker,
};
use lihua_vision::detection::VisionDetection;

#[derive(Debug, Clone, PartialEq)]
pub enum SystemStatus {
    Initializing,
    Running,
    Warning,
    Lockdown,
    Offline,
}

pub struct PipelineResult {
    pub threat_score: u32,
    pub threat_level: ThreatLevel,
    pub confirmed_threats: usize,
}

pub struct LihuaCore {
    status: SystemStatus,
    context: ContextAnalyzer,
    tracker: ThreatTracker,
}

impl LihuaCore {
    pub fn new() -> Self {
        Self {
            status: SystemStatus::Initializing,
            context: ContextAnalyzer::default(),
            tracker: ThreatTracker::default(),
        }
    }

    pub fn start(&mut self) {
        self.status = SystemStatus::Running;
    }

    pub fn shutdown(&mut self) {
        self.status = SystemStatus::Offline;
    }

    pub fn status(&self) -> &SystemStatus {
        &self.status
    }

    pub fn process_vision_detections(&mut self, detections: &[VisionDetection]) -> PipelineResult {
        let threat_detections: Vec<Detection> = detections
            .iter()
            .filter(|d| d.is_valid())
            .map(|d| Detection {
                id: d.track_id,
                object: d.class_name.clone(),
                confidence: d.confidence,
                bbox: d.bbox,
            })
            .collect();

        self.process_frame(&threat_detections)
    }

    pub fn process_frame(&mut self, detections: &[Detection]) -> PipelineResult {
        self.tracker.reset();

        let tracks: Vec<_> = detections
            .iter()
            .enumerate()
            .map(|(idx, d)| ((idx as u64) + 1, d.object.clone(), d.confidence))
            .collect();

        self.tracker.update(&tracks);

        let mut max_frame_score: u32 = 0;

        for (idx, detection) in detections.iter().enumerate() {
            let context = self.context.analyze(detection, detections);
            let base_score =
                ThreatScore::calculate_from_detection(&detection.object, detection.confidence);

            let total_item_score = if base_score == 0 {
                0
            } else {
                base_score.saturating_add(context.context_score / 2).min(100)
            };

            if total_item_score > 0 {
                let track_id = (idx as u64) + 1;
                for _ in 0..3 {
                    self.tracker.mark_threat(track_id, total_item_score);
                }
                max_frame_score = max_frame_score.max(total_item_score);
            }
        }

        let score = self.tracker.get_total_threat_score().max(max_frame_score);
        let level = DecisionEngine::analyze(score);

        self.status = match level {
            ThreatLevel::Safe => SystemStatus::Running,
            ThreatLevel::Warning => SystemStatus::Warning,
            ThreatLevel::Lockdown => SystemStatus::Lockdown,
        };

        PipelineResult {
            threat_score: score,
            threat_level: level,
            confirmed_threats: self.tracker.get_confirmed_threats().len(),
        }
    }
}

impl Default for LihuaCore {
    fn default() -> Self {
        Self::new()
    }
}
