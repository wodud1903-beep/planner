// 웹 서버 저장소(2026-12-15) — Supabase 함수 kv(supabase/functions/kv) 에 둔다. 밑줄(_)로 시작해 주소로 나가지 않는다.
//
// 예전엔 Vercel Blob 이었다. 무료 요금제 '단순 요청' 월 10,000회를 다 써서 저장소가 30일 멈췄고(2026-12-14),
// 회원 목록이 비고 폰 알림이 끊겼다. Supabase 표는 요청 횟수 한도가 없다.
//
// 지키는 것
//   · 값은 여기서 이미 잠근 글(_session.seal)만 보낸다 — Supabase 에는 열 수 없는 글만 남는다.
//   · kv 함수는 Vercel 이 서명한 이 프로젝트(production)의 OIDC 토큰만 받는다. 비밀 열쇠를 따로 두지 않는다.
//   · ⚠️ OIDC 토큰은 요청마다 붙어 온다 — 모듈 맨 위에서 받지 말고 부를 때마다 받는다(Vercel 안내).
const KV_URL = "https://tviswxsnhmsgwbujrlbk.supabase.co/functions/v1/kv";
const APIKEY = "sb_publishable_RYwAEsQlsiGhAgy_rAnOOA_4e6K24un";       // 공개용(두 PC 앱 config.OMOK_KEY 와 같다)

let _call = null;                                   // 검사가 바꿔 끼운다

class KvError extends Error {
  constructor(msg, status) { super(msg); this.statusCode = status; }
}

async function call(body) {
  if (_call) return _call(body);
  const { getVercelOidcToken } = require("@vercel/oidc");
  const tok = await getVercelOidcToken();
  let r;
  try {
    r = await fetch(KV_URL, {
      method: "POST",
      headers: { apikey: APIKEY, "x-vercel-oidc": tok, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (e) {
    throw new KvError("kv unreachable: " + (e && e.message), 503);
  }
  let j = {};
  try { j = await r.json(); } catch (e) { j = {}; }
  if (!r.ok) throw new KvError(`kv ${r.status} ${j.error || ""}`, r.status);
  return j;
}

/** 이름표(ns) 안의 한 칸 → {val, etag} (없으면 val=null). */
async function get(ns, id) {
  const j = await call({ op: "get", ns, id });
  return { val: typeof j.val === "string" ? j.val : null, etag: String(j.etag || "") };
}

/** 쓴다 → 새 etag. etag 를 주면 그 판일 때만(아니면 statusCode 412 오류). */
async function put(ns, id, val, etag) {
  const j = await call(etag ? { op: "put", ns, id, val, etag } : { op: "put", ns, id, val });
  return String(j.etag || "");
}

async function list(ns) {
  const j = await call({ op: "list", ns });
  return Array.isArray(j.ids) ? j.ids.map(String) : [];
}

async function del(ns, id) {
  await call({ op: "del", ns, id });
}

async function ping() {
  return !!(await call({ op: "ping" })).ok;
}

module.exports = { get, put, list, del, ping, KvError, KV_URL, _test: { setCall: (fn) => { _call = fn; } } };
