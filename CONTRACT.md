# netLabs!UG SIM Studio: design contract

This is a standalone desktop GUI for programming USIM/ISIM cards on the netLabs!UG 5G SA testbed. It covers everything we did on the command line with pySim:
- read and decode;
- IMSI, PLMN lists, SPN, LOCI;
- K/OPc and the algorithm (Milenage, XOR, TUAK, COMP128);
- AKA test;
- ISIM;
- 5G/SUCI;
- PINs;
- the expert APDU console;
- batch programming;
- pushing subscribers to the live Open5GS core over SSH.

It targets Linux first (AppImage), then macOS (.app).

The stack is Python 3.14, PySide6 6.12 and **pySim used as a library**. pySim is installed from its pinned Git revision. pyscard does PC/SC.

## Developer rules
1. **Never touch real hardware in tests.** Every test uses fakes. ADM attempts on real cards are limited.
2. **Never read secrets** in code or tests: key files, vendor output files, `*.env`, the vault, or any K/OPc/ADM values. Test fixtures use made-up or 3GPP test-vector keys only.
3. Never log, print or snapshot secrets unmasked: K, OP, OPc, ADM, PINs, PUKs, KIc/KID/KIK. Mask as `**` or `<secret 16B>`.
4. Write tests for everything you build.

## Safety model (the reason this app exists)
- **ADM**
  - The user picks the format explicitly (hex, ascii, ascii-upper).
  - The engine sends a raw `00 20 00 0A 08 <8 bytes>` VERIFY. Never use pySim's `verify_adm`: it lower-cases ASCII, and that burned one Eastcompeace attempt.
  - The retry count is queried with an empty VERIFY (`00 20 00 0A`, SW `63Cx`). `6F00` or anything else means unknown.
  - If the count is unknown or ≤ 3, the call needs `confirmed=True`; otherwise it raises `AdmConfirmationRequired`.
  - **Never retry automatically.** After a success, the format (not the ADM) is remembered per ICCID in `paths.cards_dir()/<iccid>.json`.
- **Writes**
  - Writes only go through `CardSession.apply(ChangeSet, confirmed=True)`.
  - Before the first write of a session, `apply` takes a full `read_all()` snapshot to `paths.snapshots_dir()/<iccid>/<UTC-ts>.json`.
  - Each change is written, then read back and compared.
  - It stops at the first failure and reports it.
  - Every applied change goes to `paths.audit_dir()` as JSON lines (time, ICCID, path, record, old/new hex, masked when secret).
- **Capabilities:** each card profile states what the card can do and why not. The GUI greys out what's unavailable and shows the reason.
- **Restore:** `restore_plan(snapshot)` builds a ChangeSet of the writable, non-secret files that differ from the card.

## Card facts (from real use on this testbed; non-secret)
- **sysmoISIM-SJA2, Amarisoft-branded ("Magic")**
  - ICCID prefix `8988211`. Has ISIM.
  - ADM1 is an 8-char ASCII string (format `ascii`). The empty VERIFY answers `6F00`, so remaining tries are unknown.
  - **No DF.5GS, and it can't be created:** ADF.USIM's security attributes allow no admin CREATE (6982). MF CREATE is allowed but useless for this.
  - UST services 122–125 must stay off, since their files are absent.
  - Proprietary files are under `MF/DF.SYSTEM`: EF.USIM_AUTH_KEY (algorithm milenage/sha1_aka/xor; K, OPc, use_opc flag), EF.USIM_AUTH_KEY_2G, EF.SIM_AUTH_KEY, EF.MILENAGE_CFG, EF.USIM_SQN. See pySim's `pySim/sysmocom_sja2.py`.
- **sysmoISIM-SJA5:** as SJA2, plus DF.5GS (SUCI) and TUAK (same module).
- **Eastcompeace**
  - ICCID prefix `892562`.
  - ADM1 is an 8-char vendor string that must be sent **upper-case ASCII** (format `ascii-upper`). The counter is 10 and resets on success.
  - UST is only 12 bytes (services 1–96). No DF.5GS. No EF.EHPLMN (`6A82`).
  - K/OPc come from the vendor's output file: they're AES-128-ECB encrypted with the K4 that the file contains (ops `vendor/` importer).
  - IMSI/PLMN/SPN/LOCI edits work. Whether new K/OPc can be written is unknown: model it as a capability that is "unknown – probe read-only" (`available=False`, with that reason).
- **Generic:** standard TS 31.102/31.103 files only. Capabilities come from the ARR access rules.
- The reference script for the "move to test PLMN 001/01" preset is `sim/program-test-plmn.py` in the [companion kit](https://github.com/titusedwardk/netlabs-open-ran) (it contains no secrets). The new IMSI must be IMSI-encoded, and the first entry of HPLMNwAcT/OPLMNwAcT/PLMNwAcT gets the PLMN with AcT `c8c0` (UTRAN+E-UTRAN+NG-RAN+GSM). It also writes SPN and resets LOCI/PSLOCI/EPSLOCI to the new PLMN in state "not updated". 5GS3GPPLOCI gets the same reset if present.

## Cross-package API (implement exactly; others call it before it exists)

### engine (`netlabs_sim_studio.engine`)
- `create_service() -> CardService`: the real PC/SC implementation.
- `engine.fake.FakeCardService(cards: dict[int, str] | None = None)`: an in-memory service with fake readers. The `str` is a profile id (`'sysmo-sja2'`, `'sysmo-sja5'`, `'eastcompeace'`, `'generic'`). Its `FakeCardSession` implements `CardSession` fully:
  - realistic file contents (decoded too);
  - ADM with a counter (fake ADM `"12345678"`);
  - the `6F00` behaviour on SJA2;
  - PINs;
  - writes, read-back and snapshots;
  - `authenticate` running real Milenage via `netlabs_sim_studio.crypto` (test K/OPc from TS 35.208 set 1).

  The GUI, CLI and tests all use it.
- `engine.snapshot.save(snapshot) -> Path`, `load(path) -> Snapshot`, `list_snapshots(iccid) -> list[Path]`, `diff(a, b) -> list[tuple[str, str|None, str|None]]`.

### codecs / crypto / plans
- `codecs`
  - `encode_imsi`/`decode_imsi`;
  - `encode_plmn(mcc, mnc) -> hex3`, `decode_plmn`;
  - `encode_plmn_act(entry: PlmnEntry) -> hex5`, `decode_plmn_act`;
  - `encode_spn(name, display_cond) -> hex` (padded to the file length when given), `decode_spn`;
  - `encode_loci_reset(kind, mcc, mnc, length)` for `'loci'|'psloci'|'eps'|'5gs'`;
  - `encode_ad`/`decode_ad` (MNC length);
  - `encode_acc`;
  - `encode_msisdn`/`decode_msisdn`;
  - `service_names(table) -> dict[int, str]` for `'UST'|'IST'|'EST'`, with `service_table_set(hex, enable, disable) -> hex`;
  - ISIM IMPI/IMPU/domain/P-CSCF TLV encode/decode.

  Prefer pySim's own encoders from `pySim.ts_31_102` and friends where they exist. Wrap them, don't reimplement.
- `crypto`
  - `milenage`: `f1, f1star, f2345, f5star`, `derive_opc(k, op)`, with custom constants R1–R5/C1–C5.
  - `xor3g` (TS 34.108 §8.1.2).
  - `tuak` (TS 35.231/35.233).
  - `aka.generate_vector(k, opc|op, sqn:int, amf:str, rand:bytes|None, algorithm='milenage', **algo_params) -> AuthVector(rand, autn, xres, ck, ik, ak)`.
  - `aka.check(vector, AuthResponse) -> AkaCheck(ok: bool, kind, details: list[str])`.
  - `aka.resync_sqn(k, opc, rand, auts, algorithm='milenage') -> int`: verifies MAC-S with AMF `0000`; a bad MAC raises.
  - `keys.random_key(nbytes=16) -> hex`.
  - `suci.generate_hn_keypair(profile: 'A'|'B') -> (priv_hex, pub_hex)`: Profile A is X25519 and Profile B is secp256r1 (compressed public key). There's also an export helper for Open5GS's `hnet` key file format.

  Use pycryptodomex or cryptography (both installed). Check every algorithm against the official 3GPP test vectors. As an independent cross-check you may read (only read) the C implementations in `~/UERANSIM` or `~/openairinterface5g`.
- `plans`: pure functions with signature `(snapshot: Snapshot, ...) -> ChangeSet`. Each fills `old_raw`/`old_text`/`description`, sets `secret` for key material, and adds `warnings`, e.g. "UST 124 enabled but EF.SUCI_Calc_Info absent", or "the MNC length in EF.AD disagrees with the new MNC".
  - `plans.identity.plan_identity(snap, *, imsi=None, msisdn=None, spn=None, spn_display=None, acc=None, mnc_length=None, iccid=None)`
  - `plans.network.plan_test_plmn(snap, *, mcc, mnc, imsi=None, spn=None)`: the 001/01 preset described above.
  - `plans.network.plan_plmn_lists(snap, *, hplmn=None, oplmn=None, plmn=None, ehplmn=None, clear_fplmn=False)`: lists of `PlmnEntry`; `ehplmn` is a list of `(mcc, mnc)`.
  - `plans.network.plan_reset_loci(snap, *, mcc, mnc)`
  - `plans.auth.plan_auth(snap, profile_id, *, algorithm, k, opc=None, op=None, milenage_constants=None, sqn_config=None, res_len=None, tuak_params=None)`: sysmo SJA2/SJA5 DF.SYSTEM files. Other profiles raise `NotAllowed` with the reason.
  - `plans.services.plan_services(snap, table, enable: set[int], disable: set[int])`
  - `plans.isim.plan_isim(snap, *, impi=None, impus=None, domain=None, pcscf=None)`
  - `plans.fiveg.plan_suci(snap, *, protection_schemes, hn_keys, routing_indicator=None, suci_by_usim=False)`

### gui (`netlabs_sim_studio.gui`)
- `gui.app.main(argv=None)` is the entry point. `--fake[=profile,...]` runs on `FakeCardService`.
- The GUI implements `AppContext` (api.py).
- Tabs are modules `gui/tabs/<name>.py` exposing `TITLE: str`, `ORDER: int` and `create_page(ctx: AppContext) -> QWidget`.
- The registry imports the known names and **skips missing modules quietly**. That's how the ops tabs `core_tab`, `batch_tab` and `vault_tab` plug in.

### ops
- `vault.open_vault(path=None) -> Vault`:
  - encrypted file, scrypt or Argon2-style KDF + AES-256-GCM, atomic writes, mode 600;
  - the on/off toggle is stored in plain `settings.json`, as `vault_enabled`;
  - turning it off keeps the encrypted file unless `wipe=True`.
- `vendor.eastcompeace.parse_output_file(path) -> list[CardSecrets]`: decrypts Ki/OPc using the K4 in that file. The importer is generic and driven by field mapping. It follows the typical vendor "output file" layout (header block with K4/transport keys, then per-card rows with ICCID, IMSI, encrypted Ki/OPc, PINs/PUKs/ADM). The field mapping is configurable; tests use synthetic fixtures only.
- `corenet`
  - Build Open5GS subscriber documents, PyHSS IMS subscriber records, and an OAI nrUE `uicc` config block.
  - **Push over SSH** to configurable targets, with `confirmed=True` required, a dry-run that shows the exact command (secrets masked), an existing-subscriber check, and update-not-duplicate behaviour. Never delete.
  - Defaults:
    - target `lab`: `ssh core1` with kubectl context `lab`, namespace `open5gs`, `deploy/open5gs-mongodb` container `mongodb`, `mongosh --quiet open5gs`, JS piped on stdin;
    - DNNs `internet` + `ims`, SST 1, SD `000001`, AMF `8000`, SQN 0;
    - IMS domain `ims.mnc<MNC3>.mcc<MCC>.3gppnetwork.org`.

  Shape the documents on the companion kit's `cloud/` subscriber scripts (https://github.com/titusedwardk/netlabs-open-ran).
- `batch`: CSV in (ICCID-matched rows), then a plan per card, then a result CSV.
- `cli`: a `netlabs-sim` CLI on top of the same API (`readers`, `read`, `snapshot`, `apply-plan`, `aka-test`, `push`, `vault`).
- `packaging`:
  - a PyInstaller spec plus `packaging/linux/build-appimage.sh` (onedir, then AppDir, then AppImage via `appimagetool` when present);
  - `packaging/macos/build-app.sh` (.app + .dmg);
  - `.github/workflows/ci.yml` and `release.yml` (tests on three operating systems; draft releases on `v*` tags).

