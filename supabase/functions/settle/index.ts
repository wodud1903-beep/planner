// 직원 정산(v1.69.0) — 일정관리기 · 업무자료검색의 구글 로그인으로 정산에 들어가게 하는 서버.
//
// Supabase 'jaeyoung2' 프로젝트의 Edge Function(settle). 배포: Supabase MCP deploy_edge_function(verify_jwt=false —
// 이 함수가 구글 토큰으로 스스로 사람을 확인한다). 이 파일이 원본이다(저장소의 supabase/functions/settle).
//
//   POST {action: "st_login"}   머리: x-google-token: <앱의 구글 접근 토큰>
//     → {token, employee}       지점장이 이 구글 계정을 이어 둔(사용 중) 정산 직원이면 정산 세션(12시간)
//     → 403 {error:"no_access"}  권한 없음(앱은 [직원 정산] 을 숨긴다) · 401 {error:"auth"} 구글 확인 실패
//   그 뒤 정산 자료는 앱이 홈페이지와 같은 st_* 함수(Supabase rpc)를 그 세션으로 부른다(규칙은 그 함수들이 지킨다).
//   이메일은 앱이 보낸 것을 믿지 않는다 — 구글(tokeninfo)에 직접 묻고, 우리 앱이 받은 토큰만 믿는다(CLIENT_IDS).
import { createClient } from "npm:@supabase/supabase-js@2";

const SB_URL = Deno.env.get("SUPABASE_URL")!;
const KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const db = createClient(SB_URL, KEY, { auth: { persistSession: false } });
const TOKENINFO = "https://oauth2.googleapis.com/tokeninfo";
// ⚠️ api/_members.js · supabase/functions/omok 의 CLIENT_IDS 와 같아야 한다(검사가 대조).
const CLIENT_IDS = new Set([
  "593737105209-fs5uf4btuvckv697uhnol9j6f36rj1ae.apps.googleusercontent.com",
  "593737105209-o24o5moa3k2lo3hqivkgl6stpogpqgnf.apps.googleusercontent.com",
]);

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-google-token",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { ...CORS, "Content-Type": "application/json" } });

async function who(token: string): Promise<string> {
  if (!token) return "";
  try {
    const r = await fetch(`${TOKENINFO}?access_token=${encodeURIComponent(token)}`);
    if (!r.ok) return "";
    const j = await r.json();
    if (!CLIENT_IDS.has(String(j.azp || j.aud || ""))) return "";     // 남의 앱에서 받은 토큰
    if (String(j.email_verified) === "false") return "";
    return String(j.email || "").trim().toLowerCase();
  } catch (_e) {
    return "";
  }
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return json({ error: "method" }, 405);
  let b: Record<string, unknown> = {};
  try {
    b = await req.json();
  } catch (_e) {
    b = {};
  }
  const me = await who(req.headers.get("x-google-token") || "");
  if (!me) return json({ error: "auth" }, 401);
  if (b.action === "st_login") {
    const { data, error } = await db.rpc("st_login_email", { p_email: me });
    if (error) {
      const no = /no_access/.test(String(error.message || ""));
      return json({ error: no ? "no_access" : "st" }, no ? 403 : 500);
    }
    return json(data);
  }
  return json({ error: "action" }, 400);
});
