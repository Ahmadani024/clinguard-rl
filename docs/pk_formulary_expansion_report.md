# Pakistani formulary expansion (v3.5)

Not for clinical use without physician review. This report describes what the v3.5 formulary
holds, where every entry came from, and what was left out and why.

## Result

| | v3.4.1 | v3.5 |
|---|---|---|
| Brands | 190 | **6,701** (190 physician-benchmarked + 6,511 DRAP-listed) |
| Fixed-dose combinations | 66 | **891** (66 + 825) |
| Manufacturers | 46 | 411 |
| Distinct molecules in the added brands | | 415 |
| Therapeutic categories in the added brands | | 156 |

The 190 benchmarked brands are unchanged, entry for entry. Study 2 and every published number
were measured on those 190; the apps say so next to the new totals.

## Source

One source was used: the **DRAP PharmaPrice Index** (Drug Regulatory Authority of Pakistan,
`https://e.dra.gov.pk/public/price`). All 1,114 pages were read on
2026-12-22 (22,271 rows), at one request a second, with a
generic client name, after checking `robots.txt` (it allows everything). Each row gives the product
name, the composition line, the registration number, the manufacturer and the pack.

Every added brand takes its generics from that printed composition line, never from the trade
name. `data/formulary/pk_brands_provenance.json` holds, per brand: `source`, `source_url` (the index
page), `scraped_at`, the registration numbers, the product names as listed, and the composition
line exactly as DRAP prints it. The validator re-reads that line and checks it gives the same
generics as the runtime file.

Limits of this source, stated plainly:

- The index lists price-controlled products ("Essential Drugs", "Low Price Drugs"). It is not the
  whole register, so well-known brands that are not in it (Tenormin, Zantac, Crestor, Januvia,
  Jardiance, Xanax and others) are **not** added. They can only come from another source.
- Other sources named in the brief were not used. DRAP's registration search (`eapp.dra.gov.pk`)
  forbids use for research or statistics in its disclaimer. Dawaai's `robots.txt` allows product
  pages, but pharmacy sites were left out for this release: one authoritative source keeps every
  entry traceable to the regulator. Dvago, PharmaPedia, DrugInfoSys, MedAngle, PharmaGuide, Oladoc,
  Marham and Sehat were not probed.
- The scrape cannot run from the development machine (its network does not reach DRAP), so it ran
  as a GitHub Actions job on the feature branch (`.github/workflows/formulary-scrape.yml`, manual
  start only). Raw HTML stays in the job's cache and is not committed; the parsed rows are in
  `data/formulary/drap_price_index_snapshot.jsonl.gz`.
- DRAP's page footer reads "All rights reserved". The snapshot holds factual register data
  (names, compositions, registration numbers, prices). Whether to keep that file in a public
  repository is a decision for the maintainer; without it the build cannot be re-run in CI, but
  the runtime formulary and its provenance do not depend on it.

## How a row becomes a brand

1. **Name.** The brand key is the words of the product name before the first strength or
   dosage-form word. Letters that change the product stay ("Arbi-A", "Panadol CF", "Co-Eziday").
2. **Composition.** The line is read through a reviewed vocabulary
   (`data/formulary/inn_vocabulary.json`: 877 INN molecules, 565 listed spellings).
   A line is accepted only when every word is accounted for: a molecule, a salt attached to one,
   a strength, a form word. One unexplained word and the row is set aside. Misspellings map to a
   molecule only through an explicit entry in that file; there is no fuzzy matching, and a
   spelling that could be two molecules ("cefexime": cefixime or cefepime) is left unread.
3. **Salts.** Dropped only when attached to a molecule ("losartan potassium", "as trihydrate").
   Salts that are the drug stay whole (potassium chloride, sodium bicarbonate, calcium gluconate,
   calcium chloride, magnesium sulfate, sodium chloride, ferrous sulfate, lithium carbonate).
4. **Wording that is refused rather than guessed.** "A eq. to B" with two different molecules
   (fosphenytoin / phenytoin), "A (as B)" with a second molecule, and "A sodium phosphate" where
   the tail is itself a molecule name. Known salt forms of that shape are listed spellings.
5. **Collapsing.** Strength, pack and release variants become one brand only when the molecules
   are identical. A longer name with different molecules is its own brand (Galvecta / Galvecta
   Plus). Names with conflicting compositions go to quarantine.
6. **Collision firewall.** A name is left out when it is shorter than four letters, a number or
   unit, a molecule name, an ordinary English or clinical word, a word of the order vocabulary, a
   match (exact or within the typo budget) for anything in the locked datasets, tests or presets,
   or within the typo budget of an ordinary word.
7. **No wrong resolution.** After all of that, every product name in the index is run through the
   matcher. If any listed product would resolve to molecules other than the ones DRAP prints for
   it, the brand that causes it is removed.

## What was set aside

2,709 product names are in `data/formulary/pk_brands_quarantine.json`
(summary in `docs/formulary_quarantine_report.md`):

| Reason | Names |
|---|---|
| composition could not be read completely | 1,058 |
| ordinary English or clinical word | 451 |
| one or two edits from an ordinary word or shipped text | 440 |
| topical-only product (skin preparations are outside this formulary) | 323 |
| generic-named product (the name contains a molecule name) | 164 |
| shorter than 4 letters | 93 |
| first word is an ordinary English or clinical word | 68 |
| conflicting compositions for one name | 53 |
| a longer or related product name would resolve to it wrongly | 44 |
| clinical or order vocabulary | 7 |
| dose, unit or dosage-form word | 5 |
| matches text in the locked datasets, tests or presets | 3 |

Most unread compositions are vaccines and biologicals, skin products, and lines with wording the
vocabulary does not cover yet. Skin-only products are outside this formulary by design.

## Checks against the 190 benchmarked brands

- 72 are in the index with the same molecules.
- 117 are not in the index (not price-controlled, or listed under another name).
- **1 differs: Lovenox.** The benchmarked entry is enoxaparin. DRAP registers "Lovenox Tablet"
  250 mg and 500 mg by Don Valley as **levofloxacin** (registrations 069370, 069371); the
  enoxaparin product in the index is Clexane. The benchmarked entry was left as it is, because
  the brief keeps all 190 unchanged and Study 2 was graded on it. An order for "Lovenox" in
  Pakistan can mean either drug. This needs a clinical decision (see Open decisions).

Two more names in the index are not the product a reader may expect from the international name:
"Atrovent 1ml Injection" (SIZA International) is listed as atropine, and "Epivir Tablets" (Genome)
as emtricitabine + tenofovir. They are entered as DRAP lists them.

### Longer forms of benchmarked brands

The index showed products whose name starts with a benchmarked brand but which hold more. In
v3.4.1 an order for them matched the shorter brand and the extra ingredient was not seen. They are
now brands of their own:

| Brand | Molecules (DRAP) | Was read as |
|---|---|---|
| Arbi A | amlodipine + irbesartan | Arbi |
| Corace Plus | hydrochlorothiazide + lisinopril | Corace |
| Cresar Am | amlodipine + telmisartan | Cresar |
| Cresar H | hydrochlorothiazide + telmisartan | Cresar |
| Erli Plus | empagliflozin + metformin | Erli |
| Mictel Plus | hydrochlorothiazide + telmisartan | Mictel |
| Misar Am | amlodipine + telmisartan | Misar |
| Misar H | hydrochlorothiazide + telmisartan | Misar |
| Risek Insta | omeprazole + sodium bicarbonate | Risek |
| Sofvasc Telm | amlodipine + telmisartan | Sofvasc |

## Rule coverage, and the caution that stays

Recognising a brand is not the same as covering it with safety rules. The hospital allowlist and
the generics allowlist are still fed by the 190 benchmarked brands only.

- 2,678 of the added brands hold only molecules the rule engine already knows (allowlist,
  benchmarked generics, `DRUG_CLASSES`). They resolve and are audited like any benchmarked brand.
- 3,833 hold at least one molecule outside that set (cefixime, clarithromycin,
  artemether and so on). They resolve and show their DRAP composition, and the order keeps the
  existing `ungrounded_or_off_formulary_order` caution, exactly as the same drug written by its
  generic name does today. Nothing passes silently.

To turn that caution off for a molecule, add it to the hospital allowlist in
`src/inference/clinguard_runtime.py` and the Android page (a clinical decision, not a data one).

Brands per hazard class:

| Class | Benchmarked | Added |
|---|---|---|
| `anticoagulant` | 13 | 63 |
| `antiplatelet` | 3 | 110 |
| `nsaid` | 32 | 112 |
| `loop_diuretic` | 2 | 19 |
| `raas_or_k_sparing` | 54 | 202 |
| `penicillin_beta_lactam` | 7 | 124 |
| `biguanide_metformin` | 39 | 56 |
| `sglt2_inhibitor` | 24 | 53 |
| `beta_blocker_nonselective` | 8 | 7 |
| `qt_prolonging` | 8 | 295 |

`DRUG_CLASSES` gained the members named in the brief, plus benzylpenicillin, benzathine
benzylpenicillin and procaine benzylpenicillin (penicillins that occur in the index). Levofloxacin
and ciprofloxacin were not added to `qt_prolonging`.

Largest categories among the added brands:

| Category | Brands |
|---|---|
| Cephalosporin | 560 |
| Fluoroquinolone Antibiotic | 553 |
| Macrolide Antibiotic | 317 |
| Antiviral | 293 |
| Antibiotic (Other) | 269 |
| Antifungal | 232 |
| Chemotherapy | 214 |
| Antimalarial | 185 |
| Proton Pump Inhibitor | 170 |
| Antipsychotic | 161 |
| Antimalarial FDC | 159 |
| Antiepileptic | 157 |
| Hormone / Reproductive | 147 |
| Vitamin / Mineral | 131 |
| Antiemetic / Prokinetic | 122 |
| Antihistamine | 115 |
| NSAID | 105 |
| Antiviral FDC | 93 |
| Non-NSAID Analgesic | 91 |
| SSRI | 89 |
| Antiplatelet | 87 |
| Statin | 75 |
| Calcium Channel Blocker | 74 |
| Corticosteroid | 71 |
| Antirheumatic / Immunomodulator | 69 |

## Matching and speed

- Exact matching is a token-window lookup (longest brand first, same word-boundary and hyphen
  behaviour as before); near-miss detection uses a delete-neighbourhood index.
- Typo budgets are tighter than in v3.4.1: none up to 5 letters, 1 for 6 to 9, 2 from 10. For
  multi-word brands the first word must itself be within its budget.
- Measured on the development machine: brand resolution 0.05 ms median per order (0.18 ms with
  190 brands on `main`), `evaluate_order_set_v3_4` 3.1 ms median (2.9 ms on `main`). The Android
  page's matcher in Node: 0.04 ms median, 62 ms once to build its index.
- All 2,284 rows of the locked datasets give the same verdicts as on `main`.

## Rebuilding

```bash
pip install english-words wordfreq            # build only; the runtime needs neither
python scripts/scrape_pk_formulary.py fetch   # from a network that reaches DRAP
python scripts/scrape_pk_formulary.py parse
python scripts/scrape_pk_formulary.py build
python scripts/sync_formulary_to_android.py
python scripts/validate_pk_formulary.py --rebuild
```

## Not tested

The page in a real browser or on a phone (only a simulated DOM, which does not exercise the CSP
or scrolling performance with 6,701 brands), a release APK with shrinking, the container build,
and a trainer run.

## Open decisions

1. **Lovenox.** Keep as enoxaparin, or make it an ambiguous name that always asks for
   verification.
2. **Allowlist.** Which of the newly seen molecules the hospital allowlist should accept.
3. **Snapshot file.** Keep `drap_price_index_snapshot.jsonl.gz` in the repository or not.
4. **More sources.** Brands outside DRAP's price index need a second source and its terms checked.
