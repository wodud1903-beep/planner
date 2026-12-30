// [알림 켜기] — 이 폰의 알림 주소를 로그인(쿠키의 갱신 토큰)과 묶어 둔다.
// 켜 둔 폰은 앱을 열 때마다 다시 불러, 로그인을 새로 했으면 그 토큰으로 바꿔 둔다.
//
//   POST /api/push/subscribe {subscription}  →  200 {ok, id, email}   (email = 이 폰의 알림을 받는 계정)
//                                                403 blocked — 지점장이 사용을 제한한 계정(남은 기록도 지운다)
//                                                401 로그인 전 · 400 이상한 주소
const s = require("../_session.js");
const p = require("../_push.js");
const members = require("../_members.js");

module.exports = async (req, res) => {
  if (!s.guard(req, res)) return;
  if (!p.storeReady()) { s.send(res, 503, { error: "no_store" }); return; }
  const sess = s.unseal(s.cookie(req, s.SESSION));
  if (!sess || !sess.rt) { s.send(res, 401, { error: "signin" }); return; }
  const body = await p.readBody(req);
  const sub = body.subscription;
  if (!p.validSub(sub)) { s.send(res, 400, { error: "subscription" }); return; }
  const id = p.subId(sub.endpoint);
  if ((await members.check(sess.email)).blocked) {
    await p.store().del(id).catch(() => {});
    s.send(res, 403, { error: "blocked" });
    return;
  }
  // '보냄' 기록(last · lastWeekly)은 남긴다 — 예전엔 lastWeekly 를 지워 같은 주에 주간 보고가 두 번 갔다(v1.83).
  // 폰의 계정이 바뀌었으면 새 계정 것은 아직 안 보낸 것이다.
  let old = {};
  try { const cur = await p.store().get(id); old = (cur && cur.rec) || {}; } catch (e) { /* 처음 */ }
  const email = sess.email || "";
  const same = String(old.email || "").toLowerCase() === email.toLowerCase();
  await p.store().put(id, {
    sub: { endpoint: sub.endpoint, keys: { p256dh: sub.keys.p256dh, auth: sub.keys.auth } },
    rt: sess.rt, email, at: Date.now(),
    last: (same && old.last) || "", lastWeekly: (same && old.lastWeekly) || "",
  });
  s.send(res, 200, { ok: true, id, email });
};
