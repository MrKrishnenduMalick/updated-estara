# ESTARA demo dataset: validation report

**Result: PASS**. 2900 records, every one marked "FICTIONAL DEMO PROPERTY — NOT A REAL LISTING".

| Check | Result |
| --- | --- |
| Total records (≥ 2,500) | 2900 (2841 for sale, 59 rentals) |
| Budget bands at or above target | 10 of 10 |
| Synthetic nearby places | 5758 (0 invalid) |
| Stored distances re-checked against the places | 0 mismatches |
| Invalid records | 0 |
| Duplicate ids | 0 |
| Duplicate records (same city, project, type, bedrooms, area, price) | 0 |
| Duplicate descriptions | 0 |
| Duplicate property names | 4 |
| JSON parse errors | 0 |
| CSV files whose row count differs from JSON | 0 |
| Records missing an optional field | 0 |

### By country

| Value | Records |
| --- | --- |
| India | 1964 |
| United States | 261 |
| United Kingdom | 191 |
| United Arab Emirates | 182 |
| Canada | 135 |
| Australia | 99 |
| Singapore | 56 |
| Portugal | 12 |

### By city

| Value | Records |
| --- | --- |
| Kolkata | 260 |
| Bengaluru | 157 |
| Chennai | 154 |
| Hyderabad | 137 |
| Pune | 132 |
| Dubai | 120 |
| Mumbai | 114 |
| London | 100 |
| Toronto | 84 |
| Gurgaon | 83 |
| New York | 77 |
| Houston | 69 |
| Delhi | 65 |
| Manchester | 63 |
| Abu Dhabi | 62 |
| Howrah | 56 |
| Singapore | 56 |
| Sydney | 54 |
| Los Angeles | 54 |
| Ahmedabad | 53 |
| Vancouver | 51 |
| Kochi | 46 |
| Greater Noida | 45 |
| Chandigarh | 45 |
| Melbourne | 45 |
| Alibaug | 41 |
| Noida | 38 |
| Bhubaneswar | 38 |
| Jaipur | 36 |
| Lucknow | 36 |
| Thane | 33 |
| Navi Mumbai | 33 |
| Dallas | 33 |
| Durgapur | 32 |
| Mysuru | 29 |
| Surat | 29 |
| Nagpur | 28 |
| Coimbatore | 28 |
| Birmingham | 28 |
| Chicago | 28 |
| Guwahati | 27 |
| Ghaziabad | 25 |
| Visakhapatnam | 25 |
| Nashik | 25 |
| Vadodara | 24 |
| Indore | 24 |
| Bhopal | 21 |
| Siliguri | 17 |
| Patna | 16 |
| Dehradun | 12 |
| Lisbon | 12 |

### By property type

| Value | Records |
| --- | --- |
| apartment | 718 |
| flat | 361 |
| villa | 248 |
| studio | 217 |
| penthouse | 192 |
| independent_house | 181 |
| office | 169 |
| plot | 166 |
| luxury_apartment | 130 |
| retail | 102 |
| duplex | 88 |
| mixed_use | 68 |
| premium_estate | 59 |
| townhouse | 57 |
| luxury_villa | 53 |
| commercial_building | 52 |
| farmhouse | 38 |
| investment_unit | 1 |

### By listing type

| Value | Records |
| --- | --- |
| sale | 2841 |
| rent | 59 |

### By currency

| Value | Records |
| --- | --- |
| INR | 1964 |
| USD | 261 |
| GBP | 191 |
| AED | 182 |
| CAD | 135 |
| AUD | 99 |
| SGD | 56 |
| EUR | 12 |

### By budget band (INR equivalent, sale listings)

| Band | Records | Target | Met |
| --- | --- | --- | --- |
| ₹20–30 lakh | 208 | 200 | yes |
| ₹30–50 lakh | 270 | 250 | yes |
| ₹50 lakh–1 crore | 420 | 300 | yes |
| ₹1–2 crore | 431 | 300 | yes |
| ₹2–5 crore | 316 | 300 | yes |
| ₹5–10 crore | 260 | 250 | yes |
| ₹10–20 crore | 260 | 250 | yes |
| ₹20–50 crore | 260 | 250 | yes |
| ₹50–100 crore | 208 | 200 | yes |
| ₹100 crore and above | 208 | 200 | yes |

### Nearby places by category

| Value | Records |
| --- | --- |
| restaurant | 676 |
| school | 507 |
| bus_stop | 507 |
| atm | 507 |
| hospital | 338 |
| clinic | 338 |
| pharmacy | 338 |
| market | 338 |
| supermarket | 338 |
| park | 338 |
| bank | 338 |
| office | 338 |
| college | 169 |
| shopping_mall | 169 |
| railway_station | 153 |
| metro_station | 111 |
| university | 102 |
| business_district | 102 |
| airport | 51 |

### By construction status

| Value | Records |
| --- | --- |
| ready | 1301 |
| under_construction | 1237 |
| new_launch | 362 |

### By availability

| Value | Records |
| --- | --- |
| available | 2033 |
| limited | 414 |
| sold_out | 237 |
| on_hold | 216 |

### Files (JSON)

| Value | Records |
| --- | --- |
| properties_india/properties_bengaluru.json | 157 |
| properties_india/properties_chennai.json | 154 |
| properties_india/properties_delhi_ncr.json | 256 |
| properties_india/properties_hyderabad.json | 137 |
| properties_india/properties_kolkata.json | 316 |
| properties_india/properties_mumbai.json | 221 |
| properties_india/properties_other_india.json | 591 |
| properties_india/properties_pune.json | 132 |
| properties_international/properties_canada.json | 135 |
| properties_international/properties_dubai.json | 182 |
| properties_international/properties_other_international.json | 167 |
| properties_international/properties_uk.json | 191 |
| properties_international/properties_usa.json | 261 |
