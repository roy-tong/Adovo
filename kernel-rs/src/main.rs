use adovo_kernel::execute;
use std::io::{self, Read};

fn main() {
    let operation = std::env::args().nth(1).unwrap_or_default();
    if operation == "--version" || operation == "version" {
        println!("{}", env!("CARGO_PKG_VERSION"));
        return;
    }
    let mut raw = String::new();
    if io::stdin().read_to_string(&mut raw).is_err() {
        eprintln!("stdin read failed");
        std::process::exit(2);
    }
    let input: serde_json::Value = match serde_json::from_str(&raw) {
        Ok(value) => value,
        Err(error) => {
            eprintln!("invalid JSON: {error}");
            std::process::exit(2);
        }
    };
    match execute(&operation, &input) {
        Ok(value) => println!("{}", adovo_kernel::canonical_json(&value)),
        Err(message) => {
            println!("{}", serde_json::json!({"code":"KERNEL_ERROR","message":message}));
            std::process::exit(1);
        }
    }
}
