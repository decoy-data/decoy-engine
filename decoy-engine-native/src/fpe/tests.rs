use super::*;

/// Plain FF1 (no checksum scheme), the shape every test below exercises.
#[allow(clippy::too_many_arguments)]
fn fpe_transform_array(
    array: &dyn Array,
    mask_key: Option<&[u8]>,
    namespace: &str,
    tweak: &[u8],
    charset: &[char],
    preserve_separators: bool,
    validate_luhn: bool,
    forward: bool,
    threads: usize,
) -> Result<FpeArrayResult, FpeKernelError> {
    super::fpe_transform_array(
        array,
        mask_key,
        namespace,
        tweak,
        charset,
        preserve_separators,
        validate_luhn,
        None,
        forward,
        threads,
    )
}

fn digits() -> Vec<char> {
    "0123456789".chars().collect()
}

fn key32() -> Vec<u8> {
    (0..32u8).collect()
}

#[test]
fn empty_mask_key_fails_closed() {
    let array = StringArray::from(vec![Some("123456789")]);
    let ds = digits();
    let err =
        fpe_transform_array(&array, Some(&[]), "ns", b"", &ds, true, false, true, 1).unwrap_err();
    assert!(matches!(err, FpeKernelError::MaskKeyRequired));
}

#[test]
fn null_and_empty_pass_through() {
    let array = StringArray::from(vec![None, Some(""), Some("123456789")]);
    let ds = digits();
    let key = key32();
    let r = fpe_transform_array(&array, Some(&key), "ns", b"", &ds, true, false, true, 1).unwrap();
    assert!(r.values.is_null(0));
    assert_eq!(r.values.value(1), "");
    assert_ne!(r.values.value(2), "123456789");
    assert_eq!(r.errors.len(), 0);
}

#[test]
fn round_trips() {
    let array = StringArray::from(vec![Some("123-45-6789"), Some("000111222")]);
    let ds = digits();
    let key = key32();
    let tweak = b"\x01\x01\x00\x03ssn";
    let enc =
        fpe_transform_array(&array, Some(&key), "ns", tweak, &ds, true, false, true, 1).unwrap();
    let ct = StringArray::from(vec![
        Some(enc.values.value(0).to_string()),
        Some(enc.values.value(1).to_string()),
    ]);
    let dec =
        fpe_transform_array(&ct, Some(&key), "ns", tweak, &ds, true, false, false, 1).unwrap();
    assert_eq!(dec.values.value(0), "123-45-6789");
    assert_eq!(dec.values.value(1), "000111222");
}

#[test]
fn preserve_separators_keeps_structure() {
    let array = StringArray::from(vec![Some("123-45-6789")]);
    let ds = digits();
    let key = key32();
    let out =
        fpe_transform_array(&array, Some(&key), "ns", b"", &ds, true, false, true, 1).unwrap();
    let v = out.values.value(0);
    assert_eq!(v.len(), "123-45-6789".len());
    assert_eq!(&v[3..4], "-");
    assert_eq!(&v[6..7], "-");
}

#[test]
fn no_in_charset_is_unencryptable_value() {
    let array = StringArray::from(vec![Some("----------")]);
    let ds = digits();
    let key = key32();
    let out =
        fpe_transform_array(&array, Some(&key), "ns", b"", &ds, true, false, true, 1).unwrap();
    assert!(out.values.is_null(0));
    assert_eq!(out.errors[0].code, CODE_UNENCRYPTABLE_VALUE);
}

#[test]
fn below_domain_is_unencryptable_domain() {
    // digits min_domain_length == 6; a 5-digit value is below the floor.
    let array = StringArray::from(vec![Some("12345")]);
    let ds = digits();
    let key = key32();
    let out =
        fpe_transform_array(&array, Some(&key), "ns", b"", &ds, true, false, true, 1).unwrap();
    assert_eq!(out.errors[0].code, CODE_UNENCRYPTABLE_DOMAIN);
}

#[test]
fn non_preserve_out_of_charset_fails_closed() {
    let array = StringArray::from(vec![Some("123-45-6789")]);
    let ds = digits();
    let key = key32();
    let out =
        fpe_transform_array(&array, Some(&key), "ns", b"", &ds, false, false, true, 1).unwrap();
    assert!(out.values.is_null(0));
    assert_eq!(out.errors[0].code, CODE_UNENCRYPTABLE_VALUE);
}

#[test]
fn oversized_charset_keeps_validation_order() {
    // A 65-symbol printable-ASCII charset (radix 65 > FF1_MAX_RADIX 64) builds no cipher.
    // The per-value charset check still runs first (plan §3d pinned order), so an
    // out-of-charset value fails `fpe_unencryptable_value` while an in-charset value reaches
    // `_permute`'s radix guard and fails `fpe_unencryptable_length` -- matching the oracle.
    let big: Vec<char> = (33u8..98u8).map(|b| b as char).collect();
    assert_eq!(big.len(), 65);
    let key = key32();
    // "☃" is not in the ASCII charset -> value; "!!!!!!" is all in-charset -> length.
    let array = StringArray::from(vec![Some("☃"), Some("!!!!!!")]);
    for preserve in [true, false] {
        let out = fpe_transform_array(
            &array,
            Some(&key),
            "ns",
            b"",
            &big,
            preserve,
            false,
            true,
            1,
        )
        .unwrap();
        assert_eq!(out.errors.len(), 2, "preserve={preserve}");
        assert_eq!(out.errors[0].row_index, 0);
        assert_eq!(
            out.errors[0].code, CODE_UNENCRYPTABLE_VALUE,
            "preserve={preserve}"
        );
        assert_eq!(out.errors[1].row_index, 1);
        assert_eq!(
            out.errors[1].code, CODE_UNENCRYPTABLE_LENGTH,
            "preserve={preserve}"
        );
    }
}

#[test]
fn thread_count_never_changes_output() {
    let values: Vec<Option<String>> = (0..500)
        .map(|i| match i % 7 {
            0 => None,
            1 => Some(String::new()),
            _ => Some(format!("{:09}", i * 12345)),
        })
        .collect();
    let array = StringArray::from(values);
    let ds = digits();
    let key = key32();
    let tweak = b"\x01\x01\x00\x03ssn";
    let baseline =
        fpe_transform_array(&array, Some(&key), "ns", tweak, &ds, true, false, true, 1).unwrap();
    for threads in [2usize, 3, 4, 8] {
        let out = fpe_transform_array(
            &array,
            Some(&key),
            "ns",
            tweak,
            &ds,
            true,
            false,
            true,
            threads,
        )
        .unwrap();
        assert_eq!(out.values, baseline.values, "threads={threads}");
        assert_eq!(out.errors, baseline.errors, "threads={threads}");
    }
}

#[test]
fn luhn_appends_valid_check_digit() {
    let array = StringArray::from(vec![Some("4111111111111111")]);
    let ds = digits();
    let key = key32();
    let out = fpe_transform_array(&array, Some(&key), "ns", b"", &ds, true, true, true, 1).unwrap();
    let v = out.values.value(0);
    assert_eq!(v.len(), 16);
    // The appended check digit must be the Luhn digit of the first 15 characters.
    let body = &v[..15];
    assert_eq!(v.chars().last().unwrap(), luhn_check_digit(body));
}

/// Locks the whole native pipeline (FF1 key derivation + tweak + FF1 + charset) to the
/// Python-pinned `FPE_KAT` vectors in `decoy_engine.execution.native._crypto_ext`, so a drift
/// anywhere in the kernel (not just the raw FF1 the crate-parity gate covers) is caught here.
/// mask_key = bytes(range(32)); namespace = "people.ssn"; tweak = build_ff1_tweak(COLUMN, "ssn").
#[test]
fn matches_python_fpe_kat() {
    let key: Vec<u8> = (0..32u8).collect();
    let ns = "people.ssn";
    let tweak_ssn: &[u8] = &[1, 1, 0, 3, b's', b's', b'n'];
    let ds = digits();

    let check = |pt: &str, expected: &str, luhn: bool| {
        let array = StringArray::from(vec![Some(pt)]);
        let out = fpe_transform_array(&array, Some(&key), ns, tweak_ssn, &ds, true, luhn, true, 1)
            .unwrap();
        assert_eq!(out.values.value(0), expected, "FPE_KAT pt={pt}");
        assert!(out.errors.is_empty());
    };
    check("123456789", "566184649", false);
    check("123-45-6789", "566-18-4649", false);
    check("4111111111111111", "3663799520739755", true);
}

#[test]
fn min_domain_length_matches_reference_values() {
    assert_eq!(min_domain_length(2), 20);
    assert_eq!(min_domain_length(10), 6);
    assert_eq!(min_domain_length(16), 5);
    assert_eq!(min_domain_length(36), 4);
    assert_eq!(min_domain_length(62), 4);
    assert_eq!(min_domain_length(64), 4);
}
