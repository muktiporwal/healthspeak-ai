// Always-visible emergency information on the patient's intake screens.
//
// Deliberately STATIC: no request, no translation lookup, no risk detection and no state, so nothing that
// fails can hide it. English only until a reviewed translation exists (do not machine-translate it).
// 112 is India's emergency number, used for this India-based demonstration.
import React from "react";
import { Phone } from "lucide-react";

export const EMERGENCY_NUMBER = "112";

export default function EmergencyNotice({ sticky = true }) {
  return (
    <aside
      className={"emergency-notice" + (sticky ? " sticky" : "")}
      data-testid="emergency-notice"
      aria-label="Emergency information"
      lang="en"
      dir="ltr"
    >
      <a href={`tel:${EMERGENCY_NUMBER}`} className="emergency-call">
        <Phone aria-hidden="true" /> Emergency: call {EMERGENCY_NUMBER}
      </a>
      <p>
        Contact emergency services directly. Do not wait for HealthSpeak AI: staff see this chat only after you
        send it.
      </p>
    </aside>
  );
}
