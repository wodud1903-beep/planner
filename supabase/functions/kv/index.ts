// jyplanner 웹 서버(Vercel)의 저장소 — 회원 기록 · 권한 · 폰 알림 구독(2026-12-15).
//
// 예전엔 Vercel Blob 에 두었는데, 무료 요금제의 '단순 요청' 월 10,000회를 다 써서 저장소가 30일 멈췄다
// (회원 목록이 비고 · 폰 알림이 끊겼다). 이제 Supabase 표(server_kv) 하나에 둔다 — 요청 횟수 한도가 없다.
//
//   POST {op, ns, id?, val?, etag?}   머리: x-vercel-oidc: <Vercel 함수가 받은 OIDC 토큰>
//     ping                        → {ok}
//     get   {ns, id}              → {val|null, etag}
//     put   {ns, id, val, etag?}  → {etag}        etag 를 주면 그 판일 때만 바꾼다(아니면 412)
//     list  {ns}                  → {ids}
//     del   {ns, id}              → {ok}
//   ns = members | push. 값(val)은 Vercel 쪽에서 이미 잠근 글(_session.seal) — 여기서는 열 수 없다.
//
// 누가 부를 수 있나: **Vercel 이 서명한 OIDC 토큰**을 가진 jyplanner 프로젝트(production) 함수만.
//   비밀 열쇠를 따로 만들어 두 곳에 나눠 두지 않는다 — Vercel 의 공개 열쇠(JWKS)로 서명을 확인한다.
//   배포: Supabase MCP deploy_edge_function(verify_jwt=false — 이 함수가 스스로 확인한다).
import { createClient } from "npm:@supabase/supabase-js@2";
import * as jose from "npm:jose@5.9.6";

const SB_URL = Deno.env.get("SUPABASE_URL")!;
const KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const db = createClient(SB_URL, KEY, { auth: { persistSession: false } });

const TEAM = "wodud1903-4051s-projects";
const PROJECT = "jyplanner";
const AUD = `https://vercel.com/${TEAM}`;
const SUB = `owner:${TEAM}:project:${PROJECT}:environment:production`;
// 팀 발급자 · 전체 발급자(Vercel 설정의 'issuer mode') 둘 다 받는다
const ISSUERS = [`https://oidc.vercel.com/${TEAM}`, "https://oidc.vercel.com"];
const JWKS = new Map(ISSUERS.map((i) => [i, jose.createRemoteJWKSet(new URL(`${i}/.well-known/jwks`))]));
const NS = new Set(["members", "push"]);

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

async function trusted(token: string): Promise<boolean> {
  if (!token) return false;
  let iss = "";
  try { iss = String(jose.decodeJwt(token).iss || ""); } catch (_e) { return false; }
  const jwks = JWKS.get(iss);
  if (!jwks) return false;
  try {
    await jose.jwtVerify(token, jwks, { issuer: iss, audience: AUD, subject: SUB });
    return true;
  } catch (_e) {
    return false;
  }
}

const okId = (id: unknown) => typeof id === "string" && id.length >= 1 && id.length <= 200;

Deno.serve(async (req) => {
  if (req.method !== "POST") return json({ error: "method" }, 405);
  if (!(await trusted(req.headers.get("x-vercel-oidc") || ""))) return json({ error: "auth" }, 401);
  // deno-lint-ignore no-explicit-any
  let b: any = {};
  try { b = await req.json(); } catch (_e) { b = {}; }
  const op = String(b.op || "");
  if (op === "ping") {
    const { error } = await db.from("server_kv").select("id").limit(1);
    return error ? json({ error: "db" }, 500) : json({ ok: true });
  }
  const ns = String(b.ns || "");
  if (!NS.has(ns)) return json({ error: "ns" }, 400);

  if (op === "list") {
    const ids: string[] = [];
    for (let from = 0; from < 20000; from += 1000) {
      const { data, error } = await db.from("server_kv").select("id").eq("ns", ns).order("id").range(from, from + 999);
      if (error) return json({ error: "db" }, 500);
      for (const r of data || []) ids.push(r.id);
      if (!data || data.length < 1000) break;
    }
    return json({ ids });
  }
  if (!okId(b.id)) return json({ error: "id" }, 400);
  const id = String(b.id);

  if (op === "get") {
    const { data, error } = await db.from("server_kv").select("val, etag").eq("ns", ns).eq("id", id).maybeSingle();
    if (error) return json({ error: "db" }, 500);
    return json(data ? { val: data.val, etag: data.etag } : { val: null, etag: "" });
  }
  if (op === "del") {
    const { error } = await db.from("server_kv").delete().eq("ns", ns).eq("id", id);
    return error ? json({ error: "db" }, 500) : json({ ok: true });
  }
  if (op === "put") {
    if (typeof b.val !== "string" || b.val.length > 200000) return json({ error: "val" }, 400);
    const etag = crypto.randomUUID();
    const row = { ns, id, val: b.val, etag, updated_at: new Date().toISOString() };
    if (b.etag) {
      // 그 판일 때만(두 예약 작업이 같은 알림을 두 번 보내지 않게 — push/cron)
      const { data, error } = await db.from("server_kv").update(row).eq("ns", ns).eq("id", id).eq("etag", String(b.etag))
        .select("etag");
      if (error) return json({ error: "db" }, 500);
      if (!data || !data.length) return json({ error: "etag" }, 412);
      return json({ etag });
    }
    const { error } = await db.from("server_kv").upsert(row, { onConflict: "ns,id" });
    return error ? json({ error: "db" }, 500) : json({ etag });
  }
  return json({ error: "op" }, 400);
});
