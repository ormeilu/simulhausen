use std::collections::{BTreeMap, BTreeSet};

use serde::Deserialize;
use serde_json::{Map, Value, json};

use super::invalid;

const GROUPS: [&str; 3] = ["targets", "suites", "judges"];

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct AliasEdit {
    original: Option<String>,
    alias: Option<String>,
}

fn valid_name(name: &str) -> bool {
    name.len() <= 100
        && name.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric)
        && name
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'_' | b'-'))
}

fn names(items: &Value) -> Vec<String> {
    let candidates: Vec<&str> = match items {
        Value::Array(values) => values.iter().filter_map(Value::as_str).collect(),
        Value::Object(values) => values.keys().map(String::as_str).collect(),
        _ => Vec::new(),
    };
    let mut seen = BTreeSet::new();
    candidates
        .into_iter()
        .filter(|name| valid_name(name) && seen.insert(*name))
        .map(str::to_owned)
        .collect()
}

pub(super) fn describe(document: &Value) -> Value {
    let editable = document.is_object() || document.as_array().is_some_and(Vec::is_empty);
    Value::Object(
        GROUPS
            .into_iter()
            .map(|group| {
                let items = document.get(group).unwrap_or(&Value::Null);
                let choices = if editable && (items.is_null() || items.is_object() || items.is_array()) {
                    json!(names(items))
                } else {
                    Value::Null
                };
                (group.to_owned(), choices)
            })
            .collect(),
    )
}

pub(super) fn merge(document: Value, edits: Option<Value>) -> laravel::Result<Value> {
    let Some(edits) = edits else { return Ok(document) };
    let edits: BTreeMap<String, Option<Vec<AliasEdit>>> =
        serde_json::from_value(edits).map_err(|_| invalid("registry_aliases", "Enter valid registry alias edits."))?;
    let mut document = document;
    for (group, edits) in edits {
        if !GROUPS.contains(&group.as_str()) {
            return Err(invalid("registry_aliases", "Choose a valid registry alias group."));
        }
        let Some(edits) = edits else { continue };
        let field = format!("registry_aliases.{group}");
        if edits
            .iter()
            .flat_map(|edit| [&edit.original, &edit.alias])
            .flatten()
            .any(|name| !valid_name(name))
        {
            return Err(invalid(
                &field,
                "Use aliases of up to 100 letters, digits, dots, underscores or hyphens, starting with a letter or digit.",
            ));
        }
        let edits: Vec<_> = edits.into_iter().filter(|edit| edit.original != edit.alias).collect();
        if edits.is_empty() {
            continue;
        }
        if document.as_array().is_some_and(Vec::is_empty) {
            document = json!({});
        }
        let groups = document
            .as_object_mut()
            .ok_or_else(|| invalid(&field, "This registry format cannot be edited here."))?;
        let items = groups
            .remove(&group)
            .filter(|items| !items.is_null())
            .unwrap_or_else(|| json!([]));
        groups.insert(group, edit_group(items, edits, &field)?);
    }
    Ok(document)
}

fn edit_group(items: Value, edits: Vec<AliasEdit>, field: &str) -> laravel::Result<Value> {
    let existing = names(&items);
    let mut changes = BTreeMap::new();
    let mut additions = Vec::new();
    for edit in edits {
        match (edit.original, edit.alias) {
            (None, Some(alias)) => additions.push(alias),
            (None, None) => {}
            (Some(original), alias) => {
                if !existing.contains(&original) || changes.insert(original, alias).is_some() {
                    return Err(invalid(
                        field,
                        "These aliases changed. Reopen the environment and try again.",
                    ));
                }
            }
        }
    }
    let mut resulting = BTreeSet::new();
    for alias in existing
        .iter()
        .filter_map(|name| changes.get(name).map_or(Some(name), Option::as_ref))
        .chain(&additions)
    {
        if !resulting.insert(alias) {
            return Err(invalid(field, "Use each alias only once in this group."));
        }
    }
    match items {
        Value::Object(items) => {
            let mut updated = Map::new();
            for (name, metadata) in items {
                if let Some(alias) = changes.remove(&name).unwrap_or(Some(name)) {
                    updated.insert(alias, metadata);
                }
            }
            updated.extend(additions.into_iter().map(|alias| (alias, json!({}))));
            Ok(Value::Object(updated))
        }
        Value::Array(items) => {
            let mut updated = Vec::new();
            for value in items {
                match value.as_str().and_then(|name| changes.get(name)) {
                    Some(Some(alias)) => updated.push(Value::String(alias.clone())),
                    Some(None) => {}
                    None => updated.push(value),
                }
            }
            updated.extend(additions.into_iter().map(Value::String));
            Ok(Value::Array(updated))
        }
        _ => Err(invalid(field, "This registry format cannot be edited here.")),
    }
}
