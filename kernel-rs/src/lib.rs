use ed25519_dalek::{Signature, Signer, SigningKey, Verifier, VerifyingKey};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeSet, HashMap, HashSet};

pub fn canonical_json(value: &Value) -> String {
    match value {
        Value::Null => "null".into(),
        Value::Bool(v) => v.to_string(),
        Value::Number(n) => n.to_string(),
        Value::String(s) => serde_json::to_string(s).unwrap(),
        Value::Array(items) => format!("[{}]", items.iter().map(canonical_json).collect::<Vec<_>>().join(",")),
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let body = keys.into_iter().map(|k| format!("{}:{}", canonical_json(&Value::String(k.clone())), canonical_json(&map[k]))).collect::<Vec<_>>().join(",");
            format!("{{{body}}}")
        }
    }
}

fn sha256_hex(data: &[u8]) -> String { hex::encode(Sha256::digest(data)) }
fn canonical_sha(value: &Value) -> String { sha256_hex(canonical_json(value).as_bytes()) }
fn text(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(s)) => s.trim().to_string(),
        Some(Value::Bool(v)) => v.to_string(),
        Some(Value::Number(n)) => n.to_string(),
        _ => String::new(),
    }
}
fn is_int(v: Option<&Value>) -> bool { v.and_then(Value::as_i64).is_some() }
fn is_nonneg_int(v: Option<&Value>) -> bool { v.and_then(Value::as_i64).map(|x| x >= 0).unwrap_or(false) }
fn currency(code: &str) -> bool { matches!(code, "USD"|"EUR"|"GBP"|"CAD"|"AUD"|"JPY"|"HKD"|"CNY"|"SGD") }
fn sorted_errors(errors: HashSet<String>) -> Vec<String> { errors.into_iter().collect::<BTreeSet<_>>().into_iter().collect() }
fn result_pass(errors: Vec<String>) -> Value { json!({"verdict": if errors.is_empty() {"PASS"} else {"FAIL"}, "errors": errors}) }

pub fn review_rebalance_ir(plan: &Value) -> Value {
    if !plan.is_object() { return json!({"verdict":"FAIL","errors":["plan_not_object"]}); }
    let mut errors = HashSet::new();
    if plan.get("schema").and_then(Value::as_str) != Some("adovo.rebalance-plan/1") { errors.insert("schema_mismatch".into()); }
    if plan.get("status").and_then(Value::as_str) != Some("PENDING_HUMAN_APPROVAL") { errors.insert("status_not_pending_human_approval".into()); }
    let curr = text(plan.get("currency")).to_uppercase();
    if !currency(&curr) { errors.insert("invalid_currency".into()); }
    let cap = plan.get("daily_account_cap_minor");
    let mut cap_value = cap.and_then(Value::as_i64).unwrap_or(0);
    if !is_nonneg_int(cap) { errors.insert("invalid_daily_account_cap_minor".into()); cap_value = 0; }
    let proposed_total = plan.get("proposed_total_daily_minor");
    let mut proposed_value = proposed_total.and_then(Value::as_i64).unwrap_or(-1);
    if !is_nonneg_int(proposed_total) { errors.insert("invalid_proposed_total_daily_minor".into()); proposed_value = -1; }
    let proposals = plan.get("proposals").and_then(Value::as_array).filter(|x| !x.is_empty()).cloned().unwrap_or_default();
    if proposals.is_empty() { errors.insert("proposals_missing_or_empty".into()); }
    let mut seen = HashSet::new();
    for (idx, p) in proposals.iter().enumerate() {
        if !p.is_object() { errors.insert(format!("proposal_{idx}_not_object")); continue; }
        let channel = text(p.get("channel"));
        if channel.is_empty() || !seen.insert(channel) { errors.insert(format!("proposal_{idx}_channel_invalid_or_duplicate")); }
        let cur = p.get("current_daily_minor"); let new = p.get("proposed_daily_minor"); let delta = p.get("delta_minor");
        if !is_nonneg_int(cur) { errors.insert(format!("proposal_{idx}_invalid_current_daily_minor")); }
        if !is_nonneg_int(new) { errors.insert(format!("proposal_{idx}_invalid_proposed_daily_minor")); }
        if !is_int(delta) { errors.insert(format!("proposal_{idx}_invalid_delta_minor")); }
        else if is_int(cur) && is_int(new) && delta.and_then(Value::as_i64) != new.and_then(Value::as_i64).zip(cur.and_then(Value::as_i64)).map(|(n,c)| n-c) {
            errors.insert(format!("proposal_{idx}_delta_mismatch"));
        }
    }
    let values: Vec<i64> = proposals.iter().filter_map(|p| p.get("proposed_daily_minor").and_then(Value::as_i64)).collect();
    if values.len() == proposals.len() && !proposals.is_empty() && values.iter().sum::<i64>() != proposed_value { errors.insert("proposed_total_mismatch".into()); }
    if proposed_value >= 0 && proposed_value > cap_value { errors.insert("exceeds_daily_account_cap_minor".into()); }
    if !curr.is_empty() && plan.get("cross_currency").and_then(Value::as_bool).unwrap_or(false) { errors.insert("cross_currency_forbidden".into()); }
    result_pass(sorted_errors(errors))
}

fn round_half_even(x: f64) -> i64 {
    let floor = x.floor(); let frac = x - floor;
    if frac < 0.5 { floor as i64 } else if frac > 0.5 { (floor + 1.0) as i64 } else if (floor as i64) % 2 == 0 { floor as i64 } else { (floor + 1.0) as i64 }
}

pub fn review_fx_consolidation_ir(doc: &Value) -> Value {
    if !doc.is_object() { return json!({"verdict":"FAIL","errors":["doc_not_object"]}); }
    let mut errors = HashSet::new();
    if doc.get("schema").and_then(Value::as_str) != Some("adovo.fx-consolidation/1") { errors.insert("schema_mismatch".into()); }
    let rep = text(doc.get("reporting_currency")).to_uppercase();
    if !currency(&rep) { errors.insert("invalid_reporting_currency".into()); }
    let date_ok = doc.get("fx_effective_date").and_then(Value::as_str).map(|s| !s.trim().is_empty()).unwrap_or(false);
    if !date_ok { errors.insert("missing_fx_effective_date".into()); }
    let rates_obj = doc.get("fx_rates_to_reporting").and_then(Value::as_object).filter(|m| !m.is_empty());
    if rates_obj.is_none() { errors.insert("fx_rates_missing".into()); }
    let mut rates: HashMap<String, f64> = HashMap::new();
    if let Some(map) = rates_obj {
        for (code, rate) in map {
            let normalized = code.trim().to_uppercase();
            if !currency(&normalized) { errors.insert(format!("invalid_fx_currency_{code}")); }
            let n = rate.as_f64().unwrap_or(0.0);
            if rate.is_boolean() || n <= 0.0 { errors.insert(format!("non_positive_fx_rate_{code}")); }
            rates.insert(normalized, n);
        }
        if let Some(rate) = map.get(&rep).and_then(Value::as_f64) { if rep != "" && rate != 1.0 { errors.insert("reporting_currency_rate_not_one".into()); } }
    }
    let mut canonical = Map::new();
    canonical.insert("reporting_currency".into(), doc.get("reporting_currency").cloned().unwrap_or(Value::Null));
    canonical.insert("effective_date".into(), doc.get("fx_effective_date").cloned().unwrap_or(Value::Null));
    canonical.insert("rates".into(), doc.get("fx_rates_to_reporting").cloned().unwrap_or(Value::Null));
    if doc.get("fx_table_sha256").and_then(Value::as_str) != Some(canonical_sha(&Value::Object(canonical)).as_str()) { errors.insert("fx_table_sha256_mismatch".into()); }
    let markets = doc.get("markets").and_then(Value::as_array).cloned().unwrap_or_default();
    if !doc.get("markets").map(Value::is_array).unwrap_or(false) { errors.insert("markets_not_list".into()); }
    for (idx, row) in markets.iter().enumerate() {
        if !row.is_object() { errors.insert(format!("market_{idx}_not_object")); continue; }
        let native_curr = text(row.get("native_currency"));
        if !rates.contains_key(&native_curr) { errors.insert(format!("market_{idx}_missing_fx_rate")); continue; }
        let native = row.get("native").filter(|v| v.is_object());
        let reporting = row.get("reporting").filter(|v| v.is_object());
        let (native, reporting) = match (native, reporting) { (Some(n), Some(r)) => (n, r), _ => { errors.insert(format!("market_{idx}_totals_not_object")); continue; } };
        for key in ["ad_spend_minor", "net_revenue_minor"] { if !is_nonneg_int(native.get(key)) { errors.insert(format!("market_{idx}_invalid_native_{key}")); } }
        let native_label = if native.get("currency").is_some() { text(native.get("currency")) } else { native_curr.clone() };
        if native_label != native_curr || text(reporting.get("currency")) != rep { errors.insert(format!("market_{idx}_currency_label_mismatch")); }
        for key in ["ad_spend_minor", "net_revenue_minor", "gross_profit_minor"] {
            if let (Some(n), Some(r)) = (native.get(key).and_then(Value::as_i64), reporting.get(key).and_then(Value::as_i64)) {
                let rate = rates.get(&native_curr).copied().unwrap_or(0.0);
                if rate > 0.0 && round_half_even(n as f64 * rate) != r { errors.insert(format!("market_{idx}_reporting_{key}_conversion_mismatch")); }
            }
        }
    }
    result_pass(sorted_errors(errors))
}

pub fn stage_preflight_ir(input: &Value) -> Result<Value, String> {
    let args = input.get("args").and_then(Value::as_array).ok_or("args must be an array")?;
    let plan = args.get(0).unwrap_or(&Value::Null); let m = args.get(1).unwrap_or(&Value::Null); let mandate = args.get(2).unwrap_or(&Value::Null);
    let workspace = input.get("kwargs").and_then(|k| k.get("workspace_root")).map(|v| text(Some(v))).filter(|s| !s.is_empty()).unwrap_or_else(|| "ir-preflight".into());
    if !plan.is_object() || !m.is_object() || !mandate.is_object() { return Ok(json!({"verdict":"BLOCKED","initial_status":"PAUSED","reason_codes":["input_not_object"],"claims":[]})); }
    let mut reasons: HashSet<String> = HashSet::new();
    let passing = |v: &Value| matches!(text(v.get("verdict")).as_str(), "PASS"|"PASS_WITH_GAP");
    if text(plan.get("status")) != "READY" || !passing(plan) { reasons.insert("PLAN_NOT_READY_OR_VERDICT_NOT_PASSING".into()); }
    let plan_sha = text(plan.get("plan_sha256"));
    if plan_sha.is_empty() || text(m.get("plan_sha256")) != plan_sha { reasons.insert("MATCH_PLAN_SHA_MISMATCH".into()); }
    if !passing(m) { reasons.insert("MATCH_VERDICT_NOT_PASSING".into()); }
    if text(mandate.get("exclude_existing_customers_sha256")).is_empty() { reasons.insert("MANDATE_MISSING_EXCLUDE_EXISTING_CUSTOMERS".into()); }
    if !text(mandate.get("currency")).is_empty() && !text(plan.get("currency")).is_empty() && text(mandate.get("currency")) != text(plan.get("currency")) { reasons.insert("MANDATE_CURRENCY_MISMATCH".into()); }
    let channel = text(plan.get("channel"));
    let arms = plan.get("arms").and_then(Value::as_array).cloned().unwrap_or_default();
    if channel.is_empty() || arms.is_empty() { reasons.insert("PLAN_CHANNEL_OR_ARMS_INVALID".into()); }
    let mut claims = Vec::new();
    for (idx, arm) in arms.iter().enumerate() {
        if !arm.is_object() { reasons.insert(format!("ARM_{idx}_NOT_OBJECT")); continue; }
        let arm_id = text(arm.get("arm_id"));
        let budget = arm.get("daily_budget_minor");
        let label = if arm_id.is_empty() { idx.to_string() } else { arm_id.clone() };
        if arm_id.is_empty() { reasons.insert(format!("ARM_{idx}_MISSING_ARM_ID")); }
        if !is_nonneg_int(budget) || budget.and_then(Value::as_i64) == Some(0) { reasons.insert(format!("ARM_{label}_INVALID_DAILY_BUDGET_MINOR")); }
        if text(arm.get("tagged_url")).is_empty() || text(arm.get("hook_headline")).is_empty() || text(arm.get("primary_copy")).is_empty() { reasons.insert(format!("ARM_{label}_INCOMPLETE_CREATIVE_SPEC")); }
        if !arm_id.is_empty() && !plan_sha.is_empty() && !channel.is_empty() {
            let key_doc = json!({"workspace":workspace,"channel":channel,"plan_sha256":plan_sha,"arm_id":arm_id});
            claims.push(json!({"arm_id":arm_id,"claim_key":canonical_sha(&key_doc),"initial_status":"PAUSED","daily_budget_minor":if is_int(budget) { budget.cloned().unwrap_or(Value::Null) } else { Value::Null }}));
        }
    }
    claims.sort_by(|a,b| text(a.get("arm_id")).cmp(&text(b.get("arm_id"))));
    let codes: Vec<String> = reasons.into_iter().collect::<BTreeSet<_>>().into_iter().collect();
    Ok(json!({"verdict":if codes.is_empty(){"PASS"}else{"BLOCKED"},"initial_status":"PAUSED","reason_codes":codes,"claims":claims}))
}

fn hex_bytes(payload: &Value, key: &str, expected: Option<usize>) -> Result<Vec<u8>, String> {
    let raw = payload.get(key).and_then(Value::as_str).ok_or_else(|| format!("{key}_not_string"))?;
    let data = hex::decode(raw).map_err(|_| format!("{key}_invalid_hex"))?;
    if expected.map(|n| n != data.len()).unwrap_or(false) { return Err(format!("{key}_wrong_length")); }
    Ok(data)
}

pub fn review_ed25519_ir(payload: &Value) -> Value {
    if !payload.is_object() { return json!({"verdict":"FAIL","reason":"payload_not_object"}); }
    let result: Result<Value, String> = (|| {
        let message = if payload.get("message_hex").is_some() { hex_bytes(payload, "message_hex", None)? }
            else if payload.get("message_utf8").and_then(Value::as_str).is_some() { payload["message_utf8"].as_str().unwrap().as_bytes().to_vec() }
            else { return Err("message_missing".into()); };
        let ok;
        if payload.get("seed_hex").is_some() {
            let seed: [u8;32] = hex_bytes(payload, "seed_hex", Some(32))?.try_into().unwrap();
            let signer = SigningKey::from_bytes(&seed);
            let pub_bytes = signer.verifying_key().to_bytes();
            let sig_bytes = signer.sign(&message).to_bytes();
            let expected_pub = text(payload.get("expected_public_key_hex"));
            if !expected_pub.is_empty() && hex::encode(pub_bytes) != expected_pub.to_lowercase() { return Ok(json!({"verdict":"FAIL","reason":"derived_public_key_mismatch"})); }
            let expected_sig = text(payload.get("expected_signature_hex"));
            if !expected_sig.is_empty() && hex::encode(sig_bytes) != expected_sig.to_lowercase() { return Ok(json!({"verdict":"FAIL","reason":"signature_mismatch"})); }
            ok = signer.verifying_key().verify(&message, &Signature::from_bytes(&sig_bytes)).is_ok();
        } else {
            let pub_vec = hex_bytes(payload, "public_key_hex", Some(32))?;
            let sig_vec = hex_bytes(payload, "signature_hex", Some(64))?;
            let pub_arr: [u8;32] = pub_vec.try_into().unwrap();
            let sig_arr: [u8;64] = sig_vec.try_into().unwrap();
            ok = match VerifyingKey::from_bytes(&pub_arr) { Ok(vk) => vk.verify(&message, &Signature::from_bytes(&sig_arr)).is_ok(), Err(_) => false };
        }
        Ok(json!({"verdict":if ok{"PASS"}else{"FAIL"},"reason":if ok{"verified"}else{"signature_invalid"},"message_sha256":sha256_hex(&message)}))
    })();
    result.unwrap_or_else(|reason| json!({"verdict":"FAIL","reason":reason}))
}

pub fn execute(operation: &str, input: &Value) -> Result<Value, String> {
    match operation {
        "review-rebalance-ir" => Ok(review_rebalance_ir(input)),
        "review-fx-consolidation-ir" => Ok(review_fx_consolidation_ir(input)),
        "stage-preflight-ir" => stage_preflight_ir(input),
        "review-ed25519-ir" => Ok(review_ed25519_ir(input)),
        _ => Err(format!("unknown operation: {operation}")),
    }
}
