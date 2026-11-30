import { Button } from "@fluentui/react-components";
import { Next20Regular, Pause20Filled, Play20Filled, Previous20Regular, Dismiss20Regular, Gavel24Regular } from "@fluentui/react-icons";
import { AnimatePresence, motion } from "motion/react";
import { palette } from "../../shared/theme";
import { useAfn } from "../state/store";

export function CaptionBar() {
  const { tour, chapters, startTour, stopTour, toggleTourPause } = useAfn();
  const c = tour.active ? chapters[tour.index] : null;
  return (
    <>
      <AnimatePresence>
        {c ? (
          <motion.div key="cap" className="afn-caption" initial={{ opacity: 0, y: 30 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 30 }}>
            <div className="afn-row" style={{ gap: 12 }}>
              <span style={{ background: palette.teal, color: "#fff", fontWeight: 800, fontSize: 12, borderRadius: 999, padding: "4px 10px" }}>
                {tour.index + 1} / {chapters.length}
              </span>
              <AnimatePresence mode="wait">
                <motion.span key={c.id} initial={{ opacity: 0, x: 10 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: -10 }}
                  style={{ fontSize: 21, fontWeight: 800, letterSpacing: "-0.01em" }}>
                  {c.title}
                </motion.span>
              </AnimatePresence>
              {tour.phase === "done" ? <span style={{ color: palette.tealBright, fontWeight: 700 }}>End of tour</span> : null}
              <div className="afn-spacer" />
              <div className="afn-row" style={{ gap: 4 }}>
                {chapters.map((x, i) => (
                  <span key={x.id} title={x.title} style={{
                    width: i === tour.index ? 22 : 8, height: 8, borderRadius: 4, transition: "width .3s",
                    background: i < tour.index ? palette.tealBright : i === tour.index ? "#fff" : "rgba(255,255,255,0.25)",
                  }} />
                ))}
              </div>
              <Button appearance="subtle" icon={<Previous20Regular />} style={{ color: "#fff" }} disabled={tour.index === 0}
                onClick={() => startTour(tour.index - 1)} aria-label="Previous chapter" />
              <Button appearance="subtle" icon={tour.paused ? <Play20Filled /> : <Pause20Filled />} style={{ color: "#fff" }}
                onClick={toggleTourPause} aria-label={tour.paused ? "Resume" : "Pause"} />
              <Button appearance="subtle" icon={<Next20Regular />} style={{ color: "#fff" }} disabled={tour.index >= chapters.length - 1}
                onClick={() => startTour(tour.index + 1)} aria-label="Next chapter" />
              <Button appearance="subtle" icon={<Dismiss20Regular />} style={{ color: "#fff" }} onClick={stopTour} aria-label="Stop tour" />
            </div>
            <AnimatePresence mode="wait">
              <motion.div key={c.id} className="afn-caption-cols" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
                <div><h4>What you see</h4><p>{c.what}</p></div>
                <div><h4>Why it matters</h4><p>{c.why}</p></div>
                <div className="guard"><h4>Guardrail applied</h4><p>{c.guardrail}</p></div>
              </motion.div>
            </AnimatePresence>
            <div className="afn-caption-progress" style={{ width: `${(tour.phase === "dwell" || tour.phase === "decided" ? tour.progress : 0) * 100}%` }} />
          </motion.div>
        ) : null}
      </AnimatePresence>
      <AnimatePresence>
        {c?.countdown && (tour.phase === "countdown" || tour.phase === "decided") ? (
          <motion.div key="cd" className="afn-countdown" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <motion.div className="afn-countdown-box" initial={{ scale: 0.9, y: -10 }} animate={{ scale: 1, y: 0 }}
              style={{ borderColor: tour.phase === "decided" ? palette.green : palette.amber, marginTop: -160 }}>
              <div style={{ position: "relative", width: 96, height: 96, flex: "none" }}>
                <svg width={96} height={96} viewBox="0 0 96 96">
                  <circle cx={48} cy={48} r={42} fill="none" stroke="#EEF1F5" strokeWidth={8} />
                  <circle cx={48} cy={48} r={42} fill="none" stroke={tour.phase === "decided" ? palette.green : palette.amber} strokeWidth={8}
                    strokeDasharray={2 * Math.PI * 42} strokeDashoffset={tour.phase === "decided" ? 0 : (2 * Math.PI * 42) * (1 - tour.countdown / 20)}
                    strokeLinecap="round" transform="rotate(-90 48 48)" style={{ transition: "stroke-dashoffset 1s linear" }} />
                </svg>
                <div style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center", fontSize: 30, fontWeight: 800, color: palette.navy }}>
                  {tour.phase === "decided" ? <Gavel24Regular style={{ width: 34, height: 34, color: palette.green }} /> : tour.countdown}
                </div>
              </div>
              <div>
                <div style={{ fontSize: 12, fontWeight: 800, letterSpacing: "0.12em", textTransform: "uppercase", color: tour.phase === "decided" ? palette.green : "#9A6412" }}>
                  {tour.phase === "decided" ? "Decision recorded" : "Waiting for compliance"}
                </div>
                <div style={{ fontSize: 20, fontWeight: 800, color: palette.navy, margin: "4px 0" }}>
                  {tour.phase === "decided" ? c.countdown.decidedText : "The agent has asked. Only a human (or the labelled simulated officer) can decide."}
                </div>
                <div className="afn-muted" style={{ fontSize: 14 }}>
                  {tour.phase === "decided" ? "Actor, time, evidence and policy references are written to the audit chain." : "Presenter: this is the moment to ask the panel what they would decide."}
                </div>
              </div>
            </motion.div>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </>
  );
}
