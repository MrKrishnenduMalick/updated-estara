# Dataset

The dataset is in `dataset/ESTARA_DEMO_DATA/`. It has **2,900 synthetic properties** (2,841 for
sale, 59 to rent) in 51 cities and 8 countries, and **5,758 synthetic nearby places** in 19
categories. Every property is marked "FICTIONAL DEMO PROPERTY — NOT A REAL LISTING" and every
place "Synthetic demo place: invented name and position, not a verified facility". Projects,
developers, legal status, availability and rental yields are invented and are never presented as
real or verified.

**Budget bands** (sale listings, price converted to INR at fixed demo rates):

| Band | Records | Target |
| --- | ---: | ---: |
| ₹20–30 lakh | 208 | 200 |
| ₹30–50 lakh | 270 | 250 |
| ₹50 lakh–₹1 crore | 420 | 300 |
| ₹1–2 crore | 431 | 300 |
| ₹2–5 crore | 316 | 300 |
| ₹5–10 crore | 260 | 250 |
| ₹10–20 crore | 260 | 250 |
| ₹20–50 crore | 260 | 250 |
| ₹50–100 crore | 208 | 200 |
| ₹100 crore and above | 208 | 200 |

Bands are filled from each locality's own price per square foot (`dataset/expand.py`): a ₹100
crore record is a large estate, tower floor or commercial building in a location where that rate
is plausible (Mumbai's Worli, London's Mayfair, Dubai's Palm Jumeirah), not a small flat with an
inflated price. Each record stores its original currency (INR, AED, GBP, USD, CAD, SGD, AUD, EUR)
and `price_inr`, converted directly at fixed demo rates (INR 84 per USD, 2026-11-01).

| | |
| --- | --- |
| Countries | India 1,964, USA 261, UK 191, UAE 182, Canada 135, Australia 99, Singapore 56, Portugal 12 |
| Types | apartments, flats, studios, independent houses, villas, luxury villas, penthouses, duplexes, townhouses, plots, farmhouses, premium estates, offices, retail, commercial buildings, mixed use, investment units |
| Positions | latitude/longitude near real locality centres for the main cities (approximate), synthetic offsets elsewhere; marked `location_source` and `location_verified: false` |

**Files**

- `properties_india/*.json` and `properties_international/*.json`: 13 files, split by market.
- `nearby_places/nearby_places.json` and `csv/nearby_places.csv`: the synthetic places.
- `csv/*.csv`: the same records as CSV. Lists are joined with ` | `; lists of objects (nearby facilities)
  are JSON; investment fields become `investment_estimated_*` columns.
- `dataset_metadata.json`: the seed, the rates and the counts.
- `validation_report.json` and `dataset_report.md`: the validator's output. Result: **PASS**,
  with 0 invalid records, 0 duplicate IDs, records or descriptions, every band at target, 0
  invalid places and 0 stored distances that disagree with the places; 4 repeated names
  (different projects) are reported, not failed.

**Fields.** Each record has:

- identity: property_id (for example `EST-IN-KOL-0001`), name, project, developer
- location: country, city, locality, address
- type: type and category, sale or rent
- price: amount, currency, period
- size: bedrooms, bathrooms, area, carpet and built-up area
- the unit: furnishing, floor and total floors, parking
- stage: construction status, possession date, availability
- surroundings: amenities, connectivity, nearby landmarks, lifestyle, neighbourhood character,
  `nearby_facilities` (nearest place of each category, with distance)
- release 3 fields: state, subtype, price_min/price_max, price_inr, lift, maintenance charges,
  legal status ("demo data, not verified"), rental potential, investment suitability,
  data_updated_at
- investment: an estimated gross rental yield and monthly rent, with a note that these are
  estimates
- selling material: buyer profiles, description, features, unique selling points, advantages,
  disadvantages, sales talking points, tags
- `image_references`: these point to the generated elevation drawings, not photos

**Rebuild or check the data**

```powershell
py dataset\generate.py    # the same seed (20261128) always gives the same data
py dataset\validate.py    # writes validation_report.json and dataset_report.md
```

The API loads the dataset through the same importer that staff use. See [import.md](import.md).


**In the database.** After loading, **Dataset quality** in the dashboard (or
`app.properties.dataset.validate`) runs 12 checks against the stored records: count, unique codes,
duplicates, coordinates, currencies, INR consistency, price and size plausibility, mandatory
fields, categories, band targets, synthetic labels, and search/filter accuracy (results of
`engine.search` compared with direct SQL). Searches use indexed SQL with pagination; the inventory
is never loaded into memory.
