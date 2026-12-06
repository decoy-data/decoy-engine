//! Checksum-scheme body permutation for the native FPE batch path.
//!
//! Ports `transforms/_fpe_checksum.py::_fpe_checksum_permute` for the six native schemes. The
//! value arrives with its separators already removed by `fpe::fpe_one` (strict membership in the
//! configured charset). Here the scheme's length rule and, going forward, its check digit are
//! verified, the body is permuted with the shared `fpe::permute`, and the check digit is
//! recomputed. The permutation alphabet is not the configured charset: digit schemes permute over
//! canonical `0123456789`, and vin over the configured charset filtered to the VIN alphabet in
//! its configured order (FF1 numerals are indexes into that string, so the order is part of the
//! ciphertext). The check slot is never permuted, so a lowercase check character is accepted
//! and comes back uppercase.
//!
//! Inputs stay inside the ASCII alphabets the Python route admits. The oracle's Unicode digit
//! and case normalization is not ported.

use aes::Aes256;
use fpe::ff1::FF1;

use crate::checksum::{check_digit, length_ok, validate, Scheme};
use crate::fpe::{permute, ResolvedConfig};

pub const CODE_CHECKSUM_UNSUPPORTED: &str = "fpe_checksum_unsupported";
pub const CODE_CHECKSUM_INVALID_SOURCE: &str = "fpe_checksum_invalid_source";

const DIGITS: &str = "0123456789";
/// 49 CFR 565: digits and capital letters without I, O and Q.
const VIN_ALPHABET: &str = "0123456789ABCDEFGHJKLMNPRSTUVWXYZ";

/// The batch-wide checksum state: the scheme plus the permutation config and its FF1 instance,
/// both built once on the permutation alphabet.
pub(crate) struct ChecksumMode<'a> {
    pub(crate) scheme: Scheme,
    pub(crate) cfg: &'a ResolvedConfig<'a>,
    pub(crate) ff1: Option<&'a FF1<Aes256>>,
}

/// The longest value a fixed-width scheme can accept, `None` for luhn (any length of 2 or more).
pub(crate) fn length_ceiling(scheme: Scheme) -> Option<usize> {
    match scheme {
        Scheme::Luhn => None,
        Scheme::Npi => Some(10),
        Scheme::Ean13 | Scheme::Isbn13 => Some(13),
        Scheme::Gtin => Some(14),
        Scheme::Vin => Some(17),
    }
}

/// Decide an overlength cell before any row buffer exists, in the oracle's order. Counts the
/// in-charset characters and stops at the first one past `limit` when separators are preserved
/// (`fpe_checksum_unsupported`, as the oracle does after its fixed digit count). Without
/// separators every character must be in the charset first, so an out-of-charset character
/// anywhere still wins (`fpe_unencryptable_value`) and the scan reads the whole cell, still
/// without copying it. `None` means the cell is within the ceiling: the normal path decides.
pub(crate) fn overlength_code(
    chars: impl Iterator<Item = char>,
    in_charset: impl Fn(char) -> bool,
    preserve_separators: bool,
    limit: usize,
) -> Option<&'static str> {
    let mut count = 0usize;
    for ch in chars {
        if in_charset(ch) {
            count += 1;
            if preserve_separators && count > limit {
                return Some(CODE_CHECKSUM_UNSUPPORTED);
            }
        } else if !preserve_separators {
            return Some(crate::fpe::CODE_UNENCRYPTABLE_VALUE);
        }
    }
    (count > limit).then_some(CODE_CHECKSUM_UNSUPPORTED)
}

/// The alphabet the body is permuted over (`_fpe_checksum_permute`): canonical digits, or for vin
/// the configured charset kept in order and filtered to the VIN alphabet, with digits when fewer
/// than two symbols remain.
pub fn permutation_alphabet(scheme: Scheme, charset: &[char]) -> Vec<char> {
    if scheme == Scheme::Vin {
        let filtered: Vec<char> = charset
            .iter()
            .copied()
            .filter(|c| VIN_ALPHABET.contains(*c))
            .collect();
        if filtered.len() >= 2 {
            return filtered;
        }
    }
    DIGITS.chars().collect()
}

/// Permute (or invert) one separator-free value and return it with its recomputed check digit.
pub(crate) fn checksum_value(
    mode: &ChecksumMode<'_>,
    tweak: &[u8],
    s: &[char],
    forward: bool,
) -> Result<String, &'static str> {
    let scheme = mode.scheme;
    let n = s.len();
    if !length_ok(scheme, n) {
        return Err(CODE_CHECKSUM_UNSUPPORTED);
    }
    if forward && !validate(scheme, s) {
        return Err(CODE_CHECKSUM_INVALID_SOURCE);
    }
    let run = |body: &[char]| permute(mode.cfg, mode.ff1, tweak, body, forward);
    // The pinned leading digit (npi) and bookland prefix (isbn13) skip `permute`.
    let pinned_digits = |part: &[char]| {
        if part.iter().all(char::is_ascii_digit) {
            Ok(())
        } else {
            Err(CODE_CHECKSUM_UNSUPPORTED)
        }
    };
    match scheme {
        Scheme::Luhn | Scheme::Ean13 | Scheme::Gtin => {
            let mut out = run(&s[..n - 1])?;
            let check = check_digit(scheme, &out.chars().collect::<Vec<_>>());
            out.push(check);
            Ok(out)
        }
        Scheme::Npi => {
            pinned_digits(&s[..1])?;
            Ok(with_pinned(scheme, &s[..1], run(&s[1..9])?))
        }
        Scheme::Isbn13 => {
            pinned_digits(&s[..3])?;
            Ok(with_pinned(scheme, &s[..3], run(&s[3..12])?))
        }
        Scheme::Vin => {
            let mut raw = s[..8].to_vec();
            raw.extend_from_slice(&s[9..]);
            let enc: Vec<char> = run(&raw)?.chars().collect();
            let check = check_digit(scheme, &enc);
            let mut out: String = enc[..8].iter().collect();
            out.push(check);
            out.extend(&enc[8..]);
            Ok(out)
        }
    }
}

/// Pinned prefix, permuted middle, recomputed check digit (npi and isbn13).
fn with_pinned(scheme: Scheme, prefix: &[char], middle: String) -> String {
    let mut body: Vec<char> = prefix.to_vec();
    body.extend(middle.chars());
    let check = check_digit(scheme, &body);
    let mut out: String = body.into_iter().collect();
    out.push(check);
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    fn digit(ch: char) -> bool {
        ch.is_ascii_digit()
    }

    #[test]
    fn the_scan_stops_one_past_the_ceiling_when_separators_are_kept() {
        let read = Cell::new(0usize);
        let cell = std::iter::repeat_n('7', 1_000_000).inspect(|_| read.set(read.get() + 1));
        let code = overlength_code(cell, digit, true, 10);
        assert_eq!(code, Some(CODE_CHECKSUM_UNSUPPORTED));
        assert_eq!(
            read.get(),
            11,
            "the eleventh digit decides, nothing after it is read"
        );
    }

    #[test]
    fn separators_between_digits_do_not_count_toward_the_ceiling() {
        let cell = "1-2-3-4-5-6-7-8-9-0".chars();
        assert_eq!(overlength_code(cell, digit, true, 10), None);
    }

    #[test]
    fn without_separators_an_out_of_charset_character_beats_the_length_rule() {
        let cell = "12345678901234x";
        assert_eq!(
            overlength_code(cell.chars(), digit, false, 10),
            Some(crate::fpe::CODE_UNENCRYPTABLE_VALUE)
        );
        let digits_only = "12345678901234";
        assert_eq!(
            overlength_code(digits_only.chars(), digit, false, 10),
            Some(CODE_CHECKSUM_UNSUPPORTED)
        );
    }

    #[test]
    fn every_fixed_width_scheme_has_a_ceiling_and_luhn_has_none() {
        let fixed = [
            (Scheme::Npi, 10),
            (Scheme::Ean13, 13),
            (Scheme::Isbn13, 13),
            (Scheme::Gtin, 14),
            (Scheme::Vin, 17),
        ];
        for (scheme, ceiling) in fixed {
            assert_eq!(length_ceiling(scheme), Some(ceiling));
            assert!(!length_ok(scheme, ceiling + 1));
        }
        assert_eq!(length_ceiling(Scheme::Luhn), None);
    }
}
