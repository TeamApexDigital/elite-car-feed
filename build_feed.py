#!/usr/bin/env python3
"""Builds Elite Car Outlet's daily Facebook car list (Meta vehicle catalog feed).

Reads every car page listed in elitecaroutlet.com's sitemap, copies the details
Facebook needs, and writes elite-vehicles.csv. Uses only Python's built-in tools,
so it runs on GitHub's computers with nothing to install.

vehicle_id = Dealer Car Search's car ID (the number in /vdp/<id>/ and in the page's
init_utag_data.product_id). The website tracking code must send the same number.
"""
import csv, html, json, re, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

SITE = "https://elitecaroutlet.com"
SITEMAP = "https://www.elitecaroutlet.com/sitemap"
OUT_CSV = "elite-vehicles.csv"
OUT_STATUS = "status.json"
UA = "Mozilla/5.0 (compatible; EliteCarFeed/1.0; +https://teamapexdigital.github.io/elite-car-feed/)"

DEALER = {
    "dealer_name": "Elite Car Outlet",
    "dealer_phone": "+1 6307829200",
    "address.addr1": "178 IL-83",
    "address.city": "Elmhurst",
    "address.region": "IL",
    "address.postal_code": "60126",
    "address.country": "US",
    "latitude": "41.902948",   # US Census geocoder, 178 State Rte 83, Elmhurst IL
    "longitude": "-87.965109",
}
MAX_IMAGES = 20

# Elite's listings mix a stock "Getting Approved is Easy / Bad Credit? No Credit? No Problem."
# picture in with the car photos. Credit wording in an ad falls under Meta's "Financial products
# and services" special ad category, so that picture must never reach the Facebook car list.
# Every copy is the identical file (1070x511 JPEG, 62,623 bytes, SHA-1 0b45dc3a0bcf9631...),
# so a cheap size check (HEAD request, no download) finds it. status.json counts how many were
# removed; if that drops to 0 while cars still have it, the store changed the picture.
FINANCE_GRAPHIC_BYTES = {62623}

def head_size(url):
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            return int(r.headers.get("Content-Length") or -1)
    except Exception:
        return -1

def drop_finance_graphics(photos):
    """Returns (photos without the financing picture, how many were removed)."""
    check = photos[:MAX_IMAGES + 5]
    with ThreadPoolExecutor(max_workers=6) as ex:
        sizes = list(ex.map(head_size, check))
    keep = [p for p, n in zip(check, sizes) if n not in FINANCE_GRAPHIC_BYTES]
    return keep, len(check) - len(keep)

def fetch(url, data=None, tries=3):
    for n in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", "ignore")
        except Exception as e:
            if n == tries - 1:
                raise
            time.sleep(3 * (n + 1))

def clean(t):
    t = re.sub(r"<[^>]+>", " ", t or "")
    return re.sub(r"\s+", " ", html.unescape(t)).strip()

def car_urls():
    s = fetch(SITEMAP)
    urls = re.findall(r"<loc>\s*([^<]+?/vdp/\d+/[^<]*?)\s*</loc>", s)
    seen, out = set(), []
    for u in urls:
        cid = re.search(r"/vdp/(\d+)/", u).group(1)
        if cid not in seen:
            seen.add(cid); out.append(u)
    return out

def parse_car(url, s):
    cid = re.search(r"/vdp/(\d+)/", url).group(1)
    rows = dict((k.strip().rstrip(":").lower(), clean(v)) for k, v in
                re.findall(r'<label>\s*([^<]+?)\s*</label>\s*<span class="info-text">\s*([^<]*?)\s*</span>', s))
    def u(key):
        m = re.search(r'"%s"\s*:\s*"([^"]*)"' % key, s)
        return html.unescape(m.group(1)).strip() if m else ""
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", s, re.S)
    trim = re.search(r'class="i17r-vehicle-trim-title"[^>]*>(.*?)</p>', s, re.S)
    canon = re.search(r'<link rel="canonical" href="([^"]+)"', s)
    price_txt = u("product_price")
    photos = []
    for p in re.findall(r"https://imagescdn\.dealercarsearch\.com/Media/\d+/%s/[0-9A-Za-z_-]+\.(?:jpg|jpeg|png)" % cid, s, re.I):
        if p not in photos:
            photos.append(p)
    desc = ""
    body = re.search(r'id="collapseDetails".*?<div class="card-body">(.*?)</div>', s, re.S)
    if body:
        car_part = re.split(r"<br\s*/?>\s*<br\s*/?>", body.group(1))[0]
        desc = clean(car_part)
    miles = re.sub(r"[^\d]", "", rows.get("miles", ""))
    return {
        "id": cid, "url": canon.group(1) if canon else url,
        "year": u("product_year"), "make": u("product_make"), "model": u("product_model"),
        "trim": clean(trim.group(1)) if trim else "",
        "h1": clean(h1.group(1)) if h1 else "",
        "price": price_txt, "condition": u("product_condition"),
        "vin": rows.get("vin", ""), "miles": miles, "stock": rows.get("stock", ""),
        "exterior": rows.get("exterior", ""), "interior": rows.get("interior", ""),
        "transmission": rows.get("transmission", ""), "drive": rows.get("drive train", ""),
        "photos": photos, "description": desc,
    }

def decode_vins(vins):
    """Free US government (NHTSA vPIC) VIN decoder: body style, fuel, drive type."""
    out = {}
    vins = [v for v in vins if len(v) == 17]
    for i in range(0, len(vins), 50):
        batch = vins[i:i + 50]
        data = urllib.parse.urlencode({"format": "json", "data": ";".join(batch)}).encode()
        try:
            res = json.loads(fetch("https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVINValuesBatch/", data))
            for r in res.get("Results", []):
                out[r.get("VIN", "")] = r
        except Exception as e:
            print("VIN decoder unavailable for a batch:", e, file=sys.stderr)
    return out

def body_style(bodyclass, model):
    b = (bodyclass or "").lower()
    if "pickup" in b: return "TRUCK"
    if "minivan" in b: return "MINIVAN"
    if "crossover" in b: return "CROSSOVER"
    if "sport utility" in b or "suv" in b: return "SUV"
    if "convertible" in b or "cabriolet" in b: return "CONVERTIBLE"
    if "coupe" in b: return "COUPE"
    if "hatchback" in b or "liftback" in b: return "HATCHBACK"
    if "wagon" in b: return "WAGON"
    if "van" in b: return "VAN"
    if "sedan" in b or "saloon" in b: return "SEDAN"
    return "OTHER"

def fuel_type(r):
    f = (r.get("FuelTypePrimary") or "").lower()
    e = (r.get("ElectrificationLevel") or "").lower()
    if "hev" in e or "hybrid" in e: return "HYBRID"
    if "electric" in f and not f.startswith("gas"): return "ELECTRIC"
    if "flex" in f: return "FLEX"
    if "diesel" in f: return "DIESEL"
    if "gas" in f: return "GASOLINE"
    return ""

def drivetrain(site_value, r):
    d = (site_value or r.get("DriveType") or "").upper()
    if "AWD" in d or "ALL" in d: return "AWD"
    if "4WD" in d or "4X4" in d or "4-WHEEL" in d or "FOUR" in d: return "4X4"
    if "FWD" in d or "FRONT" in d: return "FWD"
    if "RWD" in d or "REAR" in d: return "RWD"
    if "4X2" in d or "2WD" in d: return "4X2"
    return ""

def tidy_color(c):
    c = (c or "").strip()
    return c.title() if c.isupper() else c

def transmission(t):
    t = (t or "").lower()
    if "manual" in t: return "Manual"
    if "auto" in t or "cvt" in t: return "Automatic"
    return ""

def main():
    urls = car_urls()
    print(f"Car pages in sitemap: {len(urls)}")
    cars, skipped = [], []
    finance_removed = 0
    for n, url in enumerate(urls, 1):
        try:
            car = parse_car(url, fetch(url))
        except Exception as e:
            skipped.append((url, f"page error: {e}")); continue
        if car["photos"]:
            car["photos"], dropped = drop_finance_graphics(car["photos"])
            finance_removed += dropped
        reason = None
        if not car["photos"]: reason = "no photos"
        elif not car["price"] or float(car["price"] or 0) <= 0: reason = "no price"
        elif not (car["year"] and car["make"] and car["model"]): reason = "missing year/make/model"
        if reason:
            skipped.append((url, reason)); continue
        cars.append(car)
        time.sleep(0.4)  # be gentle with the website
    print(f"Cars usable: {len(cars)} · skipped: {len(skipped)} · financing pictures removed: {finance_removed}")
    # Safety net: if the website looked broken, stop before touching the files,
    # so yesterday's good list stays online.
    if len(cars) < 10:
        print("Too few cars found; leaving the existing feed alone.", file=sys.stderr)
        sys.exit(1)
    vin_info = decode_vins([c["vin"] for c in cars])

    cols = ["vehicle_id", "vin", "title", "description", "url", "make", "model", "year", "trim",
            "mileage.value", "mileage.unit", "body_style", "price", "exterior_color", "interior_color",
            "state_of_vehicle", "transmission", "drivetrain", "fuel_type", "availability",
            "stock_number", "dealer_id"] + list(DEALER.keys()) + [f"image[{i}].url" for i in range(MAX_IMAGES)]
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, quoting=csv.QUOTE_MINIMAL)
        w.writeheader()
        for c in cars:
            r = vin_info.get(c["vin"], {})
            title = " ".join(x for x in [c["year"], c["make"], c["model"], c["trim"]] if x)
            desc = c["description"] or f"Used {title} for sale at Elite Car Outlet in Elmhurst, IL."
            row = {
                "vehicle_id": c["id"], "vin": c["vin"], "title": title[:500], "description": desc[:5000],
                "url": c["url"], "make": c["make"], "model": c["model"], "year": c["year"], "trim": c["trim"][:50],
                "mileage.value": c["miles"] or "0", "mileage.unit": "MI",
                "body_style": body_style(r.get("BodyClass"), c["model"]),
                "price": f"{round(float(c['price']))} USD",
                "exterior_color": tidy_color(c["exterior"]) or "Other", "interior_color": tidy_color(c["interior"]),
                "state_of_vehicle": "CPO" if c["condition"].upper() == "CPO" else "Used",
                "transmission": transmission(c["transmission"]), "drivetrain": drivetrain(c["drive"], r),
                "fuel_type": fuel_type(r), "availability": "available",
                "stock_number": c["stock"], "dealer_id": "22112",
            }
            row.update(DEALER)
            for i, p in enumerate(c["photos"][:MAX_IMAGES]):
                row[f"image[{i}].url"] = p
            w.writerow(row)

    status = {
        "built_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "car_pages_on_website": len(urls), "cars_in_feed": len(cars),
        "finance_graphics_removed": finance_removed,
        "skipped": [{"url": u, "reason": why} for u, why in skipped],
    }
    with open(OUT_STATUS, "w", encoding="utf-8") as f:
        json.dump(status, f, indent=2)
    print(f"Wrote {OUT_CSV} with {len(cars)} cars")

if __name__ == "__main__":
    main()
