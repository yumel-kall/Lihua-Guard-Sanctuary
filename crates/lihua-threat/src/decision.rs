#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ThreatLevel {
    Safe,
    Warning,
    Lockdown,
}

pub struct DecisionEngine;

impl DecisionEngine {
    pub fn analyze(score: u32) -> ThreatLevel {
        match score {
            80..=100 => ThreatLevel::Lockdown,
            50..=79 => ThreatLevel::Warning,
            _ => ThreatLevel::Safe,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn detects_safe_level() {
        assert_eq!(DecisionEngine::analyze(0), ThreatLevel::Safe);
    }

    #[test]
    fn detects_warning_level() {
        assert_eq!(DecisionEngine::analyze(50), ThreatLevel::Warning);
    }

    #[test]
    fn detects_lockdown_level() {
        assert_eq!(DecisionEngine::analyze(80), ThreatLevel::Lockdown);
    }
}
