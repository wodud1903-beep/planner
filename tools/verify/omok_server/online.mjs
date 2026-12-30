// v1.84 — 접속 표시: 끄면 '접속 중' 에서 바로 빠지고 마지막 접속 시각은 남는다.
import { call, done, ok, tables } from "./harness.mjs";
const OWNER = process.env.OWNER;
console.log("[서버] 접속 표시 · 마지막 접속");
await call("a@example.com", "seen", { app: "planner", ver: "1.84.0" });
await call("b@example.com", "seen", { app: "kb", ver: "1.35.0" });
await call("b@example.com", "seen", { app: "kb", ver: "", bye: true });
await call("c@example.com", "seen", { app: "planner", ver: "1.84.0" });
tables.get("app_online").find((r) => r.email === "c@example.com").seen_at = new Date(Date.now() - 3 * 3600e3).toISOString();
let r = await call(OWNER, "online");
ok("켜 있는 사람만 online(끈 사람 · 3시간째 소식 없는 사람은 빠진다)", r.online.map((x) => x.email).join() === "a@example.com", r);
ok("마지막 접속은 모두 · 서버 시각도", r.last.length === 3 && r.last.every((x) => x.seen_at) && !!r.now, r);
await call("b@example.com", "seen", { app: "kb", ver: "1.35.0" });
r = await call(OWNER, "online");
ok("다시 켜면 다시 접속 중", r.online.some((x) => x.email === "b@example.com"));
ok("지점장만 본다", (await call("a@example.com", "online")).error === "owner");
done();
