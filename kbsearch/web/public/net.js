// 인터넷이 끊겼을 때의 말 — 브라우저는 "Failed to fetch"(크롬) · "Load failed"(사파리) 처럼 영어로만 알려 준다(v1.84).
// 앱의 모든 fetch 가 여기를 거치게 해, 어느 화면에서 나든 한글로 보이게 한다. 화면이 켜질 때 맨 먼저 불러온다.
// (업무자료검색 웹 kbsearch/web/public/net.js 는 이 파일의 그대로 사본)
export const offlineText = () => (typeof navigator !== "undefined" && navigator.onLine === false
  ? "인터넷에 연결되지 않았습니다."
  : "인터넷 연결이 끊기거나 불안정합니다 — 잠시 뒤 다시 해 주세요.");

/** fetch 가 던진 것 → 보여 줄 오류. 연결이 안 된 것(TypeError)만 한글로 바꾸고 나머지(중단 등)는 그대로. */
export function readable(e) {
  if (!e || e.name !== "TypeError") return e;
  const x = new TypeError(offlineText());
  x.offline = true;
  return x;
}

if (typeof window !== "undefined" && typeof window.fetch === "function" && !window.fetch.readable) {
  const go = window.fetch.bind(window);
  const wrapped = (...a) => go(...a).catch((e) => { throw readable(e); });
  wrapped.readable = true;
  window.fetch = wrapped;
}
