//! Bounded HTTPS. Python schedules sellers and enforces per-shop spacing.
use pyo3::{
    exceptions::{PyOSError, PyValueError},
    prelude::*,
};
use scraper::Html;
use serde_json::Value;
use std::time::Duration;
use ureq::{
    tls::{RootCerts, TlsConfig, TlsProvider},
    Agent,
};

const LIMIT: usize = 2_000_000;
const URLS: &[&str] = &[
    "https://dailyshot.co/m/item/4330",
    "https://m.kihya.com/goods/goods_view.php?goodsNo=1000014619",
    "https://www.whiskysite.nl/en/tamnavulin-sherry-cask.html",
    "https://dailyshot.co/m/item/28963",
    "https://www.whiskysite.nl/en/redbreast-lustau-070-ltr-46.html",
    "https://dailyshot.co/m/item/2329?item=303432",
    "https://m.kihya.com/goods/goods_view.php?goodsNo=1000015010",
    "https://www.whiskysite.nl/en/glenfiddich-12-years-old.html",
    "https://whiskyinternationalonline.com/products/glenfiddich-12-year-old-whisky-40",
    "https://m.kihya.com/goods/goods_view.php?goodsNo=1000006807",
    "https://www.sooldamhwa.com/damhwaMarket/detail/93",
    "https://m.kihya.com/goods/goods_view.php?goodsNo=1000018886",
    "https://www.sooldamhwa.com/damhwaMarket/detail/1264",
    "https://www.shinanoya-tokyo.jp/view/item/000000021308",
    "https://www.shinanoya-tokyo.jp/view/item/000000020608",
    "https://www.plus9.tw/wine-detail/K01838",
    "https://www.dj9.com.tw/products/%E4%BA%9E%E4%BC%AF%E6%A8%82-%E5%96%AE%E6%A1%B6%E9%9B%AA%E8%8E%89-14%E5%B9%B4-%E5%96%AE%E4%B8%80%E9%BA%A5%E8%8A%BD%E5%A8%81%E5%A3%AB%E5%BF%8C-%E5%8F%B0%E7%81%A3%E9%99%90%E5%AE%9A%E7%89%8832312-aberlour-14yo-single-cask-taiwan-exclusive-32312",
    "https://www.whisky.fr/kilchoman-10-ans-2016-caroni-rum-cask.html",
    "https://www.whisky.fr/penderyn-11-ans-2015-oloroso-sherry-cask.html",
    "https://www.whisky.fr/glenfarclas-11-ans-2014-the-family-cask-1962-214.html",
    "https://singlecasknation.com/products/glen-elgin-12-year-old",
    "https://singlecasknation.com/products/glen-moray-13-year-old-bourbon-barrel",
    "https://singlecasknation.com/products/rock-town-10-year-old",
    "https://singlecasknation.com/products/loch-lomond-inchmurrin-17yo-new-charred-oak-cask",
    "https://oldrumandmore.com/prodotto/kilchoman-beija-flor-single-mezcal-cask-finish-741-2013/",
    "https://tiendaliber.com/whisky/50-liber-single-malt-whisky-13-anos-700-ml-45.html",
    "https://www.whiskyzone.de/finlaggan-10-jahre-ex-bourbon-single-cask-release-for-germany-2026",
    "https://shop.whiskybase.com/us/glencadam-2011-arc-archives.html",
    "https://shop.whiskybase.com/us/teaninich-2008-arc-archives.html",
    "https://shop.whiskybase.com/us/linkwood-2007-archives.html",
    "https://shop.whiskybase.com/us/aberlour-2008-arc-archives.html",
    "https://shop.theglenallachie.com/products/online-exclusive-the-glenallachie-2009-madeira-hogshead-single-cask-7652",
    "https://shop.theglenallachie.com/products/online-exclusive-the-glenallachie-2012-amontillado-hogshead-single-cask-6460",
    "https://shop.theglenallachie.com/products/online-exclusive-4-0-2021-pedro-ximenez-sherry-hogshead-9113",
    "https://www.whisky-online.com/products/whistlepig-rye-whiskey-single-barrel-102222-whisky-online-exclusive",
    "https://www.whisky-online.com/products/whistlepig-rye-whiskey-single-barrel-102130-whisky-online-exclusive",
    "https://www.whisky-online.com/products/glendronach-1992-2018-26-year-old-single-cask-220-whisky-online-exclusive",
];

#[pyfunction]
pub fn allowed_urls() -> Vec<&'static str> {
    URLS.to_vec()
}

#[pyfunction]
pub fn fetch(py: Python<'_>, url: String) -> PyResult<(u16, Vec<u8>)> {
    if !URLS.contains(&url.as_str()) {
        return Err(PyValueError::new_err("등록되지 않은 판매처 주소"));
    }
    py.detach(move || {
        let agent = Agent::config_builder()
            .tls_config(
                TlsConfig::builder()
                    .provider(TlsProvider::NativeTls)
                    .root_certs(RootCerts::PlatformVerifier)
                    .build(),
            )
            .max_redirects(0)
            .http_status_as_error(false)
            .timeout_global(Some(Duration::from_secs(8)))
            .build()
            .new_agent();
        let mut response = agent
            .get(&url)
            .call()
            .map_err(|_| PyOSError::new_err("판매처 연결 실패"))?;
        let status = response.status().as_u16();
        if status != 200 {
            return Ok((status, vec![]));
        }
        let bytes = response
            .body_mut()
            .with_config()
            .limit(LIMIT as u64)
            .read_to_vec()
            .map_err(|_| PyOSError::new_err("응답 크기 또는 연결 확인 필요"))?;
        Ok((status, bytes))
    })
}

type PageData = (Vec<String>, Vec<String>, Option<usize>);
fn extract(html: &str) -> PageData {
    let doc = Html::parse_document(html);
    let mut lines = Vec::new();
    let mut products = Vec::new();
    let mut heading = None;
    for node in doc.tree.nodes() {
        if let Some(el) = node.value().as_element() {
            if heading.is_none() && el.name() == "h1" {
                heading = Some(lines.len());
            }
            continue;
        }
        let Some(text) = node.value().as_text() else {
            continue;
        };
        if let Some(parent) = node.parent().and_then(|p| p.value().as_element()) {
            if parent.name() == "script" && parent.attr("type") == Some("application/ld+json") {
                if let Ok(value) = serde_json::from_str::<Value>(text) {
                    let items = match &value {
                        Value::Array(v) => v.as_slice(),
                        _ => std::slice::from_ref(&value),
                    };
                    for item in items {
                        if item["@type"] == "Product" {
                            products.push(item.to_string());
                        }
                    }
                }
                continue;
            }
        }
        if text.trim().is_empty()
            || node
                .ancestors()
                .filter_map(|n| n.value().as_element())
                .any(|e| matches!(e.name(), "script" | "style" | "noscript" | "svg"))
        {
            continue;
        }
        lines.push(text.split_whitespace().collect::<Vec<_>>().join(" "));
    }
    (lines, products, heading)
}

#[pyfunction]
pub fn parse_page(py: Python<'_>, html: &str) -> PyResult<PageData> {
    if html.len() > LIMIT {
        return Err(PyValueError::new_err("페이지 용량 초과"));
    }
    Ok(py.detach(|| extract(html)))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn read_structured_product() {
        let (lines, items, heading) = extract(
            r#"<title>A</title><h1>B &amp; C</h1><script type="application/ld+json">[{"@type":"Product"}]</script><style>hidden</style>"#,
        );
        assert_eq!(lines, ["A", "B & C"]);
        assert_eq!(heading, Some(1));
        assert_eq!(items.len(), 1);
    }
}
