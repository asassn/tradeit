# ADR-0043: The phone is notified by TradeIt itself, encrypted end to end

**Status:** accepted
**Date:** 2026-12-16
**Approved by:** the owner, in chat, 2026-12-16 (*"Yes, build it"*), having been
told that messages would pass through the phone browser's push service encrypted,
and that the Mac's Tailscale name would appear in a public certificate list.

## Context

Every screen waits to be opened, and a nightly run that fails is silent. The
first answer was an iMessage, built and sent the same day. It never arrived: the
owner's phone is not an iPhone.

## Decision

The nightly run sends a **web push** notification to each browser that asked.

1. **Encrypted to the phone** (RFC 8291) and signed with a key made on this Mac
   (RFC 8292). The push service sees a size and a time, never a ticker or figure.
2. **Turned on from the phone**, on the Notifications screen. The switch sends a
   notification at once and reports "on" only if it was accepted.
3. **The view-only copy gains one write**: which browsers to notify. ADR-0041
   reserved writing to somebody at this machine, for strategy drafts; that rule
   stands, and this write reaches no record, portfolio or strategy. It is refused
   unless the page asking is TradeIt's own, because an address added by another
   site would be sent this portfolio every night.
4. **Addresses are capabilities**: never logged or committed, kept in a file only
   the owner can read, and accepted only for the push services of real browsers.
5. **The phone's copy is served over `https`**, which browsers require. This
   reverses the runbook's choice of plain `http`, for the reason it gave against
   `https`: the Mac's name is now in a public list. The page is not.

6. **Every one sent is kept in full** and a tap opens it, on the Notifications
   screen. A phone shows the first lines and forgets them once tapped; opening
   Today, as it did for its first hour, left the rest nowhere to be read.

## Rejected

- **Email.** Readable by the provider, and easy to miss among others.
- **SMS.** Needs a paid sender; the free carrier gateways cannot be relied on.
- **A notification service with its own app.** Another company able to read the
  summary, or a second server to keep running.
- **`pywebpush`.** Two more HTTP clients for about sixty lines over
  `cryptography`, which are checked against the standard's worked example.

## Consequences

A Mac that is off sends nothing, so silence after a trading day is itself the
warning. Accepted by a push service is still not *seen*.
