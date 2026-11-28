chrome.runtime.sendMessage({ type: "wake" }).catch(() => {});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") {
    chrome.runtime.sendMessage({ type: "wake" }).catch(() => {});
  }
});
