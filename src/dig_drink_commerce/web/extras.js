"use strict";
// Isolated requests never serialize view state, files or journal records.
async function requestExtra(op, input = {}) {
  const response = await fetch("/api", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Session": document.querySelector("meta[name=session]").content,
    },
    body: JSON.stringify({ op, ...input }),
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "요청을 확인하세요.");
  return payload;
}

function deliveryLink(r) {
  if (r.url.startsWith("https://www.whiskysite.nl/en/")) {
    return link("https://www.whiskysite.nl/en/service/shippinginformation-outside-eu/", "해외 운임표");
  }
  if (r.url.startsWith("https://whiskyinternationalonline.com/products/")) {
    return link("https://whiskyinternationalonline.com/pages/korean-customer-support", "한국 배송 안내");
  }
  return "";
}
function taxSummary(t) {
  const kind = t.relief ? "자가사용 소액 기준 적용" : t.entered === "" ? "기본관세 가정" : "입력 관세율 적용";
  return `<div class="estimate"><strong>예상 세금 ${won(t.total)}</strong> · ${esc(t.category)}
  <small>${kind} · 과세가격 ${won(t.base)} · 관세율 ${fmt(t.duty_pct)}%</small>
  <div class="tiles">${[
    ["관세", t.duty],
    ["주세", t.liquor],
    ["교육세", t.education],
    ["부가세", t.vat],
  ]
    .map(([k, v]) => `<div><small>${k}</small>${won(v)}</div>`)
    .join("")}</div>
  <small>${esc(t.day)} 확인 · 과세환율 ${fmt(t.fx)}원 · USD ${fmt(t.usd)}원</small></div>`;
}
function taxFields(r) {
  const t = r.tax;
  const auto =
    t?.mode ||
    (r.method === "직배송" && ["해외 공개 페이지", "참고 자료"].includes(r.source) ? "personal" : "manual");
  return `<section class="wide taxBox">
  <h3>세금과 수수료</h3>
  <label>계산 방식<select name="tax_mode">
  <option value="manual">직접 입력 · 세금 포함가</option>
  <option value="personal" ${auto === "personal" ? "selected" : ""}>한국 직배송 · 자가사용 한 병</option>
  <option value="full" ${auto === "full" ? "selected" : ""}>한국 직배송 · 소액 면제 미적용</option></select></label>
  <div id="taxPanel" hidden>
  <p class="hint">개인 직구 한 병 기준입니다. 1L 이하, 물품가격 150달러 이하의 자가사용 조건을 충족해도 주세와 해당 교육세는 부과됩니다. 합산과세·묶음·여행자 휴대품은 제외합니다.</p>
  <button type="button" id="fetchCustoms">관세청 환율 불러오기</button>
  ${link("https://www.customs.go.kr/kcs/ad/tax/BuyTaxCalculation.do?mi=2853", "공식 계산기")}
  <p class="hint" id="rateInfo">결제 환율과 별도입니다. 적용일과 통화 1단위당 원화를 확인하세요.</p>
  <div class="fields">
  ${input("customs_rate", "상품 과세환율 (원)", t?.day === data.day ? t.fx : "", decimal)}
  ${input("customs_usd", "USD 과세환율 (원)", t?.day === data.day ? t.usd : "", decimal)}
  ${input("duty_pct", "확인한 관세율 (%)", t?.entered, decimal + ' max="100"')}
  <p class="hint">면제 대상이 아닐 때 위스키·와인은 빈칸이면 기본관세 30%로 가정합니다. 협정세율은 별도 확인 후 입력하세요.</p>
  </div><button type="button" id="previewTax">예상 세금 계산</button>
  <div id="taxResult" aria-live="polite"></div>
  <label id="taxReview" hidden><input type="checkbox" name="tax_confirmed"> 과세환율과 통관 조건, 예상 세액을 확인함</label>
  </div>
  <div id="fees">${input("extras_krw", '<span id="feeLabel">세금과 수수료 (원)</span>', r.extras_krw, 'type="number" min="0"')}</div>
  <label id="includedLabel"><input name="included" type="checkbox" ${r.included ? "checked" : ""}> 부대비용이 이미 포함됨</label></section>`;
}
function taxData(d) {
  if (d.tax_mode === "manual") return {};
  return {
    tax_mode: d.tax_mode,
    tax_day: data.day,
    customs_rate: d.customs_rate,
    customs_usd: d.customs_usd,
    duty_pct: d.duty_pct,
    tax_confirmed: !!d.tax_confirmed,
  };
}
function bindTax() {
  const form = $("form"),
    fields = form.elements;
  let revision = 0;
  const clear = () => {
    revision++;
    const domestic = fields.method.value === "국내 택배";
    const forward = fields.method.value === "배대지";
    if (forward) fields.tax_mode.value = "manual";
    if (domestic) {
      fields.tax_mode.value = "manual";
      fields.currency.value = "KRW";
      fields.krw_per_unit.value = "";
    }
    for (const option of fields.tax_mode.options) option.disabled = (domestic || forward) && option.value !== "manual";
    for (const option of fields.currency.options) option.disabled = domestic && option.value !== "KRW";
    fields.krw_per_unit.disabled = domestic;
    const manual = fields.tax_mode.value === "manual";
    $("taxPanel").hidden = manual;
    $("taxPanel")
      .querySelectorAll("input")
      .forEach((el) => (el.disabled = manual));
    $("includedLabel").hidden = !manual;
    if (!manual) fields.included.checked = false;
    $("feeLabel").textContent = forward ? "세금·대행료·포장비 등 (원)" : manual ? "세금과 수수료 (원)" : "세금 외 수수료만 (원)";
    $("taxResult").textContent = "";
    fields.tax_confirmed.checked = false;
    $("taxReview").hidden = true;
    form.querySelector('[type="submit"]').disabled = !manual;
  };
  clear();
  form.addEventListener("input", (e) => {
    const name = e.target.name;
    if (name === "tax_confirmed") {
      form.querySelector('[type="submit"]').disabled = !e.target.checked;
      return;
    }
    if (name === "currency") fields.customs_rate.value = "";
    if (name === "tax_mode" || name === "method") fields.extras_krw.value = "";
    if (["currency", "customs_usd", "customs_rate"].includes(name))
      $("rateInfo").textContent = "통화와 과세환율을 확인하세요.";
    if (
      [
        "currency",
        "customs_usd",
        "customs_rate",
        "tax_mode",
        "duty_pct",
        "method",
        "region",
        "bottles",
        "price",
        "ml",
        "shipping",
      ].includes(name)
    )
      clear();
  });
  $("fetchCustoms").onclick = async (e) => {
    const button = e.currentTarget;
    button.disabled = true;
    clear();
    const id = revision;
    const info = $("rateInfo");
    info.textContent = "과세환율 조회 중…";
    try {
      const fx = await requestExtra("customs");
      if (!form.isConnected || id !== revision) return;
      if (!fx.rates[fields.currency.value]) {
        fields.customs_rate.value = "";
        throw new Error("해당 통화의 과세환율을 확인한 뒤 직접 입력하세요.");
      }
      fields.customs_rate.value = fx.rates[fields.currency.value];
      fields.customs_usd.value = fx.rates.USD;
      data.day = fx.day;
      info.textContent = `${fx.day} 관세청 계산기 조회 · 적용 기간은 통관 시점 기준으로 확인하세요.`;
    } catch (err) {
      info.textContent = err.message;
    } finally {
      button.disabled = false;
    }
  };
  $("previewTax").onclick = async () => {
    clear();
    const id = revision;
    const d = Object.fromEntries(new FormData(form));
    const result = $("taxResult");
    const row = {
      ...taxData(d),
      catalog_id: current.id,
      ml: Number(d.ml),
      bottles: Number(d.bottles),
      currency: d.currency,
      method: d.method,
      region: d.region.trim(),
      price: d.price,
      shipping: d.shipping,
      included: false,
    };
    try {
      const t = await requestExtra("tax", { row });
      if (!form.isConnected || id !== revision) return;
      result.innerHTML = taxSummary(t);
      $("taxReview").hidden = false;
      $("error").textContent = "";
    } catch (err) {
      if (id === revision) result.textContent = err.message;
    }
  };
}

let criteria = null;
function filtered(rows) {
  $("activeFilter").hidden = !criteria;
  if (!criteria) return rows;
  const c = criteria;
  $("activeFilter").innerHTML = `${[
    c.category,
    ...c.include.map((t) => "선호 " + t),
    ...c.exclude.map((t) => "제외 " + t),
    c.budget_krw ? "예산 " + won(data.budget) + " · 가격 미확인 포함" : "",
  ]
    .filter(Boolean)
    .map((t) => badge(t))
    .join("")}<button id="clearFilter" class="text">검색 조건 해제</button>`;
  $("clearFilter").onclick = () => {
    criteria = null;
    render();
  };
  return rows.filter(
    (p) =>
      (!c.category || p.category === c.category) &&
      (!c.include.length || c.include.some((t) => p.tags.includes(t))) &&
      !c.exclude.some((t) => p.tags.includes(t)) &&
      (!c.budget_krw || !Number.isFinite(cheapest(p)) || cheapest(p) <= data.budget),
  );
}
$("filters").onclick = () => {
  if (!data || busy) return;
  const cats = [...new Set(data.items.map((p) => p.category))].sort();
  const tags = [...new Set(data.items.flatMap((p) => p.tags))].sort();
  modal(
    "조건 검색",
    `<p class="hint">직접 입력하거나 FreeLLMAPI로 문장을 분석한 뒤 조건을 검토하세요.</p>
  <details id="ai"><summary>FreeLLMAPI로 조건 읽기</summary>
  <div class="fields">
  <label>로컬 연결<select id="gateway"><option value="desktop">데스크톱 · 31415</option><option value="server">서버 · 3001</option></select></label>
  <label>모델 ID<input id="model" value="auto" maxlength="150"></label>
  <label class="wide">내 통합 키<input id="apiKey" type="password" autocomplete="off" maxlength="512" placeholder="창을 닫으면 지워집니다"></label>
  <button id="checkAI">연결 확인</button>
  <label class="wide">검색 문장<input id="query" autocomplete="off" maxlength="300" placeholder="15만원 이하, 바닐라 향 위스키. 피트는 제외"></label></div>
  <p class="hint">분석을 누르면 입력한 문장과 공개 분류·향미 목록이 로컬 FreeLLMAPI를 통해 외부 모델로 전달될 수 있습니다. 개인 정보는 입력하지 마세요. 시음 기록은 보내지 않습니다.</p>
  <button id="analyze">문장 분석</button><p id="aiStatus" role="status"></p></details>
  <div class="fields">
  <label>주종<select id="category"><option value="">전체 주종</option>${cats.map((c) => `<option>${esc(c)}</option>`).join("")}</select></label>
  <label>한 병 상한 (원)<input id="limit" type="number" min="1" max="10000000000" placeholder="제한 없음"></label>
  <label>선호 향미 중 하나<input id="include" list="tags" placeholder="바닐라, 무화과"></label>
  <label>제외할 향미<input id="exclude" list="tags" placeholder="피트"></label>
  <datalist id="tags">${tags.map((t) => `<option value="${esc(t)}"></option>`).join("")}</datalist></div>
  <p class="hint">향미 여러 개는 쉼표로 구분합니다. 상한을 입력하면 한 병 예산이 바뀌고, 총액을 확인할 수 있는 제품 중 예산 초과 제품을 숨깁니다.</p>
  <button id="applyFilter" class="solid">전체 제품에 적용</button>`,
  );
  const box = $("ai");
  function review(c) {
    $("category").value = c.category || "";
    $("limit").value = c.budget_krw || "";
    $("include").value = c.include.join(", ");
    $("exclude").value = c.exclude.join(", ");
  }
  if (criteria) review({ ...criteria, budget_krw: criteria.budget_krw ? data.budget : null });
  async function analyze(op) {
    const status = $("aiStatus");
    const buttons = box.querySelectorAll("button,input,select");
    buttons.forEach((b) => (b.disabled = true));
    $("applyFilter").disabled = true;
    status.textContent = "FreeLLMAPI 응답 대기 중…";
    const checking = op === "llm_check";
    try {
      const result = await requestExtra(op, {
        key: $("apiKey").value.trim(),
        gateway: $("gateway").value,
        ...(checking ? {} : { query: $("query").value, model: $("model").value.trim() }),
      });
      if (!box.isConnected) return;
      if (!checking) review(result);
      status.textContent = checking
        ? `연결됨 · 모델 ${result.count}개`
        : "아래 조건을 확인하고 필요한 부분을 수정하세요.";
    } catch (err) {
      status.textContent = err.message;
    } finally {
      buttons.forEach((b) => (b.disabled = false));
      if (box.isConnected) $("applyFilter").disabled = false;
    }
  }
  $("checkAI").onclick = () => analyze("llm_check");
  $("analyze").onclick = () => analyze("llm_search");
  $("applyFilter").onclick = async () => {
    const list = (id) => [
      ...new Set(
        $(id)
          .value.split(",")
          .map((t) => t.trim())
          .filter(Boolean),
      ),
    ];
    const include = list("include"),
      exclude = list("exclude");
    if ([...include, ...exclude].some((t) => !tags.includes(t)) || include.some((t) => exclude.includes(t)))
      return error("목록에 있는 향미를 선택하고 중복된 조건을 확인하세요.");
    if (!$("limit").reportValidity()) return;
    const budget_krw = Number($("limit").value) || null;
    const next = { category: $("category").value, budget_krw, include, exclude };
    if (budget_krw && !(await call("view", { budget: budget_krw }))) return;
    criteria = next.category || budget_krw || include.length || exclude.length ? next : null;
    closeModal();
    changeTab("all");
  };
};
$("dialog").addEventListener("close", () => {
  if ($("apiKey")) $("modal").replaceChildren();
});
call();
