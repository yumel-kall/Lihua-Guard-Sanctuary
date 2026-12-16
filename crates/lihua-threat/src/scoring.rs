use std::collections::HashMap;

pub struct ThreatScore {
    score: u32,
}

impl ThreatScore {
    pub fn new() -> Self {
        Self { score: 0 }
    }

    pub fn add_score(&mut self, value: u32) {
        self.score = self.score.saturating_add(value).min(100);
    }

    pub fn get_score(&self) -> u32 {
        self.score
    }

    pub fn reset(&mut self) {
        self.score = 0;
    }

    pub fn calculate_from_detection(object: &str, confidence: f64) -> u32 {
        let object = object.to_lowercase();

        if confidence < 45.0 || object == "person" {
            return 0;
        }

        let thresholds: HashMap<&str, [u32; 5]> = HashMap::from([
            ("knife", [75, 82, 88, 92, 96]),
            ("scissors", [60, 68, 75, 82, 88]),
            ("baseball bat", [65, 72, 78, 84, 90]),
            ("suitcase", [45, 50, 55, 60, 65]),
            ("backpack", [35, 40, 48, 52, 58]),
        ]);

        let Some(scores) = thresholds.get(object.as_str()) else {
            return 0;
        };

        if confidence >= 90.0 {
            scores[4]
        } else if confidence >= 80.0 {
            scores[3]
        } else if confidence >= 70.0 {
            scores[2]
        } else if confidence >= 60.0 {
            scores[1]
        } else {
            scores[0]
        }
    }
}

impl Default for ThreatScore {
    fn default() -> Self {
        Self::new()
    }
}
