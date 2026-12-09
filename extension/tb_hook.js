(() => {
  if (window.__UGC_TB_HOOK__) return;
  let currentItem, buffer;
  function current() {
    const item = new URL(location.href).searchParams.get("id");
    if (!buffer || item !== currentItem) {
      currentItem = item;
      buffer = { pages: [], networkGate: "" };
    }
    return buffer;
  }
  window.__UGC_TB_HOOK__ = { current };

  const rateUrl = /mtop\.taobao\.rate\.|rate\.tmall\.com\/list_detail_rate|feedRateList/i;
  function capture(target, value) {
    const text = typeof value === "string" ? value : JSON.stringify(value);
    if (/RGV587|FAIL_SYS_USER_VALIDATE|SESSION_EXPIRED|请先登录|滑块|验证码|访问受限/i.test(text)) {
      target.networkGate = text;
      return;
    }
    if (typeof value === "string") {
      try { value = JSON.parse(value); } catch { return; }
    }
    if (value) target.pages.push(value);
  }

  const fetch = window.fetch;
  window.fetch = function (input) {
    const response = fetch.apply(this, arguments);
    if (rateUrl.test(input?.url || input)) {
      const target = current();
      response.then(res => res.clone().text()).then(text => capture(target, text)).catch(() => {});
    }
    return response;
  };

  const open = XMLHttpRequest.prototype.open;
  const send = XMLHttpRequest.prototype.send;
  const requests = new WeakMap();
  XMLHttpRequest.prototype.open = function (method, url) {
    requests.set(this, rateUrl.test(url));
    return open.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function () {
    if (requests.get(this)) {
      const target = current();
      this.addEventListener("loadend", () => {
        if (this.responseType === "json") capture(target, this.response);
        else if (!this.responseType || this.responseType === "text") capture(target, this.responseText);
      }, { once: true });
    }
    return send.apply(this, arguments);
  };

  const wrapped = new WeakSet();
  function observeScript(script) {
    if (!rateUrl.test(script.src)) return;
    const name = new URL(script.src).searchParams.get("callback");
    if (!name || !/^\w+$/.test(name)) return;
    const original = window[name];
    if (typeof original !== "function" || wrapped.has(original)) return;
    const target = current();
    window[name] = function (data) {
      capture(target, data);
      return original.apply(this, arguments);
    };
    wrapped.add(window[name]);
  }
  new MutationObserver(records => {
    for (const record of records) {
      if (record.type === "attributes" && record.target.tagName === "SCRIPT") observeScript(record.target);
      for (const node of record.addedNodes) {
        if (node.tagName === "SCRIPT") observeScript(node);
        else node.querySelectorAll?.("script[src]").forEach(observeScript);
      }
    }
  }).observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ["src"] });
})();
