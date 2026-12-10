use std::collections::{BTreeSet, HashMap, HashSet};

use laravel::inertia::{self, Page};
use laravel::prelude::*;
use serde_json::{Value, json};

use super::data::{self, Scope, array, canonical, invalid};
use super::views::{job_summary, run_summary};

pub(super) async fn compare(request: Request) -> laravel::Result<Page> {
    let scope = Scope::require(&request, "reader").await?;
    let left = data::required_query_uuid(&request, "left")?;
    let right = data::required_query_uuid(&request, "right")?;
    if left == right {
        return Err(invalid("right", "Choose a different run."));
    }
    let left_run = data::run(scope.id(), left).await?;
    let right_run = data::run(scope.id(), right).await?;
    let left_jobs = data::jobs(scope.id(), left).await?;
    let right_jobs = data::jobs(scope.id(), right).await?;
    let left_run = run_summary(&left_run, &left_jobs);
    let right_run = run_summary(&right_run, &right_jobs);
    let comparisons = comparisons(&left_run, &right_run, &left_jobs, &right_jobs);
    Ok(inertia::render(
        "Runs/Compare",
        json!({
            "project": scope.project(), "left": left_run, "right": right_run, "comparisons": comparisons,
        }),
    ))
}

struct Case<'a> {
    id: &'a str,
    scenario: &'a str,
    attempts: Vec<Value>,
}

fn group(jobs: &[Value]) -> Vec<Case<'_>> {
    let mut cases: Vec<Case<'_>> = Vec::new();
    let mut indices = HashMap::new();
    for job in jobs {
        let scenario = job["scenario_id"].as_str().unwrap_or_default();
        let id = job["case_id"].as_str().unwrap_or(scenario);
        let index = *indices.entry(id).or_insert_with(|| {
            let index = cases.len();
            cases.push(Case {
                id,
                scenario,
                attempts: Vec::new(),
            });
            index
        });
        cases[index].attempts.push(job_summary(job));
    }
    cases
}

fn comparisons(left: &Value, right: &Value, left_jobs: &[Value], right_jobs: &[Value]) -> Vec<Value> {
    let before = group(left_jobs);
    let after = group(right_jobs);
    let left_ids: HashSet<_> = before.iter().map(|case| case.id).collect();
    let right_by_id: HashMap<_, _> = after.iter().map(|case| (case.id, case)).collect();
    let mut pairs = Vec::new();
    let mut left_unmatched = Vec::new();
    for case in &before {
        if let Some(other) = right_by_id.get(case.id) {
            pairs.push((Some(case), Some(*other)));
        } else {
            left_unmatched.push(case);
        }
    }
    let right_unmatched: Vec<_> = after.iter().filter(|case| !left_ids.contains(case.id)).collect();
    let mut seen = HashSet::new();
    for case in left_unmatched.iter().chain(&right_unmatched) {
        if !seen.insert(case.scenario) {
            continue;
        }
        let previous: Vec<_> = left_unmatched
            .iter()
            .copied()
            .filter(|candidate| candidate.scenario == case.scenario)
            .collect();
        let current: Vec<_> = right_unmatched
            .iter()
            .copied()
            .filter(|candidate| candidate.scenario == case.scenario)
            .collect();
        if let ([previous], [current]) = (previous.as_slice(), current.as_slice()) {
            pairs.push((Some(*previous), Some(*current)));
        } else {
            pairs.extend(previous.into_iter().map(|case| (Some(case), None)));
            pairs.extend(current.into_iter().map(|case| (None, Some(case))));
        }
    }
    pairs
        .into_iter()
        .filter_map(|(before, after)| {
            let case = after.or(before)?;
            Some(compare_case(case, before, after, &left["gate"], &right["gate"]))
        })
        .collect()
}

fn compare_case(
    case: &Case<'_>,
    before: Option<&Case<'_>>,
    after: Option<&Case<'_>>,
    left_gate: &Value,
    right_gate: &Value,
) -> Value {
    let left = before.map(|previous| representative(previous, left_gate));
    let right = after.map(|current| representative(current, right_gate));
    let mut changes = Vec::new();
    let mut target_changes = Vec::new();
    let transition = match (before, left.as_ref(), after, right.as_ref()) {
        (None, _, _, _) => "added",
        (_, _, None, _) => "removed",
        (Some(previous), Some(left), Some(current), Some(right)) => {
            changes = basis_changes(left, right, &previous.attempts, &current.attempts);
            if left["application_version"] != right["application_version"] {
                target_changes.push("Application version");
            }
            match (changes.is_empty(), left["status"].as_str(), right["status"].as_str()) {
                (false, _, _) => "changed_basis",
                (_, Some("pass"), Some("fail")) => "new_failure",
                (_, Some("fail"), Some("pass")) => "fixed",
                _ => "unchanged",
            }
        }
        _ => "unchanged",
    };
    json!({
        "case_id": case.id, "scenario_id": case.scenario, "left": left, "right": right,
        "left_attempts": before.map_or(&[] as &[Value], |case| &case.attempts),
        "right_attempts": after.map_or(&[] as &[Value], |case| &case.attempts),
        "changes": changes, "target_changes": target_changes, "transition": transition,
    })
}

fn representative(case: &Case<'_>, gate: &Value) -> Value {
    let mut first = case.attempts.first().cloned().unwrap_or_default();
    let status = array(&gate["cases"])
        .iter()
        .find(|item| item["case_id"] == case.id)
        .and_then(|item| item["status"].as_str())
        .unwrap_or_else(|| crate::suite_policy::status(None, &case.attempts));
    first["status"] = status.into();
    first
}

fn basis_changes(left: &Value, right: &Value, before: &[Value], after: &[Value]) -> Vec<&'static str> {
    let mut changes = Vec::new();
    for (field, label) in [
        ("revision", "Scenario revision"),
        ("scenario_sha256", "Scenario contents"),
        ("case_id", "Scenario source"),
        ("operation", "Operation"),
        ("attempt_count", "Attempt count"),
    ] {
        if left[field] != right[field] {
            changes.push(label);
        }
    }
    for (field, label) in [
        ("environment", "Environment"),
        ("registry_sha256", "Environment registry"),
        ("policy", "Policy"),
    ] {
        if canonical(&left["manifest"][field]) != canonical(&right["manifest"][field]) {
            changes.push(label);
        }
    }
    for (pointer, label) in [
        ("/criteria", "Criteria"),
        ("/checks", "Deterministic checks"),
        ("/judge", "Judge"),
        ("/initial_world/sha256", "Initial world"),
    ] {
        let basis = |attempts: &[Value]| -> BTreeSet<_> {
            attempts
                .iter()
                .map(|item| canonical(item["finish_metadata"].pointer(pointer).unwrap_or(&Value::Null)))
                .collect()
        };
        if basis(before) != basis(after) {
            changes.push(label);
        }
    }
    changes
}

#[cfg(test)]
mod tests {
    use super::*;

    fn job(case: &str, verdict: &str, version: &str) -> Value {
        json!({"scenario_id":"shared", "case_id":case, "status":verdict,
               "payload":{"application_version":version, "revision":"same"}})
    }

    #[test]
    fn application_version_changes_without_changing_the_comparison_basis() {
        let rows = comparisons(
            &Value::Null,
            &Value::Null,
            &[job("one", "pass", "a")],
            &[job("one", "fail", "b")],
        );
        assert_eq!(rows[0]["transition"], "new_failure");
        assert_eq!(rows[0]["target_changes"], json!(["Application version"]));
    }

    #[test]
    fn multiple_unmatched_cases_sharing_the_same_scenario_are_not_paired() {
        let rows = comparisons(
            &Value::Null,
            &Value::Null,
            &[job("one", "pass", "a"), job("two", "pass", "a")],
            &[job("three", "pass", "a")],
        );
        let transitions: Vec<_> = rows.iter().map(|row| row["transition"].as_str().unwrap()).collect();
        assert_eq!(transitions, ["removed", "removed", "added"]);
    }
}
