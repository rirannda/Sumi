//! Regenerate the offline catalog from the same Typst version as the Python wheel.
//! cargo run --quiet --manifest-path scripts/completion-catalog/Cargo.toml > sumi/assets/completion.json
use serde_json::{Value as Json, json};
use std::collections::{BTreeMap, BTreeSet};
use typst::foundations::{CastInfo, Func, Repr, Scope, Value};
use typst::{Library, LibraryExt};

fn choices(path: &str, param: &str, info: &CastInfo, out: &mut BTreeSet<String>) {
    match info {
        CastInfo::Value(value, _) => {
            out.insert(value.repr().to_string());
        }
        CastInfo::Type(ty) => {
            let words = match ty.short_name() {
                "bool" => "true false",
                "auto" => "auto",
                "none" => "none",
                "direction" if path == "stack" => "ltr rtl ttb btt",
                "direction" => "ltr rtl",
                "alignment" => match (path, param) {
                    ("page", "binding") => "left right",
                    ("table.hline" | "grid.hline" | "figure.caption", "position") => "top bottom",
                    ("table.vline" | "grid.vline", "position") | ("par.line", "number-margin") => {
                        "start left right end"
                    }
                    ("str.trim", "at") => "start end",
                    ("math.mat" | "math.vec" | "raw", "align") | ("par.line", "number-align") => {
                        "start left center right end"
                    }
                    ("figure", "placement") | ("box", "baseline") => "top horizon bottom",
                    _ => "left center right top horizon bottom start end",
                },
                "length" => "1pt 1em 12pt",
                "ratio" => "50% 100%",
                "color" => {
                    "black white gray silver red blue green navy teal aqua purple orange yellow lime maroon olive fuchsia"
                }
                _ => "",
            };
            out.extend(words.split_whitespace().map(str::to_owned));
        }
        CastInfo::Union(infos) => infos.iter().for_each(|v| choices(path, param, v, out)),
        CastInfo::Any => {}
    }
}

fn signature(path: &str, func: &Func) -> Json {
    let mut named = BTreeMap::new();
    let mut positional = Vec::new();
    let mut settable = Vec::new();
    for info in func.params() {
        let Some(p) = info.to_native() else { continue };
        let mut options = BTreeSet::new();
        choices(path, p.name, &p.input, &mut options);
        if p.named {
            named.insert(p.name, options.clone());
        }
        if p.positional {
            positional.push(options);
        }
        if p.named && p.settable {
            settable.push(p.name);
        }
    }
    json!({ "named": named, "positional": positional, "settable": settable })
}

fn collect(scope: &Scope, prefix: &str, catalog: &mut BTreeMap<String, Json>) {
    for (name, binding) in scope.iter() {
        if name == "std" || binding.deprecation().is_some() {
            continue;
        }
        let path = format!("{prefix}{name}");
        let nested = match binding.read() {
            Value::Func(f) => {
                catalog.insert(path.clone(), signature(&path, f));
                f.scope()
            }
            Value::Type(t) => {
                if let Ok(f) = t.constructor() {
                    catalog.insert(path.clone(), signature(&path, &f));
                }
                Some(t.scope())
            }
            Value::Module(m) => Some(m.scope()),
            _ => None,
        };
        if let Some(children) = nested {
            collect(children, &format!("{path}."), catalog);
        }
    }
}

fn main() {
    let mut catalog = BTreeMap::new();
    collect(Library::default().global.scope(), "", &mut catalog);
    // One function per line keeps changes to individual signatures reviewable.
    let lines: Vec<_> = catalog
        .iter()
        .map(|(k, v)| format!("  {}: {}", json!(k), v))
        .collect();
    println!("{{\n{}\n}}", lines.join(",\n"));
}
