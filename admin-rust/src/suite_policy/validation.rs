use std::collections::HashSet;

use laravel::http::StatusCode;
use laravel::validation::InvalidInput;
use serde_json::{Map, Value};
use uuid::Uuid;

const POLICY_FIELDS: &[&str] = &[
    "trial_pass_rate",
    "min_judged_fraction",
    "fail_below",
    "warn_below",
    "min_verification",
    "attempts",
    "scenario",
];
const CASE_FIELDS: &[&str] = &[
    "case_id",
    "scenario_id",
    "test_id",
    "name",
    "critical",
    "trial_pass_rate",
    "min_judged_fraction",
    "attempts",
];

pub(crate) fn validate_policy(input: &Value, cases: &[(String, String)]) -> laravel::Result<()> {
    // Older Laravel writers use an empty JSON array for the default policy.
    if input.as_array().is_some_and(Vec::is_empty) {
        return Ok(());
    }

    let policy = object(input, POLICY_FIELDS, "policy")?;
    for field in &POLICY_FIELDS[..5] {
        range(policy.get(*field), &format!("policy.{field}"), false, false)?;
    }
    range(policy.get("attempts"), "policy.attempts", false, true)?;

    if policy.get("fail_below").and_then(number).unwrap_or(1.0)
        > policy.get("warn_below").and_then(number).unwrap_or(1.0)
    {
        return Err(error(
            "policy.fail_below",
            "The fail threshold must be at most the warn threshold.",
        ));
    }

    let Some(entries) = policy.get("scenario") else {
        return Ok(());
    };
    let entries = entries
        .as_array()
        .ok_or_else(|| error("policy.scenario", "Scenario rules must be a list."))?;
    let mut seen = HashSet::new();
    for (index, entry) in entries.iter().enumerate() {
        let path = format!("policy.scenario.{index}");
        let rule = object(entry, CASE_FIELDS, &path)?;
        for field in ["case_id", "scenario_id", "test_id", "name"] {
            if let Some(value) = rule.get(field).filter(|value| !value.is_null()) {
                let valid = value.as_str().is_some_and(|string| match field {
                    "case_id" => Uuid::parse_str(string).is_ok(),
                    "name" => string.chars().count() <= 255,
                    _ => true,
                });
                if !valid {
                    return Err(error(&format!("{path}.{field}"), "Enter a valid scenario rule value."));
                }
            }
        }
        if rule.get("critical").is_some_and(|value| boolean(value).is_none()) {
            return Err(error(
                &format!("{path}.critical"),
                "The critical field must be true or false.",
            ));
        }
        for field in ["trial_pass_rate", "min_judged_fraction", "attempts"] {
            range(rule.get(field), &format!("{path}.{field}"), true, field == "attempts")?;
        }

        let case = rule.get("case_id").and_then(Value::as_str);
        let id = rule
            .get("scenario_id")
            .and_then(Value::as_str)
            .or_else(|| rule.get("test_id").and_then(Value::as_str));
        let valid = cases.iter().any(|(case_id, stable_id)| match case {
            Some(case) => case_id == case && id.is_none_or(|id| stable_id == id),
            None => id == Some(stable_id.as_str()),
        });
        if !valid || !seen.insert(case.map(|case| (true, case)).or_else(|| id.map(|id| (false, id)))) {
            return Err(error(
                "policy.scenario",
                "Each rule must reference a different selected case or stable scenario ID.",
            ));
        }
    }
    Ok(())
}

pub(super) fn number(value: &Value) -> Option<f64> {
    value.as_f64().or_else(|| value.as_str()?.parse().ok())
}

pub(super) fn integer(value: &Value) -> Option<u32> {
    value
        .as_u64()
        .and_then(|number| u32::try_from(number).ok())
        .or_else(|| value.as_str()?.parse().ok())
}

pub(super) fn boolean(value: &Value) -> Option<bool> {
    match value {
        Value::Bool(value) => Some(*value),
        Value::Number(number) => match number.as_i64()? {
            0 => Some(false),
            1 => Some(true),
            _ => None,
        },
        Value::String(value) if value == "0" || value == "1" => Some(value == "1"),
        _ => None,
    }
}

fn object<'a>(value: &'a Value, fields: &[&str], path: &str) -> laravel::Result<&'a Map<String, Value>> {
    value
        .as_object()
        .filter(|object| object.keys().all(|key| fields.contains(&key.as_str())))
        .ok_or_else(|| error(path, "The policy contains an invalid field."))
}

fn range(value: Option<&Value>, path: &str, nullable: bool, attempts: bool) -> laravel::Result<()> {
    let Some(value) = value else { return Ok(()) };
    if nullable && value.is_null() {
        return Ok(());
    }
    if attempts {
        if integer(value).is_none_or(|count| !(1..=100).contains(&count)) {
            return Err(error(path, "Enter a number of attempts between 1 and 100."));
        }
    } else if number(value).is_none_or(|fraction| !(0.0..=1.0).contains(&fraction)) {
        return Err(error(path, "Enter a number between 0 and 1."));
    }
    Ok(())
}

fn error(field: &str, message: &str) -> laravel::Error {
    laravel::Error::new(
        StatusCode::UNPROCESSABLE_ENTITY,
        InvalidInput::new().with(field, message),
    )
}
