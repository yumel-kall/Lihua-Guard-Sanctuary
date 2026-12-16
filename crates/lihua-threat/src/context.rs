use std::collections::HashMap;

#[derive(Debug, Clone)]
pub struct Detection {
    pub id: u64,
    pub object: String,
    pub confidence: f64,
    pub bbox: [f64; 4],
}

#[derive(Debug, Clone, PartialEq)]
pub struct ContextResult {
    pub context_score: u32,
    pub relation: String,
    pub movement: f64,
    pub persistent: bool,
    pub approaching: bool,
    pub distance_normalized: Option<f64>,
}

pub struct ContextAnalyzer {
    history_frames: usize,
    positions: HashMap<u64, Vec<(f64, f64)>>,
    distances: HashMap<u64, Vec<f64>>,
}

impl ContextAnalyzer {
    pub fn new(history_frames: usize) -> Self {
        Self {
            history_frames,
            positions: HashMap::new(),
            distances: HashMap::new(),
        }
    }

    fn center(bbox: [f64; 4]) -> (f64, f64) {
        ((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0)
    }

    pub fn analyze(&mut self, object: &Detection, detections: &[Detection]) -> ContextResult {
        let name = object.object.to_lowercase();

        if name != "knife" && name != "baseball bat" {
            return Self::empty("not_applicable");
        }

        let people: Vec<_> = detections
            .iter()
            .filter(|d| d.object.eq_ignore_ascii_case("person"))
            .collect();

        if people.is_empty() {
            return Self::empty("isolated");
        }

        let (ox, oy) = Self::center(object.bbox);
        let mut nearest = f64::MAX;
        let mut relation = "separate";

        for person in people {
            let [x1, y1, x2, y2] = person.bbox;
            let px = ox.clamp(x1, x2);
            let py = oy.clamp(y1, y2);
            let distance = ((ox - px).powi(2) + (oy - py).powi(2)).sqrt();
            let height = (y2 - y1).abs().max(1.0);
            let normalized = distance / height;

            if normalized < nearest {
                nearest = normalized;
                relation = if normalized <= 0.15 {
                    "overlapping"
                } else if normalized <= 0.50 {
                    "very_near"
                } else if normalized <= 1.00 {
                    "near"
                } else {
                    "separate"
                };
            }
        }

        let distance_history = self.distances.entry(object.id).or_default();
        distance_history.push(nearest);
        if distance_history.len() > self.history_frames {
            distance_history.remove(0);
        }

        let approaching = distance_history.len() >= 2
            && nearest < distance_history[distance_history.len() - 2] - 0.01;

        let positions = self.positions.entry(object.id).or_default();
        positions.push((ox, oy));
        if positions.len() > self.history_frames {
            positions.remove(0);
        }

        let movement = if positions.len() >= 2 {
            let previous = positions[positions.len() - 2];
            ((ox - previous.0).powi(2) + (oy - previous.1).powi(2)).sqrt()
        } else {
            0.0
        };

        let persistent = positions.len() >= 5
            && approaching
            && (relation == "overlapping" || relation == "very_near");

        let mut score = 0;
        if movement >= 8.0 && approaching {
            score += match relation {
                "overlapping" => 40,
                "very_near" => 30,
                "near" => 20,
                _ => 0,
            };
        }

        if persistent {
            score += 10;
        }

        ContextResult {
            context_score: score.min(50),
            relation: relation.to_string(),
            movement,
            persistent,
            approaching,
            distance_normalized: Some(nearest),
        }
    }

    fn empty(relation: &str) -> ContextResult {
        ContextResult {
            context_score: 0,
            relation: relation.to_string(),
            movement: 0.0,
            persistent: false,
            approaching: false,
            distance_normalized: None,
        }
    }

    pub fn cleanup(&mut self, active_ids: &[u64]) {
        self.positions.retain(|id, _| active_ids.contains(id));
        self.distances.retain(|id, _| active_ids.contains(id));
    }
}

impl Default for ContextAnalyzer {
    fn default() -> Self {
        Self::new(8)
    }
}
