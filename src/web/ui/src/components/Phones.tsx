import type { Conversation } from "../api";
import { plain } from "../util";

function Bubbles({ c }: { c: Conversation }) {
  return (
    <>
      {c.turns.map((t, i) => (
        <div key={i} className={`bubble ${t.from}`}>
          {t.from === "owner" && <span className="lang-tag">{plain(c.language)}</span>}
          {t.text}
        </div>
      ))}
    </>
  );
}

export function Phone({ channel, conv }: { channel: "whatsapp" | "sms" | "ussd"; conv: Conversation | undefined }) {
  const title = channel === "whatsapp" ? "WhatsApp" : channel === "sms" ? "SMS" : "USSD";
  return (
    <div className="phone-col">
      <div className={`phone ${channel}`}>
        <div className="phone-notch" />
        <div className="phone-head">
          {channel === "whatsapp" && <><span className="avatar">A</span><b>AFN Support</b><small>online</small></>}
          {channel === "sms" && <><b>AFN Support</b><small>Text message</small></>}
          {channel === "ussd" && <b>*483# AFN</b>}
        </div>
        <div className="phone-screen">
          {!conv && <p className="phone-empty">No message yet</p>}
          {conv && channel !== "ussd" && <Bubbles c={conv} />}
          {conv && channel === "ussd" && (
            <div className="lcd">
              {conv.turns.map((t, i) => (
                <p key={i}><span>{t.from === "owner" ? "YOU>" : "AFN>"}</span> {t.text}</p>
              ))}
              <p className="lcd-cursor">1.Reply 0.Exit _</p>
            </div>
          )}
        </div>
      </div>
      <div className="phone-caption"><b>{title}</b>{conv && <span className="muted"> · {conv.outlet}</span>}</div>
    </div>
  );
}
