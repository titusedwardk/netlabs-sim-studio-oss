# User guide

This guide describes the integrated source app's 15 tabs. Use a fake card to
learn the workflow; physical reader/card acceptance is still pending. See the
[README](../README.md#quick-start-without-hardware) for an isolated demo and
the [hardware checklist](hardware-validation.md) for owner-led real-card work.

## Shared controls and workflow

The header shows the connected reader, card profile, ICCID, IMSI, PLMN, SPN,
ADM state, vault state, and pending-change count. Automatic profile detection
is the default. Override it only when you know the model; access checks still
apply. A disabled control's help explains the missing capability or prerequisite.

Most editors **queue** a plan. Queuing does not write to the card:

1. Connect and read the correct card; check its ICCID in the header.
2. Enter the intended values in an editor and queue the change.
3. If ADM is required, open the **ADM** header button. Choose the documented
   format explicitly: **Hex** is eight bytes written as 16 hex digits;
   **ASCII** preserves eight characters; **ASCII upper-case** converts the
   eight-character vendor value to upper-case before transmission.
4. Check the retry information. Unknown or three-or-fewer attempts requires
   acknowledgement. Choose **Verify ADM once** only for a known credential.
   If verification fails, stop and investigate the source/format; do not guess.
5. Open **Pending changes**. Review warnings, old/new public values and the
   target card. Secret changes stay masked. Remove unwanted items, then
   **Apply changes…** and confirm the writes.
6. Inspect the result for each change and the saved pre-write snapshot path.
   A write is successful only after read-back verification.

The engine takes a public snapshot before the first write of the session,
stops at the first failure, and records masked audit entries. A failed operation
can leave earlier writes applied or a partial failed write. Inspect and read
again before deciding what to do next; there is no automatic rollback/retry.

PIN operations, AKA challenges, Expert commands, vault changes, and core pushes
have their own immediate actions and confirmations; they are not ordinary
pending file edits. AKA may advance the card's sequence number (SQN).

**Snapshots…** lists saved captures for the current ICCID. Save the current
read, compare two captures or compare one with a fresh card read, then choose
**Queue restore from first snapshot** if needed. Review/apply that plan as usual.
Restore covers supported writable non-secret files on the same card. It cannot
recover K, OP/OPc, ADM, PINs, or PUKs, or recreate absent card files.

Keyboard shortcuts: **Ctrl+R** reads all files, **Ctrl+Return** opens pending
changes, **Ctrl+Shift+A** opens ADM verification, and **Ctrl+Shift+S** opens
snapshots. Navigation remains available while a worker operation is busy.

## Card

Choose a reader, use **Refresh readers** if necessary, and **Connect**. Connection
reads the card and displays profile/ATR/application information. **Read all
files** refreshes the public snapshot; protected key files are identified without
reading their values into ordinary snapshots.

Inspect the capability explanations before planning a write. “Unknown” support
does not authorize a write. The Eastcompeace **Probe proprietary files
(read-only)** is a bounded SELECT-only metadata probe; it neither discovers
keys nor proves key writability. Follow the hardware checklist for physical use.

## Overview

Check the IMSI, home PLMN, SPN, ADM state, enabled services, network lists,
registration/location states, ISIM, and available 5G information. A red rejection
state needs investigation; “not updated” is a distinct state after a location
reset. Expand **File details** for individual public decoded/raw values.

**Export report…** creates a public JSON or HTML report excluding secret files.
It can still contain ICCID, IMSI, phone numbers and network identities; review
it before sharing.

## Identity

Edit IMSI, MSISDN, SPN/display condition, access classes (ACC), and MNC length
where supported. ICCID editing is available only when the profile/access rules
permit it. Blank text inputs leave their values unchanged. Check leading zeros,
the two- versus three-digit MNC, and the proposed differences, then choose
**Queue identity changes**.

Changing an IMSI alone does not necessarily update the home PLMN lists or core
subscriber. Use Network's coordinated preset when moving to the test network.

## Network

**Queue move to test PLMN** prepares the `001 / 01` preset: an IMSI based on the
existing subscriber number when its MNC length is known (or your explicit
replacement), SPN, the first entries of supported PLMN-with-access-technology
lists, and a reset of available location files to “not updated”. The planner
also corrects a conflicting MNC length. Review warnings and the proposed IMSI.

For individual lists, select HPLMNwAcT, OPLMNwAcT, PLMNwAcT or EHPLMN, add/remove
entries, and use **Queue selected network list**. The technology controls cover
UTRAN, E-UTRAN, NG-RAN and GSM; existing extra technology bits are preserved.
Enter MCC/MNC with leading zeros. **Queue location state reset** and **Queue
forbidden PLMN list clear** prepare separate edits; neither sends a network
registration request.

## Authentication

Choose a supported algorithm and enter K with OP or OPc as appropriate. **Generate
K** proposes a new random key; **Derive OPc from K + OP** computes OPc locally.
**Fill from vault** and **Save to vault** require an enabled, unlocked vault;
saving there does not program the card. **Queue key change** creates a masked
plan for review/apply.

Sysmo SJA2 supports the implemented Milenage/XOR and 2G COMP128 contexts; TUAK
requires SJA5. COMP128 configures 2G contexts and is not a 3G AKA test algorithm.
Unsupported contexts are reported rather than silently programmed. Eastcompeace
auth-key writes remain disabled because writability is unknown.

Expand advanced parameters only when needed. After ADM verification, **Read
current authentication parameters** loads a private in-memory view. Milenage
controls distinguish proposed, current and standard R1–R5/C1–C5 values.
**Reset to standard** proposes defaults; it does not write them. SQN and TUAK
parameters are optional edits, with a JSON fallback. The RES length here is in
**bytes**, while AKA test uses **bits**. Keep secure copies of any new credentials:
ordinary snapshots cannot undo secret changes.

## Services

Choose UST, IST or EST, search by service name/number, and check/uncheck services.
The enabled count covers the whole table even while filtering. **Queue service
table changes** proposes only the differences.

The table is bounded by the actual card file. Eastcompeace's 12-byte UST cannot
hold services above 96. A service bit cannot create its backing file: leave
services 122–125 off on the SJA2, which has no DF.5GS. Read dependency warnings
before applying.

## ISIM

Prepare IMPI, the IMPU identity list, IMS home domain, and P-CSCF address.
Blank inputs and an empty proposed IMPU list mean unchanged. Use **Add identity**
and **Remove selected** to edit the proposed list, then **Queue ISIM changes**.

**Use test IMS domain** fills `ims.mnc001.mcc001.3gppnetwork.org` for the `001/01`
testbed. Check that the domain and identities match your core. Absent ISIM
files/applications cannot be created through this editor.

## 5G / SUCI

This tab provisions public SUCI configuration on cards with DF.5GS. Choose
Profile A (X25519) or B (secp256r1), generate a key pair or supply the intended
public key, and use **Use public key below** to populate the proposed
configuration. Review protection scheme/key identifiers, routing indicator and
whether the USIM or equipment calculates SUCI; then **Queue SUCI configuration**.

Only home-network **public** keys go into the card plan. Generated private keys
stay masked unless explicitly revealed and must be provisioned securely to the
core separately. This tab does not install the private key on the core.

Cards without DF.5GS show the limitation and disable provisioning. SJA2 cannot
gain that directory through a service-bit toggle. A missing SUCI file should
not be treated as proof of concealed-identity support.

## PINs

Each PIN1/PIN2/UPIN card shows the known enabled/blocked state and PIN/PUK retry
counts. Use the status refresh action explicitly; opening the page does not verify
a credential. Unknown counts remain unknown.

Verify, change, enable/disable, and unblock are immediate card operations with
their own confirmation. Enter the correct PIN or PUK in the appropriate masked
field. A wrong value can consume a limited attempt or permanently block access.
No operation retries automatically. Do not use placeholder credentials on a
physical card.

## AKA test

Enter matching K/OPc (TOPc for TUAK; no operator parameter for XOR), algorithm,
SQN and two-byte AMF, or **Fill from vault**. Match the card's configured RES
length in **bits** and TUAK parameters when applicable. **Run AKA test once**
compares the response to a locally generated vector and reports PASS/FAIL.

An AKA challenge can advance the card SQN. A clean synchronization failure may
display a recovered sequence number after validating AUTS; review the guidance
before another explicit test. Do not interpret a sync failure as permission to
rewrite keys. Session history omits credentials and vector/session-key material
and clears on card removal. A local PASS does not prove live core connectivity.

## Core network

**Fill from card** proposes public identity and, if available, unlocked-vault
credentials. Choose Open5GS or PyHSS, target, DNN/IMS session, and slice values.
The default targets use the site's SSH configuration; confirm them with the owner.

Keep **Offline dry run · no network connection** checked to inspect the masked
command/payload without contacting a core. This is the mode for fake-card demos;
it does not fetch an existing subscriber or enable Push. OAI uicc copy is an
explicit secret-bearing export to the clipboard, which is cleared after 30 seconds.

With the owner's approval for a live connection, turn off offline mode and
**Preview** to read the existing subscriber over SSH. Inspect the masked managed
field differences. **Push…** requires that live preview and explicit target/IMSI
confirmation. Editing inputs, changing target or switching cards invalidates it.
The push rechecks freshness, updates rather than duplicates/deletes, and preserves
existing live SQN. PyHSS multi-record changes are not transactional: inspect a
failure before retrying. Real target templates still need first-use validation.

## Batch

Load a CSV whose rows identify the intended cards by ICCID. Preserve leading
zeros by treating identifiers as text. A public-only example for a fake card is:

```csv
ICCID,SPN
8988211000000000001,Demo network
```

Replace that example ICCID with the connected fake card's actual ICCID. Optional
columns include IMSI, MSISDN, PLMN (or MCC/MNC), K, OPC, algorithm, ADM, adm_format,
and vault_ref. An ADM value needs its explicit format; prefer vault references
over plaintext credential files. Duplicate ICCIDs are rejected.

1. Insert/connect the row's matching card and read it.
2. **Prepare current card** queues the plan for the normal review/apply dialog.
3. If required, explicitly verify the CSV/vault ADM once, after checking format
   and retries. Insertion never verifies ADM automatically.
4. Apply and check verified results before advancing. Failed/unverified plans
   remain for investigation. Use **Skip row** only as an explicit decision.
5. Export the results CSV, which omits keys/credentials. The optional push for
   the last verified card has its own live preview and confirmation.

## Vault

The large switch enables/disables credential storage. First enable asks for and
confirms a new passphrase; re-enabling a retained file asks for its existing
passphrase. A locked vault needs **Unlock** before entries can be used.

Add/edit credentials or import a supported vendor file; the table masks secret
fields. Showing/editing an existing entry requires reauthentication. The idle
timeout locks decrypted state (five minutes by default; zero disables the
timeout). The header vault button opens the appropriate enable/unlock workflow.

Use encrypted backup export/import and keep the passphrase separately. Import
replacement has its own confirmation. Turning **Off** locks and retains identical
ciphertext; **Turn off and delete vault file…** is a separate confirmed deletion,
not a promise to erase SSD or backup copies. The real Eastcompeace vendor layout
remains owner-validated work; never attach vendor files to bug reports.

## Expert

Refresh the file tree and select a file to inspect decoded public data, raw
hex and access information. Secret-file values stay masked. The console defaults
to basic read-only APDUs; arbitrary reads can still require ADM. Commands are
sent once, and errors do not trigger a retry. Filter, copy or export the masked
live log as needed; public identifiers can still be present.

**Unlock unrestricted…** requires typing `I UNDERSTAND` for the current session.
It allows commands that can alter or block a card, displays a persistent warning,
and asks before modifying commands. The engine snapshots public state before a
modifying command and records a masked audit; this cannot recover secrets or
undo arbitrary vendor effects. Choose **Lock mode** when finished; card changes
also lock it. Prefer the dedicated editors for ordinary provisioning.

**Launch pySim-shell…** releases this app's card session to an external terminal;
use **Reconnect** afterwards. Configure its script path in Settings. It is
disabled for fake cards. External pySim-shell is direct control outside this
app's review, masking and snapshot workflow.

## Settings

Choose System, Light or Dark appearance and set default MCC/MNC, SPN, IMS domain,
and the pySim-shell script path; choose **Save settings**. These defaults affect
future forms and do not themselves change a card or core subscriber.

**Open snapshot folder** opens the public capture directory. **About netLabs!UG
SIM Studio** (also in the sidebar) shows the application version, pySim credit,
and font licence texts.

## Data and troubleshooting

`NETLABS_SIM_STUDIO_HOME`, when set, selects the whole app data directory. Otherwise
Linux uses `$XDG_DATA_HOME/netlabs-sim-studio` or
`~/.local/share/netlabs-sim-studio`; macOS uses
`~/Library/Application Support/netlabs-sim-studio`. Windows uses
`%APPDATA%\netlabs-sim-studio`. The directory contains settings, remembered
successful ADM **formats**, public snapshots, masked audit, and optional encrypted
vault storage. The ADM value is not stored in the card-format record.

- **No reader:** check host PC/SC/driver setup, refresh, and use the hardware
  checklist. Never solve permissions by routinely running the app as root.
- **Disabled editor / missing file:** read its capability reason. Changing a
  profile override cannot create missing files or remove access requirements.
- **Wrong ADM / PIN:** stop; check vendor documentation and format with the owner.
  Do not repeat guesses or try to bypass a blocked counter.
- **Failed/partial apply:** keep the pre-snapshot path and masked result, reread
  the card, and review a public restore plan if appropriate. Secret changes need
  separately retained credentials.
- **Reporting a problem:** record the app version, OS, fake/real profile, exact
  action and masked error. Review any public report/log before sharing. Never send
  keys, ADM/PIN/PUK, vendor output, decrypted vault contents or private HN keys.
