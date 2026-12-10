//! The original PHP server hashes sorted JSON with escaped Unicode and preserved float fractions.

use std::fmt::Write;

use serde_json::{Number, Value};

pub(crate) fn canonical_json(value: &Value) -> String {
    let mut output = String::new();
    write_value(&mut output, value);
    output
}

fn write_value(output: &mut String, value: &Value) {
    match value {
        Value::Array(values) => {
            output.push('[');
            for (index, value) in values.iter().enumerate() {
                comma(output, index);
                write_value(output, value);
            }
            output.push(']');
        }
        Value::Object(values) => {
            let mut values = values.iter().collect::<Vec<_>>();
            // Sort explicitly in case another dependency enables serde_json's preserve_order.
            values.sort_unstable_by_key(|(key, _)| *key);
            output.push('{');
            for (index, (key, value)) in values.into_iter().enumerate() {
                comma(output, index);
                string(output, key);
                output.push(':');
                write_value(output, value);
            }
            output.push('}');
        }
        Value::String(value) => string(output, value),
        Value::Number(value) => number(output, value),
        Value::Bool(true) => output.push_str("true"),
        Value::Bool(false) => output.push_str("false"),
        Value::Null => output.push_str("null"),
    }
}

fn comma(output: &mut String, index: usize) {
    if index != 0 {
        output.push(',');
    }
}

fn string(output: &mut String, value: &str) {
    output.push('"');
    for unit in value.encode_utf16() {
        match unit {
            8 => output.push_str("\\b"),
            9 => output.push_str("\\t"),
            10 => output.push_str("\\n"),
            12 => output.push_str("\\f"),
            13 => output.push_str("\\r"),
            34 => output.push_str("\\\""),
            92 => output.push_str("\\\\"),
            32..=127 => output.push(unit as u8 as char),
            _ => {
                let _ = write!(output, "\\u{unit:04x}");
            }
        }
    }
    output.push('"');
}

fn number(output: &mut String, value: &Number) {
    if let Some(value) = value.as_i64() {
        let _ = write!(output, "{value}");
        return;
    }
    // PHP decodes integers outside the signed 64-bit range as doubles. Use serde_json's shortest
    // representation, which rounds halfway digits to even like PHP's dtoa.
    let float = value.as_f64().and_then(Number::from_f64);
    let text = float.as_ref().unwrap_or(value).to_string();
    let unsigned = if let Some(magnitude) = text.strip_prefix('-') {
        output.push('-');
        magnitude
    } else {
        &text
    };
    if let Some((mantissa, exponent)) = unsigned.split_once('e') {
        // Laravel's PHP runtime uses fixed notation through decimal exponent 16.
        if matches!(exponent, "16" | "+16") {
            let (whole, fraction) = mantissa.split_once('.').unwrap_or((mantissa, ""));
            output.push_str(whole);
            output.push_str(fraction);
            output.extend(std::iter::repeat_n('0', 17 - whole.len() - fraction.len()));
            output.push_str(".0");
            return;
        }
        write_scientific(output, mantissa, exponent);
    } else if let Some(digits) = unsigned.strip_prefix("0.0000") {
        // PHP switches to scientific notation one decade sooner than serde_json.
        let digits = digits.trim_start_matches('0');
        let (first, rest) = digits.split_at(1);
        let mantissa = if rest.is_empty() {
            first.to_owned()
        } else {
            format!("{first}.{rest}")
        };
        write_scientific(output, &mantissa, "-5");
    } else {
        output.push_str(unsigned);
    }
}

fn write_scientific(output: &mut String, mantissa: &str, exponent: &str) {
    output.push_str(mantissa);
    if !mantissa.contains('.') {
        output.push_str(".0");
    }
    output.push('e');
    if !exponent.starts_with(['-', '+']) {
        output.push('+');
    }
    output.push_str(exponent);
}
