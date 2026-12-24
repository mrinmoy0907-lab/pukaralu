# Real base data (bundled)

`aoi1.json.gz` (Rajamahendravaram ghats + NH-16 at Morampudi, bbox 81.752–81.815 E, 16.955–17.030 N) and `aoi2.json.gz`
(Kovvur / Goshpada Kshetram, bbox 81.722–81.748 E, 17.003–17.028 N) are extracts of the
**Overture Maps** release `2026-12-16.0` (water, land use, infrastructure, road segments, buildings, places).

Refresh with `python tools/fetch_real_data.py [release]` (needs `pyarrow`, reads only the matching row groups from AWS Open Data).

Licences and attribution:
- © OpenStreetMap contributors – ODbL 1.0 (roads, paths, water, land use, places, part of the buildings)
- Overture Maps Foundation – ODbL / CDLA Permissive 2.0
- Google Open Buildings – CC BY 4.0 · Microsoft Global ML Building Footprints – ODbL

Zones, gates, steps, cameras, holding areas and the queue complex are drawn *indicatively* on this base by
`app/realgeo.py` until GPMA shares the Pushkaralu sector plan, ghat survey and ICCC camera register.
Set `KDT_GEOMETRY=synthetic` to use the original fully synthetic demo frame.
