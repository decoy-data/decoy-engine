//! The positional PRF: a keyed index draw from a row number (NATIVE-THREADS-DEFAULT S2b).
//!
//! ```text
//! K     = HKDF-SHA256(salt = "decoy-engine/positional-prf/v1", ikm = root,
//!                     info = u32_be(len(ns_utf8)) || ns_utf8, L = 32)
//! block = u64_be(code) || u64_be(position)            one 16-byte AES block
//! index = u64_be(AES-256_K(block)[0..8]) mod pool_size
//! ```
//!
//! Byte-identical to the Python reference `decoy_engine.determinism._positional_prf`; the shared
//! `vectors/positional_prf_kat.json` pins both (`tests/kat_positional.rs`). Every block is
//! independent, so the batch is plain ECB: no chaining or counter state crosses rows, and a row's
//! index does not depend on the thread split. The cipher is the audited `aes` crate (AES-NI on
//! x86_64, ARMv8 crypto on aarch64, constant-time software elsewhere); nothing is hand-rolled.
//!
//! Errors reuse `derive`'s codes and carry no root, key or position. `Debug` is the RustCrypto
//! key-redacted form.

use aes::cipher::{Block, BlockCipherEncrypt, KeyInit};
use aes::Aes256;
use hkdf::Hkdf;
use sha2::Sha256;

use crate::derive::{DeriveError, SEED_LENGTHS};

const SALT: &[u8] = b"decoy-engine/positional-prf/v1";

/// Blocks encrypted per call, so the backend can pipeline them.
const GROUP: usize = 8;

/// The AES key for one (root, namespace), built once per batch.
#[derive(Debug, Clone)]
pub struct PositionalPrfContext {
    cipher: Aes256,
}

impl PositionalPrfContext {
    /// Refuses what `derive` refuses, in its order: root length, then an empty namespace.
    pub fn new(root: &[u8], namespace: &str) -> Result<Self, DeriveError> {
        if !SEED_LENGTHS.contains(&root.len()) {
            return Err(DeriveError::new(
                "seed_wrong_length",
                format!(
                    "mask_key must be 8 (job_seed) or 32 (mask_key) bytes; got {}",
                    root.len()
                ),
            ));
        }
        if namespace.is_empty() {
            return Err(DeriveError::new(
                "namespace_empty",
                "namespace must be non-empty",
            ));
        }
        let ns = namespace.as_bytes();
        // `str::len()` is the UTF-8 byte count; a namespace past u32 is not a real input, and the
        // Python side frames it the same way, so the cast cannot disagree for any admitted size.
        let mut info = Vec::with_capacity(4 + ns.len());
        info.extend_from_slice(&(ns.len() as u32).to_be_bytes());
        info.extend_from_slice(ns);
        let mut key = [0u8; 32];
        Hkdf::<Sha256>::new(Some(SALT), root)
            .expand(&info, &mut key)
            .expect("32-byte HKDF-SHA256 output is always within the RFC 5869 length bound");
        Ok(Self {
            cipher: Aes256::new(&key.into()),
        })
    }

    /// Writes `positions.len()` indices in `[0, pool_size)` into `out`, in groups of 8 blocks.
    /// `pool_size` must be at least 1 (the callers check it); `out` must match `positions`.
    pub fn fill_indices(&self, code: u64, positions: &[u64], pool_size: u64, out: &mut [u64]) {
        assert_eq!(positions.len(), out.len(), "one output slot per position");
        let code_be = code.to_be_bytes();
        for (pos, dst) in positions.chunks(GROUP).zip(out.chunks_mut(GROUP)) {
            let mut blocks = [Block::<Aes256>::default(); GROUP];
            for (block, position) in blocks.iter_mut().zip(pos) {
                block[..8].copy_from_slice(&code_be);
                block[8..].copy_from_slice(&position.to_be_bytes());
            }
            self.cipher.encrypt_blocks(&mut blocks[..pos.len()]);
            for (slot, block) in dst.iter_mut().zip(&blocks) {
                let head = u64::from_be_bytes(block[..8].try_into().expect("8 of 16 bytes"));
                *slot = head % pool_size;
            }
        }
    }
}
