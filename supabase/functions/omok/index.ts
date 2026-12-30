// 숨은 오목(v1.49) — 일정관리기에 로그인한 사람끼리 두는 오목의 서버.
//
// Supabase 'jaeyoung2' 프로젝트의 Edge Function(omok). 배포: Supabase MCP deploy_edge_function(verify_jwt=false —
// 이 함수가 구글 토큰으로 스스로 사람을 확인한다). 이 파일이 원본이다(저장소의 supabase/functions/omok).
// 올릴 때는 옮겨 적지 않고(v1.84) 밀어 둔 커밋의 이 파일을 가리키는 한 줄만 올린다 — 올리는 순간 통째로 묶인다:
//   import "https://raw.githubusercontent.com/wodud1903-beep/planner/<커밋>/supabase/functions/omok/index.ts";
//
//   POST {action, ...}   머리: x-google-token: <일정관리기의 구글 접근 토큰>
//     hello                → {email, inbox, rooms}      inbox = 내 초대함 실시간 채널(이메일을 서버 열쇠로 잠근 이름)
//     list                 → {rooms}
//     create {invite:[…]}  → {room}                      방을 만들고 초대(초대받은 사람 초대함으로 바로 알림)
//     invite {room,email}  → {room}                      방장만 · 아직 상대가 없을 때
//     accept {room}        → {room}                      초대받은 사람 — 흑백은 무작위, 흑이 먼저
//     decline {room}       → {ok}
//     move {room,x,y}      → {room}                      차례 · 빈칸 · 15×15 를 서버가 확인하고 다섯(이상)이면 승
//     resign {room} · rematch {room} · leave {room} · state {room}
//     trophy               → {type, image(base64)}       승리 화면 사진(v1.53, 로그인한 사람만)
//     ping                 → {ok}                        (로그인 없이) 프로젝트가 잠들지 않게 — 하루 한 번
//   전적(v1.54): 판이 끝날 때마다 omok_results 에 한 줄(두 사람 · 이긴 사람/무승부). 방을 보낼 때
//     record = {wins: {이메일: 승 수, ...}, draws} 를 붙인다(두 사람 사이 · 같은 게임의 모든 판).
//   게임(v1.58): 방마다 game = 'omok' | 'alkkagi'. create {invite, game}.
//     오목 — 쌍삼(3·3) 금지(흑백 모두 · 다섯이 되는 수는 괜찮다) → error 'double_three'.
//     알까기 — alk_shot {room, stone, vx, vy} : 서버가 물리를 셈해 끝 자리를 정한다(v1.84 — 예전엔 쏜 사람 PC 가 셈한
//       result 를 믿었다. 옛 판이 보내는 result 는 보지 않는다). 저장 state = {stones, shot, seq}.
//       두 PC 는 shot(처음 자리 · 세기)으로 같은 움직임을 그리고 끝에 stones 로 맞춘다.
//     당구 4구(v1.61) — bil_shot {room, vx, vy, spin} : 같은 방식(v1.84 — result · hits 는 보지 않는다).
//       state = {balls, score:{b,w}, shot, seq, last:{by, kind, pts}}. 득점(빨강 둘)이면 차례 유지, 파울(상대 수구) −1,
//       BIL_TARGET 점 먼저 내면 승. spin:[sx, sy](v1.62 당점)을 shot 에 같이 둔다 — 상대 PC 가 같은 회전으로 다시 그린다.
//     판 놀이 넷(v1.85 — 리버시 reversi · 다트 darts · 윷놀이 yut · 같은 그림 찾기 pairs) — play {room, seq, …값} 하나로.
//       규칙 · 운은 games.ts 가 정한다. seq 는 이 PC 가 보고 있는 수 번호(다르면 'conflict' — 두 번 눌러도 한 번만).
//   닉네임(v1.63): nick_set {nick} → {nick}(빈 글이면 지움 · 다른 사람이 쓰면 'nick_taken' · 못 쓰는 글 'nick_bad')
//     · nicks {emails:[…]} → {nicks:{이메일: 닉네임}}(초대 고르기 — 이미 아는 이메일만 묻는다)
//     · hello 에 내 nick · 방마다 nicks(방장 · 상대 · 초대받은 사람). 바꾸면 내 방들에 다시 알린다.
//   채팅(v1.64): chat_send {room, text} → {message} · chat_list {room} → {room, chat:[…최근 100]}
//     message = {room, id, from, text, at} — 두 사람만(상대가 들어온 방). 방 채널 · 상대 초대함으로 'chat' 을 보낸다.
//   방 나가기(v1.64): leave 는 방을 지운다(채팅도 함께 — omok_chat 이 방에 딸려 지워진다). 전적(omok_results)은 남는다.
//     두는 중에 나가면 상대 승으로 적는다(v1.84 — rules.ts leaveLoses). 닫힘 알림의 winner 로 상대도 안다.
//   실시간: 판이 바뀌면 방 채널(omok-room-<방 id>)과 상대 초대함으로 'room' 을 보낸다(Realtime 브로드캐스트).
//   승리 사진: 비공개 저장소(Storage 'omok' 통 · win.jpg — 공개 저장소에는 넣지 않는다)를 이 함수만 읽어 준다.
//   방 id(무작위 uuid)와 초대함 이름은 이 함수가 확인한 사람에게만 알려 준다. 표는 RLS 로 막아 이 함수만 읽고 쓴다.
//   접속 표시(v1.68.0 — 회원 목록의 초록 O): 켜 있는 앱이 몇 분마다 알린다.
//     seen {app, ver, bye?} → {ok}     app = planner | kb. bye 면 나간 시각을 적는다(앱을 끌 때). 표 app_online(이메일 · 앱 하나에 한 줄).
//     online                → {online:[{email, app, seen_at}]}   지점장만 · ONLINE_MIN 분 안에 알린 것.
import { createClient } from "npm:@supabase/supabase-js@2";
import {
  alive, alkInit, alkShot, BIL_CUE, BIL_TARGET, bilInit, bilJudge, bilShot, bilSpin, cleanChat, cleanNick, doubleThree,
  five, leaveLoses, SIZE,
} from "./rules.ts";
import { hideState, PLAY, playGame, startGame } from "./games.ts";

const SB_URL = Deno.env.get("SUPABASE_URL")!;
const KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const db = createClient(SB_URL, KEY, { auth: { persistSession: false } });
const KEEP_DAYS = 7;
const OWNER = "wodud1903@gmail.com";               // 지점장 — api/_members.js OWNER 와 같다
const ONLINE_APPS = new Set(["planner", "kb"]);
const ONLINE_MIN = 10;                             // 앱은 4분마다 알린다 — 두 번 놓쳐도 '접속 중' 으로 남게
const TOKENINFO = "https://oauth2.googleapis.com/tokeninfo";
// 우리 앱(일정관리기 · 업무자료검색 PC · 웹)이 받은 토큰만 믿는다(v1.64.3) — 예전엔 '누구냐' 만 물어, 아무 구글
// 계정이나 다른 곳에서 받은 토큰으로 방을 만들고 직원들에게 초대(맨 위 창 + 소리)를 마구 보낼 수 있었다.
// ⚠️ api/_members.js CLIENT_IDS 와 같아야 한다(웹 검사가 대조).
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
const looksEmail = (e: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e) && e.length <= 200;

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

async function inbox(email: string): Promise<string> {
  const k = await crypto.subtle.importKey("raw", new TextEncoder().encode(KEY), { name: "HMAC", hash: "SHA-256" },
    false, ["sign"]);
  const sig = new Uint8Array(await crypto.subtle.sign("HMAC", k, new TextEncoder().encode("omok:" + email)));
  return "omok-inbox-" + [...sig].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 32);
}
const roomTopic = (id: string) => "omok-room-" + id;

async function broadcast(messages: { topic: string; event: string; payload: unknown }[]) {
  if (!messages.length) return;
  try {
    await fetch(`${SB_URL}/realtime/v1/api/broadcast`, {
      method: "POST",
      headers: { apikey: KEY, Authorization: "Bearer " + KEY, "Content-Type": "application/json" },
      body: JSON.stringify({ messages }),
    });
  } catch (_e) { /* 실시간을 못 보내도 판은 저장됐다 — 상대는 다시 불러오면 본다 */ }
}

// deno-lint-ignore no-explicit-any
type Row = Record<string, any>;

const GAMES = new Set(["omok", "alkkagi", "carom", ...PLAY]);       // 표 omok_rooms 의 game 제약(omok_games_four.sql)과 같다
const rnd = () => crypto.getRandomValues(new Uint32Array(1))[0] / 2 ** 32;
const fresh = (game: string) => PLAY.has(game) ? startGame(game, rnd) : game === "alkkagi" ? { stones: alkInit(), shot: null, seq: 0 }
  : game === "carom" ? { balls: bilInit(), score: { b: 0, w: 0 }, shot: null, seq: 0, last: null } : null;

function view(r: Row, nicks: Record<string, string> = {}) {
  const who = [r.host, r.guest, ...(r.invited || [])].filter(Boolean);
  const nk: Record<string, string> = {};
  for (const e of who) if (nicks[e]) nk[e] = nicks[e];
  return {
    id: r.id, host: r.host, guest: r.guest, invited: r.invited || [], status: r.status,
    black: r.black, white: r.white, moves: r.moves || [], turn: r.turn, winner: r.winner,
    round: r.round, updated_at: r.updated_at, created_at: r.created_at, topic: roomTopic(r.id),
    game: r.game || "omok", state: hideState(r.state), nicks: nk,
  };
}

/** 닉네임 — 묻는 이메일 것만(v1.63). */
async function nicksFor(emails: string[]): Promise<Record<string, string>> {
  const es = [...new Set(emails.filter((e) => typeof e === "string" && e))].slice(0, 300);
  const out: Record<string, string> = {};
  if (!es.length) return out;
  const { data } = await db.from("omok_nicks").select("email, nick").in("email", es);
  for (const x of data || []) out[x.email] = x.nick;
  return out;
}

// deno-lint-ignore no-explicit-any
const chatView = (x: any) => ({ id: x.id, from: x.sender, text: x.body, at: x.created_at });

const pairKey = (a: string, b: string) => [a, b].sort().join("|");
const recKey = (r: Row) => (r.game || "omok") + "#" + pairKey(r.host, r.guest);

/** 두 사람 사이 전적(게임마다 따로) — 여러 방이면 한 번에 묻는다. 'game#pair' → {wins, draws} */
async function records(rows: Row[]) {
  const out = new Map<string, { wins: Record<string, number>; draws: number }>();
  const keys = [...new Set(rows.map(recKey))];
  if (!keys.length) return out;
  const pairs = [...new Set(rows.map((r) => pairKey(r.host, r.guest)))];
  const { data } = await db.from("omok_results").select("pair, winner, game").in("pair", pairs);
  for (const k of keys) {
    const [a, b] = k.split("#")[1].split("|");
    out.set(k, { wins: { [a]: 0, [b]: 0 }, draws: 0 });
  }
  for (const x of data || []) {
    const rec = out.get((x.game || "omok") + "#" + x.pair);
    if (!rec) continue;
    if (x.winner === "draw") rec.draws++;
    else if (x.winner in rec.wins) rec.wins[x.winner]++;
  }
  return out;
}

async function viewAll(rows: Row[]) {
  const [recs, nicks] = await Promise.all([records(rows.filter((r) => r.guest)),
    nicksFor(rows.flatMap((r) => [r.host, r.guest, ...(r.invited || [])]))]);
  return rows.map((r) => ({ ...view(r, nicks), record: r.guest ? recs.get(recKey(r)) || null : null }));
}
const viewOne = async (r: Row) => (await viewAll([r]))[0];

/** 판이 끝났다 — 전적에 한 줄(같은 방 · 같은 판은 한 번만). */
async function finish(r: Row) {
  if (!r.guest || !r.winner) return;
  await db.from("omok_results").upsert(
    { pair: pairKey(r.host, r.guest), winner: r.winner, room: r.id, round: r.round || 1, game: r.game || "omok" },
    { onConflict: "room,round", ignoreDuplicates: true });
}

let _trophy: { type: string; image: string } | null = null;
/** 승리 화면 사진 — 비공개 통에서 한 번 읽어 base64 로 들고 있는다. */
async function trophy() {
  if (_trophy) return _trophy;
  const { data, error } = await db.storage.from("omok").download("win.jpg");
  if (error || !data) return null;
  const bytes = new Uint8Array(await data.arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  _trophy = { type: data.type || "image/jpeg", image: btoa(bin) };
  return _trophy;
}

async function getRoom(id: string): Promise<Row | null> {
  if (!/^[0-9a-f-]{36}$/.test(id || "")) return null;
  const { data } = await db.from("omok_rooms").select("*").eq("id", id).maybeSingle();
  return data;
}

async function myRooms(me: string) {
  const since = new Date(Date.now() - KEEP_DAYS * 86400e3).toISOString();
  const q = () => db.from("omok_rooms").select("*").neq("status", "closed").gte("updated_at", since)
    .order("updated_at", { ascending: false }).limit(30);
  const [a, b, c] = await Promise.all([q().eq("host", me), q().eq("guest", me), q().contains("invited", [me])]);
  const seen = new Map<string, Row>();
  for (const r of [...(a.data || []), ...(b.data || []), ...(c.data || [])]) seen.set(r.id, r);
  return await viewAll([...seen.values()].sort((x, y) => String(y.updated_at).localeCompare(String(x.updated_at))));
}

/** 판을 저장한다 — 그사이 다른 쪽이 먼저 바꿨으면(같은 updated_at 이 아니면) null. */
async function save(r: Row, patch: Row): Promise<Row | null> {
  const { data } = await db.from("omok_rooms").update({ ...patch, updated_at: new Date().toISOString() })
    .eq("id", r.id).eq("updated_at", r.updated_at).select("*");
  return data && data.length ? data[0] : null;
}

async function announce(r: Row, also: string[] = []) {
  const v = await viewOne(r);
  const people = [...new Set([r.host, r.guest, ...also].filter(Boolean))];
  const msgs = [{ topic: roomTopic(r.id), event: "room", payload: v }];
  for (const p of people) msgs.push({ topic: await inbox(p), event: "room", payload: v });
  await broadcast(msgs);
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return json({ error: "method" }, 405);
  // deno-lint-ignore no-explicit-any
  let b: any = {};
  try { b = await req.json(); } catch (_e) { b = {}; }
  const act = String(b.action || "");
  if (act === "ping") {
    await db.from("omok_rooms").select("id").limit(1);
    return json({ ok: true });
  }
  const me = await who(req.headers.get("x-google-token") || "");
  if (!me) return json({ error: "auth" }, 401);

  if (act === "hello") {
    const [ib, rooms, mine] = await Promise.all([inbox(me), myRooms(me), nicksFor([me])]);
    return json({ email: me, inbox: ib, rooms, nick: mine[me] || "" });
  }
  if (act === "nicks") {
    const es = (Array.isArray(b.emails) ? b.emails : []).map((e: unknown) => String(e || "").trim().toLowerCase())
      .filter(looksEmail);
    return json({ nicks: await nicksFor(es) });
  }
  if (act === "nick_set") {
    const nk = cleanNick(b.nick);
    if (nk === null) return json({ error: "nick_bad" }, 400);
    if (!nk) {
      await db.from("omok_nicks").delete().eq("email", me);
    } else {
      const { error } = await db.from("omok_nicks").upsert({ email: me, nick: nk, updated_at: new Date().toISOString() },
        { onConflict: "email" });
      if (error) return json({ error: (error as { code?: string }).code === "23505" ? "nick_taken" : "nick" }, 409);
    }
    // 내가 들어 있는 방들에 다시 알린다 — 상대 화면의 이름도 바로 바뀌게
    const since = new Date(Date.now() - KEEP_DAYS * 86400e3).toISOString();
    const q = () => db.from("omok_rooms").select("*").in("status", ["waiting", "playing", "done"])
      .gte("updated_at", since).limit(30);
    const [a, c] = await Promise.all([q().eq("host", me), q().eq("guest", me)]);
    const rows = [...new Map([...(a.data || []), ...(c.data || [])].map((r) => [r.id, r])).values()];
    const views = await viewAll(rows);
    const msgs: { topic: string; event: string; payload: unknown }[] = [];
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      msgs.push({ topic: roomTopic(r.id), event: "room", payload: views[i] });
      for (const pp of [...new Set([r.host, r.guest, ...(r.invited || [])].filter(Boolean))]) {
        msgs.push({ topic: await inbox(pp), event: "room", payload: views[i] });
      }
    }
    await broadcast(msgs);
    return json({ nick: nk });
  }
  if (act === "seen") {
    const app = String(b.app || "");
    if (!ONLINE_APPS.has(app)) return json({ error: "app" }, 400);
    if (b.bye) {
      const now = new Date().toISOString();                 // 줄은 남긴다 — 회원 목록의 '마지막 접속'(v1.84)
      await db.from("app_online").update({ seen_at: now, left_at: now }).eq("email", me).eq("app", app);
    } else {
      await db.from("app_online").upsert({ email: me, app, ver: String(b.ver || "").slice(0, 20),
        seen_at: new Date().toISOString(), left_at: null }, { onConflict: "email,app" });
    }
    return json({ ok: true });
  }
  if (act === "online") {
    if (me !== OWNER) return json({ error: "owner" }, 403);
    const now = Date.now(), since = now - ONLINE_MIN * 60e3;
    const { data } = await db.from("app_online").select("email,app,seen_at,left_at").order("seen_at", { ascending: false })
      .limit(1000);
    const all = data || [];
    // online = 지금 켜 있는 것(예전 판 PC 가 읽는 모양 그대로) · last = 모두의 마지막 접속(v1.84) · now = 서버 시각
    return json({ online: all.filter((r) => !r.left_at && new Date(r.seen_at).getTime() >= since)
      .map(({ email, app, seen_at }) => ({ email, app, seen_at })),
      last: all.map(({ email, app, seen_at }) => ({ email, app, seen_at })), now: new Date(now).toISOString() });
  }
  if (act === "list") return json({ rooms: await myRooms(me) });
  if (act === "trophy") {
    const t = await trophy();
    return t ? json(t) : json({ error: "trophy" }, 404);
  }

  if (act === "create") {
    const inv = [...new Set((Array.isArray(b.invite) ? b.invite : []).map((e: unknown) =>
      String(e || "").trim().toLowerCase()).filter((e: string) => looksEmail(e) && e !== me))].slice(0, 10);
    const game = String(b.game || "omok");
    if (!GAMES.has(game)) return json({ error: "game" }, 400);
    const { data, error } = await db.from("omok_rooms").insert({ host: me, invited: inv, status: "waiting", game })
      .select("*").single();
    if (error || !data) return json({ error: "create" }, 500);
    await announce(data, inv);
    return json({ room: await viewOne(data) });
  }

  const r = await getRoom(String(b.room || ""));
  if (!r) return json({ error: "no_room" }, 404);
  const isPlayer = me === r.host || me === r.guest;
  const isInvited = (r.invited || []).includes(me);
  if (!isPlayer && !isInvited) return json({ error: "not_yours" }, 403);

  if (act === "state") return json({ room: await viewOne(r) });

  if (act === "invite") {
    const e = String(b.email || "").trim().toLowerCase();
    if (me !== r.host) return json({ error: "host_only" }, 403);
    if (r.guest || r.status !== "waiting") return json({ error: "full" }, 409);
    if (!looksEmail(e) || e === me) return json({ error: "email" }, 400);
    const inv = [...new Set([...(r.invited || []), e])].slice(0, 10);
    const n = await save(r, { invited: inv });
    if (!n) return json({ error: "conflict" }, 409);
    await announce(n, inv);
    return json({ room: await viewOne(n) });
  }

  if (act === "accept") {
    if (r.guest && r.guest !== me) return json({ error: "taken" }, 409);
    if (r.status !== "waiting" || !isInvited) return json({ error: "not_invited" }, 409);
    const hostBlack = Math.random() < 0.5;
    const others = (r.invited || []).filter((e: string) => e !== me);
    const n = await save(r, {
      guest: me, invited: [], status: "playing", black: hostBlack ? r.host : me, white: hostBlack ? me : r.host,
      moves: [], turn: "b", winner: null, round: 1,
      state: fresh(r.game),
    });
    if (!n) return json({ error: "conflict" }, 409);
    await announce(n, others);                // 다른 초대받은 사람들 목록에서도 사라지게
    return json({ room: await viewOne(n) });
  }

  if (act === "decline") {
    if (!isInvited) return json({ ok: true });
    const n = await save(r, { invited: (r.invited || []).filter((e: string) => e !== me) });
    if (n) await announce(n, [me]);
    return json({ ok: true });
  }

  if (act === "leave") {
    // 방을 지운다(v1.64) — 채팅도 함께 지워진다. 두 사람 · 초대받은 사람에게 '닫힘' 을 알린다.
    if (!isPlayer) return json({ error: "not_yours" }, 403);
    const winner = leaveLoses(r, me, Date.now()) ? (me === r.host ? r.guest : r.host) : null;      // 지고 있을 때 나가 패배를 없애지 못하게
    if (winner) await finish({ ...r, winner });
    const { error } = await db.from("omok_rooms").delete().eq("id", r.id);
    if (error) return json({ error: "leave" }, 500);
    await announce({ ...r, status: "closed", invited: [], winner, updated_at: new Date().toISOString() }, r.invited || []);
    return json({ ok: true });
  }

  if (!isPlayer) return json({ error: "not_yours" }, 403);

  if (act === "chat_list") {
    const { data } = await db.from("omok_chat").select("id, sender, body, created_at").eq("room", r.id)
      .order("id", { ascending: false }).limit(100);
    return json({ room: r.id, chat: (data || []).reverse().map(chatView) });
  }

  if (act === "chat_send") {
    if (!r.guest) return json({ error: "chat_alone" }, 409);
    const t = cleanChat(b.text);
    if (!t) return json({ error: "chat_bad" }, 400);
    const { data, error } = await db.from("omok_chat").insert({ room: r.id, sender: me, body: t })
      .select("id, sender, body, created_at").single();
    if (error || !data) return json({ error: "chat" }, 500);
    const m = { room: r.id, ...chatView(data) };
    const opp = me === r.host ? r.guest : r.host;
    await broadcast([{ topic: roomTopic(r.id), event: "chat", payload: m },
      { topic: await inbox(opp), event: "chat", payload: m }]);
    return json({ message: m });
  }

  if (act === "move") {
    const x = Number(b.x), y = Number(b.y);
    if ((r.game || "omok") !== "omok") return json({ error: "action" }, 400);
    if (r.status !== "playing") return json({ error: "not_playing" }, 409);
    const c = me === r.black ? "b" : me === r.white ? "w" : "";
    if (c !== r.turn) return json({ error: "turn" }, 409);
    if (!Number.isInteger(x) || !Number.isInteger(y) || x < 0 || y < 0 || x >= SIZE || y >= SIZE) {
      return json({ error: "cell" }, 400);
    }
    const moves = [...(r.moves || [])];
    if (moves.some((m: Row) => m.x === x && m.y === y)) return json({ error: "taken_cell" }, 409);
    if (doubleThree(moves, x, y, c)) return json({ error: "double_three" }, 409);
    moves.push({ x, y, c });
    const win = five(moves, x, y, c);
    const full = moves.length >= SIZE * SIZE;
    const n = await save(r, {
      moves, turn: c === "b" ? "w" : "b",
      status: win || full ? "done" : "playing", winner: win ? me : full ? "draw" : null,
    });
    if (!n) return json({ error: "conflict" }, 409);
    if (n.status === "done") await finish(n);
    await announce(n);
    return json({ room: await viewOne(n) });
  }

  if (act === "alk_shot") {
    if (r.game !== "alkkagi") return json({ error: "action" }, 400);
    if (r.status !== "playing") return json({ error: "not_playing" }, 409);
    const c = me === r.black ? "b" : me === r.white ? "w" : "";
    if (c !== r.turn) return json({ error: "turn" }, 409);
    const st = (r.state && Array.isArray(r.state.stones)) ? r.state.stones : alkInit();
    const vx = Number(b.vx), vy = Number(b.vy), stone = Number(b.stone);
    const after = alkShot(st, c, stone, vx, vy);
    if (!after) return json({ error: "shot" }, 400);
    const o = c === "b" ? "w" : "b";
    const mineLeft = alive(after, c), oppLeft = alive(after, o);
    const done = mineLeft === 0 || oppLeft === 0;
    const winner = !done ? null : mineLeft === 0 && oppLeft === 0 ? "draw" : oppLeft === 0 ? me
      : (me === r.host ? r.guest : r.host);
    const n = await save(r, {
      state: { stones: after, shot: { id: stone, vx, vy, by: c, from: st }, seq: (r.state?.seq || 0) + 1 },
      turn: o, status: done ? "done" : "playing", winner,
    });
    if (!n) return json({ error: "conflict" }, 409);
    if (n.status === "done") await finish(n);
    await announce(n);
    return json({ room: await viewOne(n) });
  }

  if (act === "bil_shot") {
    if (r.game !== "carom") return json({ error: "action" }, 400);
    if (r.status !== "playing") return json({ error: "not_playing" }, 409);
    const c = me === r.black ? "b" : me === r.white ? "w" : "";
    if (c !== r.turn) return json({ error: "turn" }, 409);
    const st0 = r.state || fresh("carom");
    const balls = Array.isArray(st0.balls) && st0.balls.length === 4 ? st0.balls : bilInit();
    const vx = Number(b.vx), vy = Number(b.vy);
    const chk = bilShot(balls, c, vx, vy, b.spin);
    if (!chk) return json({ error: "shot" }, 400);
    const j = bilJudge(chk.hits, c);
    const score = { b: Number(st0.score?.b || 0), w: Number(st0.score?.w || 0) };
    score[c as "b" | "w"] = Math.max(0, score[c as "b" | "w"] + j.pts);
    const won = score[c as "b" | "w"] >= BIL_TARGET;
    const o = c === "b" ? "w" : "b";
    const n = await save(r, {
      state: { balls: chk.balls, score, seq: (st0.seq || 0) + 1, last: { by: c, kind: j.kind, pts: j.pts },
        shot: { id: BIL_CUE[c], vx, vy, by: c, from: balls, spin: bilSpin(b.spin) } },
      turn: j.kind === "score" && !won ? c : o, status: won ? "done" : "playing", winner: won ? me : null,
    });
    if (!n) return json({ error: "conflict" }, 409);
    if (n.status === "done") await finish(n);
    await announce(n);
    return json({ room: await viewOne(n) });
  }

  if (act === "play") {
    if (!PLAY.has(r.game)) return json({ error: "action" }, 400);
    if (r.status !== "playing") return json({ error: "not_playing" }, 409);
    const c = me === r.black ? "b" : me === r.white ? "w" : "";
    if (!c || c !== r.turn) return json({ error: "turn" }, 409);
    const st = r.state || fresh(r.game);
    if (b.seq !== undefined && Number(b.seq) !== st.seq) return json({ error: "conflict" }, 409);
    const out = playGame(r.game, st, c, b, rnd);
    if (typeof out === "string") return json({ error: out }, 409);
    const n = await save(r, {
      state: out.state, turn: out.turn, status: out.winner ? "done" : "playing",
      winner: !out.winner || out.winner === "draw" ? out.winner : out.winner === "b" ? r.black : r.white,
    });
    if (!n) return json({ error: "conflict" }, 409);
    if (n.status === "done") await finish(n);
    await announce(n);
    return json({ room: await viewOne(n) });
  }

  if (act === "resign") {
    if (r.status !== "playing") return json({ error: "not_playing" }, 409);
    const n = await save(r, { status: "done", winner: me === r.host ? r.guest : r.host });
    if (!n) return json({ error: "conflict" }, 409);
    await finish(n);
    await announce(n);
    return json({ room: await viewOne(n) });
  }

  if (act === "rematch") {
    if (r.status !== "done" || !r.guest) return json({ error: "not_done" }, 409);
    const n = await save(r, {
      status: "playing", black: r.white, white: r.black, moves: [], turn: "b", winner: null,
      round: (r.round || 1) + 1,
      state: fresh(r.game),
    });
    if (!n) return json({ error: "conflict" }, 409);
    await announce(n);
    return json({ room: await viewOne(n) });
  }

  return json({ error: "action" }, 400);
});
