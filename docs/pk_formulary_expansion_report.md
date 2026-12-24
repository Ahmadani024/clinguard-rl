# Pakistani formulary expansion (v3.5)

Not for clinical use without physician review. This report describes what the v3.5 formulary
holds, where every entry came from, and what was left out and why.

## Result

| | v3.4.1 | v3.5 |
|---|---|---|
| Brands | 190 | **6,703** (190 physician-benchmarked + 6,513 DRAP-listed) |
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
name. The audit trail is `data/formulary/pk_brands_provenance.json.gz` (compact JSON, gzip, about
400 KB). Per brand it holds `source`, `source_url` (the index page), `scraped_at`, the DRAP
registration numbers, the product names as listed, and the composition line exactly as DRAP
prints it. The validator re-reads that line and checks it gives the same generics as the runtime
file. Read it with `python -c "import gzip,json; print(json.load(gzip.open('data/formulary/pk_brands_provenance.json.gz'))['brands']['clexane'])"`.

Limits of this source, stated plainly:

- The index lists price-controlled products ("Essential Drugs", "Low Price Drugs"). It is not the
  whole register, so well-known brands that are not in it (Tenormin, Zantac, Crestor, Januvia,
  Jardiance, Xanax and others) are **not** added. They can only come from another source.
- Other sources named in the brief were not used. DRAP's registration search (`eapp.dra.gov.pk`)
  forbids use for research or statistics in its disclaimer. Dawaai's `robots.txt` allows product
  pages, but pharmacy sites were left out for this release: one authoritative source keeps every
  entry traceable to the regulator. Dvago, PharmaPedia, DrugInfoSys, MedAngle, PharmaGuide, Oladoc,
  Marham and Sehat were not probed.
- The scrape cannot run from the development machine (its network does not reach DRAP), so it runs
  as a GitHub Actions job (`.github/workflows/formulary-scrape.yml`). The job starts by hand only
  (`workflow_dispatch`): no schedule, no push or pull-request trigger. It commits nothing and
  uploads the parsed index as a run artifact.
- The parsed index (`drap_price_index_snapshot.jsonl.gz`, 930 KB) and the raw pages are **not** in
  the repository. The build reads the parsed index from `data/formulary/` when it is there
  (git-ignored). DRAP's page footer reads "All rights reserved"; the repository keeps only what
  the provenance rule needs (registration numbers and the composition line per brand).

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
   or within the typo budget of an ordinary word. Code comments (docstrings) do not count as
   shipped text, so rewording one cannot add or remove a brand.
7. **No wrong resolution.** After all of that, every product name in the index is run through the
   matcher. If any listed product would resolve to molecules other than the ones DRAP prints for
   it, the brand that causes it is removed.

## What was set aside

2,707 product names are in `data/formulary/pk_brands_quarantine.json.gz`
(summary in `docs/formulary_quarantine_report.md`):

| Reason | Names |
|---|---|
| composition could not be read completely | 1,058 |
| ordinary English or clinical word | 451 |
| one or two edits from an ordinary word or shipped text | 437 |
| topical-only product (skin preparations are outside this formulary) | 323 |
| generic-named product (the name contains a molecule name) | 164 |
| shorter than 4 letters | 93 |
| first word is an ordinary English or clinical word | 68 |
| conflicting compositions for one name | 53 |
| a longer or related product name would resolve to it wrongly | 45 |
| clinical or order vocabulary | 7 |
| dose, unit or dosage-form word | 5 |
| matches text in the locked datasets, tests or presets | 3 |

Most unread compositions are vaccines and biologicals, skin products, and lines with wording the
vocabulary does not cover yet. Skin-only products are outside this formulary by design.

## Checks against the 190 benchmarked brands

- 72 are in the index with the same molecules.
- 117 are not in the index (not price-controlled, or listed under another name).
- 1 is a cross-market name collision: **Lovenox** (next section).

Ten more names in the index are another drug in the US FDA's directory, among them Atrovent and
Epivir. All carry a caution (see "The systematic check" below).

### Lovenox: one name, two drugs

DRAP registers "Lovenox Tablet" 250 mg and 500 mg by Don Valley as **levofloxacin**
(registrations 069370, 069371). Internationally Lovenox is **enoxaparin** injection, sold as
Clexane in Pakistan. The maintainer's decision, as implemented:

- The benchmarked entry is unchanged: with no route, or a parenteral one, Lovenox reads as
  enoxaparin, so anticoagulant, renal and bleeding rules are never missed.
- Whenever the name is entered (ordered or held) the audit shows, at CAUTION level, in Python and
  on Android: "Cross-market brand collision: Lovenox is Levofloxacin (Don Valley) in Pakistan DRAP
  and Enoxaparin internationally — confirm generic name." A hazard that blocks the order still
  blocks it; the caution rides in the order's details.
- The order reads as levofloxacin only when the order itself says the oral form: a tablet word
  directly before the name ("Tab. Lovenox"), or a tablet or oral word directly after the name and
  its strength ("Lovenox 500 mg PO OD"). A route written for another drug in the same text does
  not count, and any parenteral word anywhere in the text keeps enoxaparin.
- The decision is recorded in `data/formulary/cross_market_collisions.json`; the build checks it
  against the DRAP listing and the FDA listing and copies it into the runtime file and the
  Android asset.

### Atrovent and Epivir

| Name | DRAP listing (registration) | US FDA listing |
|---|---|---|
| Atrovent | atropine 1 mg injection, MS SIZA INTERNATIONAL PVT LTD (009094) | ipratropium bromide inhaler, Boehringer Ingelheim (Atrovent HFA) |
| Epivir | emtricitabine + tenofovir tablets, Genome Pharmaceuticals (078450) | lamivudine, ViiV Healthcare |

The maintainer confirmed both international generics and decided:

- **Atrovent is a route collision inside Pakistan.** DRAP 009094 is an atropine injection; the
  Boehringer Ingelheim inhaler and nebuliser solution used in Pakistani hospitals are
  ipratropium. An order reads as ipratropium when an inhaler or nebuliser word stands directly
  before the name ("Neb. Atrovent") or directly after the name and its strength ("Atrovent 500
  mcg neb QID", "Atrovent 2 puffs"). An injected or unspecified order reads as atropine, the
  DRAP listing. An inhaled word written for another drug on the line does not count, and any
  injection word anywhere in the text keeps atropine. The caution names both drugs on every
  route.
- **Epivir stays emtricitabine + tenofovir**, as DRAP lists it, whatever route is written, with
  the caution.
- The ipratropium reading is the FDA-listed product of the same name, so it has a printed source
  like every other composition here.
- ClinGuard has no class or hazard rule for atropine, ipratropium, emtricitabine, tenofovir or
  lamivudine, so these readings change the composition shown, not a verdict.

### The systematic check: DRAP against the US FDA NDC directory

Lovenox was first found because the build compares each benchmarked brand with DRAP's row of
the same name. Atrovent and Epivir were first noticed by eye. To stop relying on that, every
brand name in the formulary is now compared with the FDA's National Drug Code directory
(`scripts/audit_cross_market_collisions.py`; full tables in
`docs/cross_market_brand_collisions.md`).

- **Data.** The openFDA NDC bulk file (139,050 product records, FDA data dated 2026-12-21) is
  read by the manual workflow in its `fda_ndc` mode, because the development machine cannot
  reach the FDA. The bulk file is thrown away; the 156 rows whose brand name is a formulary
  brand name are kept in `data/formulary/fda_ndc_brand_matches.json.gz` (8 KB).
- **Reading.** FDA ingredient names go through the same vocabulary and salt handling as DRAP
  lines, so diclofenac sodium against diclofenac potassium, or the FDA's acetaminophen against
  paracetamol, is agreement. Four FDA substances outside the vocabulary and one FDA spelling are
  listed in `data/formulary/fda_substance_names.json`. An FDA name that cannot be read leaves
  its product unjudged; it is never reported as a collision.
- **Result.** 6,703 brands audited. 78 names are also in the FDA directory: 67 hold the same
  molecules, 11 do not. Tier 1 (a ClinGuard hazard-class molecule on either side): Anacin,
  Lovenox, Qutenza. Tier 2: Atrovent, Epivir, Fungicure, Lamprene, Lidonex, Lipostat, Qulipta,
  Virex.
- **Wiring.** Every one of the 11 shows a caution whenever the name is entered, in Python,
  Streamlit and the Android app. The sentence is assembled from the two registers' own strings
  (DRAP molecules and maker, FDA molecules and labeler); Lovenox keeps the maintainer's
  sentence. Each resolves to the DRAP listing, except Lovenox (benchmarked as enoxaparin) and
  the inhaled Atrovent.
- **Anacin, by the maintainer's sign-off, is checked as both drugs.** It is shown as
  ciprofloxacin, as DRAP lists it, and the hazard rules also see the FDA-listed aspirin +
  caffeine, so an aspirin contraindication (for example active bleeding) blocks it exactly as it
  blocks a plain aspirin brand. `data/formulary/cross_market_collisions.json` now holds only the
  reviewed decisions; the build refuses a decision the two registers do not bear out.
- **Limits.** The directory lists US-marketed products only. A collision with a brand sold
  elsewhere but not in the US is not found, 6,625 names are not in the directory at all, only
  exact names are compared, and withdrawn US products are gone from it.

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

## Grounding check (Stage C) and rule coverage

An exact formulary brand clears the grounding check, whatever it holds: its composition is the
regulator's, and it is shown. Misspelt brands, invented names (alone, after "with", "plus" or
"and", or in brackets) and every clinical hazard rule behave as before. Unchanged from v3.4.1: an
unknown word inside the same phrase as a real brand, with no joining word, is not caught.

Recognising a brand is not the same as covering it with safety rules, and the screen says which
case applies:

- 2,678 of the added brands hold only molecules the rule engine knows (hospital allowlist,
  benchmarked generics, `DRUG_CLASSES`). They are audited like any benchmarked brand.
- 3,835 hold at least one of 323 molecules that no ClinGuard rule covers (cefixime,
  clarithromycin, artemether and so on). They clear as well. Their card stays CLEAR and reads
  "Verified DRAP brand. ClinGuard has no safety rules for <molecule>, so only the brand and its
  composition were checked." This is an information line, not a caution, and it does not change
  the audit status.
- The allowlists themselves are still fed by the 190 benchmarked brands only, so an order written
  by generic name passes exactly what it passed before.

In the first version of this branch (6,511 added brands) 3,833 of them kept the off-formulary
caution on purpose: a gate on rule coverage. 13 more were flagged because the word "Plus" in the
brand name split the order into two parts, and none because of a near miss between two valid
brands. Both causes are fixed. 111 brands also carried a harmless internal near-miss entry for a
word inside their own name; that is removed too.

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
| Antifungal | 233 |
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
  page's matcher in Node: 0.04 ms median, about 60 ms once to build its index.
- All 2,284 rows of the locked datasets give the same verdicts as on `main`.

## Rebuilding

```bash
pip install english-words wordfreq            # build only; the runtime needs neither
# get the parsed index: run the "PK Formulary Scrape (DRAP)" workflow by hand (mode: full) and put
# its artifact at data/formulary/drap_price_index_snapshot.jsonl.gz, or run fetch + parse from a
# network that reaches DRAP:
python scripts/scrape_pk_formulary.py fetch
python scripts/scrape_pk_formulary.py parse
# optional, to refresh the FDA rows for the cross-market audit: run the same workflow by hand with
# mode: fda_ndc (it commits data/formulary/fda_ndc_brand_matches.json.gz to the branch), or
#   python scripts/audit_cross_market_collisions.py extract --download
python scripts/scrape_pk_formulary.py build   # also writes docs/cross_market_brand_collisions.md
python scripts/sync_formulary_to_android.py
python scripts/validate_pk_formulary.py --rebuild
```

Without the parsed index the validator still runs every check that does not need it.

## Not tested

The page in a real browser or on a phone (only a simulated DOM, which does not exercise the CSP
or scrolling performance with 6,703 brands), a release APK with shrinking, the container build,
and a trainer run.

## Open decisions

1. **Allowlist.** Which of the newly seen molecules the hospital allowlist and the rule engine
   should cover; until then their brands carry the "no safety rules" line.
2. **More sources.** Brands outside DRAP's price index need a second source and its terms checked.
3. **Qutenza.** Quetiapine in DRAP, capsaicin in the FDA directory. It resolves to quetiapine, the
   side with the hazard-class molecule; the maintainer has not yet said otherwise.
4. **Other markets.** The audit covers the US only. A second register (for example the UK or
   the EU) would catch names the FDA directory does not hold.
