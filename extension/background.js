const BRIDGE_URL = "http://127.0.0.1:47851";
const H5_APP_KEY = "12574478";

// 轻量 MD5（用于 MTOP H5 签名）
function md5(str) {
  const bytes = new TextEncoder().encode(str);
  const words = [];
  for (let i = 0; i < bytes.length; i++) {
    words[i >> 2] |= bytes[i] << ((i % 4) * 8);
  }
  const bitLen = bytes.length * 8;
  words[bitLen >> 5] |= 0x80 << (bitLen % 32);
  words[(((bitLen + 64) >>> 9) << 4) + 14] = bitLen;

  const K = new Uint32Array(64);
  for (let i = 0; i < 64; i++) K[i] = Math.floor(Math.abs(Math.sin(i + 1)) * 0x100000000);
  const S = [
    7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
    5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
    4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
    6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
  ];
  let a0 = 0x67452301, b0 = 0xefcdab89, c0 = 0x98badcfe, d0 = 0x10325476;
  const add = (x, y) => (x + y) >>> 0;
  const rotl = (x, n) => ((x << n) | (x >>> (32 - n))) >>> 0;

  for (let i = 0; i < words.length; i += 16) {
    let A = a0, B = b0, C = c0, D = d0;
    for (let j = 0; j < 64; j++) {
      let f, g;
      if (j < 16) { f = (B & C) | (~B & D); g = j; }
      else if (j < 32) { f = (D & B) | (~D & C); g = (5 * j + 1) % 16; }
      else if (j < 48) { f = B ^ C ^ D; g = (3 * j + 5) % 16; }
      else { f = C ^ (B | ~D); g = (7 * j) % 16; }
      const temp = D;
      D = C;
      C = B;
      B = add(B, rotl(add(add(A, f), add(K[j], words[i + g] | 0)), S[j]));
      A = temp;
    }
    a0 = add(a0, A); b0 = add(b0, B); c0 = add(c0, C); d0 = add(d0, D);
  }
  return [a0, b0, c0, d0].map((v) => {
    let hex = "";
    for (let i = 0; i < 4; i++) hex += ((v >>> (i * 8)) & 0xff).toString(16).padStart(2, "0");
    return hex;
  }).join("");
}

async function getTaobaoCookieMap() {
  const list = await chrome.cookies.getAll({ domain: "taobao.com" });
  const map = {};
  for (const c of list) map[c.name] = c.value;
  return map;
}

async function getTaobaoTabId() {
  const tabs = await chrome.tabs.query({ url: ["https://*.taobao.com/*", "https://*.tmall.com/*"] });
  if (!tabs.length) {
    throw new Error("未找到已打开的淘宝/天猫网页标签页，请先在 Chrome 打开 https://www.taobao.com 并登录。");
  }
  const searchTab = tabs.find((t) => t.url && t.url.includes("s.taobao.com/search"));
  const active = tabs.find((t) => t.active);
  return (searchTab || active || tabs[0]).id;
}

async function handleTaobaoSearch(params) {
  const { keyword, sort = "default" } = params;
  const tabId = await getTaobaoTabId();
  const qs = new URLSearchParams({ q: String(keyword || "") });
  if (sort && sort !== "default") {
    qs.set("sort", String(sort));
  }
  const targetUrl = `https://s.taobao.com/search?${qs.toString()}`;

  const tab = await chrome.tabs.get(tabId);
  const currentUrl = tab && tab.url ? tab.url : "";
  const encodedKw = encodeURIComponent(String(keyword || ""));
  const sameSort = !sort || sort === "default" ? !currentUrl.includes("sort=") : currentUrl.includes(`sort=${encodeURIComponent(sort)}`);
  const alreadyOnSearch = currentUrl.includes("s.taobao.com/search") && currentUrl.includes(encodedKw) && sameSort;
  if (!alreadyOnSearch) {
    await chrome.tabs.update(tabId, { url: targetUrl });
    await new Promise((r) => setTimeout(r, 2500));
  }

  const deadline = Date.now() + 12000;
  while (Date.now() < deadline) {
    try {
      const res = await chrome.scripting.executeScript({
        target: { tabId },
        world: "MAIN",
        func: () => {
          const href = location.href || "";
          const bodyText = (document.body?.innerText || "").slice(0, 1200);
          if (
            href.includes("login.taobao.com") ||
            href.includes("login.tmall.com") ||
            href.includes("punish") ||
            Boolean(document.querySelector("#baxia-dialog-content, .baxia-dialog, #nc_1_n1z, .nc-container")) ||
            /滑块|验证码|亲，请先登录|访问受限/.test(bodyText)
          ) {
            return { risk: true, page_url: href };
          }

          const items = [];
          const seen = new Set();
          for (const a of document.querySelectorAll('a[href*="item.taobao.com/item.htm"], a[href*="detail.tmall.com/item.htm"]')) {
            const rawHref = a.getAttribute("href") || "";
            let parsedUrl;
            try {
              parsedUrl = new URL(rawHref, location.origin);
            } catch {
              continue;
            }
            const itemId = parsedUrl.searchParams.get("id") || "";
            if (!/^\d+$/.test(itemId) || seen.has(itemId)) continue;
            seen.add(itemId);

            const card = a.closest('[class*="Card--"], [class*="doubleCard"], [data-index], .item, .ctx-box') || a.parentElement;
            const titleEl = card?.querySelector('[class*="title"], [class*="Title"], .title');
            const imgEl = card?.querySelector("img[alt]");
            const title = (titleEl?.textContent || imgEl?.getAttribute("alt") || a.textContent || "").trim().replace(/\s+/g, " ");
            const priceInt = card?.querySelector('[class*="priceInt"]')?.textContent?.trim() || "";
            const priceFloat = card?.querySelector('[class*="priceFloat"]')?.textContent?.trim() || "";
            const priceFallback = card?.querySelector('[class*="price"], .price')?.textContent?.trim() || "";
            const price = priceInt ? `${priceInt}${priceFloat}` : priceFallback.replace(/\s+/g, "");
            const shopName = (card?.querySelector('[class*="shopName"], [class*="shop"] a, [class*="nick"], .shop')?.textContent || "").trim().replace(/\s+/g, " ");
            const sales = (card?.querySelector('[class*="realSales"], [class*="deal"], .deal-cnt')?.textContent || "").trim().replace(/\s+/g, " ");

            items.push({
              item_id: itemId,
              title: title.slice(0, 120),
              shop_name: shopName.slice(0, 60),
              price: price.slice(0, 30),
              sales: sales.slice(0, 30),
              item_url: parsedUrl.href,
            });
          }

          if (!items.length && window.g_page_config?.mods?.itemlist?.data?.auctions) {
            for (const auc of window.g_page_config.mods.itemlist.data.auctions) {
              const itemId = String(auc.nid || "").trim();
              if (!/^\d+$/.test(itemId) || seen.has(itemId)) continue;
              seen.add(itemId);
              items.push({
                item_id: itemId,
                title: String(auc.raw_title || auc.title || "").replace(/<[^>]+>/g, "").trim(),
                shop_name: String(auc.nick || "").trim(),
                price: String(auc.view_price || "").trim(),
                sales: String(auc.view_sales || "").trim(),
                item_url: `https://item.taobao.com/item.htm?id=${itemId}`,
              });
            }
          }
          return { risk: false, items, page_url: href };
        },
      });
      const out = res && res[0] ? res[0].result : null;
      if (out && out.risk) {
        return {
          ok: false,
          error: `淘宝搜索触发登录或滑块验证，请在 Chrome 手动完成验证后重试（验证页面地址：${out.page_url}）。`,
          page_url: out.page_url,
        };
      }
      if (out && Array.isArray(out.items) && out.items.length > 0) {
        return { ok: true, status: 200, text: "", json: { data: { items: out.items } }, page_url: out.page_url || targetUrl };
      }
    } catch {}
    await new Promise((r) => setTimeout(r, 600));
  }

  return { ok: false, error: `淘宝搜索页未渲染出关键词 "${keyword}" 的商品列表，请确认已登录且无验证码（页面地址：${targetUrl}）。` };
}

async function handleTaobaoDoctor() {
  const cookies = await getTaobaoCookieMap();
  const hasTk = Boolean(cookies._m_h5_tk && cookies._m_h5_tk.includes("_"));
  const hasLogin = ["_tb_token_", "cookie2", "unb", "lgc"].some((k) => Boolean(cookies[k]));
  return {
    ok: true,
    doctor: {
      chrome_cookies_count: Object.keys(cookies).length,
      has_h5_tk: hasTk,
      has_login_cookie: hasLogin,
      ready: hasTk && hasLogin,
    },
  };
}

async function handleTaobaoRate(params) {
  const { item_id, page_no = 1, page_size = 20 } = params;
  const payload = JSON.stringify({
    auctionNumId: String(item_id),
    pageNo: page_no,
    pageSize: page_size,
    rateType: "",
    orderType: "sort_weight",
  });

  for (let attempt = 0; attempt < 2; attempt++) {
    const cookies = await getTaobaoCookieMap();
    const h5Tk = cookies._m_h5_tk || "";
    const token = h5Tk.includes("_") ? h5Tk.split("_", 1)[0] : "";
    const ts = String(Date.now());
    const sign = md5(`${token}&${ts}&${H5_APP_KEY}&${payload}`);
    const qs = new URLSearchParams({
      jsv: "2.6.1",
      appKey: H5_APP_KEY,
      t: ts,
      sign,
      api: "mtop.taobao.rate.detaillist.get",
      v: "6.0",
      type: "originaljson",
      dataType: "json",
      data: payload,
    });
    const url = `https://h5api.m.taobao.com/h5/mtop.taobao.rate.detaillist.get/6.0/?${qs.toString()}`;
    const resp = await fetch(url, { credentials: "include" });
    const text = await resp.text();
    let json = null;
    try { json = JSON.parse(text); } catch {}
    const retStr = json && Array.isArray(json.ret) ? json.ret.join(",") : "";
    if (attempt === 0 && /FAIL_SYS.*TOKEN|ILLEGAL_ACCESS|ILEGAL_ACCESS/i.test(retStr)) {
      continue;
    }
    return { ok: true, status: resp.status, text, json, page_url: `https://detail.tmall.com/item.htm?id=${item_id}` };
  }
  return { ok: false, error: "MTOP token refresh failed" };
}

async function taobaoReviewPage(item_id, max_pages, delay_ms, inspectOnly) {
  let networkGate = "";
  const checkPage = () => {
    const text = document.body?.innerText || "";
    let error = networkGate;
    if (/^login\.(taobao|tmall)\.com$/.test(location.hostname) || text.includes("请先登录")) {
      error = "SESSION_EXPIRED 请先登录";
    } else if (/punish|RGV587/i.test(location.href) ||
        document.querySelector("#baxia-dialog-content, .baxia-dialog, #nc_1_n1z, .nc-container") ||
        /滑块|验证码|访问受限|RGV587/.test(text)) {
      error = "RGV587 页面触发风控验证";
    }
    return error ? { ok: false, error, page_url: location.href } : null;
  };
  const gate = checkPage();
  if (gate) return gate;
  const sameItem = location.pathname === "/item.htm" && new URL(location.href).searchParams.get("id") === item_id;
  if (inspectOnly) return { sameItem, ready: sameItem && document.readyState !== "loading" };
  if (!sameItem) return { ok: false, error: "商品页面已切换", page_url: location.href };

  const raw_pages = [], dom = new Map(), reviewKeys = new Set();
  const rateUrl = /mtop\.taobao\.rate\.|rate\.tmall\.com\/list_detail_rate|\/feedRateList/i;
  const capture = (value, url) => {
    let data = value;
    if (typeof value === "string") {
      try { data = JSON.parse(value); } catch { data = null; }
    }
    if (rateUrl.test(url) || data?.ret) {
      const text = typeof value === "string" ? value : JSON.stringify(value);
      if (/RGV587|FAIL_SYS_USER_VALIDATE|SESSION_EXPIRED|请先登录|滑块|验证码|访问受限/i.test(text)) networkGate = text;
    }
    for (const obj of [data?.data, data?.data?.rateDetail, data?.rateDetail, data]) {
      const rows = obj?.rateList || obj?.comments || obj?.feedRateList;
      if (!Array.isArray(rows)) continue;
      raw_pages.push(data);
      for (const r of rows) {
        const key = r?.id || r?.rateId || r?.feedback || r?.rateContent || r?.content;
        if (key) reviewKeys.add(String(key));
      }
      break;
    }
  };
  const originalFetch = window.fetch;
  const proto = XMLHttpRequest.prototype;
  const originalOpen = proto.open, originalSend = proto.send;
  const urls = new WeakMap();
  window.fetch = async function (...args) {
    const res = await originalFetch.apply(this, args);
    if (rateUrl.test(res.url) || /json/i.test(res.headers.get("content-type") || "")) {
      res.clone().text().then(text => capture(text, res.url)).catch(() => {});
    }
    return res;
  };
  proto.open = function (method, url, ...rest) {
    urls.set(this, String(url));
    return originalOpen.call(this, method, url, ...rest);
  };
  proto.send = function (...args) {
    this.addEventListener("load", function () {
      const url = urls.get(this) || "";
      if (this.responseType === "json") capture(this.response, url);
      else if ((!this.responseType || this.responseType === "text") &&
          (rateUrl.test(url) || /json/i.test(this.getResponseHeader("Content-Type") || ""))) capture(this.responseText, url);
    }, { once: true });
    return originalSend.apply(this, args);
  };

  // Dynamic JSONP scripts invoke a named page callback after the insertion microtask.
  const callbacks = new Map();
  const observer = new MutationObserver(records => {
    for (const record of records) for (const script of record.addedNodes) {
      if (script.tagName !== "SCRIPT" || !script.src) continue;
      const name = new URL(script.src).searchParams.get("callback");
      if (!name || !/^\w+$/.test(name) || typeof window[name] !== "function") continue;
      const original = window[name];
      if (original === callbacks.get(name)?.wrapped) continue;
      const wrapped = function (data, ...args) {
        capture(data, script.src);
        return original.call(this, data, ...args);
      };
      callbacks.set(name, { wrapped, original });
      window[name] = wrapped;
    }
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });

  const visible = el => el.getClientRects().length && getComputedStyle(el).visibility !== "hidden";
  const control = (root, pattern) => {
    const matches = el => visible(el) && pattern.test((el.innerText || "").trim());
    return [...root.querySelectorAll('button,a,[role="tab"],[role="button"]')].find(matches) ||
      [...root.querySelectorAll("span,div")].find(el => !el.childElementCount && matches(el));
  };
  const cards = '[data-rate-id],[data-review-id],[class*="CommentItem" i],[class*="reviewItem" i],[class*="rateItem" i],[class*="review-item" i],[class*="rate-item" i]';
  const scrape = () => {
    for (const card of document.querySelectorAll(cards)) {
      if (!visible(card)) continue;
      const field = selector => card.querySelector(selector)?.innerText?.trim() || "";
      const content = field('[class*="commentContent" i],[class*="rate-content" i],[class*="review-content" i],[class*="content" i]');
      if (!content || /^(回复|点赞|查看全部评价|展开|收起)$/.test(content)) continue;
      const images = [...card.querySelectorAll('[class*="pic" i] img,[class*="photo" i] img,[class*="media" i] img')];
      const review = { review_id: card.dataset.rateId || card.dataset.reviewId || "", content,
        author: field('[class*="nick" i],[class*="userName" i],[class*="author" i]'),
        sku: field('[class*="sku" i]'), date: field('time,[class*="date" i],[class*="time" i]'),
        append_content: field('[class*="append" i]'), images_count: images.length,
        image_urls: images.map(img => img.currentSrc || img.src).filter(Boolean) };
      dom.set(review.review_id || content, review);
    }
  };
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const reviewTab = /^(宝贝评价|用户评价|累计评价|商品评价|评价)(?:\s*[（(]?[\d万.+]+[）)]?)?$/;
  const allReviews = /^(查看全部评价|查看全部评论|全部评价)(?:\s*[（(]?[\d万.+]+[）)]?)?$/;
  let pages_fetched = 0;
  try {
    let tabClicked = false, drawerClicked = false;
    const openDeadline = Date.now() + 4500;
    while (max_pages > 0 && Date.now() < openDeadline) {
      const blocked = checkPage();
      if (blocked) return blocked;
      const all = control(document, allReviews);
      const tab = !tabClicked && control(document, reviewTab);
      if (all || tab) {
        const el = all || tab;
        el.scrollIntoView({ block: "center" });
        el.click();
        if (all) { drawerClicked = true; break; }
        tabClicked = true;
      } else if (!tabClicked) {
        window.scrollBy(0, innerHeight);
      }
      await sleep(300);
    }
    let before = 0;
    for (let page = 0; page < max_pages; page++) {
      const deadline = Date.now() + 4500;
      let lastChange = Date.now(), count = before;
      while (Date.now() < deadline) {
        const blocked = checkPage();
        if (blocked) return blocked;
        if (!page && !drawerClicked) {
          const all = control(document, allReviews);
          if (all) { all.click(); drawerClicked = true; }
        }
        scrape();
        const size = reviewKeys.size + dom.size;
        if (size !== count) { count = size; lastChange = Date.now(); }
        if (count && (!page || count > before) && Date.now() - lastChange >= 500) break;
        await sleep(200);
      }
      if (page && reviewKeys.size + dom.size <= before) break;
      if (!reviewKeys.size && !dom.size && !raw_pages.length) break;
      pages_fetched++;
      if (page + 1 >= max_pages) break;
      await sleep(delay_ms * (0.8 + Math.random() * 0.4));
      const blocked = checkPage();
      if (blocked) return blocked;
      before = reviewKeys.size + dom.size;
      const card = [...document.querySelectorAll(cards)].find(visible);
      const root = card?.closest('[role="dialog"],[class*="drawer" i],[class*="rate-list" i],[class*="reviewList" i]') ||
        document.querySelector('[role="dialog"],[class*="CommentList" i],[class*="reviewList" i],[class*="rate-list" i]') || card?.parentElement?.parentElement || document;
      const next = control(root, /^下一页$/) || root.querySelector('[aria-label="下一页"],[title="下一页"],.next-next');
      if (next) {
        if (next.closest(':disabled,[aria-disabled="true"],[class*="disabled" i]')) break;
        next.click();
      } else {
        let scroller = card?.parentElement || (root === document ? document.scrollingElement : root);
        while (scroller && !(scroller.scrollHeight > scroller.clientHeight && /auto|scroll/.test(getComputedStyle(scroller).overflowY))) {
          scroller = scroller.parentElement;
        }
        (scroller || document.scrollingElement).scrollBy(0, (scroller || document.documentElement).clientHeight);
      }
    }
    return checkPage() || { ok: true, item_id, page_url: location.href, title: document.title,
      method: raw_pages.length ? (dom.size ? "hook+dom" : "hook") : "dom",
      pages_fetched, raw_pages, dom_reviews: [...dom.values()] };
  } finally {
    observer.disconnect();
    for (const [name, { original, wrapped }] of callbacks) if (window[name] === wrapped) window[name] = original;
    window.fetch = originalFetch;
    proto.open = originalOpen;
    proto.send = originalSend;
  }
}

async function handleTaobaoPageReviews({ item_id, max_pages = 5, delay_ms = 2000 }) {
  const tabId = await getTaobaoTabId();
  const run = async inspectOnly => {
    const [out] = await chrome.scripting.executeScript({ target: { tabId }, world: "MAIN",
      func: taobaoReviewPage, args: [String(item_id), max_pages, delay_ms, inspectOnly] });
    return out?.result;
  };
  let state = await run(true);
  if (state?.error) return state;
  if (!state?.sameItem) await chrome.tabs.update(tabId, { url: 'https://detail.tmall.com/item.htm?id=' + encodeURIComponent(item_id) });
  const deadline = Date.now() + 12000;
  while (!state?.ready && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 250));
    state = await run(true);
    if (state?.error) return state;
  }
  if (state?.ready) {
    // A login redirect can destroy the injected document while its promise is pending.
    try {
      const result = await run(false);
      if (result) return result;
    } catch (err) {
      const current = await run(true);
      if (current?.error) return current;
      return { ok: false, error: String(err), page_url: (await chrome.tabs.get(tabId)).url };
    }
    state = await run(true);
    if (state?.error) return state;
  }
  return { ok: false, error: "商品详情页未就绪", page_url: (await chrome.tabs.get(tabId)).url };
}

async function getXhsTabId() {
  const tabs = await chrome.tabs.query({ url: "https://*.xiaohongshu.com/*" });
  if (!tabs.length) {
    throw new Error("未找到已打开的小红书网页标签页，请先在 Chrome 打开 https://www.xiaohongshu.com 并登录。");
  }
  const searchTab = tabs.find((t) => t.url && t.url.includes("/search_result"));
  const active = tabs.find((t) => t.active);
  return (searchTab || active || tabs[0]).id;
}

async function runInXhsMain(func, args = []) {
  const tabId = await getXhsTabId();
  const results = await chrome.scripting.executeScript({
    target: { tabId },
    world: "MAIN",
    func,
    args,
  });
  return results && results[0] ? results[0].result : { ok: false, error: "executeScript returned empty" };
}

async function handleXhsDoctor() {
  return runInXhsMain(async () => {
    const hasSigner = typeof window._webmsxyw === "function";
    const cookies = document.cookie || "";
    const hasSession = cookies.includes("web_session=");
    let selfInfo = null;
    let sigKeys = [];
    try {
      const url = "https://edith.xiaohongshu.com/api/sns/web/v2/user/me";
      const headers = { "Content-Type": "application/json;charset=UTF-8" };
      if (hasSigner) {
        const sig = window._webmsxyw("/api/sns/web/v2/user/me", undefined);
        sigKeys = sig ? Object.keys(sig) : [];
        if (sig && sig["X-s"]) headers["X-s"] = sig["X-s"];
        if (sig && sig["X-t"]) headers["X-t"] = String(sig["X-t"]);
        if (sig && sig["X-s-common"]) headers["X-s-common"] = sig["X-s-common"];
      }
      const r = await fetch(url, { credentials: "include", headers });
      selfInfo = await r.json().catch(() => ({ status: r.status }));
    } catch (e) {
      selfInfo = { error: String(e) };
    }
    const isGuest = Boolean(selfInfo && selfInfo.data && selfInfo.data.guest);
    return {
      ok: true,
      doctor: {
        has_signer: hasSigner,
        sig_keys: sigKeys,
        has_web_session: hasSession,
        is_guest: isGuest,
        self_info_success: Boolean(selfInfo && selfInfo.success),
        self_info_msg: selfInfo && selfInfo.msg ? selfInfo.msg : "",
        ready: hasSigner && !isGuest,
      },
    };
  });
}

async function handleXhsSearch(params) {
  const { keyword } = params;
  const tabId = await getXhsTabId();
  const targetUrl = `https://www.xiaohongshu.com/search_result?keyword=${encodeURIComponent(keyword)}&source=web_search_result_notes`;

  // 如果当前标签页不在该关键词的搜索结果页，自动导航过去让小红书网页自己完成搜索
  const tab = await chrome.tabs.get(tabId);
  const currentUrl = tab && tab.url ? tab.url : "";
  const alreadyOnSearch = currentUrl.includes("/search_result") && currentUrl.includes(encodeURIComponent(keyword));
  if (!alreadyOnSearch) {
    await chrome.tabs.update(tabId, { url: targetUrl });
    await new Promise((r) => setTimeout(r, 2500));
  }

  const deadline = Date.now() + 10000;
  while (Date.now() < deadline) {
    try {
      const res = await chrome.scripting.executeScript({
        target: { tabId },
        world: "MAIN",
        func: () => {
          const items = [];
          for (const sec of document.querySelectorAll("section.note-item")) {
            // 优先取可见的封面链接 a.cover（带 xsec_token），避开隐藏的 SEO /explore/ 链接
            const cover = sec.querySelector("a.cover[href]") || sec.querySelector('a[href*="xsec_token"]') || sec.querySelector('a[href*="/search_result/"], a[href*="/explore/"]');
            const href = cover ? cover.getAttribute("href") || "" : "";
            const m = href.match(/\/(?:explore|search_result)\/([a-zA-Z0-9]+)/);
            if (!m) continue;
            const linkUrl = new URL(href, location.origin);
            const title = (sec.querySelector(".title span, .title")?.textContent || "").trim();
            const author = (sec.querySelector(".author .name, .name")?.textContent || "").trim();
            const liked = (sec.querySelector(".like-wrapper .count, .count")?.textContent || "0").trim();
            items.push({
              id: m[1],
              xsec_token: linkUrl.searchParams.get("xsec_token") || "",
              note_card: {
                display_title: title,
                type: "normal",
                user: { nickname: author },
                interact_info: { liked_count: liked },
              },
            });
          }
          return items;
        },
      });
      const items = res && res[0] ? res[0].result : [];
      if (Array.isArray(items) && items.length > 0) {
        return { ok: true, status: 200, text: "", json: { success: true, data: { items } }, page_url: targetUrl };
      }
    } catch {}
    await new Promise((r) => setTimeout(r, 500));
  }

  return { ok: false, error: `搜索页未渲染出关键词 "${keyword}" 的笔记列表，请确认小红书已正常登录且无验证码（页面地址：${targetUrl}）。` };
}

async function handleXhsComments(params) {
  const { note_id } = params;
  const tabId = await getXhsTabId();
  const beforeTabs = await chrome.tabs.query({ url: "https://*.xiaohongshu.com/*" });
  const beforeTabIds = new Set(beforeTabs.map((t) => t.id));
  let clicked = false;
  let activeTabId = tabId;

  try {
    // 若卡片尚未渲染在当前视口，最多向下滚动 3 次触发懒加载
    let clickRes = null;
    for (let attempt = 0; attempt < 4; attempt++) {
      try {
        const res = await chrome.scripting.executeScript({
          target: { tabId },
          world: "MAIN",
          func: (nid, shouldScroll) => {
            window.__ugcXhsComments = window.__ugcXhsComments || {};
            delete window.__ugcXhsComments[nid];
            let secFound = null;
            for (const sec of document.querySelectorAll("section.note-item")) {
              if (sec.querySelector(`a[href*="${nid}"]`)) {
                secFound = sec;
                break;
              }
            }
            if (!secFound) {
              if (shouldScroll) window.scrollBy(0, Math.round(window.innerHeight * 0.8));
              return { ok: false, error: `当前页面未找到笔记 ${nid} 的可见封面卡片` };
            }
            const target = secFound.querySelector("a.cover[href]") || secFound.querySelector(`a[href*="${nid}"][href*="xsec_token"]`) || secFound.querySelector("a.cover");
            if (!target) return { ok: false, error: `当前页面未找到笔记 ${nid} 的可见封面卡片` };
            for (const a of secFound.querySelectorAll("a[target]")) a.removeAttribute("target");
            const origOpen = window.open;
            window.open = (url) => {
              if (url) location.assign(url);
              return window;
            };
            try {
              target.click();
            } finally {
              window.open = origOpen;
            }
            return { ok: true, href: target.getAttribute("href") || "" };
          },
          args: [note_id, attempt < 3],
        });
        clickRes = res && res[0] ? res[0].result : null;
        if (clickRes && clickRes.ok) {
          clicked = true;
          break;
        }
      } catch (e) {
        // 如果点击触发了整页跳转，等待新页面加载后继续读取 xhs_hook.js 捕获的数据
        clicked = true;
        break;
      }
      await new Promise((r) => setTimeout(r, 700));
    }
    if (!clicked && clickRes && !clickRes.ok) return clickRes;

    const deadline = Date.now() + 6000;
    let captured = null;
    while (clicked && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 500));
      const nowTabs = await chrome.tabs.query({ url: "https://*.xiaohongshu.com/*" });
      const spawned = nowTabs.find((t) => !beforeTabIds.has(t.id));
      if (spawned) activeTabId = spawned.id;
      try {
        const res = await chrome.scripting.executeScript({
          target: { tabId: activeTabId },
          world: "MAIN",
          func: (nid) => {
            const data = window.__ugcXhsComments ? window.__ugcXhsComments[nid] : null;
            if (data) return { source: "hook", data };

            // 兜底：直接从已打开的笔记详情弹窗 DOM 读取评论
            const container = document.querySelector("#noteContainer, .note-container, .note-detail-mask");
            if (!container) return null;
            const items = container.querySelectorAll(".comment-item, [class*='comment-item']");
            const noComment = container.querySelector(".no-comments, [class*='no-comments']");
            if (!items.length && !noComment) return null;

            const comments = [];
            let idx = 0;
            for (const el of items) {
              idx += 1;
              const content = (el.querySelector(".content, .note-text, [class*='comment-content']")?.textContent || "").trim();
              if (!content) continue;
              const nick = (el.querySelector(".author-wrapper .name, .name, [class*='author'] a")?.textContent || "").trim();
              const date = (el.querySelector(".date, .info .time, [class*='date']")?.textContent || "").trim();
              const like = (el.querySelector(".like .count, .count")?.textContent || "0").trim();
              const cid = el.getAttribute("id") || `${nid}_${idx}`;
              comments.push({
                id: cid,
                content,
                create_time: date,
                like_count: like,
                user_info: { nickname: nick },
                ip_location: "",
                pictures: [],
              });
            }
            return { source: "dom", data: { success: true, data: { comments, cursor: "", has_more: false } } };
          },
          args: [note_id],
        });
        if (res && res[0] && res[0].result) {
          captured = res[0].result.data;
          break;
        }
      } catch {}
    }

    // 关闭详情弹窗（回到搜索列表以便下一篇）
    if (activeTabId === tabId) {
      try {
        await chrome.scripting.executeScript({
          target: { tabId },
          world: "MAIN",
          func: (nid) => {
            const closeBtn = document.querySelector(".close-circle, .close-box, [class*='close-icon']");
            if (closeBtn) closeBtn.click();
            else if (location.pathname.includes(`/explore/${nid}`) || location.pathname.includes(`/search_result/${nid}`)) history.back();
          },
          args: [note_id],
        });
      } catch {}
    }

    if (!captured) {
      let diag = {};
      try {
        const dRes = await chrome.scripting.executeScript({
          target: { tabId: activeTabId },
          world: "MAIN",
          func: () => ({
            url: location.href,
            hasNoteContainer: Boolean(document.querySelector("#noteContainer, .note-container, .note-detail-mask")),
            commentEls: document.querySelectorAll("[class*='comment']").length,
            hookKeys: Object.keys(window.__ugcXhsComments || {}),
          }),
        });
        diag = dRes && dRes[0] ? dRes[0].result : {};
      } catch {}
      return { ok: false, error: `打开笔记 ${note_id} 后未捕获到评论接口响应 (${JSON.stringify(diag)})` };
    }
    let activePageUrl = "";
    try { activePageUrl = (await chrome.tabs.get(activeTabId))?.url || ""; } catch {}
    return { ok: true, status: 200, text: JSON.stringify(captured), json: captured, page_url: activePageUrl };
  } finally {
    // 清理本次点击意外弹出的新标签页，确保浏览器只保留原有标签
    await new Promise((r) => setTimeout(r, 300));
    try {
      const afterTabs = await chrome.tabs.query({ url: "https://*.xiaohongshu.com/*" });
      const extraIds = afterTabs.filter((t) => !beforeTabIds.has(t.id)).map((t) => t.id);
      if (extraIds.length) await chrome.tabs.remove(extraIds);
    } catch {}
  }
}

async function getDyTabId() {
  const tabs = await chrome.tabs.query({ url: "https://*.douyin.com/*" });
  if (!tabs.length) {
    throw new Error("未找到已打开的抖音网页标签页，请先在 Chrome 打开 https://www.douyin.com 并登录。");
  }
  const searchTab = tabs.find((t) => t.url && t.url.includes("/search/"));
  const active = tabs.find((t) => t.active);
  return (searchTab || active || tabs[0]).id;
}

async function handleDyDoctor() {
  const tabId = await getDyTabId();
  const res = await chrome.scripting.executeScript({
    target: { tabId },
    world: "MAIN",
    func: () => ({
      url: location.href,
      hooked: Boolean(window.__ugcDyHooked),
      has_login_btn: Boolean(document.querySelector('[data-e2e="login-button"], button[class*="login"]')),
    }),
  });
  const info = res && res[0] ? res[0].result : {};
  return { ok: true, doctor: { ...info, ready: Boolean(info.hooked) } };
}

async function handleDySearch(params) {
  const { keyword } = params;
  const tabId = await getDyTabId();
  const targetUrl = `https://www.douyin.com/search/${encodeURIComponent(keyword)}?type=video`;
  const tab = await chrome.tabs.get(tabId);
  const curUrl = tab && tab.url ? tab.url : "";
  if (!curUrl.includes(`/search/${encodeURIComponent(keyword)}`)) {
    await chrome.tabs.update(tabId, { url: targetUrl });
    await new Promise((r) => setTimeout(r, 3000));
  }

  const deadline = Date.now() + 12000;
  while (Date.now() < deadline) {
    try {
      const res = await chrome.scripting.executeScript({
        target: { tabId },
        world: "MAIN",
        func: () => {
          if (Array.isArray(window.__ugcDySearch) && window.__ugcDySearch.length > 0) {
            return { source: "hook", items: window.__ugcDySearch };
          }
          const items = [];
          const seen = new Set();
          for (const a of document.querySelectorAll('a[href*="/video/"]')) {
            const m = (a.getAttribute("href") || "").match(/\/video\/(\d+)/);
            if (!m || seen.has(m[1])) continue;
            seen.add(m[1]);
            const card = a.closest("li, div[data-e2e]") || a.parentElement;
            const desc = (card?.textContent || "").trim().slice(0, 120);
            items.push({ aweme_info: { aweme_id: m[1], desc, author: { nickname: "" }, statistics: { digg_count: 0, comment_count: 0 } } });
          }
          return items.length > 0 ? { source: "dom", items } : null;
        },
      });
      if (res && res[0] && res[0].result && res[0].result.items.length > 0) {
        return { ok: true, status: 200, text: "", json: { data: res[0].result.items, source: res[0].result.source }, page_url: targetUrl };
      }
    } catch {}
    await new Promise((r) => setTimeout(r, 600));
  }
  return { ok: false, error: `抖音搜索页未捕获到关键词 "${keyword}" 的视频列表，请确认已登录且页面无验证码弹窗（页面地址：${targetUrl}）。` };
}

async function handleDyComments(params) {
  const { aweme_id } = params;
  const tabId = await getDyTabId();
  await chrome.tabs.update(tabId, { url: `https://www.douyin.com/video/${aweme_id}` });
  await new Promise((r) => setTimeout(r, 2500));

  const deadline = Date.now() + 10000;
  let captured = null;
  while (Date.now() < deadline) {
    try {
      const res = await chrome.scripting.executeScript({
        target: { tabId },
        world: "MAIN",
        func: (aid) => {
          if (window.__ugcDyComments && window.__ugcDyComments[aid]) {
            return { source: "hook", data: window.__ugcDyComments[aid] };
          }
          // 兜底：从视频页 DOM 评论列表读取
          const nodes = document.querySelectorAll('[data-e2e="comment-item"]');
          if (nodes.length > 0) {
            const comments = [];
            let idx = 0;
            for (const el of nodes) {
              idx += 1;
              const text = (el.innerText || "").trim();
              if (!text) continue;
              const lines = text.split("\n").map((s) => s.trim()).filter(Boolean);
              comments.push({
                cid: `${aid}_${idx}`,
                text: lines.slice(1, 3).join(" ") || lines[0],
                user: { nickname: lines[0] || "" },
                create_time: "",
                digg_count: 0,
                ip_label: "",
              });
            }
            if (comments.length > 0) {
              return { source: "dom", data: { status_code: 0, comments, cursor: 0, has_more: 0 } };
            }
          }
          return null;
        },
        args: [aweme_id],
      });
      if (res && res[0] && res[0].result) {
        captured = res[0].result.data;
        break;
      }
    } catch {}
    await new Promise((r) => setTimeout(r, 600));
  }

  if (!captured) {
    return { ok: false, error: `打开抖音视频 ${aweme_id} 后未捕获到评论响应，请确认页面无验证码且视频有评论（页面地址：https://www.douyin.com/video/${aweme_id}）。` };
  }
  return { ok: true, status: 200, text: JSON.stringify(captured), json: captured, page_url: `https://www.douyin.com/video/${aweme_id}` };
}

const platformPolling = { taobao: false, xhs: false, douyin: false };
const PLATFORM_URL_PATTERNS = {
  taobao: ["https://*.taobao.com/*", "https://*.tmall.com/*"],
  xhs: ["https://*.xiaohongshu.com/*"],
  douyin: ["https://*.douyin.com/*"],
};
const sessionBaselineTabs = { taobao: null, xhs: null, douyin: null };

function platformOfKind(kind) {
  if (kind.startsWith("taobao_")) return "taobao";
  if (kind.startsWith("xhs_")) return "xhs";
  if (kind.startsWith("dy_")) return "douyin";
  return "";
}

async function ensureBaselineTabs(platform) {
  if (!platform || sessionBaselineTabs[platform] !== null) return;
  const patterns = PLATFORM_URL_PATTERNS[platform];
  if (!patterns) return;
  try {
    const tabs = await chrome.tabs.query({ url: patterns });
    sessionBaselineTabs[platform] = new Set(tabs.map((t) => t.id));
  } catch {}
}

async function handleCleanupTabs(params) {
  const platform = params.platform || "";
  const baseline = sessionBaselineTabs[platform];
  sessionBaselineTabs[platform] = null;
  if (!baseline) return { ok: true, closed: 0 };
  const patterns = PLATFORM_URL_PATTERNS[platform];
  if (!patterns) return { ok: true, closed: 0 };
  let closed = 0;
  try {
    const tabs = await chrome.tabs.query({ url: patterns });
    const extraIds = tabs.filter((t) => !baseline.has(t.id)).map((t) => t.id);
    if (extraIds.length) {
      await chrome.tabs.remove(extraIds);
      closed = extraIds.length;
    }
  } catch {}
  return { ok: true, closed };
}

async function runTask(task) {
  let result;
  try {
    if (task.kind === "cleanup_tabs") {
      result = await handleCleanupTabs(task.params || {});
    } else {
      await ensureBaselineTabs(platformOfKind(task.kind));
      if (task.kind === "taobao_doctor") result = await handleTaobaoDoctor();
      else if (task.kind === "taobao_search") result = await handleTaobaoSearch(task.params || {});
      else if (task.kind === "taobao_page_reviews") result = await handleTaobaoPageReviews(task.params || {});
      else if (task.kind === "taobao_rate") result = await handleTaobaoRate(task.params || {});
      else if (task.kind === "xhs_doctor") result = await handleXhsDoctor();
      else if (task.kind === "xhs_search") result = await handleXhsSearch(task.params || {});
      else if (task.kind === "xhs_comments") result = await handleXhsComments(task.params || {});
      else if (task.kind === "dy_doctor") result = await handleDyDoctor();
      else if (task.kind === "dy_search") result = await handleDySearch(task.params || {});
      else if (task.kind === "dy_comments") result = await handleDyComments(task.params || {});
      else result = { ok: false, error: `Unknown task kind: ${task.kind}` };
    }
  } catch (err) {
    result = { ok: false, error: String(err) };
  }
  await fetch(`${BRIDGE_URL}/result`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id: task.id, ...result }),
  }).catch(() => {});
}

async function pollPlatform(platform) {
  if (platformPolling[platform]) return;
  platformPolling[platform] = true;
  try {
    for (let i = 0; i < 10; i++) {
      const res = await fetch(`${BRIDGE_URL}/next?platform=${platform}`).catch(() => null);
      if (!res || res.status === 204 || !res.ok) break;
      const task = await res.json();
      await runTask(task);
    }
  } finally {
    platformPolling[platform] = false;
  }
}

async function pollOnce() {
  await Promise.all([
    pollPlatform("taobao"),
    pollPlatform("xhs"),
    pollPlatform("douyin"),
  ]);
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg && msg.type === "wake") pollOnce();
});
chrome.alarms.create("ugc_bridge_keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(() => { pollOnce(); });
setInterval(pollOnce, 1500);
pollOnce();
