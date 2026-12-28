//! Where an IBAN stands in a cell: the port of `detection/_iban_spans.py`, which states the rule.
//!
//! Established methodology: the SWIFT IBAN registry (ISO 13616) and the ISO 7064 mod-97 check, with
//! the registry rows as python-stdnum ships them. A test compares `STRUCTURES` with the installed
//! stdnum for every country.

use regex::Regex;

use super::detect::narrow_offset;
use super::validators::iban_valid;

/// The longest run of whitespace read between two characters of a number (`_MAX_GAP`).
const MAX_GAP: usize = 30;

/// Country code and BBAN structure: `n` digits, `a` capitals, `c` letters or digits.
pub(super) const STRUCTURES: [(&str, &str); 89] = [
    ("AD", "4!n4!n12!c"),
    ("AE", "3!n16!n"),
    ("AL", "8!n16!c"),
    ("AT", "5!n11!n"),
    ("AZ", "4!a20!c"),
    ("BA", "3!n3!n8!n2!n"),
    ("BE", "3!n7!n2!n"),
    ("BG", "4!a4!n2!n8!c"),
    ("BH", "4!a14!c"),
    ("BI", "5!n5!n11!n2!n"),
    ("BR", "8!n5!n10!n1!a1!c"),
    ("BY", "4!c4!n16!c"),
    ("CH", "5!n12!c"),
    ("CR", "4!n14!n"),
    ("CY", "3!n5!n16!c"),
    ("CZ", "4!n16!n"),
    ("DE", "8!n10!n"),
    ("DJ", "5!n5!n11!n2!n"),
    ("DK", "4!n9!n1!n"),
    ("DO", "4!c20!n"),
    ("EE", "2!n14!n"),
    ("EG", "4!n4!n17!n"),
    ("ES", "4!n4!n1!n1!n10!n"),
    ("FI", "3!n11!n"),
    ("FK", "2!a12!n"),
    ("FO", "4!n9!n1!n"),
    ("FR", "5!n5!n11!c2!n"),
    ("GB", "4!a6!n8!n"),
    ("GE", "2!a16!n"),
    ("GI", "4!a15!c"),
    ("GL", "4!n9!n1!n"),
    ("GR", "3!n4!n16!c"),
    ("GT", "4!c20!c"),
    ("HN", "4!a20!n"),
    ("HR", "7!n10!n"),
    ("HU", "3!n4!n1!n15!n1!n"),
    ("IE", "4!a6!n8!n"),
    ("IL", "3!n3!n13!n"),
    ("IQ", "4!a3!n12!n"),
    ("IS", "4!n2!n6!n10!n"),
    ("IT", "1!a5!n5!n12!c"),
    ("JO", "4!a4!n18!c"),
    ("KW", "4!a22!c"),
    ("KZ", "3!n13!c"),
    ("LB", "4!n20!c"),
    ("LC", "4!a24!c"),
    ("LI", "5!n12!c"),
    ("LT", "5!n11!n"),
    ("LU", "3!n13!c"),
    ("LV", "4!a13!c"),
    ("LY", "3!n3!n15!n"),
    ("MC", "5!n5!n11!c2!n"),
    ("MD", "2!c18!c"),
    ("ME", "3!n13!n2!n"),
    ("MK", "3!n10!c2!n"),
    ("MN", "4!n12!n"),
    ("MR", "5!n5!n11!n2!n"),
    ("MT", "4!a5!n18!c"),
    ("MU", "4!a2!n2!n12!n3!n3!a"),
    ("NI", "4!a20!n"),
    ("NL", "4!a10!n"),
    ("NO", "4!n6!n1!n"),
    ("OM", "3!n16!c"),
    ("PK", "4!a16!c"),
    ("PL", "8!n16!n"),
    ("PS", "4!a21!c"),
    ("PT", "4!n4!n11!n2!n"),
    ("QA", "4!a21!c"),
    ("RO", "4!a16!c"),
    ("RS", "3!n13!n2!n"),
    ("RU", "9!n5!n15!c"),
    ("SA", "2!n18!c"),
    ("SC", "4!a2!n2!n16!n3!a"),
    ("SD", "2!n12!n"),
    ("SE", "3!n16!n1!n"),
    ("SI", "5!n8!n2!n"),
    ("SK", "4!n6!n10!n"),
    ("SM", "1!a5!n5!n12!c"),
    ("SO", "4!n3!n12!n"),
    ("ST", "4!n4!n11!n2!n"),
    ("SV", "4!a20!n"),
    ("TL", "3!n14!n2!n"),
    ("TN", "2!n3!n13!n2!n"),
    ("TR", "5!n1!n16!c"),
    ("UA", "6!n19!c"),
    ("VA", "3!n15!n"),
    ("VG", "4!a16!n"),
    ("XK", "4!n10!n2!n"),
    ("YE", "4!a4!n18!c"),
];

/// The ASCII whitespace of `\s` on an eligible cell.
fn is_space(byte: u8) -> bool {
    matches!(byte, b' ' | b'\t' | b'\n' | 0x0b | 0x0c | b'\r')
}

/// The character class of each BBAN position of one country.
fn bban_kinds(structure: &str) -> Vec<u8> {
    let mut kinds = Vec::new();
    let mut count = 0;
    for byte in structure.bytes() {
        match byte {
            b'0'..=b'9' => count = count * 10 + usize::from(byte - b'0'),
            b'n' | b'a' | b'c' => {
                kinds.resize(kinds.len() + count, byte);
                count = 0;
            }
            _ => {}
        }
    }
    kinds
}

/// The next character of a number after `end`, and the offset behind it.
fn next_char(bytes: &[u8], end: usize) -> Option<(u8, usize)> {
    let gap = bytes[end..]
        .iter()
        .take(MAX_GAP)
        .take_while(|b| is_space(**b))
        .count();
    let byte = *bytes.get(end + gap)?;
    Some((byte, end + gap + 1))
}

/// The end of the number of the country's length that starts at `start`, if one stands there.
fn end_at_country_length(bytes: &[u8], start: usize) -> Option<usize> {
    let first = bytes[start];
    if !first.is_ascii_alphabetic() {
        return None;
    }
    let (second, end) = next_char(bytes, start + 1)?;
    let (tens, end) = next_char(bytes, end)?;
    let (units, mut end) = next_char(bytes, end)?;
    if !(second.is_ascii_alphabetic() && tens.is_ascii_digit() && units.is_ascii_digit()) {
        return None;
    }
    let country = [first.to_ascii_uppercase(), second.to_ascii_uppercase()];
    let (_, structure) = STRUCTURES.iter().find(|(cc, _)| cc.as_bytes() == country)?;
    let kinds = bban_kinds(structure);
    let mut number = vec![country[0], country[1], tens, units];
    for kind in kinds {
        let (byte, behind) = next_char(bytes, end)?;
        let fits = match kind {
            b'n' => byte.is_ascii_digit(),
            b'a' => byte.is_ascii_alphabetic(),
            _ => byte.is_ascii_alphanumeric(),
        };
        if !fits {
            return None;
        }
        number.push(byte.to_ascii_uppercase());
        end = behind;
    }
    let remainder = number[4..]
        .iter()
        .chain(&number[..4])
        .fold(0u32, |rem, &c| match c {
            b'0'..=b'9' => (rem * 10 + u32::from(c - b'0')) % 97,
            _ => (rem * 100 + u32::from(c - b'A') + 10) % 97,
        });
    (remainder == 1).then_some(end)
}

fn at_country_length(bytes: &[u8]) -> Vec<(usize, usize)> {
    (0..bytes.len())
        .filter_map(|start| end_at_country_length(bytes, start).map(|end| (start, end)))
        .collect()
}

/// The spans in order, those that overlap joined.
fn merged(mut spans: Vec<(usize, usize)>) -> Vec<(usize, usize)> {
    spans.sort_unstable();
    let mut joined: Vec<(usize, usize)> = Vec::new();
    for (start, end) in spans {
        match joined.last_mut() {
            Some(last) if start < last.1 => last.1 = last.1.max(end),
            _ => joined.push((start, end)),
        }
    }
    joined
}

/// The IBAN spans of one eligible cell, appended to `out` under the detector index `idx`.
/// `capital_run` is the catalog's `iban` pattern.
pub(super) fn scan_iban(
    text: &str,
    idx: usize,
    capital_run: &Regex,
    out: &mut Vec<(u32, u32, u32)>,
) {
    let bytes = text.as_bytes();
    let mut spans = at_country_length(bytes);
    let mut covered = vec![false; bytes.len()];
    for (start, end) in merged(spans.clone()) {
        covered[start..end].fill(true);
    }
    for found in capital_run.find_iter(text) {
        if !iban_valid(found.as_str()) {
            continue;
        }
        let length = found.as_str().bytes().rposition(|b| !is_space(b));
        let end = found.start() + length.map_or(0, |last| last + 1);
        // A run that only restates characters of exact matches adds nothing and would join two.
        if (found.start()..end).any(|i| !covered[i] && !is_space(bytes[i])) {
            spans.push((found.start(), end));
        }
    }
    out.extend(
        merged(spans)
            .into_iter()
            .map(|(start, end)| (idx as u32, narrow_offset(start), narrow_offset(end))),
    );
}
