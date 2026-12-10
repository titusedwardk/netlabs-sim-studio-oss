# netLabs!UG SIM Studio: visual style contract

This document is owned by the integrator. All UI jobs follow it. Pages never hard-code colours or fonts. They set the **style vocabulary** below, and `gui/theme.py` (the **brand** job) styles it.

## Brand source of truth
The netLabs website design system lives in `~/netlabs-website/netlabs-v2/backend/static/` (read only):
- `css/site.css`: tokens;
- `img/netlabs-logo@2x.png` (306×88): logo;
- `fonts/`: fonts plus OFL licence files.

| Token | Hex | Use |
|---|---|---|
| ink | `#14171A` | primary text (light), dark-theme background base |
| ink-2 | `#2B3036` | secondary dark surface |
| slate | `#5B5F64` | secondary text |
| mute | `#8A8F95` | muted text, placeholders |
| rule | `#E3E5E8` | borders/dividers (light) |
| paper | `#FFFFFF` | light surfaces |
| mist | `#F3F4F5` | light page background |
| **blue** | `#0A709F` | **primary brand colour**: primary buttons, focus, selection, links |
| blue-dark | `#075A80` | primary hover/pressed |
| blue-tint | `#E7F1F6` | selected rows, info callouts (light) |
| **signal** | `#F58634` | **orange brand accent** (from the logo): highlights, the active nav marker, key numbers, "attention" chips. Use sparingly. |
| danger | `#B3261E` | errors, reject states, destructive actions |
| ok | `#1E6B3A` | success, PASS, verified |

- **Typefaces:**
  - **Instrument Sans** (variable): UI text.
  - **IBM Plex Mono** (400/500): hex, IMSI/ICCID, APDUs.

  Instrument Sans ships as static TTF instances at 400/500/600/700 because Qt's
  QSS does not apply the weight axis of the variable WOFF2. The original WOFF2
  remains the regeneration source; run `gui/assets/fonts/generate_fonts.py`
  with the development venv. IBM Plex Mono remains WOFF2. Qt loads the static
  faces with `QFontDatabase.addApplicationFont`; all fonts and their original
  OFL licence files are bundled in `gui/assets/fonts/`.
- **Dark theme:** derived from ink/ink-2. The blue and orange are lightened only as far as needed for WCAG AA text contrast on dark surfaces. It must still read as the same brand.
- **Logo:** never distort, recolour the orange, or crop the wordmark. On dark backgrounds, use a dark-theme variant (grey parts lifted to light) or place it on a light plate. The app icon is the cloud-network mark alone.

## Style vocabulary (dynamic properties / object names)
Pages use ONLY these. Set them with `w.setProperty(name, value)` or `setObjectName`. Re-polish after changing them at runtime: `w.style().unpolish(w); w.style().polish(w)`.

| Widget | Property / name | Values |
|---|---|---|
| QPushButton | `variant` | `primary` (max ONE per section card), `secondary` (default), `ghost` (low-emphasis), `danger` (destructive) |
| QLabel | objectName | `title` (page title), `subtitle`, `section` (card heading), `muted` |
| QLabel | `role` | `eyebrow` (small caps label above a heading), `stat-value` (big number), `stat-label`, `mono` (hex/IDs), `kv-key`, `kv-value`, `help` (explanatory paragraph) |
| QLabel | `chip` | `ok`, `neutral`, `info`, `warn`, `danger`, `brand` (orange) |
| QFrame | objectName `panel` | a section card |
| QFrame | `tone` | `info`, `warn`, `danger`, `brand`: callout/banner frames |
| QLineEdit/QPlainTextEdit | `hex` | `true`: monospace |
| QPushButton | `primary` | `true` (legacy alias of `variant=primary`; keep working) |

Legacy object names that already exist (`chip`, `rejectBadge`, `updatedBadge`, `notUpdatedBadge`, `pass`, `fail`, `available`, `warning`, `danger`, `brand`, `vaultStatus`) must keep working. The brand job maps them onto the new look; page jobs migrate to the vocabulary above as they touch them.

Final-pass clarifications:
- `summaryValue` names compact Overview stat values: all use the same 18px/400
  scale, with `role=mono` for subscriber/card identifiers. Large standalone
  counts and AKA outcomes retain `role=stat-value`.
- Use the shared `Chip` label for content-sized status badges, including in
  table-cell containers. Long status text may wrap within the available width.
- Callout tone styles apply to the frame and explanatory help, not to section
  headings or nested chips. `tone=brand` uses primary blue; orange is reserved
  for the nav marker, count badges and `chip=brand` (plus semantic warnings).
- The requested 650 section/button weight uses the bundled 600 static face
  explicitly so every Qt platform selects the same outline.
- Shared `FormLayout` aligns labels left and vertically centres them on inputs,
  with zero inset inside a card and 12px row/column gaps.

## Layout rules
- Sizes: page title 26px/700, section heading 16px/650, body 13px, small 12px.
- Spacing scale: 4/8/12/16/24/32. Cards have 20px padding and a 12px gap between cards.
- One primary action per card, aligned bottom-right or full-width at the bottom. Destructive actions are `danger` and never sit next to primary without a gap.
- Forms use label-left `QFormLayout`, inputs max ~560px wide unless they hold hex/lists, and a help line under a field instead of long labels.
- Every page starts with title + subtitle and ends with no huge empty areas. Empty states explain what to do next.
- Secrets stay masked exactly as today. The visual work must not change any safety behaviour.
