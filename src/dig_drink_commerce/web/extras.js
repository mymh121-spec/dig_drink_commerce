"use strict";
// Isolated requests never serialize view state, files or journal records.
function todayISO() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}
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
function tariffChips() {
  const guide = data?.tariffs?.[current?.category];
  if (!guide) return "";
  return `<div class="presetRow"><small>HS ${esc(guide.hs)} 참고 세율</small>${guide.presets
    .map((p) => `<button type="button" class="preset" data-duty="${esc(p.pct)}">${esc(p.label)}</button>`)
    .join("")}</div>`;
}
function taxFields(r) {
  const t = r.tax;
  const currentDay = todayISO();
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
  ${input("customs_rate", "상품 과세환율 (원)", t?.day === currentDay ? t.fx : "", decimal)}
  ${input("customs_usd", "USD 과세환율 (원)", t?.day === currentDay ? t.usd : "", decimal)}
  ${input("duty_pct", "확인한 관세율 (%)", t?.entered, decimal + ' max="100"')}
  ${tariffChips()}
  <p class="hint">면제 대상이 아닐 때 위스키·와인은 빈칸이면 기본관세 30%로 가정합니다. 협정세율은 원산지 증빙과 직접운송 요건을 확인한 뒤 선택하세요.</p>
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
    tax_day: todayISO(),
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
    const method = fields.method.value;
    const domestic = method === "국내 택배";
    const forward = method === "배대지";
    const direct = method === "직배송";
    if (!direct) fields.tax_mode.value = "manual";
    if (domestic) {
      fields.currency.value = "KRW";
      fields.krw_per_unit.value = "";
    }
    for (const option of fields.tax_mode.options) option.disabled = !direct && option.value !== "manual";
    for (const option of fields.currency.options) option.disabled = domestic && option.value !== "KRW";
    fields.krw_per_unit.disabled = domestic;
    const manual = fields.tax_mode.value === "manual";
    $("taxPanel").hidden = manual;
    $("taxPanel")
      .querySelectorAll("input,.preset")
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
  for (const btn of $("taxPanel").querySelectorAll("[data-duty]")) {
    btn.onclick = () => {
      fields.duty_pct.value = btn.dataset.duty;
      clear();
    };
  }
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
        "volume_unit",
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
      ml: typeof volumeToMl === "function" ? volumeToMl(d.ml, d.volume_unit) : Number(d.ml),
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
// Only the current scan is kept, so an unknown code can be linked after choosing a bottle.
let lastCode = "";
let activeStream = null;
function stopCamera() {
  if (activeStream) {
    activeStream.getTracks().forEach((t) => t.stop());
    activeStream = null;
  }
  const box = $("cameraBox"),
    video = $("cameraVideo");
  if (video) video.srcObject = null;
  if (box) box.hidden = true;
}
$("dialog").addEventListener("close", stopCamera);
if ($("fxTrend")) {
  $("fxTrend").onclick = async () => {
    if (!data || busy) return;
    modal("30일 환율 추이 · Frankfurter 공개 API", '<p class="hint" id="trendStatus">한 달 전 기준 환율과 비교하는 중…</p><div id="trendRows"></div>');
    try {
      const res = await requestExtra("fx_trend", { days: 30 });
      if (!$("trendRows")?.isConnected) return;
      $("trendStatus").textContent = `기준일 ${res.target_day} 대비 1단위당 원화 변동입니다. 로그인 없이 공개 중앙은행 고시 환율만 조회합니다.`;
      $("trendRows").innerHTML = res.items
        .map((r) => {
          const up = r.pct > 0,
            flat = r.pct === 0;
          const label = flat ? "변동 없음" : up ? "원화 약세 · 직구 부담 상승" : "원화 강세 · 직구 부담 완화";
          return `<div class="record fxTrendRow"><div><b>${esc(r.code)} ${fmt(r.current)}원</b> <small>(${esc(r.source)} · ${esc(r.day)})</small><p><small>30일 전 (${esc(r.past_day)}) ${fmt(r.past)}원 → ${esc(r.diff)}원 (${r.pct > 0 ? "+" : ""}${r.pct.toFixed(2)}%)</small></p></div>${badge(label, up ? "warn" : "dim")}</div>`;
        })
        .join("");
    } catch (e) {
      if ($("trendStatus")?.isConnected) $("trendStatus").textContent = e.message;
    }
  };
}
function barcodeLabel(b) {
  return [b.edition, b.vintage && "빈티지 " + b.vintage, b.batch && "배치 " + b.batch,
    b.cask && "캐스크 " + b.cask, b.ml + "mL", b.abv_tenths / 10 + "%", b.bottles + "병"]
    .filter(Boolean).join(" · ");
}
function barcodeInfo(b) {
  const codes = Object.entries(b.barcodes);
  if (!b.can_link && !codes.length) return "";
  return `<div class="storeList"><small>바코드</small>
    ${codes.map(([code, url]) => {
      const text = code + (!code.startsWith("0") ? " · 포장 단위 확인" : "");
      return url ? link(url, text) : esc(text) + " · 내 연결";
    }).join(" ")}
    <button class="text" id="manageCodes">이 병의 바코드 관리</button></div>`;
}

function barcodeDialog(target = null) {
  stopCamera();
  const name = target ? product(target.catalog_id)?.name || target.catalog_id : "";
  const personal = target ? Object.keys(target.barcodes).filter((c) => !target.barcodes[c]) : [];
  modal(target ? "이 병의 바코드 관리" : "바코드 찾기", `
    ${target ? `<p><b>${esc(name)}</b><br><small>${esc(barcodeLabel(target))}</small></p>` : ""}
    <form id="scanForm">
      <input aria-label="바코드 번호" id="gtin" maxlength="40" inputmode="numeric" autocomplete="off"
        required placeholder="예) 5010327000176" value="${esc(lastCode)}">
      <button class="solid">찾기</button>
    </form>
    <p class="row"><button type="button" id="readPhoto">사진 읽기</button>
      <button type="button" id="liveScan">실시간 카메라</button>
      <input id="barcodePhoto" type="file" accept="image/jpeg,image/png,image/webp" hidden>
      <span class="hint">사진·카메라 프레임은 이 PC 메모리에서만 처리</span></p>
    <div id="cameraBox" hidden>
      <video id="cameraVideo" playsinline muted></video>
      <button type="button" class="text" id="stopScan">카메라 닫기</button>
    </div>
    <div id="barcodeResults" aria-live="polite"></div>
    ${personal.map((c) => `<div class="record">내 연결 · ${esc(c)}
      <button class="text" data-unlink="${esc(c)}">연결 해제</button></div>`).join("")}`);

  const form = $("scanForm"), field = $("gtin"), results = $("barcodeResults");
  field.focus();
  field.select();
  let sequence = 0;
  field.oninput = () => {
    ++sequence;
    stopCamera();
    lastCode = "";
    results.textContent = $("error").textContent = "";
  };
  async function lookup(body) {
    const ticket = ++sequence;
    $("error").textContent = "";
    results.textContent = "바코드 확인 중…";
    try {
      const { gtin } = await requestExtra("barcode", await body);
      if (!form.isConnected || ticket !== sequence || !$("dialog").open) return;
      field.value = lastCode = gtin;
      const hits = data.items.flatMap((p) =>
        p.bottles.filter((b) => Object.hasOwn(b.barcodes, gtin)).map((b) => ({ p, b })));
      const pack = !gtin.startsWith("0");
      const hint = pack ? "포장 단위 확인이 필요해 한 병 가격에 연결하지 않습니다."
        : !hits.length ? "미등록 번호입니다. 제품과 규격을 선택한 뒤 ‘이 병의 바코드 관리’에서 연결할 수 있어요."
        : hits.length > 1 ? "같은 번호의 병입판이 여러 개입니다. 라벨에서 배치와 캐스크를 확인해 선택하세요."
        : "라벨에 적힌 출시판, 용량과 도수를 대조하세요.";
      results.innerHTML = `<div class="subhead"><b>후보 ${hits.length}건</b>${badge("GTIN " + gtin, "dim")}</div>
        <p class="hint">${hint}</p>` + hits.map(({p,b}, i) => `<button data-hit="${i}" ${pack ? "disabled" : ""}>
          ${esc(p.name)} &nbsp;${badge(b.barcodes[gtin] ? "판매처 표기" : "내 연결")}
          <small>${esc(barcodeLabel(b))}</small></button>`).join("");
      for (const el of results.querySelectorAll("[data-hit]")) {
        el.onclick = () => {
          const {p, b} = hits[el.dataset.hit];
          criteria = null;
          selections.set(p.id, b.spec);
          closeModal();
          changeTab("all", p.id);
          $("list").querySelector(".selected")?.scrollIntoView({block: "nearest", inline: "nearest"});
          $("detail").scrollIntoView({block: "start"});
        };
      }
      if (target?.can_link && !pack && !Object.hasOwn(target.barcodes, gtin)) {
        if (hits.some(({b}) => b.ml !== target.ml || b.bottles !== target.bottles)) {
          error("기존 바코드와 용량 또는 병 수가 다릅니다.");
          return;
        }
        if (hits.some(({p}) => p.producer !== product(target.catalog_id).producer)) {
          error("다른 생산자의 제품에 등록된 바코드입니다.");
          return;
        }
        results.insertAdjacentHTML("beforeend", `<div class="record">
          <label><input type="checkbox" id="verifyGtin"> ${esc(name)} · ${esc(barcodeLabel(target))} 라벨과 번호를 확인했습니다.</label>
          <button id="linkGtin" class="solid" disabled>이 PC에 ${hits.length ? "추가 " : ""}연결</button></div>`);
        $("verifyGtin").onchange = (e) => { $("linkGtin").disabled = !e.target.checked; };
        $("linkGtin").onclick = async () => {
          if (await call("link_gtin", {gtin, spec: target.spec, confirmed: $("verifyGtin").checked})) closeModal();
        };
      }
      if (!pack) {
        results.insertAdjacentHTML("beforeend", `<div class="record openFactsBox">
          <button type="button" id="openFacts">공개 상품 DB 조회 (Open Food Facts)</button>
          <div id="openFactsResult"></div></div>`);
        $("openFacts").onclick = async (ev) => {
          const btn = ev.currentTarget, box = $("openFactsResult");
          btn.disabled = true;
          box.textContent = "Open Food Facts 공개 DB 조회 중…";
          try {
            const info = await requestExtra("open_facts", { gtin });
            if (!box.isConnected || ticket !== sequence) return;
            if (!info.found) {
              box.innerHTML = `<p class="hint">공개 DB에 아직 등록되지 않은 번호입니다. ${link(info.source_url, "Open Food Facts")}</p>`;
              return;
            }
            const matched = info.matched_id ? product(info.matched_id) : null;
            const summary = [info.brand, info.name, info.ml && info.ml + "mL", info.abv_tenths && info.abv_tenths / 10 + "%"].filter(Boolean).join(" · ");
            const canDraft = Boolean(matched || target || current);
            box.innerHTML = `<p><b>${esc(summary || "이름 미상")}</b> ${link(info.source_url, "출처")}</p>
              <p class="hint">공개 크라우드소싱 참고 정보입니다. 병 라벨의 출시판·배치·캐스크·도수를 직접 확인하세요.${matched ? ` 카탈로그 후보: ${esc(matched.name)}` : ""}</p>
              ${canDraft ? '<button type="button" id="draftFromFacts">이 초안으로 견적 입력</button>' : ""}`;
            if ($("draftFromFacts")) {
              $("draftFromFacts").onclick = () => {
                const chosenProduct = matched || (target ? product(target.catalog_id) : current);
                if (!chosenProduct) return;
                closeModal();
                changeTab("all", chosenProduct.id);
                const base = target || chosen(chosenProduct) || {};
                offerForm(
                  { gtin, url: info.source_url },
                  {
                    ...base,
                    edition: base.edition || info.name || "",
                    ml: info.ml || base.ml || "",
                    abv_tenths: info.abv_tenths || base.abv_tenths || "",
                    bottles: 1,
                  },
                );
              };
            }
          } catch (err) {
            if (box.isConnected) box.textContent = err.message;
          } finally {
            btn.disabled = false;
          }
        };
      }
    } catch (e) {
      if (form.isConnected && ticket === sequence && $("dialog").open) {
        results.textContent = "";
        error(e.message);
      }
    }
  }
  form.onsubmit = (e) => {
    e.preventDefault();
    lookup({gtin: field.value.trim()});
  };
  $("readPhoto").onclick = () => {
    stopCamera();
    $("barcodePhoto").click();
  };
  $("stopScan").onclick = stopCamera;
  $("liveScan").onclick = async () => {
    stopCamera();
    $("error").textContent = "";
    if (typeof BarcodeDetector !== "function" || !navigator.mediaDevices?.getUserMedia) {
      return error("이 브라우저는 실시간 바코드 인식을 지원하지 않습니다. ‘사진 읽기’나 번호 입력을 사용하세요.");
    }
    try {
      const detector = new BarcodeDetector({ formats: ["ean_13", "ean_8", "upc_a"] });
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
        audio: false,
      });
      if (!form.isConnected || !$("dialog").open) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      activeStream = stream;
      const video = $("cameraVideo");
      video.srcObject = stream;
      $("cameraBox").hidden = false;
      await video.play();
      let busyFrame = false;
      const scanTick = async () => {
        if (activeStream !== stream || !$("dialog").open) return;
        if (!busyFrame && video.readyState >= 2) {
          busyFrame = true;
          try {
            const found = await detector.detect(video);
            const code = found.find((b) => b.rawValue)?.rawValue;
            if (code && activeStream === stream) {
              stopCamera();
              lookup({ gtin: code.trim() });
              return;
            }
          } catch (_) {
            // Keep scanning subsequent frames.
          } finally {
            busyFrame = false;
          }
        }
        setTimeout(scanTick, 240);
      };
      setTimeout(scanTick, 240);
    } catch (_) {
      stopCamera();
      error("카메라 권한 또는 장치 연결을 확인하거나 ‘사진 읽기’를 사용하세요.");
    }
  };
  $("barcodePhoto").onchange = (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    field.value = lastCode = "";
    field.oninput();
    if (file.size > 5000000) return error("5MB 이하의 사진을 선택하세요.");
    lookup(new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve({image: reader.result.split(",")[1]});
      reader.onerror = () => reject(new Error("사진을 읽을 수 없습니다."));
      reader.readAsDataURL(file);
    }));
  };
  for (const el of $("modal").querySelectorAll("[data-unlink]")) {
    el.onclick = async () => {
      if (!confirm("이 번호로 저장한 견적은 재확인 전까지 최저가에서 제외됩니다. 연결을 해제할까요?")) return;
      if (await call("unlink_gtin", {gtin: el.dataset.unlink, spec: target.spec})) closeModal();
    };
  }
  if (target && lastCode) form.requestSubmit();
}
$("barcode").onclick = () => barcodeDialog();
call();
