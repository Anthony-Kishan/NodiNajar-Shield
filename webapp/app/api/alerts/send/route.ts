/**
 * Live alert sending for demos: the fixed Bangla/English template for one stretch,
 * to an opt-in Telegram channel and (optionally) by SMS to an allowlist of team phones.
 *
 * Environment (Vercel → Settings → Environment Variables; never in the repo):
 *   ALERTS_ADMIN_TOKEN   secret; required to send (falls back to DOCS_ADMIN_TOKEN)
 *   TELEGRAM_BOT_TOKEN   from @BotFather
 *   TELEGRAM_CHAT_ID     channel, e.g. @nodinajar_alerts (the bot must be an admin of it)
 *   TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM   optional SMS
 *   ALERT_SMS_TO         optional, comma-separated +880… numbers that agreed to receive tests
 *
 * Safety: fixed templates only (no free text), admin token checked on the server,
 * every message marked TEST, red/amber stretches only, rate-limited, every send logged.
 */
import { createHash, timingSafeEqual } from "node:crypto";
import { alertText } from "@/lib/alerts";
import type { SegmentProps } from "@/lib/types";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MIN_GAP_MS = 20_000;
const MAX_PER_HOUR = 20;
const sent: number[] = [];

function env() {
  return {
    admin: process.env.ALERTS_ADMIN_TOKEN || process.env.DOCS_ADMIN_TOKEN || "",
    tgToken: process.env.TELEGRAM_BOT_TOKEN || "",
    tgChat: process.env.TELEGRAM_CHAT_ID || "",
    twSid: process.env.TWILIO_ACCOUNT_SID || "",
    twAuth: process.env.TWILIO_AUTH_TOKEN || "",
    twFrom: process.env.TWILIO_FROM || "",
    smsTo: (process.env.ALERT_SMS_TO || "").split(",").map((s) => s.trim()).filter((s) => /^\+\d{8,15}$/.test(s)),
  };
}

function sameSecret(a: string, b: string): boolean {
  const ha = createHash("sha256").update(a).digest();
  const hb = createHash("sha256").update(b).digest();
  return timingSafeEqual(ha, hb);
}

function channelUrl(chat: string): string | null {
  return chat.startsWith("@") ? `https://t.me/${chat.slice(1)}` : null;
}

export async function GET() {
  const e = env();
  return Response.json({
    telegram: Boolean(e.tgToken && e.tgChat), sms: Boolean(e.twSid && e.twAuth && e.twFrom && e.smsTo.length),
    smsRecipients: e.smsTo.length, channelUrl: channelUrl(e.tgChat), adminConfigured: Boolean(e.admin),
  });
}

export async function POST(req: Request) {
  const e = env();
  let body: { id?: string; lang?: string; channel?: string; token?: string };
  try { body = await req.json(); } catch { return Response.json({ error: "Bad request." }, { status: 400 }); }
  const { id, channel = "telegram", token = "" } = body;
  const lang = body.lang === "en" ? "en" : "bn";

  if (!e.admin) return Response.json({ error: "Sending is not set up: add ALERTS_ADMIN_TOKEN in Vercel." }, { status: 503 });
  if (!sameSecret(String(token), e.admin)) return Response.json({ error: "Wrong admin token." }, { status: 401 });
  if (channel !== "telegram" && channel !== "sms") return Response.json({ error: "Unknown channel." }, { status: 400 });
  if (channel === "telegram" && !(e.tgToken && e.tgChat)) return Response.json({ error: "Telegram is not set up in Vercel." }, { status: 503 });
  if (channel === "sms" && !(e.twSid && e.twAuth && e.twFrom && e.smsTo.length)) return Response.json({ error: "SMS is not set up in Vercel." }, { status: 503 });

  const now = Date.now();
  while (sent.length && now - sent[0] > 3_600_000) sent.shift();
  if (sent.length && now - sent[sent.length - 1] < MIN_GAP_MS) return Response.json({ error: "Please wait 20 seconds between test alerts." }, { status: 429 });
  if (sent.length >= MAX_PER_HOUR) return Response.json({ error: "Hourly limit for test alerts reached." }, { status: 429 });

  const origin = new URL(req.url).origin;
  const [segs, man] = await Promise.all([
    fetch(`${origin}/data/segments.geojson`, { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
    fetch(`${origin}/data/manifest.json`, { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
  ]);
  const seg: SegmentProps | undefined = segs?.features?.map((f: { properties: SegmentProps }) => f.properties).find((p: SegmentProps) => p.id === id);
  if (!seg || !man) return Response.json({ error: "Unknown stretch." }, { status: 404 });
  if (seg.level !== "red" && seg.level !== "amber") return Response.json({ error: "Only red and watch stretches can be alerted." }, { status: 400 });

  const head = lang === "bn" ? "[পরীক্ষামূলক বার্তা · TEST]" : "[TEST · demo alert]";
  const text = `${head}\n${alertText(seg, man.period_days, lang)}`;
  sent.push(now);

  try {
    if (channel === "telegram") {
      const r = await fetch(`https://api.telegram.org/bot${e.tgToken}/sendMessage`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: e.tgChat, text, disable_web_page_preview: true }),
      });
      const j = await r.json().catch(() => ({}));
      const ok = r.ok && j.ok;
      console.log(JSON.stringify({ event: "alert_sent", channel, id, lang, ok, at: new Date(now).toISOString() }));
      if (!ok) return Response.json({ error: `Telegram refused the message (${j.description ?? r.status}).` }, { status: 502 });
      const url = channelUrl(e.tgChat);
      return Response.json({ ok: true, channel, link: url ? `${url}/${j.result.message_id}` : null, text });
    }
    const auth = Buffer.from(`${e.twSid}:${e.twAuth}`).toString("base64");
    const results = await Promise.all(e.smsTo.map(async (to) => {
      const r = await fetch(`https://api.twilio.com/2010-04-01/Accounts/${e.twSid}/Messages.json`, {
        method: "POST", headers: { Authorization: `Basic ${auth}`, "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ To: to, From: e.twFrom, Body: text }),
      });
      return r.ok;
    }));
    const delivered = results.filter(Boolean).length;
    console.log(JSON.stringify({ event: "alert_sent", channel, id, lang, ok: delivered > 0, recipients: results.length, delivered, at: new Date(now).toISOString() }));
    if (!delivered) return Response.json({ error: "The SMS gateway refused every message." }, { status: 502 });
    return Response.json({ ok: true, channel, delivered, recipients: results.length, text });
  } catch {
    console.log(JSON.stringify({ event: "alert_failed", channel, id, lang, at: new Date(now).toISOString() }));
    return Response.json({ error: "Could not reach the messaging service." }, { status: 502 });
  }
}
