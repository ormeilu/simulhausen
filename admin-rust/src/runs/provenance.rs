use std::borrow::Cow;

use laravel::str::Uuid;
use serde::Serialize;
use serde_json::{Value, json};

use super::data;

pub(super) fn source_id(record: &Value) -> Option<Uuid> {
    Uuid::try_parse(record["source_job_id"].as_str()?).ok()
}

pub(super) async fn compare(project: Uuid, source_id: Uuid, child: &Value) -> laravel::Result<Value> {
    let source = data::find_job(project, source_id, None).await?;
    let (source_run_id, aspects) = match source.as_ref() {
        Some(source) => {
            let source_manifest = runner_manifest(source).await?;
            let child_manifest = runner_manifest(child).await?;
            let reused_recording = child["operation"] == "regrade"
                && data::reuses_transcript(project, source_id, data::stored_uuid(child, "id")?).await?;
            let generated = compare_value(
                generated_inputs(source).await?.as_deref(),
                generated_inputs(child).await?.as_deref(),
            );
            (
                &source["run_id"],
                compare_attempts(
                    source,
                    child,
                    &source_manifest,
                    &child_manifest,
                    reused_recording,
                    generated,
                ),
            )
        }
        None => (&Value::Null, [Comparison::Unknown; 5]),
    };
    let [world_inputs, scenario_revision, target, judge, settings] = aspects;
    Ok(json!({
        "source_run_id": source_run_id, "source_job_id": source_id,
        "world_inputs": world_inputs, "scenario_revision": scenario_revision,
        "target": target, "judge": judge, "settings": settings,
    }))
}

async fn runner_manifest(job: &Value) -> laravel::Result<Value> {
    let Some(id) = job["id"].as_str() else {
        return Ok(Value::Null);
    };
    Ok(crate::evidence::json(id, "manifest.json")
        .await?
        .filter(|manifest| manifest["job_id"] == id)
        .unwrap_or(Value::Null))
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize)]
#[serde(rename_all = "snake_case")]
enum Comparison {
    Same,
    Unknown,
    Changed,
}

fn compare_attempts(
    source: &Value,
    child: &Value,
    source_manifest: &Value,
    child_manifest: &Value,
    reused_recording: bool,
    generated: Comparison,
) -> [Comparison; 5] {
    let before = &source["finish_metadata"];
    let after = &child["finish_metadata"];
    let world_inputs = compare_fields(before, after, &[("/world_seed", nullable_unsigned)])
        .max(generated)
        .max(compare_snapshots(
            before,
            after,
            source_manifest,
            child_manifest,
            reused_recording,
        ));
    let revision = compare_fields(
        source,
        child,
        &[
            ("/scenario_id", nonempty_string),
            ("/payload/revision", nonempty_string),
            ("/payload/scenario_sha256", nonempty_string),
        ],
    );
    let target = compare_target(source, child, source_manifest, child_manifest, reused_recording);
    let judge = compare_value(effective_judge(before), effective_judge(after));
    let settings = compare_fields(
        before,
        after,
        &[
            ("/criteria", Value::is_array),
            ("/checks", Value::is_array),
            ("/judge/score_threshold", nullable_unsigned),
        ],
    )
    .max(compare_value(settings_digest(before), settings_digest(after)));
    [world_inputs, revision, target, judge, settings]
}

fn compare_snapshots(
    before: &Value,
    after: &Value,
    source_manifest: &Value,
    child_manifest: &Value,
    reused_recording: bool,
) -> Comparison {
    let source_digest = before
        .pointer("/initial_world/sha256")
        .filter(|value| nonempty_string(value));
    let child_digest = after
        .pointer("/initial_world/sha256")
        .filter(|value| nonempty_string(value));
    let has_no_snapshot_contract = |metadata: &Value, manifest: &Value| {
        nonempty_string(&manifest["resolution"]["sha256"])
            && manifest["resolution"]["repeat"].is_null()
            && metadata["initial_world"].is_null()
            && metadata["repeat_contract"].is_null()
    };
    match (source_digest, child_digest) {
        (Some(source), Some(child)) => compare_value(Some(source), Some(child)),
        (Some(_), None) if reused_recording => Comparison::Same,
        (None, None)
            if has_no_snapshot_contract(before, source_manifest) && has_no_snapshot_contract(after, child_manifest) =>
        {
            Comparison::Same
        }
        _ => Comparison::Unknown,
    }
}

fn compare_target(
    source: &Value,
    child: &Value,
    source_manifest: &Value,
    child_manifest: &Value,
    reused_recording: bool,
) -> Comparison {
    let source_execution = if source["operation"] == "regrade" {
        &Value::Null
    } else {
        source_manifest
    };
    let child_execution = if child["operation"] != "regrade" {
        child_manifest
    } else if reused_recording && child_manifest["source_job_id"] == source["id"] {
        // A regrade's queued environment and version describe the grading job. Its target comes from the recording.
        source_execution
    } else {
        &Value::Null
    };
    compare_fields(
        source_manifest,
        child_manifest,
        &[
            ("/resolution/name", nonempty_string),
            ("/resolution/sha256", nonempty_string),
        ],
    )
    .max(compare_fields(
        source_execution,
        child_execution,
        &[
            ("/environment", nonempty_string),
            ("/application_version", nonempty_string),
        ],
    ))
}

async fn generated_inputs(job: &Value) -> laravel::Result<Option<Cow<'_, Value>>> {
    let inputs = match job["finish_metadata"].get("generated_inputs") {
        // The producer always writes a map. The finish protocol also stores an empty map as an empty list.
        Some(Value::Array(values)) if values.is_empty() => {
            return Ok(Some(Cow::Owned(Value::Object(Default::default()))));
        }
        Some(value) if value.is_object() || value.is_array() => value,
        _ => return Ok(None),
    };
    if unambiguous_generated_value(inputs) {
        return Ok(Some(Cow::Borrowed(inputs)));
    }
    let id = job["id"].as_str().ok_or_else(|| laravel::abort(500))?;
    Ok(crate::evidence::json(id, "transcript.json")
        .await?
        .filter(|transcript| transcript["format"] == "simulhausen-transcript/1")
        .and_then(|mut transcript| {
            let recorded = transcript["generated_inputs"].take();
            recorded.is_object().then_some(Cow::Owned(recorded))
        }))
}

fn unambiguous_generated_value(value: &Value) -> bool {
    match value {
        // The finish protocol trims strings, normalizes blanks to null and decodes sequential maps as arrays.
        Value::Array(_) | Value::String(_) | Value::Null => false,
        Value::Object(fields) => fields.values().all(unambiguous_generated_value),
        _ => true,
    }
}

fn nullable_unsigned(value: &Value) -> bool {
    // An explicit null records the absence of a seed or threshold. An omitted key is unknown.
    value.is_null() || value.is_u64()
}

fn nonempty_string(value: &Value) -> bool {
    value.as_str().is_some_and(|text| !text.trim().is_empty())
}

fn effective_judge(metadata: &Value) -> Option<&Value> {
    if metadata["provenance_version"] != 1 {
        return None;
    }
    metadata["judge"]
        .get("effective_model")
        .filter(|value| value.is_null() || nonempty_string(value))
}

fn settings_digest(metadata: &Value) -> Option<&Value> {
    if metadata["provenance_version"] != 1 {
        return None;
    }
    metadata.get("grading_settings_sha256").filter(|value| {
        value
            .as_str()
            .is_some_and(|digest| digest.len() == 64 && digest.bytes().all(|byte| byte.is_ascii_hexdigit()))
    })
}

type Field = (&'static str, fn(&Value) -> bool);

fn compare_fields(source: &Value, child: &Value, fields: &[Field]) -> Comparison {
    fields
        .iter()
        .map(|(pointer, valid)| {
            let before = source.pointer(pointer).filter(|value| valid(value));
            let after = child.pointer(pointer).filter(|value| valid(value));
            compare_value(before, after)
        })
        .max()
        .unwrap_or(Comparison::Unknown)
}

fn compare_value(source: Option<&Value>, child: Option<&Value>) -> Comparison {
    match (source, child) {
        (Some(source), Some(child)) if source == child => Comparison::Same,
        (Some(_), Some(_)) => Comparison::Changed,
        _ => Comparison::Unknown,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn optional_snapshot_needs_no_digest_when_neither_target_declares_a_contract() {
        let metadata = json!({"world_seed":null, "generated_inputs":{}});
        let manifest = json!({"resolution":{"name":"refund", "sha256":"a".repeat(64)}});
        let with_contract = json!({"resolution":{
            "name":"refund", "sha256":"a".repeat(64), "repeat":{"contract":"refund/v1"},
        }});
        assert_eq!(
            compare_snapshots(&metadata, &metadata, &manifest, &manifest, false),
            Comparison::Same
        );
        assert_eq!(
            compare_snapshots(&metadata, &metadata, &manifest, &with_contract, false),
            Comparison::Unknown
        );
        assert_eq!(
            compare_snapshots(&metadata, &metadata, &manifest, &Value::Null, false),
            Comparison::Unknown
        );
    }

    #[test]
    fn explicit_unseeded_world_is_distinct_from_an_omitted_seed() {
        let unseeded = json!({"world_seed":null});
        let seeded = json!({"world_seed":2});
        let fields: [Field; 1] = [("/world_seed", nullable_unsigned)];
        assert_eq!(compare_fields(&unseeded, &unseeded, &fields), Comparison::Same);
        assert_eq!(compare_fields(&unseeded, &seeded, &fields), Comparison::Changed);
        assert_eq!(compare_fields(&unseeded, &json!({}), &fields), Comparison::Unknown);
    }
}
