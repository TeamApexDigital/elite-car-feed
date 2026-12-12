# Elite Car Outlet – daily Facebook car list

Every morning GitHub rebuilds `elite-vehicles.csv` from the cars on
[elitecaroutlet.com](https://elitecaroutlet.com) and publishes it here:

**Feed address for Facebook:** https://teamapexdigital.github.io/elite-car-feed/elite-vehicles.csv

- Built by `build_feed.py` (no extra software needed).
- `status.json` shows when it last ran, how many cars are in the list, and which cars were skipped (usually: no photos yet).
- Facebook's Vehicles catalog fetches the feed address once a day, so new cars appear and sold cars drop off by themselves.
- Contains only what is already public on Elite's website.

Maintained by Team Apex Digital.
