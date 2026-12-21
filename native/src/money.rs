//! Exact millionths on input. The largest accepted product is below 10^30.
use pyo3::{exceptions::PyValueError, prelude::*};

const SCALE: u128 = 1_000_000;
const SQUARED: u128 = SCALE * SCALE;
type Price = (String, String, String, u64, u64, u32);
type Tax = (
    String,
    String,
    String,
    String,
    Option<String>,
    u32,
    String,
    bool,
);
type Breakdown = (bool, u64, u64, u64, u64, u64, u64);

fn micro(s: &str) -> Option<u128> {
    let (whole, frac) = s.split_once('.').unwrap_or((s, ""));
    if whole.is_empty()
        || whole.len() > 9
        || frac.len() > 6
        || !whole
            .bytes()
            .chain(frac.bytes())
            .all(|c| c.is_ascii_digit())
        || s.ends_with('.')
    {
        return None;
    }
    let digits = if frac.is_empty() {
        0
    } else {
        frac.parse::<u128>().ok()?
    };
    Some(whole.parse::<u128>().ok()? * SCALE + digits * 10u128.pow(6 - frac.len() as u32))
}

fn price((amount, freight, fx, fee, tax, ml): Price) -> Option<(u128, u128)> {
    let subtotal = micro(&amount)? + micro(&freight)?;
    if subtotal >= 1_000_000_000 * SCALE || ml == 0 {
        return None;
    }
    let product = subtotal * micro(&fx)?;
    let q = product / SQUARED;
    let r = product % SQUARED;
    // FCC rounds half to even. dig_drink rounds positive unit prices half up.
    let won = q + u128::from(2 * r > SQUARED || (2 * r == SQUARED && q % 2 == 1));
    if won == 0 {
        return None;
    }
    let total = won + fee as u128 + tax as u128;
    let size = ml as u128;
    Some((total, (total * 100 + size / 2) / size))
}

#[pyfunction]
pub fn prices(py: Python<'_>, rows: Vec<Price>) -> PyResult<Vec<(u128, u128)>> {
    py.detach(move || rows.into_iter().map(price).collect::<Option<Vec<_>>>())
        .ok_or_else(|| PyValueError::new_err("원화 환산 범위를 확인하세요."))
}

fn tax(
    (amount, freight, fx, usd, pct, ml, category, personal): Tax,
) -> Result<Breakdown, &'static str> {
    let err = "과세가격 범위를 확인하세요.";
    let p = micro(&amount).ok_or(err)?;
    let sum = p + micro(&freight).ok_or(err)?;
    let fx = micro(&fx).ok_or(err)?;
    let usd = micro(&usd).ok_or(err)?;
    let base = sum * fx / SQUARED;
    if p == 0 || usd == 0 || ml == 0 || base == 0 || sum >= 1_000_000_000 * SCALE {
        return Err(err);
    }
    let relief = personal && ml <= 1000 && p * fx <= 150 * usd * SCALE;
    let rate = match pct {
        Some(text) => micro(&text).ok_or(err)?,
        None if relief => 0,
        None => return Err("이 주종은 확인한 관세율을 입력하세요."),
    };
    if rate > 100 * SCALE {
        return Err("0~100% 범위의 관세율을 입력하세요.");
    }
    let duty = if relief {
        0
    } else {
        base * rate / (SCALE * 100)
    };
    let (liquor, education_pct) = match category.as_str() {
        "맥주" if ml >= 8000 => return Err("8L 이상 맥주는 과세 조건을 별도로 확인하세요."),
        "맥주" => (ml as u128 * 885700 / SCALE, 30),
        "위스키" | "진" | "럼" | "일반 증류주" | "리큐르" => {
            ((base + duty) * 72 / 100, 30)
        }
        "약주" => ((base + duty) * 30 / 100, 0),
        "와인" => ((base + duty) * 30 / 100, 10),
        _ => return Err("세금 자동 계산을 지원하지 않는 주종입니다."),
    };
    let education = liquor * education_pct / 100;
    let vat = if relief {
        0
    } else {
        (base + duty + liquor + education) / 10
    };
    Ok((
        relief,
        base as u64,
        duty as u64,
        liquor as u64,
        education as u64,
        vat as u64,
        (duty + liquor + education + vat) as u64,
    ))
}

// Invalid tax rows must not discard valid sibling quotes.
#[pyfunction]
pub fn taxes(py: Python<'_>, rows: Vec<Tax>) -> Vec<(Option<Breakdown>, Option<&'static str>)> {
    py.detach(move || {
        rows.into_iter()
            .map(|row| match tax(row) {
                Ok(result) => (Some(result), None),
                Err(message) => (None, Some(message)),
            })
            .collect()
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn different_rounding_rules() {
        let row = |a: &str| price((a.into(), "0".into(), "1".into(), 0, 0, 400));
        assert_eq!(row("10.5"), Some((10, 3)));
        assert_eq!(row("11.5"), Some((12, 3)));
        assert_eq!(row("0.50"), None);
        assert_eq!(row("1.0000001"), None);
    }
    #[test]
    fn limit_is_checked_before_rounding() {
        let quote = |a: &str| {
            tax((
                a.into(),
                "20".into(),
                "1000".into(),
                "1000".into(),
                Some("30".into()),
                1000,
                "위스키".into(),
                true,
            ))
            .unwrap()
        };
        assert_eq!(quote("150"), (true, 170000, 0, 122400, 36720, 0, 159120));
        assert!(!quote("150.000001").0);
    }
}
