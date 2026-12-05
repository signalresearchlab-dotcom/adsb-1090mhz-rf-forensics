#!/usr/bin/env python3
"""
Upgrades ADS-B aircraft positions using BOTH Global CPR (Even+Odd pair)
and Single-Frame Local CPR anchored at receiver reference (51.4700N, -0.4543W).
"""
from __future__ import annotations
import csv, json, math, subprocess
from pathlib import Path

REF_LAT = 51.4700
REF_LON = -0.4543

def cpr_nl(lat: float) -> int:
    if abs(lat) >= 87.0:
        return 1
    a = 1.0 - math.cos(math.pi / 30.0)
    b = math.cos(math.pi / 180.0 * abs(lat)) ** 2
    return int(math.floor(2.0 * math.pi / math.acos(1.0 - a / b)))

def decode_cpr_local(hex_str: str, ref_lat: float = REF_LAT, ref_lon: float = REF_LON) -> tuple[float | None, float | None]:
    bits = [int(b) for h in hex_str for b in f"{int(h, 16):04b}"]
    if len(bits) < 88:
        return None, None
    me = bits[32:88]
    odd = me[21]
    lat_cpr = int("".join(map(str, me[22:39])), 2) / 131072.0
    lon_cpr = int("".join(map(str, me[39:56])), 2) / 131072.0

    dlat = 360.0 / (59.0 if odd else 60.0)
    j = math.floor(ref_lat / dlat) + math.floor(0.5 + ((ref_lat % dlat) / dlat) - lat_cpr)
    rlat = dlat * (j + lat_cpr)
    if rlat >= 270.0:
        rlat -= 360.0

    nl = cpr_nl(rlat)
    ni = max(nl - odd, 1)
    dlon = 360.0 / ni
    m = math.floor(ref_lon / dlon) + math.floor(0.5 + ((ref_lon % dlon) / dlon) - lon_cpr)
    rlon = dlon * (m + lon_cpr)
    if rlon >= 180.0:
        rlon -= 360.0

    if not (-90.0 <= rlat <= 90.0 and -180.0 <= rlon <= 180.0):
        return None, None
    return round(rlat, 5), round(rlon, 5)

def main() -> int:
    rep_dir = Path("/home/lts/Desktop/adsb/out_adsb/08_final_adsb_report")
    all_path = rep_dir / "adsb_all_frames.json"
    data = json.loads(all_path.read_text(encoding="utf-8"))

    ac_map = {ac["icao"]: ac for ac in data["aircraft"]}
    before_geo = sum(1 for ac in ac_map.values() if ac.get("last_lat") is not None)

    for fr in data["frames"]:
        if fr.get("df") in (17, 18) and 9 <= fr.get("tc", 0) <= 18:
            icao = fr["icao"]
            ac = ac_map[icao]
            # Use local CPR if aircraft lacks a global CPR fix or track
            if ac.get("last_lat") is None:
                lat, lon = decode_cpr_local(fr["hex"])
                if lat is not None:
                    ac["last_lat"], ac["last_lon"] = lat, lon
                    ac["cpr_mode"] = "LOCAL_SINGLE_FRAME"
                    ac.setdefault("track", []).append({
                        "time_s": fr["time_s"], "lat": lat, "lon": lon, "alt_ft": ac.get("altitude_ft")
                    })
            else:
                ac.setdefault("cpr_mode", "GLOBAL_EVEN_ODD")

    for ac in ac_map.values():
        if ac.get("last_lat") is None:
            ac["cpr_mode"] = "NO_POSITION_PACKET"

    after_geo = sum(1 for ac in ac_map.values() if ac.get("last_lat") is not None)
    all_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    # Update summary CSV
    with (rep_dir / "adsb_aircraft_summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["icao", "callsign", "exact_frames", "corrected_frames", "altitude_ft", "speed_kt", "heading_deg", "last_lat", "last_lon", "cpr_mode", "first_seen_s", "last_seen_s"])
        w.writeheader()
        for ac in data["aircraft"]:
            w.writerow({k: ac.get(k) for k in w.fieldnames})

    print("=" * 76)
    print(f"LOCAL CPR UPGRADE COMPLETE | Geolocated Aircraft: {before_geo} -> {after_geo} (out of {len(ac_map)})")
    print("=" * 76)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
