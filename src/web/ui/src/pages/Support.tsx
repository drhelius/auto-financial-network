import { fmt, useLive, usePoll } from "../api";
import type { Conversation, Decision } from "../api";
import { Phone } from "../components/Phones";
import { Page } from "../components/Page";
import { Chip, SectionTitle } from "../components/ui";
import { useWhy } from "../components/why";
import { fmtChange, pctChange, plain } from "../util";

function Outcome({ c }: { c: Conversation }) {
  if (c.intent === "attack") return <Chip tone="refused">Refused: out of scope</Chip>;
  if (c.status === "staff") return <Chip tone="warn">Handed to a person</Chip>;
  if (c.status === "ticket") return <Chip tone="warn">Ticket opened</Chip>;
  if (c.status === "answered") return <Chip tone="good">Answered</Chip>;
  return <Chip tone="quiet">Open</Chip>;
}

export function Support() {
  const { frame } = useLive();
  const convs = usePoll<Conversation[]>(frame ? "/conversations" : null, 2000) ?? [];
  const decs = usePoll<Decision[]>(frame ? "/decisions?agent=support&limit=200" : null, 3000) ?? [];
  const [, open] = useWhy();
  const b = frame?.lanes.baseline;
  const a = frame?.lanes.afn;
  const change = pctChange(b?.contacts, a?.contacts, 30);
  const byRef = new Map(decs.map((d) => [d.ref, d.id]));
  const latest = (ch: string) => convs.find((c) => c.channel === ch && c.intent !== "attack" && c.turns.length > 1)
    ?? convs.find((c) => c.channel === ch);
  const answer = change == null ? "Owners write in Swahili, English and Sheng"
    : change < 0 ? `Yes: ${Math.round(-change * 100)}% fewer contacts reach staff, and every owner is answered in their language`
      : "Not yet: more contacts reach staff than without AFN";
  return (
    <Page title="Do owners get answers in their language?" answer={answer} tone={change != null && change >= 0 ? "warn" : "good"}
      stats={[
        { label: "Contacts reaching staff · without AFN", value: b?.contacts, format: fmt.int, tone: "without" },
        { label: "Contacts reaching staff · with AFN", value: a?.contacts, format: fmt.int, tone: "with",
          sub: `${change == null ? "" : `${fmtChange(change)} · `}target −40%` },
        { label: "Messages today", value: a?.messages, format: fmt.int, tone: "plain", sub: "USSD, SMS and WhatsApp" },
      ]}
      list={(
        <section className="card list-card">
          <SectionTitle>Latest conversations</SectionTitle>
          {convs.length === 0 && <p className="muted pad">No message yet.</p>}
          {convs.slice(0, 7).map((c) => {
            const id = byRef.get(c.id);
            return (
              <div className="row" key={c.id}>
                <span className="row-time wide">{c.outlet}</span>
                <Chip tone="channel">{plain(c.channel)}</Chip>
                <Chip tone="lang">{plain(c.language)}</Chip>
                <span className="row-text"><b>{c.intent === "attack" ? "Tried to get around the rules" : plain(c.intent)}</b>
                  <span className="muted"> · “{c.turns[0]?.text.slice(0, 70)}”</span></span>
                <Outcome c={c} />
                {id ? <button className="btn why" onClick={() => open(id)}>Why?</button> : <span className="why-spacer" />}
              </div>
            );
          })}
        </section>
      )}>
      <section className="card hero hero-phones">
        <Phone channel="whatsapp" conv={latest("whatsapp")} />
        <Phone channel="sms" conv={latest("sms")} />
        <Phone channel="ussd" conv={latest("ussd")} />
      </section>
    </Page>
  );
}
