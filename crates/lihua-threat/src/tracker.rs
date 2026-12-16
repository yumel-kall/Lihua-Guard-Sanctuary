use std::collections::HashMap;

#[derive(Debug, Clone)]
pub struct Track {
    pub id: u64,
    pub object: String,
    pub confidence: f64,
    pub frames: u32,
    pub threat_frames: u32,
    pub confirmed: bool,
    pub threat_score: u32,
    pub active: bool,
    pub missing_frames: u32,
}

pub struct ThreatTracker {
    history: HashMap<u64, Track>,
    confirmation_frames: u32,
    max_missing_frames: u32,
}

impl ThreatTracker {
    pub fn new() -> Self {
        Self {
            history: HashMap::new(),
            confirmation_frames: 3,
            max_missing_frames: 10,
        }
    }

    pub fn update(&mut self, detections: &[(u64, String, f64)]) {
        for track in self.history.values_mut() {
            track.missing_frames += 1;
            if track.missing_frames > self.max_missing_frames {
                track.active = false;
            }
        }

        for (id, object, confidence) in detections {
            let track = self.history.entry(*id).or_insert_with(|| Track {
                id: *id,
                object: object.clone(),
                confidence: *confidence,
                frames: 0,
                threat_frames: 0,
                confirmed: false,
                threat_score: 0,
                active: true,
                missing_frames: 0,
            });

            track.object = object.clone();
            track.confidence = *confidence;
            track.frames += 1;
            track.missing_frames = 0;
            track.active = true;
        }
    }

    pub fn mark_threat(&mut self, id: u64, score: u32) {
        if let Some(track) = self.history.get_mut(&id) {
            if track.confirmed || !track.active {
                return;
            }

            track.threat_frames += 1;

            if track.threat_frames >= self.confirmation_frames {
                track.confirmed = true;
                track.threat_score = score.min(100);
            }
        }
    }

    pub fn is_confirmed(&self, id: u64) -> bool {
        self.history
            .get(&id)
            .is_some_and(|track| track.confirmed && track.active)
    }

    pub fn get_confirmed_threats(&self) -> Vec<&Track> {
        self.history
            .values()
            .filter(|track| track.confirmed && track.active)
            .collect()
    }

    pub fn get_total_threat_score(&self) -> u32 {
        self.get_confirmed_threats()
            .iter()
            .map(|track| track.threat_score)
            .sum::<u32>()
            .min(100)
    }

    pub fn reset(&mut self) {
        self.history.clear();
    }
}

impl Default for ThreatTracker {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn confirms_after_three_frames() {
        let mut tracker = ThreatTracker::new();

        for _ in 0..3 {
            tracker.update(&[(1, "knife".into(), 95.0)]);
            tracker.mark_threat(1, 90);
        }

        assert!(tracker.is_confirmed(1));
        assert_eq!(tracker.get_total_threat_score(), 90);
    }

    #[test]
    fn does_not_confirm_too_early() {
        let mut tracker = ThreatTracker::new();

        for _ in 0..2 {
            tracker.update(&[(1, "knife".into(), 95.0)]);
            tracker.mark_threat(1, 90);
        }

        assert!(!tracker.is_confirmed(1));
    }
}
