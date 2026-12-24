use pyo3::prelude::*;
mod crawl;
mod discovery;
mod gtin;
mod money;

#[pymodule]
fn ddc_native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(money::prices, module)?)?;
    module.add_function(wrap_pyfunction!(money::taxes, module)?)?;
    module.add_function(wrap_pyfunction!(discovery::groups, module)?)?;
    module.add_function(wrap_pyfunction!(gtin::gtins, module)?)?;
    module.add_function(wrap_pyfunction!(discovery::match_names, module)?)?;
    module.add_function(wrap_pyfunction!(discovery::rank, module)?)?;
    module.add_function(wrap_pyfunction!(discovery::history, module)?)?;
    module.add_function(wrap_pyfunction!(crawl::allowed_urls, module)?)?;
    module.add_function(wrap_pyfunction!(crawl::fetch, module)?)?;
    module.add_function(wrap_pyfunction!(crawl::parse_page, module)?)?;
    module.add("__version__", env!("CARGO_PKG_VERSION"))
}
