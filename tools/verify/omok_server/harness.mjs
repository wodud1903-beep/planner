// 게임 서버를 가짜 DB 위에서 부르는 틀 — 검사가 부른다: call(이메일, 할 일, 값들) → {status, ...답}
import { tables } from "./fake_supabase.mjs";
export { tables };
export const sent = [];                       // 실시간으로 보낸 것 [{topic, event, payload}]
let handler = null;
globalThis.Deno = { env: { get: (k) => k === "SUPABASE_URL" ? "https://fake.local" : "k".repeat(40) },
  serve: (h) => { handler = h; } };
const CLIENT = "593737105209-fs5uf4btuvckv697uhnol9j6f36rj1ae.apps.googleusercontent.com";
globalThis.fetch = async (url, opt = {}) => {
  const u = String(url);
  if (u.includes("tokeninfo")) {
    const who = decodeURIComponent(u.split("access_token=")[1] || "");
    return new Response(JSON.stringify({ email: who, azp: CLIENT, email_verified: "true" }), { status: 200 });
  }
  if (u.includes("/broadcast")) {
    sent.push(...JSON.parse(opt.body).messages);
    return new Response("{}", { status: 202 });
  }
  throw new Error("모르는 주소: " + u);
};
await import("./index.js");
export async function call(email, action, kw = {}) {
  const r = await handler(new Request("https://fake.local/f", { method: "POST",
    headers: { "x-google-token": email, "content-type": "application/json" }, body: JSON.stringify({ action, ...kw }) }));
  return { http: r.status, ...(await r.json()) };
}
let bad = 0;
export function ok(name, cond, info) {
  if (!cond) bad++;
  console.log((cond ? "  OK  " : "  FAIL ") + name + (cond || info === undefined ? "" : "  → " + JSON.stringify(info)));
}
export const done = () => { console.log(bad ? `서버 실패 ${bad}건` : "서버 모두 통과"); process.exit(bad ? 1 : 0); };
/** 두 사람이 들어간 새 방 → {room, black, white} */
export async function newRoom(game, a = "a@example.com", b = "b@example.com") {
  const c = await call(a, "create", { invite: [b], game });
  const r = await call(b, "accept", { room: c.room.id });
  return { id: c.room.id, room: r.room, black: r.room.black, white: r.room.white };
}
/** 저장된 방 줄(그대로) */
export const row = (id) => (tables.get("omok_rooms") || []).find((r) => r.id === id);
