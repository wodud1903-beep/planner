// 내 폰으로 바로 알림(v1.41 K5) — 카톡 매크로가 끝나거나 저절로 멈추면 PC 앱(일정관리기 · 업무자료검색)이 부른다.
//
//   POST /api/push/notify  {title, body}   Authorization: Bearer <PC 앱의 구글 접근 토큰>
//   → 200 {ok, sent: 보낸 폰 수} · 401 토큰 · 403 사용 제한 · 503 저장소 준비 전
//
// 이메일은 서버가 그 토큰으로 구글에 물어 정한다(_members.who) — 그 계정이 폰 웹에서 [알림 켜기] 한 폰에만 간다.
// 남의 폰으로는 보낼 수 없다. 글은 보내고 버린다(저장하지 않는다).
// 밑줄(_)로 시작해 함수가 아니다 — /api/push/notify 는 vercel.json 이 update 함수로 넘긴다(무료 요금제 함수 12개 한도).
const p = require("./_push.js");
const members = require("./_members.js");

function send(res, status, body) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
}

const cut = (x, n) => {
  const t = String(x || "").replace(/\s+/g, " ").trim();
  return t.length > n ? t.slice(0, n - 1) + "…" : t;
};

module.exports = async (req, res) => {
  if (req.method !== "POST") { send(res, 405, { error: "method" }); return; }
  const m = /^Bearer\s+(\S+)$/i.exec(String((req.headers || {}).authorization || ""));
  const email = m ? await members.who(m[1]) : "";
  if (!email) { send(res, 401, { error: "token" }); return; }
  if ((await members.check(email)).blocked) { send(res, 403, { error: "blocked" }); return; }
  if (!p.storeReady()) { send(res, 503, { error: "no_store" }); return; }
  const b = (await p.readBody(req)) || {};
  const title = cut(b.title, 60) || "카톡 매크로";
  const body = cut(b.body, 200);
  let ids = [];
  try { ids = await p.store().list(); } catch (e) { send(res, 502, { error: "store" }); return; }
  let sent = 0;
  for (const id of ids) {
    const cur = await p.store().get(id).catch(() => null);
    if (!cur || !cur.rec || String(cur.rec.email || "").trim().toLowerCase() !== email) continue;
    try {
      await p.send(cur.rec.sub, { title, body, tag: "macro", url: "#/agenda" });
      sent++;
    } catch (e) {
      if (e.statusCode === 404 || e.statusCode === 410) await p.store().del(id).catch(() => {});   // 폰이 알림 주소를 버렸다
    }
  }
  send(res, 200, { ok: true, sent });
};
