# Embankment lines: review and tracing (Akib)

Embankment Guard scores every 250 m of embankment in `data/embankments.geojson`. Wrong lines give wrong alerts, so every line needs a human check.

## 1. Get the draft from OpenStreetMap

```
python3 tools/fetch_embankments.py
```

It prints a review list: name | OSM id | tags | km.

## 2. Review in geojson.io (about 30 min)

1. Open https://geojson.io and use Open > File to load `data/embankments.geojson`.
2. Switch the basemap to Satellite (bottom left).
3. For each line, zoom in and check:
   - Is it a raised earth embankment or a protection work along the river? Keep it.
   - Is it an ordinary road, a building or a canal? Delete it.
   - Does it stop where the real embankment continues? Extend it with the line tool.
4. Click each kept line and set its properties:
   - `name`: local name, e.g. "Brahmaputra Right Embankment (BRE)", "Chauhali protection embankment"
   - `source`: "OSM way/123" or "traced by Akib, 2026-12-08, Esri imagery"
   - `checked`: "yes"

## 3. Trace what OSM is missing (priority order)

1. **Brahmaputra Right Embankment (BRE)** on the west bank, inside the box (24.00 to 24.72 N).
2. **Chauhali-Tangail protection embankment**, Barbaila to Boyalkandi, Sadia Chandpur union (GT017, breach about 25 Sep 2026; ~350 m at three points).
3. **Embankments in Chauhali and Kazipur** washed away in June 2026 (GT006, ~200 m). Ask BWDB Sirajganj for the chainage of both breaches; that turns them into a real test of the engine.
4. Kazipur town protection and the Sirajganj hard point (China Badh lines are already in OSM; check where they end).

Draw lines along the embankment crest, a point every 100 to 200 m is enough. Lines only, no polygons.

## 4. Save and run

Save as `data/embankments.geojson` (replace the file), then:

```
.venv/bin/python -m src.pipeline.export_embankments
```

Commit `data/embankments.geojson` and `webapp/public/data/embankments*.json*`.
