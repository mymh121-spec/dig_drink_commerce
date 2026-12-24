use pyo3::prelude::*;

fn canonical(raw: &str) -> Option<String> {
    if raw.len() > 40 {
        return None;
    }
    let digits: String = raw.chars().filter(|c| !matches!(c, ' ' | '-')).collect();
    if !matches!(digits.len(), 8 | 12 | 13 | 14)
        || !digits.bytes().all(|d| d.is_ascii_digit())
        || digits.bytes().all(|d| d == b'0')
    {
        return None;
    }
    let total: u32 = digits
        .bytes()
        .rev()
        .enumerate()
        .map(|(i, d)| u32::from(d - b'0') * if i % 2 == 0 { 1 } else { 3 })
        .sum();
    total.is_multiple_of(10).then(|| format!("{digits:0>14}"))
}

#[pyfunction]
pub fn gtins(py: Python<'_>, codes: Vec<String>) -> Vec<Option<String>> {
    py.detach(move || codes.iter().map(|s| canonical(s)).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserve_leading_zeroes_and_packaging_level() {
        for s in ["851460002307", "0 851460 002307", "00851460002307"] {
            assert_eq!(canonical(s).as_deref(), Some("00851460002307"));
        }
        assert_eq!(canonical("96385074").as_deref(), Some("00000096385074"));
        assert_eq!(
            canonical("10851460002205").as_deref(),
            Some("10851460002205")
        );
        for s in [
            "00000000",
            "5010739261522",
            "12345",
            "501073926152X",
            "１２３４５６７８",
        ] {
            assert!(canonical(s).is_none());
        }
    }
}
