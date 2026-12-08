//! The command contract shared with the UI: `apps/desktop/commands.json`.
//!
//! The webview can only name a command from that file and pass typed parameters;
//! this module validates them and builds the fixed CLI argv. It mirrors
//! `apps/desktop/shared/argv.mjs` (which has the executable tests); keep both in sync.

use std::collections::HashMap;

use regex::Regex;
use serde::Deserialize;
use serde_json::{Map, Value};

/// The contract is compiled into the binary: it cannot be changed at runtime.
const SPEC_JSON: &str = include_str!("../../commands.json");

#[derive(Debug, Deserialize)]
pub struct Spec {
    pub commands: HashMap<String, Command>,
    pub spawn: HashMap<String, Command>,
}

#[derive(Debug, Deserialize)]
pub struct Command {
    pub argv: Vec<Part>,
    #[serde(default)]
    pub params: HashMap<String, ParamSpec>,
    pub stdin: Option<String>,
    #[serde(default)]
    pub output: Output,
    #[serde(default)]
    pub allow_nonzero: Vec<i32>,
    #[serde(default)]
    pub mode: Mode,
}

#[derive(Debug, Deserialize, Default, PartialEq, Eq, Clone, Copy)]
#[serde(rename_all = "lowercase")]
pub enum Output {
    Json,
    #[default]
    Text,
}

#[derive(Debug, Deserialize, Default, PartialEq, Eq, Clone, Copy)]
#[serde(rename_all = "lowercase")]
pub enum Mode {
    /// Served by the persistent `enigmabrowser rpc` sidecar.
    #[default]
    Rpc,
    /// Slow command: runs in its own short-lived CLI process.
    Process,
}

/// One argv element. Variant order matters for `untagged`: objects with a
/// distinguishing key must come before the bare `{ "param": … }` form.
#[derive(Debug, Deserialize)]
#[serde(untagged)]
pub enum Part {
    Literal(String),
    Flag { flag: String, param: String },
    Repeat { repeat: String, param: String },
    Bool { bool: String, param: String },
    Switch { switch: HashMap<String, String>, param: String },
    Param { param: String },
}

#[derive(Debug, Deserialize)]
pub struct ParamSpec {
    #[serde(rename = "type")]
    pub kind: String,
    pub max: Option<i64>,
    pub min: Option<i64>,
    pub pattern: Option<String>,
    pub values: Option<Vec<String>>,
    #[serde(default)]
    pub required: bool,
    #[serde(default)]
    pub allow_empty: bool,
}

pub struct Invocation {
    pub argv: Vec<String>,
    pub stdin: Option<String>,
}

pub fn load_spec() -> Spec {
    serde_json::from_str(SPEC_JSON).expect("commands.json is embedded at build time and must be valid")
}

fn is_control(c: char) -> bool {
    (c as u32) < 0x20
}

fn check_string(name: &str, spec: &ParamSpec, value: &Value) -> Result<String, String> {
    let s = value.as_str().ok_or_else(|| format!("{name} must be a string"))?;
    if s.is_empty() && !spec.allow_empty {
        return Err(format!("{name} must not be empty"));
    }
    if s.starts_with('-') {
        return Err(format!("{name} must not start with '-'"));
    }
    if s.chars().any(is_control) {
        return Err(format!("{name} must not contain control characters"));
    }
    if let Some(max) = spec.max {
        // JS counts UTF-16 code units; count the same way so both sides agree.
        if s.encode_utf16().count() as i64 > max {
            return Err(format!("{name} exceeds {max} characters"));
        }
    }
    if let Some(pattern) = &spec.pattern {
        let re = Regex::new(pattern).map_err(|e| format!("invalid pattern for {name}: {e}"))?;
        if !re.is_match(s) {
            return Err(format!("{name} has an invalid format"));
        }
    }
    Ok(s.to_owned())
}

/// Validated parameter values, rendered as the strings that go into argv/stdin.
enum Checked {
    One(String),
    Many(Vec<String>),
    Flag(bool),
}

fn validate(command: &Command, params: &Map<String, Value>) -> Result<HashMap<String, Checked>, String> {
    for key in params.keys() {
        if !command.params.contains_key(key) {
            return Err(format!("unknown parameter {key}"));
        }
    }
    let mut out = HashMap::new();
    for (name, spec) in &command.params {
        let value = match params.get(name) {
            None | Some(Value::Null) => {
                if spec.required {
                    return Err(format!("{name} is required"));
                }
                continue;
            }
            Some(v) => v,
        };
        let checked = match spec.kind.as_str() {
            "string" => Checked::One(check_string(name, spec, value)?),
            "secret" => {
                let s = value.as_str().filter(|s| !s.is_empty()).ok_or_else(|| format!("{name} is invalid"))?;
                if s.contains(['\r', '\n', '\0']) {
                    return Err(format!("{name} is invalid"));
                }
                Checked::One(s.to_owned())
            }
            "text" => {
                let s = value.as_str().filter(|s| !s.is_empty()).ok_or_else(|| format!("{name} is invalid"))?;
                if s.contains('\0') || spec.max.is_some_and(|m| s.encode_utf16().count() as i64 > m) {
                    return Err(format!("{name} is invalid"));
                }
                Checked::One(s.to_owned())
            }
            "path" => {
                let s = value.as_str().filter(|s| !s.is_empty()).ok_or_else(|| format!("{name} must be a file path"))?;
                if s.starts_with('-') || s.chars().any(is_control) {
                    return Err(format!("{name} must be a file path"));
                }
                Checked::One(s.to_owned())
            }
            "string[]" => {
                let items = value.as_array().filter(|a| a.len() <= 64).ok_or_else(|| format!("{name} must be a list"))?;
                let mut list = Vec::with_capacity(items.len());
                for (i, item) in items.iter().enumerate() {
                    list.push(check_string(&format!("{name}[{i}]"), spec, item)?);
                }
                Checked::Many(list)
            }
            "int" => {
                let n = value.as_i64().ok_or_else(|| format!("{name} must be an integer in range"))?;
                if spec.min.is_some_and(|m| n < m) || spec.max.is_some_and(|m| n > m) {
                    return Err(format!("{name} must be an integer in range"));
                }
                Checked::One(n.to_string())
            }
            "bool" => Checked::Flag(value.as_bool().ok_or_else(|| format!("{name} must be a boolean"))?),
            "enum" => {
                let s = value.as_str().unwrap_or_default();
                let allowed = spec.values.as_deref().unwrap_or_default();
                if !allowed.iter().any(|v| v == s) {
                    return Err(format!("{name} must be one of {}", allowed.join(", ")));
                }
                Checked::One(s.to_owned())
            }
            other => return Err(format!("unsupported parameter type {other}")),
        };
        out.insert(name.clone(), checked);
    }
    Ok(out)
}

/// Validate `params` and build the CLI argv (and stdin) for `command`.
pub fn build(command: &Command, params: &Map<String, Value>) -> Result<Invocation, String> {
    let values = validate(command, params)?;
    let mut argv = Vec::new();
    for part in &command.argv {
        match part {
            Part::Literal(s) => argv.push(s.clone()),
            Part::Flag { flag, param } => match values.get(param) {
                Some(Checked::One(v)) => argv.extend([flag.clone(), v.clone()]),
                Some(Checked::Flag(b)) => argv.extend([flag.clone(), b.to_string()]),
                _ => {}
            },
            Part::Repeat { repeat, param } => {
                if let Some(Checked::Many(list)) = values.get(param) {
                    for v in list {
                        argv.extend([repeat.clone(), v.clone()]);
                    }
                }
            }
            Part::Bool { bool, param } => {
                if let Some(Checked::Flag(true)) = values.get(param) {
                    argv.push(bool.clone());
                }
            }
            Part::Switch { switch, param } => {
                if let Some(Checked::Flag(b)) = values.get(param) {
                    let key = if *b { "true" } else { "false" };
                    argv.push(switch.get(key).ok_or("invalid switch template")?.clone());
                }
            }
            Part::Param { param } => match values.get(param) {
                Some(Checked::One(v)) => argv.push(v.clone()),
                _ => return Err(format!("{param} is required")),
            },
        }
    }
    let stdin = command.stdin.as_ref().map(|key| match values.get(key) {
        Some(Checked::One(v)) => format!("{v}\n"),
        _ => "\n".to_owned(),
    });
    Ok(Invocation { argv, stdin })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn params(v: Value) -> Map<String, Value> {
        v.as_object().unwrap().clone()
    }

    #[test]
    fn builds_create_argv() {
        let spec = load_spec();
        let inv = build(&spec.commands["profiles.create"],
            &params(json!({"name": "A", "tags": ["x", "y"], "headless": false, "viewport": "1280x800"}))).unwrap();
        assert_eq!(inv.argv, ["profiles", "create", "A", "--json", "--tag", "x", "--tag", "y", "--viewport", "1280x800", "--headed"]);
    }

    #[test]
    fn rejects_injection_and_unknown_params() {
        let spec = load_spec();
        let create = &spec.commands["profiles.create"];
        assert!(build(create, &params(json!({"name": "--help"}))).is_err());
        assert!(build(create, &params(json!({"name": "A", "evil": 1}))).is_err());
        assert!(build(create, &params(json!({"name": "A", "viewport": "big"}))).is_err());
        assert!(build(&spec.commands["activity.list"], &params(json!({"limit": 5000}))).is_err());
    }

    /// Every case in test/contract-cases.json (generated from the JavaScript builder, which is itself
    /// checked against the Python CLI parser) must give the same argv/stdin, or be rejected likewise.
    #[test]
    fn matches_shared_contract_cases() {
        let spec = load_spec();
        let fixture: Value = serde_json::from_str(include_str!("../../test/contract-cases.json")).unwrap();
        let cases = fixture["cases"].as_array().unwrap();
        assert!(cases.len() > 250);
        let mut mismatches = Vec::new();
        for case in cases {
            let name = case["command"].as_str().unwrap();
            let command = spec.commands.get(name).or_else(|| spec.spawn.get(name)).expect("command in spec");
            let result = build(command, case["params"].as_object().unwrap());
            let expect = &case["expect"];
            let ok = match (&result, expect["ok"].as_bool().unwrap()) {
                (Ok(inv), true) => {
                    let argv: Vec<String> = serde_json::from_value(expect["argv"].clone()).unwrap();
                    inv.argv == argv && inv.stdin.as_deref() == expect["stdin"].as_str()
                }
                (Err(_), false) => true,
                _ => false,
            };
            if !ok {
                mismatches.push(format!("{name} {} -> {:?}", case["params"], result.map(|i| (i.argv, i.stdin))));
            }
        }
        assert!(mismatches.is_empty(), "{} mismatches:\n{}", mismatches.len(), mismatches.join("\n"));
    }

    #[test]
    fn secrets_go_to_stdin() {
        let spec = load_spec();
        let inv = build(&spec.commands["enigmaproxy.set_api_key"], &params(json!({"api_key": "k-123"}))).unwrap();
        assert!(!inv.argv.iter().any(|a| a.contains("k-123")));
        assert_eq!(inv.stdin.as_deref(), Some("k-123\n"));
    }
}
