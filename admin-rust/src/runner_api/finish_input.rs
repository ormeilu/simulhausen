use serde_json::Value;

pub(super) fn normalize_finish_input(value: &mut Value) {
    match value {
        Value::String(text) => {
            let trimmed = text.trim_matches(is_laravel_whitespace);
            if trimmed.is_empty() {
                *value = Value::Null;
            } else if trimmed.len() != text.len() {
                *text = trimmed.to_owned();
            }
        }
        Value::Array(values) => values.iter_mut().for_each(normalize_finish_input),
        Value::Object(values) => {
            values.values_mut().for_each(normalize_finish_input);
            // Laravel's associative decode turns contiguous integer-keyed objects into lists.
            if (0..values.len()).all(|index| values.contains_key(&index.to_string())) {
                let items = (0..values.len())
                    .filter_map(|index| values.remove(&index.to_string()))
                    .collect();
                *value = Value::Array(items);
            }
        }
        _ => {}
    }
}

fn is_laravel_whitespace(value: char) -> bool {
    value.is_whitespace()
        || matches!(
            value,
            '\0' | '\u{ad}' | '\u{34f}' | '\u{61c}' | '\u{115f}'..='\u{1160}' | '\u{17b4}'..='\u{17b5}'
            | '\u{180e}' | '\u{200b}'..='\u{200f}' | '\u{2060}'..='\u{2065}' | '\u{206a}'..='\u{206f}'
            | '\u{2800}' | '\u{3164}' | '\u{feff}' | '\u{ffa0}' | '\u{1d159}' | '\u{1d173}'..='\u{1d17a}'
            | '\u{e0020}'
        )
}
