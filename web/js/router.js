// 아주 단순한 해시 라우터. #/kb #/kb/3 #/about 처럼 쓴다.
const routes = [];
let _cur = null;

export function on(pattern, fn) { routes.push([pattern, fn]); }
export function current() { return _cur; }
export function go(path) {
  if (location.hash.slice(1) === path) { handle(); return; }
  location.hash = path;
}

/** 화면을 다시 그리지 않고 주소만 바꾼다 — 목록이 바뀌어 같은 자료의 번호가 달라졌을 때(v1.83). */
export function replace(path) {
  history.replaceState(null, "", "#" + path);
  for (const [pat] of routes) {
    const m = path.match(pat);
    if (m) { _cur = { path, m }; return; }
  }
}

export function handle() {
  const path = location.hash.slice(1) || "/agenda";   // 주소만 치면 일정
  for (const [pat, fn] of routes) {
    const m = path.match(pat);
    if (m) { _cur = { path, m }; fn(m, path); return; }
  }
  go("/agenda");
}

export function start() {
  addEventListener("hashchange", handle);
  handle();
}
