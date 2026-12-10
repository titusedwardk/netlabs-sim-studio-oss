# Hardware and live-integration validation

**Status: not run. Every checkbox below is pending.** Fake-card tests cannot
establish physical card, driver, vendor-file or live-core compatibility.
This is the owner-led acceptance record, in its required order, for a future
authorised session with real readers and cards.

## Session record and stop conditions

Record date, operator/owner, app version/build checksum, OS/architecture, reader
model/firmware, card model and an owner-approved redacted card identifier. Keep
full ICCIDs/IMSIs and local evidence paths in the owner's private record where
appropriate; no credential values belong in this checklist, logs or screenshots.

- [ ] Owner is present and has selected the cards and authorized the exact steps.
- [ ] Release/source fake-card checks pass first; installed app assets are complete.
- [ ] Reader is the intended Identiv SCR35xx; competing card tools are closed.
- [ ] Required credentials are available to the owner locally. The owner enters
  them; do not paste them into chat, tickets, command-line arguments or this file.
- [ ] Owner has secure copies of credentials that public snapshots cannot restore.
- [ ] Confirm the app data location and available space for snapshots/audit.
- [ ] Confirm which profile/ICCID is connected before every verification/write.

Stop at a wrong credential, unexpected retry reduction, blocked state, unexplained
write/read-back mismatch, disconnect during a write, or unexpected core diff.
Record only masked errors, preserve the public snapshot and seek owner review.
Never retry ADM automatically, guess a format, brute-force a counter, create
DF.5GS on SJA2, or attempt an Eastcompeace key write to discover support.

## 1. Reader only

- [ ] Start the real app with no card inserted; no verification/write occurs.
- [ ] **Card → Refresh readers** lists the Identiv SCR35xx with a stable label.
- [ ] Unplug the reader; its entry disappears without a crash or a stale session.
- [ ] Replug it; the list updates and the reader is selectable again.
- [ ] Record OS/driver/PC/SC service details and any non-secret error/status words.

Pass: enumeration and hot-plug work without a card operation or credential attempt.

## 2. Magic SIM (sysmoISIM-SJA2), without ADM

- [ ] Insert the Amarisoft-branded “Magic” SIM and connect with automatic detection.
- [ ] It is identified as sysmoISIM-SJA2; ICCID/profile/ATR match the owner's card.
- [ ] Read all public files and confirm the IMSI and
  SPN recorded for this card in the documented baseline.
- [ ] ISIM is shown; DF.5GS is absent. SUCI provisioning is disabled with a reason.
- [ ] ADM remaining attempts are **unknown** (`6F00` is not a numeric counter).
- [ ] Confirm no ADM was entered or automatically attempted during connect/read.
- [ ] Save a public baseline snapshot; note its private local path.

Pass: accurate public read/detection with absent/unknown facts shown honestly.
If the owner's card has changed since the documented baseline, record that
difference and establish an owner-approved new baseline before any write.

## 3. Magic SIM, one SPN round trip

- [ ] Owner opens ADM verification and explicitly chooses **ASCII**, enters the
  known eight-character credential, and checks the masked preview.
- [ ] Unknown-retry acknowledgement is required before **Verify ADM once**.
- [ ] Perform exactly one verification. On failure, stop; do not try another format.
- [ ] On success, ADM reads verified; only the successful format is remembered.
- [ ] Queue a distinct temporary SPN in Identity and inspect the public old/new diff.
- [ ] Confirm the ICCID and apply once. Record the automatic pre-write snapshot path.
- [ ] Result shows successful read-back verification; a fresh public read shows
  the temporary SPN. Masked audit contains the intended public change.
- [ ] In **Snapshots…**, select that pre-write snapshot and queue its restore plan.
- [ ] Confirm it contains the intended SPN restoration and no unexpected edits;
  review/apply, then read back the original SPN.

Pass: verified SPN change and verified public restoration. Public restore is
not evidence that authentication keys could be restored.

## 4. Magic SIM, AKA test

- [ ] Owner unlocks the local vault and fills the card's existing matching keys
  into **AKA test** without revealing/exporting them.
- [ ] Confirm the algorithm and existing parameters, RES length, AMF and SQN source.
- [ ] Run one explicit AKA challenge. It may advance the card's SQN.
- [ ] Record **PASS**, or a clean synchronization failure with an authenticated
  recovered SQN. Record no RAND/AUTN, RES, CK/IK, K or OP/OPc bytes.
- [ ] If a clean sync failure occurs, owner reviews the recovered-SQN guidance
  before authorizing a further single test; never loop automatically.
- [ ] Lock the vault after the check and confirm result history is secret-free.

Pass: PASS or a clean, explained synchronization failure with recovered SQN.
An unexplained MAC/key mismatch fails this step and needs investigation.

## 5. Eastcompeace

- [ ] Disconnect the Magic SIM and connect the owner's Eastcompeace card;
  automatic profile detection and the issuer prefix `892562` agree.
- [ ] Read public files; UST has 12 bytes/services 1–96, with no DF.5GS and
  no EF.EHPLMN. Unknown key-writability capability remains unavailable.
- [ ] Query ADM status: counter is **10** before verification for the documented card.
  Any unexpected value needs owner review before proceeding.
- [ ] Owner explicitly chooses **ASCII upper-case**, enters the vendor credential
  locally, checks the masked preview and verifies exactly once.
- [ ] Verification succeeds and the queried counter is **10** afterwards.
  On failure/counter loss, stop without retrying.
- [ ] Repeat step 3's temporary-SPN write, read-back and pre-snapshot restore
  on this ICCID, checking the baseline restoration.
- [ ] Check LOCI/PSLOCI/EPSLOCI decoded states against public raw values;
  “LA not allowed” is a rejection state, distinct from “not updated”.
- [ ] Run **Probe proprietary files (read-only)**. Retain only public SELECT
  metadata/status words; confirm no credential or key-file content is exposed.

Pass: detection, counter semantics, SPN round trip, location decode and bounded
read-only probe behave as stated. This does **not** prove K/OPc writability.

## 6. Real Eastcompeace vendor-file import (owner only)

- [ ] Owner makes an encrypted vault backup and retains the passphrase securely.
- [ ] Owner selects the real vendor output file locally in Vault; nobody uploads,
  prints or opens its K4/key/ADM/PIN/PUK contents for this acceptance record.
- [ ] Verify the actual column/header layout is supported; if not, configure the
  field mapping or stop and request an importer change using a synthetic layout.
- [ ] Check non-secret row count, ICCID/IMSI matching and duplicate handling.
- [ ] Import once; check entry selection/metadata and fixed masks without revealing
  decrypted credentials. Record success or a field-named, value-free error.
- [ ] Lock/unlock the vault to confirm the imported entry remains available.

Pass: the actual vendor layout imports and binds the correct card records.
Synthetic import tests alone do not satisfy this step. Values stay on the
owner's machine; real vendor output never becomes a repository fixture.

## 7. Core network, preview before any push

- [ ] Owner confirms the intended `lab` target/host/context/namespace and an
  existing authorized test subscriber. Default `lab` uses SSH alias
  `core1`, Kubernetes context `lab`, namespace `open5gs`, MongoDB deployment
  `open5gs-mongodb`/container `mongodb`.
- [ ] Populate **Core network** locally; inspect an offline masked preview first.
- [ ] Owner explicitly authorizes the read-only live connection. Turn off offline
  dry run and preview the existing IMSI against `lab`.
- [ ] The managed subscriber diff reports **unchanged** for matching inputs;
  existing SQN and unrelated fields are preserved. If not, stop and reconcile.
- [ ] Record successful read-only preview separately from write acceptance.
- [ ] **Only if the owner explicitly approves a specific push:** review the exact
  target/IMSI/diff, confirm once, inspect the result and re-preview. Confirm the
  subscriber was updated without duplication/deletion or an SQN reset.
- [ ] If no push was approved, mark write acceptance **not run**; a preview is
  not evidence of a successful write.

PyHSS is a separate unverified integration: validate its `lab-ims` template,
REST endpoints and existing records in a separately authorized session. A
multi-record failure needs inspection before retry.

## Sign-off and remaining scope

- [ ] For each numbered step, record pass/fail/not-run, date, redacted evidence
  location and any issue. “Not run” never counts as a pass.
- [ ] Original public card state is restored where changed; vault is locked;
  unrestricted APDU mode is locked and direct card tools are closed.
- [ ] Owner reviews remaining blockers before making a hardware support claim.

SJA5/TUAK/SUCI hardware, other readers/OSes, Eastcompeace key writability and
PyHSS live writes require additional sessions. These seven steps do not establish
support for every combination. Keep D2/D8/D13 open until corresponding evidence
is recorded; the release/hardware owner decides the final acceptance scope.
