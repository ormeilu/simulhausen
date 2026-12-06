use std::collections::{BTreeMap, HashMap};

use laravel::validation::InvalidInput;
use serde::Serialize;
use serde_json::{Value, json};

use super::validation::{boolean, integer, number};

const MAX_ATTEMPTS: u32 = 500;

pub(crate) fn attempt_counts(
    policy: &Value,
    snapshots: &[Value],
    requested: Option<u32>,
) -> laravel::Result<BTreeMap<String, u32>> {
    let rules = ScenarioRules::new(policy);
    let mut counts = BTreeMap::new();
    for snapshot in snapshots {
        let case = snapshot["scenario"].as_str().ok_or_else(|| laravel::abort(500))?;
        let scenario = snapshot["scenario_id"].as_str().ok_or_else(|| laravel::abort(500))?;
        let rule = rules.for_case(case, scenario);
        let attempts = requested.unwrap_or_else(|| {
            integer(&rule["attempts"])
                .or_else(|| integer(&policy["attempts"]))
                .unwrap_or(1)
        });
        counts.insert(case.to_owned(), attempts);
    }
    if counts.values().map(|&count| u64::from(count)).sum::<u64>() > u64::from(MAX_ATTEMPTS) {
        return Err(InvalidInput::new()
            .with("attempts", "A run can schedule at most 500 attempts.")
            .into());
    }
    Ok(counts)
}

pub(crate) fn gate(manifest: &Value, jobs: &[Value]) -> Option<Value> {
    (!manifest["suite_release"].is_null()).then(|| evaluate(&manifest["policy"], jobs))
}

pub(crate) fn status(gate: Option<&Value>, jobs: &[Value]) -> &'static str {
    let progress = progress(jobs.iter().filter_map(|job| job["status"].as_str()));
    match (progress, gate.and_then(|gate| gate["status"].as_str())) {
        ("running" | "queued", _) => progress,
        (_, Some("fail")) => "fail",
        (_, Some("warn")) => "warn",
        (_, Some("pass")) => "pass",
        _ => progress,
    }
}

fn progress<'a>(statuses: impl Iterator<Item = &'a str>) -> &'static str {
    let mut queued = false;
    let mut terminal = false;
    let mut failed = false;
    let mut unverified = false;
    for status in statuses {
        if status == "claimed" {
            return "running";
        }
        queued |= status == "queued";
        terminal |= status != "queued";
        failed |= status == "fail";
        unverified |= status == "unverified";
    }
    match () {
        _ if queued && terminal => "running",
        _ if queued => "queued",
        _ if failed => "fail",
        _ if unverified => "unverified",
        _ => "pass",
    }
}

fn evaluate(policy: &Value, jobs: &[Value]) -> Value {
    let rules = ScenarioRules::new(policy);
    let mut indices = HashMap::new();
    let mut cases: Vec<Case<'_>> = Vec::new();
    for job in jobs {
        let scenario = job["scenario_id"].as_str().unwrap_or_default();
        let case_id = job["case_id"].as_str().unwrap_or(scenario);
        let index = *indices.entry(case_id).or_insert_with(|| {
            let index = cases.len();
            cases.push(Case::new(case_id, scenario, rules.for_case(case_id, scenario), policy));
            index
        });
        cases[index].record(job["status"].as_str());
    }
    cases.iter_mut().for_each(Case::evaluate);

    let verified = cases.iter().filter(|case| case.verified).count();
    let ordinary = cases.iter().filter(|case| case.verified && !case.critical);
    let ordinary_verified = ordinary.clone().count();
    let ordinary_passed = ordinary.filter(|case| case.status == "pass").count();
    let mut reasons: Vec<_> = cases
        .iter()
        .filter(|case| case.critical && case.status == "fail")
        .map(|case| format!("Critical product failure: {}", case.scenario_id))
        .collect();
    let pending = cases.iter().any(|case| case.pending > 0);
    let status = if pending {
        if reasons.is_empty() { "pending" } else { "fail" }
    } else {
        reasons.extend(
            cases
                .iter()
                .filter(|case| case.critical && !case.verified && case.status != "fail")
                .map(|case| format!("Critical scenario unverified: {}", case.scenario_id)),
        );
        if verified == 0 || fraction(verified, cases.len()) < threshold(policy, "min_verification") {
            reasons.push("Verification coverage below minimum.".into());
        }
        let ordinary_rate = fraction(ordinary_passed, ordinary_verified);
        if ordinary_verified > 0 && ordinary_rate < threshold(policy, "fail_below") {
            reasons.push("Ordinary scenario pass rate below fail threshold.".into());
        }
        if !reasons.is_empty() {
            "fail"
        } else if ordinary_verified > 0 && ordinary_rate < threshold(policy, "warn_below") {
            reasons.push("Ordinary scenario pass rate below warn threshold.".into());
            "warn"
        } else {
            "pass"
        }
    };
    json!({
        "status": status, "reasons": reasons, "ordinary_passed": ordinary_passed,
        "ordinary_verified": ordinary_verified, "verified": verified, "total": cases.len(), "cases": cases,
        "min_verification": threshold(policy, "min_verification"), "fail_below": threshold(policy, "fail_below"),
        "warn_below": threshold(policy, "warn_below"),
    })
}

#[derive(Serialize)]
struct Case<'a> {
    case_id: &'a str,
    scenario_id: &'a str,
    critical: bool,
    verified: bool,
    status: &'static str,
    passed: usize,
    failed: usize,
    unverified: usize,
    pending: usize,
    total: usize,
    trial_pass_rate: f64,
    min_judged_fraction: f64,
}

impl<'a> Case<'a> {
    fn new(case_id: &'a str, scenario_id: &'a str, rule: &Value, policy: &Value) -> Self {
        Self {
            case_id,
            scenario_id,
            critical: boolean(&rule["critical"]).unwrap_or(false),
            verified: false,
            status: "pending",
            passed: 0,
            failed: 0,
            unverified: 0,
            pending: 0,
            total: 0,
            trial_pass_rate: number(&rule["trial_pass_rate"]).unwrap_or_else(|| threshold(policy, "trial_pass_rate")),
            min_judged_fraction: number(&rule["min_judged_fraction"])
                .unwrap_or_else(|| threshold(policy, "min_judged_fraction")),
        }
    }

    fn record(&mut self, status: Option<&str>) {
        match status {
            Some("pass") => self.passed += 1,
            Some("fail") => self.failed += 1,
            Some("unverified") => self.unverified += 1,
            _ => self.pending += 1,
        }
        self.total += 1;
    }

    fn evaluate(&mut self) {
        let judged = self.passed + self.failed;
        self.verified = judged > 0 && fraction(judged, self.total) >= self.min_judged_fraction;
        self.status = match () {
            _ if self.critical && self.failed > 0 => "fail",
            _ if self.pending > 0 => "pending",
            _ if !self.verified => "unverified",
            _ if fraction(self.passed, judged) >= self.trial_pass_rate => "pass",
            _ => "fail",
        };
    }
}

struct ScenarioRules<'a> {
    by_case: HashMap<&'a str, &'a Value>,
    by_scenario: HashMap<&'a str, &'a Value>,
}

impl<'a> ScenarioRules<'a> {
    fn new(policy: &'a Value) -> Self {
        let mut rules = Self {
            by_case: HashMap::new(),
            by_scenario: HashMap::new(),
        };
        for rule in policy["scenario"].as_array().into_iter().flatten() {
            if let Some(case) = rule["case_id"].as_str() {
                rules.by_case.insert(case, rule);
            } else if let Some(id) = rule["scenario_id"].as_str().or_else(|| rule["test_id"].as_str()) {
                rules.by_scenario.insert(id, rule);
            }
        }
        rules
    }

    fn for_case(&self, case: &str, scenario: &str) -> &'a Value {
        self.by_case
            .get(case)
            .or_else(|| self.by_scenario.get(scenario))
            .copied()
            .unwrap_or(&Value::Null)
    }
}

fn threshold(policy: &Value, key: &str) -> f64 {
    number(&policy[key]).unwrap_or(1.0)
}

fn fraction(numerator: usize, denominator: usize) -> f64 {
    if denominator == 0 {
        0.0
    } else {
        numerator as f64 / denominator as f64
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn critical_failure_is_reported_while_other_attempts_are_pending() {
        let policy = json!({"scenario": [{"scenario_id": "refund", "critical": true}]});
        let jobs = [
            json!({"scenario_id":"refund", "status":"fail"}),
            json!({"scenario_id":"refund", "status":"queued"}),
        ];
        let gate = evaluate(&policy, &jobs);
        assert_eq!(gate["status"], "fail");
        assert_eq!(status(Some(&gate), &jobs), "running");
    }

    #[test]
    fn verification_coverage_uses_cases_not_attempts() {
        let policy = json!({"min_verification":0.6});
        let jobs = [
            json!({"scenario_id":"refund", "status":"pass"}),
            json!({"scenario_id":"refund", "status":"pass"}),
            json!({"scenario_id":"delivery", "status":"unverified"}),
        ];
        assert_eq!(
            evaluate(&policy, &jobs)["reasons"],
            json!(["Verification coverage below minimum."])
        );
    }
}
