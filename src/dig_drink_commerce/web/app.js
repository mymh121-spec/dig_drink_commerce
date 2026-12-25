"use strict";
const $ = (id) => document.getElementById(id);
const esc = (v) =>
  String(v ?? "").replace(
    /[<>&"']/g,
    (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;", "'": "&#39;" })[c],
  );
const won = (n) => (n == null ? "미확인" : Number(n).toLocaleString("ko-KR") + "원");
const fmt = (v) => (v == null ? "미확인" : Number(v).toLocaleString("ko-KR", { maximumFractionDigits: 6 }));
const link = (url, title) =>
  /^https:\/\//.test(url)
    ? `<a href="${esc(url)}" target="_blank" rel="noreferrer noopener">${esc(title)} ↗</a>`
    : "";
const badge = (s, cls = "") => `<span class="chip ${cls}">${esc(s)}</span>`;
let data,
  tab = "pick",
  selected = "",
  current,
  bottle,
  busy = false;
const selections = new Map();
const names = {
  pick: "다음에 마실 한 병",
  all: "제품 둘러보기",
  rare: "해외 한정판과 현지 제품",
  watch: "가격을 지켜보는 한 병",
  log: "내가 마신 한 병",
};
const product = (id) => data.items.find((p) => p.id === id);
const label = (b) =>
  [b.edition, b.vintage, b.batch, b.cask, b.ml + "mL", b.abv_tenths / 10 + "%", b.bottles + "병"]
    .filter(Boolean)
    .join(" · ");
function error(message) {
  ($("dialog").open ? $("error") : $("updates")).textContent = message;
}
function modal(title, html) {
  $("title").textContent = title;
  $("modal").innerHTML = html;
  $("error").textContent = "";
  if (!$("dialog").open) $("dialog").showModal();
}
function closeModal() {
  $("dialog").close();
}
$("close").onclick = closeModal;
async function call(op = "view", body = {}) {
  if (busy) return false;
  const budget = body.budget ?? Number($("budget").value);
  if (data && (!Number.isInteger(budget) || budget < 1 || budget > 1e10)) {
    error("한 병 예산을 확인하세요.");
    return false;
  }
  busy = true;
  if (op === "refresh")
    $("updates").textContent = "데일리샷·키햐·술담화와 해외 판매처, 환율을 확인하고 있습니다…";
  if (op === "fx") $("updates").textContent = "최신 기준 환율을 확인하고 있습니다…";
  $("refresh").disabled = $("refreshFx").disabled = true;
  try {
    const res = await fetch("/api", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Session": document.querySelector("meta[name=session]").content,
      },
      body: JSON.stringify({ op, ...(data ? { budget } : {}), ...body }),
    });
    const state = await res.json();
    if (!res.ok) {
      error(state.error || "세션을 다시 열어 주세요.");
      return false;
    }
    data = state;
    $("budget").value = data.budget;
    render();
    return true;
  } catch (e) {
    error("로컬 앱 연결을 확인하고 다시 시도하세요.");
    console.error(e.name);
    return false;
  } finally {
    busy = false;
    $("refresh").disabled = $("refreshFx").disabled = false;
  }
}
function choicesFor(p) {
  const shop = $("seller").value;
  return shop ? p.bottles.filter((b) => Object.hasOwn(b.stores, shop)) : p.bottles;
}
function chosen(p) {
  const list = choicesFor(p);
  const active = list.find((x) => x.spec === selections.get(p.id));
  return (tab === "watch" && !active?.target ? list.find((b) => b.target) : active) || list[0];
}
function listingRows(p) {
  const shop = $("seller").value;
  return (chosen(p)?.rows || []).filter((r) => !shop || r.seller === shop);
}
function cheapest(p) {
  return listingRows(p).find((r) => r.comparable)?.total_krw ?? Infinity;
}
function stickerRow(rows) {
  const confirmed = rows.filter((r) => r.comparable);
  return (confirmed.length ? confirmed : rows)
    .filter((r) => r.sticker_krw != null)
    .sort((a, b) => Number(a.sticker_krw) - Number(b.sticker_krw))[0];
}
function sticker(p) {
  return Number(stickerRow(listingRows(p))?.sticker_krw ?? Infinity);
}
function foreignHint(r) {
  const amount = r.price_krw == null ? "" : "약 " + won(r.price_krw) + " · ";
  return amount + fmt(r.price) + " " + r.currency + " 상품가 · " + r.status;
}
function inTargetRange(p) {
  const b = chosen(p);
  const total = cheapest(p);
  return b?.ml === 700 && b.bottles === 1 && total >= 300000 && total <= 1500000;
}
function priceHint(p) {
  const rows = listingRows(p);
  const winner = rows.find((r) => r.comparable);
  if ($("sort").value === "sticker") {
    const row = stickerRow(rows);
    if (row?.comparable) return "상품가 " + won(row.sticker_krw) + " · 총액 " + won(row.total_krw);
    if (row) return "참고 · " + foreignHint(row) + " · 총액 보류";
  }
  if (winner) return "최저 총액 " + won(winner.total_krw);
  const live = rows.find((r) => r.source === "해외 공개 페이지");
  if (live && !live.blocked && live.status !== "가격 재확인" && live.available !== false)
    return "참고 · " + foreignHint(live) + " · 총액 보류";
  const other = live || rows.find((r) => !["가상", "참고 자료"].includes(r.source));
  if (other) {
    if (other.status === "수령 미확인" && other.method === "픽업" && other.currency === "KRW")
      return "참고 상품가 " + won(other.price) + " · 매장 확인";
    return other.status + " · 총액 보류";
  }
  if (rows.some((r) => r.source === "가상")) return "가상 견적 · 최저 총액 보류";
  return Object.keys(chosen(p)?.stores || {}).length ? "갱신 전" : "견적 없음";
}
function render() {
  $("barcode").disabled = false;
  const query = $("search").value.trim().toLowerCase();
  $("headline").textContent = names[tab];
  $("releaseFilters").hidden = tab !== "rare";
  $("search").placeholder = tab === "rare" ? "제품명, 캐스크 번호, 향미 검색" : "이름, 향미, 생산국 검색";
  $("engine").textContent = " · " + data.engine;
  $("summary").textContent =
    (data.sample ? "예시 메모 · " : "내 기록 · ") + data.summary + ` · 직접 기록 ${data.entries.length}건`;
  $("count").textContent = data.notices.length;
  $("updates").textContent = [
    data.message,
    ...data.errors,
    data.notices.length ? "목표가에 도달한 제품이 있습니다. 알림을 확인하세요." : "",
  ]
    .filter(Boolean)
    .join(" / ");
  $("fx").innerHTML =
    data.currencies
      .filter((code) => data.rates[code])
      .map((code) => {
        const r = data.rates[code];
        return `<span><b>${esc(code)} ${fmt(r.rate)}원${r.failed ? " (참고용)" : ""}</b>${esc(r.source)} · ${esc(r.day)}</span>`;
      })
      .join("") || `갱신 시 국내 ${data.domestic_count ?? 9}건 · 해외 ${data.overseas_count}건 · 환율 ${data.currencies.length}종 조회`;
  if ($("seller").options.length === 1) {
    const names = new Set(data.items.flatMap((p) => p.bottles.flatMap((b) => Object.keys(b.stores))));
    for (const name of names) $("seller").add(new Option(name, name));
  }
  const rare = data.items.filter((p) => p.release);
  if ($("marketCountry").options.length === 1) {
    for (const m of data.markets) $("marketCountry").add(new Option(m, m));
  }
  const market = tab === "rare" ? $("marketCountry").value : "";
  for (const option of $("seller").options)
    option.hidden = tab === "rare" && option.value !== "" && !rare.some((p) =>
      p.release.seller === option.value && (!market || p.release.market === market),
    );
  document.querySelectorAll("[data-tab]").forEach((x) => x.classList.toggle("on", x.dataset.tab === tab));
  let rows =
    tab === "pick"
      ? data.picks.map(product).filter(Boolean)
      : data.items.filter(
          (p) =>
            tab === "all" ||
            (tab === "rare" && p.release &&
              (!market || p.release.market === market) &&
              (!$("targetRange").checked || inTargetRange(p)) &&
              (!$("kind").value || p.release.kind === $("kind").value) &&
              (!$("gap").checked || !p.release.domestic)) ||
            (tab === "log" && p.tasted) ||
            (tab === "watch" && p.bottles.some((b) => b.target)),
        );
  rows = rows.filter((p) =>
    [p.name, p.original, p.country, p.category, p.release?.market, p.release?.seller, p.release?.kind, ...p.tags].join(" ").toLowerCase().includes(query),
  );
  if ($("seller").value) rows = rows.filter((p) => choicesFor(p).length);
  rows = filtered(rows);
  if (tab === "rare") {
    $("summary").textContent = `${rows.length}종 · 원화 상품가는 환율 기준 추정치입니다. 국제 운임과 한국 세금은 별도입니다.`;
    rows.sort((a, b) => Number(a.release.domestic) - Number(b.release.domestic)
      || data.markets.indexOf(a.release.market) - data.markets.indexOf(b.release.market));
  }
  if ($("sort").value === "low") rows.sort((a, b) => cheapest(a) - cheapest(b));
  if ($("sort").value === "sticker") rows.sort((a, b) => sticker(a) - sticker(b));
  current = rows.find((p) => p.id === selected) || rows[0];
  selected = current?.id || "";
  $("list").innerHTML =
    rows
      .map((p, i) => {
        const shop = $("seller").value;
        const active = chosen(p);
        const amount = esc(priceHint(p));
        const info = p.release && tab === "rare"
          ? [p.release.market, p.release.kind, active.ml + "mL", active.abv_tenths / 10 + "%", p.release.outturn && p.release.outturn + "병"].filter(Boolean).join(" · ")
          : active && p.bottles.length > 1
          ? (shop ? shop + " · " : "") + label(active)
          : shop
          ? shop + " · " + active.ml + "mL"
          : [...new Set(p.reasons.filter((r) => r.positive).map((r) => r.term))].join(" · ");
        return `<button class="item ${p === current ? "selected" : ""}" data-id="${esc(p.id)}"><span class="num">${String(i + 1).padStart(2, "0")}</span><span><span class="name">${esc(p.name)}</span><small>${esc(info || p.category)}${p.tasted ? " · 시음함" : ""}</small><span class="amount">${amount}</span></span></button>`;
      })
      .join("") || '<p class="empty">표시할 제품이 없습니다.</p>';
  if (!current) {
    const text = tab === "rare" ? ($("targetRange").checked ? "조건에 맞는 총액이 없습니다. 총액 필터를 해제하면 배송비나 세금 확인 전인 상품도 볼 수 있습니다." : "조건에 맞는 제품이 없습니다. 판매 국가, 유형 또는 판매처를 변경하세요.") : query
      ? "다른 검색어를 입력해 보세요."
      : tab === "pick"
        ? "추천할 근거가 부족해요. 좋아한 향을 기록하거나 전체 제품을 확인하세요."
        : tab === "watch"
          ? "제품에서 목표가를 저장하면 이곳에 모입니다."
          : "전체 제품에서 마신 술을 선택해 시음을 기록하세요.";
    $("detail").innerHTML = `<p class="empty">${text}</p><button id="browse">전체 제품 보기</button>`;
    $("browse").onclick = () => changeTab("all");
    return;
  }
  detail();
}
function art(i) {
  const color = ["#ac5a29", "#245640", "#653c32"][i % 3];
  return `<div class="art ${["", "alt", "cool"][i % 3]}"><svg viewBox="0 0 72 130" aria-hidden="true"><ellipse cx="37" cy="120" rx="29" ry="5" fill="#241200" opacity=".13"/><path d="M28 11h16v26Q44 42 55 47Q61 50 61 60V112Q61 120 53 120H19Q11 120 11 112V60Q11 50 17 47Q28 42 28 37Z" fill="${color}" stroke="#352b20" stroke-width="1.6"/><rect x="26" y="5" width="20" height="16" rx="2" fill="#302d21"/><path d="M27 14h18M14 109H58" stroke="#f0cb7d" stroke-width="2"/><path d="M32 23V38Q32 45 22 49Q17 53 17 61V103" fill="none" stroke="#fff" opacity=".3" stroke-width="3"/><path d="M12 64L36 58 60 64V98L36 103 12 98Z" fill="#fff4d8"/><circle cx="36" cy="75" r="8" fill="${color}"/><path d="M21 88H51M26 93H46" stroke="#897344" stroke-width="2"/></svg></div>`;
}
function allowanceLine(a) {
  if (!a) return "";
  if (a.after_tax_krw != null) {
    return a.after_tax_krw < 0
      ? `${a.ceiling_kind} ${won(a.ceiling_krw)} 기준 · 최소 주세 등 약 ${won(a.min_tax_krw)} 반영 시 무료 배송이어도 ${won(Math.abs(a.after_tax_krw))} 초과`
      : `${a.ceiling_kind} ${won(a.ceiling_krw)} 기준 · 최소 주세 등 약 ${won(a.min_tax_krw)} 제외 운임·대행료 여유 약 ${won(a.after_tax_krw)}`;
  }
  return a.gross_krw < 0
    ? `${a.ceiling_kind} ${won(a.ceiling_krw)} 기준 · 상품가만으로 ${won(Math.abs(a.gross_krw))} 초과`
    : `${a.ceiling_kind} ${won(a.ceiling_krw)} 기준 · 운임·세금·수수료 총 여유 ${won(a.gross_krw)}`;
}
function priceRow(r, i) {
  const original = r.currency === "KRW" ? won(r.price) : fmt(r.price) + " " + r.currency;
  const status = r.source === "가상" && r.total_krw != null ? "가상 견적" : r.status;
  const converted = r.price_krw == null ? "" : "약 " + won(r.price_krw);
  const amount = r.total_krw == null ? converted || original : won(r.total_krw);
  const subtype = r.total_krw == null
    ? (converted ? original + " · " : "") + "상품가 · 총액 보류"
    : "100mL당 " + won(r.per_100ml);
  const action = r.method === "직배송" ? "세금 계산 · 견적 입력" : r.method === "현지 판매" ? "배대지 견적 입력" : "확인한 가격 입력";
  const tiles = [
    ["상품가", original + (converted ? " · " + converted : "")],
    ["배송비", fmt(r.shipping) + (r.shipping == null ? "" : " " + r.currency)],
    ["환율", fmt(r.krw_per_unit) + (r.krw_per_unit == null ? "" : "원")],
    [r.tax ? "세금 외 비용" : "추가 비용", r.included ? "포함" : won(r.extras_krw)],
  ];
  return `<details class="prices"><summary><div><b>${esc(r.seller)} · ${esc(r.region)}</b><small>${esc(r.method)} · ${esc(r.source)} · ${esc(r.checked_at ? r.checked_at.slice(0, 16).replace("T", " ") : r.observed)}</small></div>${badge(status, status === "예산 이내" ? "" : status === "예산 초과" ? "warn" : "dim")}<div class="money"><strong>${esc(amount)} ﹀</strong><small>${esc(subtype)}</small></div></summary>
 <div class="cost"><div class="tiles">${tiles.map(([k, v]) => `<div><small>${k}</small>${esc(v)}</div>`).join("")}</div>
 ${r.tax ? taxSummary(r.tax) : ""}${r.allowance ? `<p class="allowance">${esc(allowanceLine(r.allowance))} (참고 역산)</p>` : ""}<p>${esc(r.note)}</p><small>${esc(r.rate_source)} ${esc(r.rate_day)} · ${r.available === false ? "품절" : r.available ? "재고 확인" : "재고 미확인"} · ${r.korea_delivery_or_pickup === false ? "수령 불가" : r.korea_delivery_or_pickup ? "수령 가능" : "수령 미확인"} · 유효기간 ${r.valid_days}일</small>
 ${r.gtin ? `<small>GTIN ${esc(r.gtin)}${r.gtin.startsWith("0") ? "" : " · 포장 단위 확인 필요"}</small>` : ""}
 <div class="row">${link(r.url, "판매처에서 확인")}${deliveryLink(r)}${r.method === "현지 문의" || (r.gtin && !r.gtin.startsWith("0")) ? "" : `<button data-quote="${i}">${action}</button>`}</div></div></details>`;
}
function storeLinks(b) {
  const links = Object.entries(b.stores);
  if (!links.length) return "";
  return `<div class="storeList"><small>자동 조회</small>${links.map(([shop, url]) => link(url, shop)).join("")}</div>`;
}
function minimumSummary(rows) {
  const real = rows.filter((r) => !["가상", "참고 자료"].includes(r.source));
  if (!real.length) return "";
  const valid = real.filter((r) => r.comparable);
  const best = valid[0];
  const excluded = [...new Set(real.filter((r) => !r.comparable).map((r) => r.status))];
  const title = best ? "최저 총액 " + won(best.total_krw) : "최저 총액 보류";
  const seller = best ? [best.seller, best.region].join(" · ") : "";
  return `<div class="minimum"><b>${esc(title)}</b>${badge("비교 가능 " + valid.length + "건", best ? "" : "dim")}
    ${esc(seller)}${excluded.length ? "<small>비교 제외 · " + esc(excluded.join(" / ")) + "</small>" : ""}</div>`;
}
function channelSummary(rows) {
  // Session.view sorts eligible totals first within one exact bottle specification.
  const sample = !rows.some((r) => !["가상", "참고 자료"].includes(r.source));
  const prices = rows.filter((r) => sample
    ? r.source === "가상" && Number.isSafeInteger(r.total_krw)
    : r.comparable);
  const local = prices.find((r) => r.currency === "KRW" && ["픽업", "국내 택배"].includes(r.method));
  if (!local) return "";
  const overseas = prices.find((r) => ["직배송", "배대지"].includes(r.method));
  if (!overseas) {
    const pending = rows.some(
      (r) =>
        r.source !== "참고 자료" && !r.blocked &&
        ["직배송", "배대지", "현지 판매"].includes(r.method) &&
        (r.source === "가상") === sample &&
        r.total_krw == null &&
        r.available !== false &&
        r.korea_delivery_or_pickup !== false,
    );
    if (!pending || sample) return "";
    return `<div class="channel"><b>국내 최저 총액 ${won(local.total_krw)}</b>${badge("직구 총액 미확인", "dim")}
    <small>직구는 배송비와 세금을 더한 총액이 이보다 낮아야 유리합니다.</small></div>`;
  }
  const gap = overseas.total_krw - local.total_krw;
  const verdict = gap === 0 ? "국내와 직구 총액이 같아요" : `${gap > 0 ? "국내가" : "직구가"} ${won(Math.abs(gap))} 저렴`;
  return `<div class="channel"><b>${verdict}</b>${badge(sample ? "가상 견적" : "한 병 예상 총액")}
  <small>국내 · ${esc(local.seller)} ${won(local.total_krw)} &nbsp; / &nbsp; 직구 · ${esc(overseas.seller)} ${won(overseas.total_krw)}</small></div>`;
}
function allowanceSummary(rows) {
  if (rows.some((r) => r.comparable && ["직배송", "배대지"].includes(r.method))) return "";
  const candidate = rows
    .filter((r) => r.allowance)
    .sort((a, b) => a.allowance.sticker_krw - b.allowance.sticker_krw)[0];
  if (!candidate) return "";
  const a = candidate.allowance;
  const over = (a.after_tax_krw ?? a.gross_krw) < 0;
  return `<div class="allowanceBox"><b>손익분기 역산 · ${esc(candidate.seller)} 상품가 약 ${won(a.sticker_krw)}</b>${badge(over ? "기준 상한 초과" : "참고 역산", over ? "warn" : "dim")}
    <small>${esc(allowanceLine(a))} · 수령 조건과 실제 운임 확인 전에는 알림에서 제외합니다.</small></div>`;
}
function releaseSummary(r) {
  if (!r) return "";
  return `<section class="release"><b>${esc(r.market)} · ${esc(r.route)} · ${esc(r.kind)}${r.outturn ? " · " + r.outturn + "병 한정" : ""}</b> &nbsp;
    ${badge(r.domestic ? "국내 견적 있음" : "국내 견적 없음", "dim")}
    <small>국내 견적은 이 앱에 등록된 같은 규격 기준입니다. 배송 가능 여부와 최종 운임은 결제 전에 확인하세요.</small>
    ${link(r.shipping_url, "판매처 배송 안내")}${link(r.spec_url, "병입 정보")}</section>`;
}
function historySummary(b) {
  const t = b.trend;
  if (!t) return "";
  const delta =
    t.change == null
      ? "이전 관측일 없음"
      : t.change === 0
        ? "직전 관측일과 동일"
        : `직전 관측일보다 ${won(Math.abs(t.change))} ${t.change < 0 ? "하락" : "상승"}`;
  return `<div class="trend"><b>이력 · ${esc(b.history[0].day)} 최저 총액 ${won(t.latest)}</b>${badge(delta, t.change > 0 ? "warn" : "dim")}
  <small>최근 ${b.history.length}건 · 관측일 ${t.days}개 · 일별 최저가 범위 ${won(t.low)} ~ ${won(t.high)}</small></div>`;
}
function detail() {
  const p = current;
  const choices = choicesFor(p);
  bottle = chosen(p);
  const log = data.entries.filter((x) => JSON.parse(x.spec).catalog_id === p.id);
  $("detail").innerHTML =
    `<div class="hero">${art(data.items.indexOf(p))}<div><div class="label">${esc(p.country)} · ${esc(p.category)} ${p.tasted ? " · 시음함" : ""}</div><h2>${esc(p.name)}</h2><p class="sub">${esc(p.original)}</p>${p.tags
      .slice(0, 5)
      .map((t) => badge(t))
      .join("")}</div></div>
 <div class="facts"><div><h3>${data.sample ? "예시 메모" : "내 시음"} · 추천 근거</h3>${p.reasons.map((r) => `<p class="fact">${esc(r.text)}<small>${r.positive ? "선호" : "아쉬움"} · ${esc(r.drink)} · ${esc(r.day)}</small></p>`).join("") || "연결된 추천 근거가 없습니다."}</div><div><h3>제품 설명</h3>${esc(p.description)}${link(p.url, "제품 출처")}</div></div>
 ${releaseSummary(p.release)}
 <div class="subhead"><h3>한 병 가격 비교</h3><button id="newOffer">＋ 견적 입력</button></div>
 ${
   bottle
     ? `<select class="spec" aria-label="출시판" id="spec">${choices.map((b, i) => `<option value="${i}" ${b === bottle ? "selected" : ""}>${esc(label(b))}</option>`).join("")}</select>
 ${storeLinks(bottle)}
 ${barcodeInfo(bottle)}
 ${minimumSummary(bottle.rows)}
 ${channelSummary(bottle.rows)}
 ${allowanceSummary(bottle.rows)}
 ${bottle.rows.map(priceRow).join("") || (Object.keys(bottle.stores).length ? "<p>가격·환율 갱신을 누르면 판매가와 재고를 조회합니다.</p>" : "<p>저장한 견적이 없습니다.</p>")}
 <p class="hint">${bottle.rows.some((r) => r.method === "국내 택배") ? "국내 택배는 일반 지역 한 병 기준입니다. 제주·도서산간 추가 요금은 별도로 확인하세요." : "가격을 눌러 세부 비용을 확인하세요. 매장 미선택 픽업과 배송 미확인 상품은 총액을 보류합니다."}</p>
 <section class="watch"><div class="subhead"><h3>${bottle.target ? `목표 ${won(bottle.target)} · ${bottle.triggered ? "알림 완료" : "대기 중"}` : "관심 제품으로 저장"}</h3>
 <button id="target">${bottle.target ? "목표가 변경" : "목표가 설정"}</button></div>
 ${historySummary(bottle)}
 ${bottle.history.length ? `<details><summary>최근 가격 이력 ${bottle.history.length}건</summary>${bottle.history.map((r) => `<div class="history"><b>${won(r.total)}</b>${esc(r.day)} · ${link(r.source, r.seller)}</div>`).join("")}</details>` : ""}</section>`
     : "<p class='sub'>이 제품은 아직 가격 정보가 없습니다. 출시판과 가격을 입력해 주세요.</p>"
 }
 <div class="subhead"><h3>시음 기록</h3><button class="solid" id="taste">＋ 시음 추가</button></div>
 ${log.map((x) => `<div class="record"><small>${esc(x.day)} · ${esc(label(JSON.parse(x.spec)))}</small><p>좋았던 점 ${esc(x.liked) || "—"} · 아쉬운 점 ${esc(x.disliked) || "—"}</p>${x.previous ? `<small>정정 전 · 선호 ${esc(x.previous.liked) || "—"} / 아쉬움 ${esc(x.previous.disliked) || "—"}</small>` : ""}<button class="text" data-edit="${x.id}">정정</button></div>`).join("") || "<p class='sub'>직접 기록한 향미 평가가 다음 추천에 반영됩니다.</p>"}`;
  if (bottle) {
    $("spec").onchange = (e) => {
      selections.set(p.id, choices[e.target.value].spec);
      render();
    };
    $("target").onclick = watchForm;
    if ($("manageCodes")) $("manageCodes").onclick = () => barcodeDialog(bottle);
  }
  $("taste").onclick = () => tasteForm();
  $("newOffer").onclick = () => offerForm();
}
const positions = new Map();
function changeTab(next, force = "", keepSeller = false) {
  if (!keepSeller) $("seller").value = "";
  positions.set(tab, selected);
  if (next !== "all") criteria = null;
  tab = next;
  selected = force || positions.get(tab) || selected;
  $("search").value = "";
  render();
}
document.querySelectorAll("[data-tab]").forEach((x) => (x.onclick = () => changeTab(x.dataset.tab)));
$("list").onclick = (e) => {
  const b = e.target.closest("[data-id]");
  if (b) {
    selected = b.dataset.id;
    render();
  }
};
$("detail").addEventListener("click", (e) => {
  const d = e.target.dataset;
  if (d.quote !== undefined) offerForm(bottle.rows[d.quote]);
  if (d.edit) tasteForm(data.entries.find((r) => r.id === Number(d.edit)));
});
$("search").oninput = render;
$("kind").onchange = $("gap").onchange = $("targetRange").onchange = render;
$("marketCountry").onchange = () => {
  $("seller").value = $("kind").value = $("search").value = selected = "";
  render();
};
$("seller").onchange = () => {
  criteria = null;
  changeTab(tab === "rare" ? "rare" : "all", "", true);
};
$("sort").onchange = () => {
  render();
  $("list").scrollTo(0, 0);
};
$("budget").onchange = () => call();
$("refresh").onclick = () => call("refresh");
$("refreshFx").onclick = () => call("fx");
$("reset").onclick = () => call("reset");
$("journal").onclick = () => $("journals").click();
$("offers").onclick = () => $("json").click();
$("journals").onchange = async (e) => {
  const files = Array.from(e.target.files);
  e.target.value = "";
  if (!files.length) return;
  if (files.some((f) => f.size > 2e6) || files.reduce((s, f) => s + f.size, 0) > 5e6)
    return error("각 파일 2MB, 합계 5MB까지 선택하세요.");
  const payload = [];
  for (const f of files) {
    const a = new Uint8Array(await f.arrayBuffer());
    let s = "";
    for (let i = 0; i < a.length; i += 16384) s += String.fromCharCode(...a.subarray(i, i + 16384));
    payload.push({ name: f.name, data: btoa(s) });
  }
  if (!(await call("preview", { files: payload }))) return;
  const v = data.preview;
  modal(
    "시음 메모 미리 보기",
    `<p>${esc(v.summary)}</p>${v.errors.map(esc).join("<br>")}${v.records.map((r, i) => `<div class="record">${esc(r.day)} · ${esc(r.name)}  <select aria-label="제품 연결" data-link="${i}"><option value="">미연결</option>${data.items.map((p) => `<option value="${esc(p.id)}" ${p.id === r.matched ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>`).join("")}<p class="hint">현재 선택을 교체합니다. 이 세션에서만 사용하며 원문은 DB에 저장하지 않습니다.</p><button class="solid" id="apply" ${v.records.length ? "" : "disabled"}>추천에 반영</button>`,
  );
  $("apply").onclick = async () => {
    if (
      await call("apply", {
        links: Object.fromEntries(
          [...document.querySelectorAll("[data-link]")].map((el) => [el.dataset.link, el.value]),
        ),
      })
    ) {
      closeModal();
      changeTab("pick");
    }
  };
};
$("dialog").addEventListener("close", () => {
  if (data?.preview) call("cancel");
});
$("json").onchange = async (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (!f) return;
  if (f.size > 3e6) return error("견적 파일은 3MB까지 지원합니다.");
  await call("offers", { data: await f.text() });
};
$("bell").onclick = () => {
  modal(
    "목표가 알림",
    data.notices
      .map((n) => {
        const b = JSON.parse(n.spec);
        const title = product(b.catalog_id)?.name || b.catalog_id;
        return `<div class="record"><b>${esc(title)} · ${won(n.total)}</b><p>${esc(label(b))}</p><p>목표 ${won(n.target)} · ${esc(n.seller)}</p><button data-read="${n.id}">확인</button></div>`;
      })
      .join("") || "확인할 알림이 없습니다.",
  );
  $("modal")
    .querySelectorAll("[data-read]")
    .forEach(
      (x) =>
        (x.onclick = async () => {
          if (await call("dismiss", { id: Number(x.dataset.read) })) $("bell").click();
        }),
    );
};
function form(title, hint, fields, send) {
  modal(
    title,
    `<p class="hint">${esc(hint)}</p><form id="form"><div class="fields">${fields}</div><button class="solid" type="submit">저장하기</button></form>`,
  );
  $("form").onsubmit = async (e) => {
    e.preventDefault();
    const entries = Object.fromEntries(new FormData(e.target));
    if ("ml" in entries && !Number.isInteger(volumeToMl(entries.ml, entries.volume_unit))) {
      return error("용량과 단위를 확인하세요. 1mL 단위로 환산되는 양수만 지원합니다.");
    }
    const req = send(entries);
    if (await call(req.op, req)) {
      closeModal();
      if (req.op === "save") {
        const b = current?.bottles.find((x) =>
          Object.keys(JSON.parse(x.spec)).every((k) => x[k] === req.row[k]),
        );
        if (b) {
          if ($("seller").value && !Object.hasOwn(b.stores, $("seller").value)) $("seller").value = "";
          selections.set(current.id, b.spec);
          render();
        }
      }
      if (req.op === "taste") {
        changeTab("log", JSON.parse(req.spec).catalog_id);
      }
    }
  };
  bindVolumeUnit($("form"));
}
const UNIT_FACTORS = { ml: 1, cl: 10, dl: 100, l: 1000 };
function volumeToMl(raw, unit = "ml") {
  const text = String(raw ?? "").trim().replace(",", ".");
  if (!/^\d{1,6}(?:\.\d{1,4})?$/.test(text)) return NaN;
  const factor = UNIT_FACTORS[unit] || 1;
  const [whole, frac = ""] = text.split(".");
  if (unit === "ml" && frac && !/^0+$/.test(frac)) return NaN;
  const micro = (Number(whole) * 10000 + Number(frac.padEnd(4, "0"))) * factor;
  if (micro % 10000 !== 0) return NaN;
  const ml = micro / 10000;
  return ml >= 1 && ml <= 100000 ? ml : NaN;
}
function bindVolumeUnit(formEl) {
  const mlInput = formEl?.elements?.ml,
    unitSelect = formEl?.elements?.volume_unit;
  if (!mlInput || !unitSelect) return;
  let prevUnit = unitSelect.value;
  const syncUnit = () => {
    const nextUnit = unitSelect.value;
    if (nextUnit === prevUnit) return;
    const currentMl = volumeToMl(mlInput.value, prevUnit);
    if (Number.isInteger(currentMl)) {
      mlInput.value = String(Number((currentMl / UNIT_FACTORS[nextUnit]).toFixed(4)));
    }
    prevUnit = nextUnit;
  };
  unitSelect.addEventListener("input", syncUnit);
  unitSelect.addEventListener("change", syncUnit);
}
const input = (name, title, value = "", opts = "") =>
  `<label>${title}<input name="${name}" value="${esc(value)}" ${opts}></label>`;
const dropdown = (name, title, choices, value) =>
  `<label>${title}<select name="${name}">${choices.map((c) => `<option ${c === value ? "selected" : ""}>${c}</option>`).join("")}</select></label>`;
const number = 'type="number" min="1" required';
const decimal = 'type="number" min="0" step="0.000001"';
function specFields(b = {}) {
  return (
    input("edition", "출시판", b.edition, "required") +
    `<label>용량<span class="unitInput"><input name="ml" value="${esc(b.ml ?? "")}" type="number" min="0.001" max="100000" step="any" required><select name="volume_unit" aria-label="용량 단위"><option value="ml" selected>mL</option><option value="cl">cL</option><option value="l">L</option></select></span></label>` +
    input(
      "abv",
      "도수 (%)",
      b.abv_tenths ? b.abv_tenths / 10 : "",
      'type="number" step="0.1" min="0.1" max="100" required',
    ) +
    input("bottles", "병 수", b.bottles || 1, number) +
    input("vintage", "빈티지", b.vintage) +
    input("batch", "배치", b.batch) +
    input("cask", "캐스크 번호", b.cask)
  );
}
function specData(d) {
  return {
    abv_tenths: Math.round(Number(d.abv) * 10),
    batch: d.batch.trim(),
    bottles: Number(d.bottles),
    cask: d.cask.trim(),
    catalog_id: current.id,
    edition: d.edition.trim(),
    ml: volumeToMl(d.ml, d.volume_unit),
    vintage: d.vintage.trim(),
  };
}
function offerForm(r = {}, specOverride = null) {
  const yn = ["미확인", "예", "아니요"];
  const flag = (x) => (x === "예" ? true : x === "아니요" ? false : null);
  const ynLabel = (v) => (v === true ? "예" : v === false ? "아니요" : "미확인");
  const manualEdit = r.source === "직접 입력";
  const nowDay = typeof todayISO === "function" ? todayISO() : data.day;
  form(
    "한 병 견적 · " + current.name,
    (r.source === "해외 공개 페이지" ? r.note + " " : "") +
      "모르는 비용은 비우고 무료일 때만 0을 적으세요. 해외 견적은 현지 세금·내륙 운임을 상품가에, 국제 운임·보험료는 배송비에 입력하세요. 배대지는 주류 취급과 한국 수령이 가능한지 먼저 확인하세요.",
    specFields(specOverride || bottle) +
      input("gtin", "바코드 (선택)", r.gtin?.startsWith("0") ? r.gtin : "", 'inputmode="numeric" maxlength="40"') +
      input("seller", "판매처", r.seller, "required") +
      input("region", "지점 또는 배송 지역", r.region === "매장 미선택" || r.method === "현지 판매" ? "" : r.region, "required") +
      input("url", "상품 출처 (https)", r.url, 'type="url" required') +
      dropdown("method", "수령 방식", ["픽업", "국내 택배", "직배송", "배대지"], r.method === "현지 판매" ? "배대지" : r.method) +
      dropdown("currency", "통화", ["KRW", ...data.currencies], r.currency) +
      input("price", "상품가", r.price, decimal + " required") +
      input("shipping", "배송비 (상품과 같은 통화)", r.shipping, decimal) +
      input(
        "krw_per_unit",
        "수동 환율 (비우면 자동)",
        r.rate_source === "수동" ? r.krw_per_unit : "",
        decimal,
      ) +
      input("observed", "가격 확인일", manualEdit && r.observed ? r.observed : nowDay, 'type="date" required') +
      input("valid_days", "가격 유효 일수 (0~30)", manualEdit ? (r.valid_days ?? 7) : 7, 'type="number" min="0" max="30" required') +
      input("note", "비용 출처 · 메모", manualEdit ? r.note : "") +
      dropdown("available", "재고 있음", yn, manualEdit ? ynLabel(r.available) : "미확인") +
      dropdown("korea_delivery_or_pickup", "배송 또는 픽업 가능", yn, manualEdit ? ynLabel(r.korea_delivery_or_pickup) : "미확인") +
      taxFields(r) +
      `<label class="wide"><input name="confirmed" type="checkbox" ${manualEdit && r.confirmed ? "checked" : ""}> 출시판과 제품 규격을 모두 확인함</label>`,
    (d) => ({
      op: "save",
      row: {
        ...specData(d),
        ...taxData(d),
        ...(d.gtin?.trim() ? { gtin: d.gtin.trim() } : {}),
        seller: d.seller,
        region: d.region,
        url: d.url,
        method: d.method,
        currency: d.currency,
        price: d.price,
        shipping: d.shipping || null,
        extras_krw: d.extras_krw === "" ? null : Number(d.extras_krw),
        ...(d.krw_per_unit ? { krw_per_unit: d.krw_per_unit } : {}),
        observed: d.observed,
        valid_days: Number(d.valid_days),
        note: d.note,
        available: flag(d.available),
        korea_delivery_or_pickup: flag(d.korea_delivery_or_pickup),
        included: !!d.included,
        confirmed: !!d.confirmed,
      },
    }),
  );
  bindTax();
}
function watchForm() {
  const b = bottle;
  form(
    "목표가 설정",
    label(b) + " · 유효한 총액이 목표가 이하가 되면 한 번 알려 드립니다. 해제는 0원을 입력하세요.",
    input("target", "목표가 (원)", b.target || data.budget, 'type="number" min="0" required'),
    (d) => ({ op: "watch", spec: b.spec, target: Number(d.target) }),
  );
}
function tasteForm(r = {}) {
  const spec = r.spec || bottle?.spec;
  form(
    (r.id ? "시음 정정 · " : "시음 기록 · ") + current.name,
    (spec ? label(JSON.parse(spec)) + " · " : "") +
      "실제로 마신 경우에만 저장하세요. 향미는 쉼표로 구분합니다. 예) 바닐라, 무화과",
    (spec ? "" : specFields()) +
      input("day", "마신 날", r.day || data.day, 'type="date" required') +
      input("liked", "좋았던 향미", r.liked) +
      input("disliked", "아쉬운 향미", r.disliked),
    (d) => ({
      op: "taste",
      spec: spec || JSON.stringify(specData(d)),
      id: r.id,
      day: d.day,
      liked: d.liked,
      disliked: d.disliked,
    }),
  );
}
