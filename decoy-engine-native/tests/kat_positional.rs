//! A7 (Rust): the positional PRF kernel reproduces `vectors/positional_prf_kat.json` exactly.
//!
//! Three computations must agree: the shared fixture (generated from the Python reference), the
//! kernel (`positional::PositionalPrfContext` and `batch::derive_position_index_array`), and a
//! third built here from the `hkdf` and `aes` crates directly, so a wrong kernel cannot pin itself.
//! The same file runs on x86_64 AES-NI, on aarch64 ARMv8 and on the software backend
//! (`RUSTFLAGS='--cfg aes_backend="soft"'`); `DECOY_EXPECT_AES_BACKEND=soft` marks that run.

use _kernel::batch::derive_position_index_array;
use _kernel::positional::PositionalPrfContext;
use aes::cipher::{BlockCipherEncrypt, KeyInit};
use aes::Aes256;
use arrow_array::UInt64Array;
use hkdf::Hkdf;
use serde::Deserialize;
use sha2::Sha256;

const SALT: &[u8] = b"decoy-engine/positional-prf/v1";

#[derive(Deserialize)]
struct Fixture {
    tag: String,
    key_cases: Vec<KeyCase>,
    index_cases: Vec<IndexCase>,
    error_cases: Vec<ErrorCase>,
}

#[derive(Deserialize)]
struct KeyCase {
    root_hex: String,
    namespace: String,
    key_hex: String,
}

#[derive(Deserialize)]
struct IndexCase {
    name: String,
    root_hex: String,
    namespace: String,
    code: u64,
    positions: Vec<String>,
    pool_size: i64,
    expected_index: Vec<u64>,
}

#[derive(Deserialize)]
struct ErrorCase {
    name: String,
    root_hex: String,
    namespace: String,
    pool_size: i64,
    expected_error_code: String,
}

fn load() -> Fixture {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/vectors/positional_prf_kat.json"
    );
    let text = std::fs::read_to_string(path).expect("positional PRF fixture must be present");
    serde_json::from_str(&text).expect("positional PRF fixture must parse")
}

fn unhex(s: &str) -> Vec<u8> {
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).expect("hex"))
        .collect()
}

fn positions(case: &IndexCase) -> Vec<u64> {
    case.positions
        .iter()
        .map(|p| p.parse().expect("u64 position"))
        .collect()
}

/// The third computation: HKDF and AES from their crates, one block at a time.
fn independent_key(root: &[u8], namespace: &str) -> [u8; 32] {
    let mut info = (namespace.len() as u32).to_be_bytes().to_vec();
    info.extend_from_slice(namespace.as_bytes());
    let mut key = [0u8; 32];
    Hkdf::<Sha256>::new(Some(SALT), root)
        .expand(&info, &mut key)
        .expect("32 bytes is in range");
    key
}

fn independent_index(key: &[u8; 32], code: u64, position: u64, pool_size: u64) -> u64 {
    let cipher = Aes256::new(key.into());
    let mut block = [0u8; 16];
    block[..8].copy_from_slice(&code.to_be_bytes());
    block[8..].copy_from_slice(&position.to_be_bytes());
    let mut out = block.into();
    cipher.encrypt_block(&mut out);
    u64::from_be_bytes(out[..8].try_into().unwrap()) % pool_size
}

#[test]
fn backend_matches_the_build() {
    let expected = std::env::var("DECOY_EXPECT_AES_BACKEND").unwrap_or_else(|_| "native".into());
    let soft = cfg!(aes_backend = "soft");
    // CI greps this line: the job fails if the positional test did not run.
    println!(
        "positional-prf aes backend: {}",
        if soft { "soft" } else { "native" }
    );
    assert_eq!(
        soft,
        expected == "soft",
        "build backend differs from the expected one"
    );
}

#[test]
fn fixture_tag_is_pinned() {
    assert_eq!(load().tag, "positional-prf/v1");
}

#[test]
fn keys_match_the_fixture_and_the_independent_derivation() {
    for case in load().key_cases {
        let root = unhex(&case.root_hex);
        let key = independent_key(&root, &case.namespace);
        assert_eq!(
            hex(&key),
            case.key_hex,
            "independent key for {:?}",
            case.namespace
        );
        PositionalPrfContext::new(&root, &case.namespace).expect("context");
    }
}

fn hex(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
}

#[test]
fn indices_match_the_fixture_and_the_independent_derivation() {
    let fixture = load();
    assert!(fixture.index_cases.len() >= 30);
    for case in &fixture.index_cases {
        let root = unhex(&case.root_hex);
        let pos = positions(case);
        let key = independent_key(&root, &case.namespace);
        for (p, want) in pos.iter().zip(&case.expected_index) {
            let got = independent_index(&key, case.code, *p, case.pool_size as u64);
            assert_eq!(got, *want, "{}: independent computation at {p}", case.name);
        }
        let ctx = PositionalPrfContext::new(&root, &case.namespace).expect("context");
        let mut out = vec![0u64; pos.len()];
        ctx.fill_indices(case.code, &pos, case.pool_size as u64, &mut out);
        assert_eq!(out, case.expected_index, "{}: kernel context", case.name);
    }
}

#[test]
fn batch_entry_matches_at_every_thread_count_and_group_boundary() {
    for case in load().index_cases.iter().take(6) {
        let root = unhex(&case.root_hex);
        let base = positions(case);
        // 37 rows cross the groups of 8 and leave a tail; null rows stay null.
        let rows: Vec<Option<u64>> = (0..37)
            .map(|i| {
                if i % 11 == 5 {
                    None
                } else {
                    Some(base[i % base.len()])
                }
            })
            .collect();
        let array = UInt64Array::from(rows.clone());
        let want: Vec<Option<u64>> = rows
            .iter()
            .map(|r| r.map(|p| case.expected_index[base.iter().position(|b| *b == p).unwrap()]))
            .collect();
        for threads in [1usize, 2, 4] {
            let got = derive_position_index_array(
                &array,
                &root,
                &case.namespace,
                case.code,
                case.pool_size,
                threads,
            )
            .expect("batch");
            let got: Vec<Option<u64>> = got.iter().collect();
            assert_eq!(got, want, "{} threads={threads}", case.name);
        }
    }
}

#[test]
fn refusals_carry_the_fixture_codes_and_no_secret_text() {
    for case in load().error_cases {
        let root = unhex(&case.root_hex);
        let array = UInt64Array::from(vec![0u64]);
        let err = derive_position_index_array(&array, &root, &case.namespace, 1, case.pool_size, 1)
            .expect_err(&case.name);
        assert_eq!(err.code(), case.expected_error_code, "{}", case.name);
        let text = format!("{err:?} {}", err.detail());
        if !root.is_empty() {
            assert!(!text.contains(&hex(&root)), "{} leaks the root", case.name);
        }
    }
}

#[test]
fn context_debug_never_prints_the_key() {
    let root = unhex("0001020304050607");
    let ctx = PositionalPrfContext::new(&root, "foo").unwrap();
    let text = format!("{ctx:?}");
    assert!(!text.contains("dedd802b"), "{text}");
}

/// A10 record, not a CI gate: `cargo test --release --test kat_positional -- --ignored --nocapture`.
/// One thread, key schedule built once; the HMAC figure is the existing index kernel on the same host.
#[test]
#[ignore = "speed record for the slice report"]
fn speed_record() {
    use std::time::Instant;
    const N: usize = 2_000_000;
    let root = unhex("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f");
    let positions = UInt64Array::from((0..N as u64).collect::<Vec<_>>());
    let t = Instant::now();
    let out = derive_position_index_array(&positions, &root, "pool.city", 1, 10_000, 1).unwrap();
    let prf = t.elapsed().as_nanos() as f64 / N as f64;
    let strings = arrow_array::StringArray::from_iter_values((0..N).map(|i| i.to_string()));
    let t = Instant::now();
    let hmac =
        _kernel::batch::derive_index_array(&strings, Some(&root), "pool.city", 10_000, 1).unwrap();
    let hmac_ns = t.elapsed().as_nanos() as f64 / N as f64;
    assert_eq!(out.len(), hmac.len());
    println!(
        "speed backend={} prf_ns_per_row={prf:.1} hmac_ns_per_row={hmac_ns:.1}",
        if cfg!(aes_backend = "soft") {
            "soft"
        } else {
            "native"
        }
    );
}

#[test]
fn pool_size_limits_match_the_index_kernel() {
    use _kernel::batch::{derive_index_array, PoolSize};
    let positions = UInt64Array::from(vec![0u64, 1]);
    let strings = arrow_array::StringArray::from_iter_values(["a", "b"]);
    let root = [7u8; 8];
    for (n, code) in [
        (0i64, Some("pool_size_invalid")),
        (1, None),
        (1 << 56, None),
        ((1 << 56) + 1, Some("pool_size_overflow")),
    ] {
        let p = derive_position_index_array(&positions, &root, "ns", 1, n, 1);
        let i = derive_index_array(&strings, Some(&root), "ns", n, 1);
        assert_eq!(
            p.as_ref().err().map(|e| e.code().to_owned()),
            code.map(String::from)
        );
        assert_eq!(
            i.as_ref().err().map(|e| e.code().to_owned()),
            code.map(String::from)
        );
    }
    assert_eq!(
        PoolSize::NotAnInteger.resolve().unwrap_err().code(),
        "pool_size_type"
    );
}
