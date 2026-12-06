//! S3-M measurement prototype: AES-256-CMAC row PRF for the pool-index draw. Throwaway.
//!
//! K = HKDF-SHA256(salt "decoy-engine/row-cmac/v1", ikm = mask_key, info = u32_be(len ns) || ns).
//! Row PRF = AES-CMAC_K(version | u32_be(len ns) | ns | u32_be(len src) | src); the draw is the
//! first 8 bytes of the 16-byte tag as a big-endian u64.

use aes::Aes256;
use cmac::{Cmac, KeyInit, Mac};
use hkdf::Hkdf;
use sha2::Sha256;

use crate::derive::DeriveError;

const SALT: &[u8] = b"decoy-engine/row-cmac/v1";
const VERSION: u8 = 7;

#[derive(Clone)]
pub struct RowCmacContext {
    keyed: Cmac<Aes256>,
    prefix: Vec<u8>,
}

impl RowCmacContext {
    pub fn new(mask_key: &[u8], namespace: &str) -> Result<Self, DeriveError> {
        if mask_key.len() != 8 && mask_key.len() != 32 {
            return Err(DeriveError::new(
                "seed_wrong_length",
                "mask_key must be 8 or 32 bytes",
            ));
        }
        if namespace.is_empty() {
            return Err(DeriveError::new(
                "namespace_empty",
                "namespace must be non-empty",
            ));
        }
        let ns = namespace.as_bytes();
        let ns_len = u32::try_from(ns.len())
            .map_err(|_| DeriveError::new("namespace_length_overflow", "namespace too long"))?
            .to_be_bytes();
        let mut info = Vec::with_capacity(4 + ns.len());
        info.extend_from_slice(&ns_len);
        info.extend_from_slice(ns);
        let mut key = [0u8; 32];
        Hkdf::<Sha256>::new(Some(SALT), mask_key)
            .expand(&info, &mut key)
            .expect("32 bytes is within the HKDF bound");
        let keyed = <Cmac<Aes256> as KeyInit>::new_from_slice(&key).expect("32-byte AES-256 key");
        let mut prefix = Vec::with_capacity(5 + ns.len());
        prefix.push(VERSION);
        prefix.extend_from_slice(&ns_len);
        prefix.extend_from_slice(ns);
        Ok(Self { keyed, prefix })
    }

    #[inline]
    pub fn draw_row(&self, canonical_source: &[u8]) -> Result<u64, DeriveError> {
        let src_len = u32::try_from(canonical_source.len())
            .map_err(|_| DeriveError::new("source_length_overflow", "source too long"))?;
        let mut mac = self.keyed.clone();
        mac.update(&self.prefix);
        mac.update(&src_len.to_be_bytes());
        mac.update(canonical_source);
        let tag = mac.finalize().into_bytes();
        Ok(u64::from_be_bytes(
            tag[..8].try_into().expect("16-byte tag"),
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rfc4493_empty_message() {
        let key = [
            0x2b, 0x7e, 0x15, 0x16, 0x28, 0xae, 0xd2, 0xa6, 0xab, 0xf7, 0x15, 0x88, 0x09, 0xcf,
            0x4f, 0x3c,
        ];
        let mut m = <Cmac<aes::Aes128> as KeyInit>::new_from_slice(&key).unwrap();
        m.update(b"");
        let t = m.finalize().into_bytes();
        assert_eq!(t[..4], [0xbb, 0x1d, 0x69, 0x29]);
    }
}
